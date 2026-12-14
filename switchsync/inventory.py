"""Read save folders, name their games, and hash the files that matter."""

from __future__ import annotations

import ctypes
import hashlib
import json
import re
from collections import defaultdict
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

from .identity import SaveIdentity, SaveIdentityError, read_save_identity

# Files that are not part of the game save. .lock is an emulator lock file.
# ExtraData is the header used to identify the save; iCloud can rewrite header
# bytes without the farm, progress, or profile files changing, so it is not
# part of the content hash. It is still copied when a save is synchronized.
SKIP_NAMES = {".lock", "desktop.ini", "Thumbs.db"}
HEADER_NAMES = {"ExtraData0", "ExtraData1"}

FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
UNAVAILABLE_ATTRIBUTES = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


class CloudFileUnavailable(Exception):
    """An iCloud file is still a placeholder and must not be copied."""


@dataclass
class SaveLocation:
    save_id: str
    path: Path
    identity: SaveIdentity
    game_name: str
    unavailable_files: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.game_name} [{self.save_id}]"


@dataclass
class PairedSave:
    identity: SaveIdentity
    game_name: str
    icloud: SaveLocation | None
    ryujinx: SaveLocation | None

    @property
    def paired(self) -> bool:
        return self.icloud is not None and self.ryujinx is not None


def _file_attributes(path: Path) -> int | None:
    get_attributes = ctypes.windll.kernel32.GetFileAttributesW
    get_attributes.argtypes = [wintypes.LPCWSTR]
    get_attributes.restype = wintypes.DWORD
    value = get_attributes(str(path))
    if value == 0xFFFFFFFF:
        return None
    return int(value)


def is_cloud_placeholder(path: Path) -> bool:
    attributes = _file_attributes(path)
    if attributes is None:
        return False
    return bool(attributes & UNAVAILABLE_ATTRIBUTES)


def load_game_names(games_dir: Path) -> dict[str, str]:
    """Read Ryujinx's per-game metadata.json files, keyed by title id."""
    names: dict[str, str] = {}
    if not games_dir.is_dir():
        return names
    for metadata_path in games_dir.glob("*/gui/metadata.json"):
        title_id = metadata_path.parents[1].name.lower()
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        title = payload.get("title")
        if isinstance(title, str) and title.strip():
            names[title_id] = title.strip()
    return names


def scan_saves(
    save_root: Path,
    game_names: dict[str, str],
    repair: bool = False,
    quarantine_root: Path | None = None,
) -> list[SaveLocation]:
    locations: list[SaveLocation] = []
    if not save_root.is_dir():
        return locations
    for child in sorted(save_root.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        try:
            identity = read_save_identity(
                child, repair=repair, quarantine_root=quarantine_root
            )
        except SaveIdentityError:
            continue
        unavailable = [
            path.relative_to(child).as_posix()
            for path in child.rglob("*")
            if path.is_file() and is_cloud_placeholder(path)
        ]
        locations.append(
            SaveLocation(
                save_id=child.name,
                path=child,
                identity=identity,
                game_name=game_names.get(identity.title_id, identity.title_id),
                unavailable_files=unavailable,
            )
        )
    return locations


def _make_pair(
    icloud: SaveLocation | None, ryujinx: SaveLocation | None
) -> PairedSave:
    """Build one pair. The Ryujinx identity is the state key, so the baseline
    recorded before this version still matches."""
    present = [item for item in (icloud, ryujinx) if item is not None]
    identity = ryujinx.identity if ryujinx is not None else icloud.identity  # type: ignore[union-attr]
    title_id = present[0].identity.title_id
    named = [item.game_name for item in present if item.game_name != title_id]
    game_name = named[0] if named else title_id
    return PairedSave(
        identity=identity,
        game_name=game_name,
        icloud=icloud,
        ryujinx=ryujinx,
    )


def pair_saves(
    icloud_saves: list[SaveLocation],
    ryujinx_saves: list[SaveLocation],
) -> tuple[list[PairedSave], list[str]]:
    """Pair the two sides. Matching is tolerant on purpose.

    MelonX and Ryujinx do not store the same numbers for the same game. The
    user id is created on each device, and the save type can differ too. A
    strict match on every header field hid real pairs (Hollow Knight on both
    emulators was one), so pairing runs in three passes:

    1. same title, save type, save index and user id: exact,
    2. same title, save type and save index: the user id differs,
    3. same title only, with one save on each side: the save shape differs.

    A save with no twin on the other side is still listed, so the window can
    show it and create the missing folder.
    """
    problems: list[str] = []
    pairs: list[PairedSave] = []
    used_icloud: set[int] = set()
    used_ryujinx: set[int] = set()

    def group(items: list[SaveLocation], attr: str) -> dict[str, list[SaveLocation]]:
        grouped: dict[str, list[SaveLocation]] = defaultdict(list)
        for item in items:
            grouped[getattr(item.identity, attr)].append(item)
        return grouped

    icloud_by_key = group(icloud_saves, "pair_key")
    ryujinx_by_key = group(ryujinx_saves, "pair_key")

    for key in sorted(set(icloud_by_key) | set(ryujinx_by_key)):
        left_group = icloud_by_key.get(key, [])
        right_group = ryujinx_by_key.get(key, [])
        # Pass 1: the same profile, so the same user id.
        for save in left_group:
            if id(save) in used_icloud:
                continue
            mate = next(
                (
                    other
                    for other in right_group
                    if id(other) not in used_ryujinx
                    and other.identity.user_id == save.identity.user_id
                ),
                None,
            )
            if mate is not None:
                used_icloud.add(id(save))
                used_ryujinx.add(id(mate))
                pairs.append(_make_pair(save, mate))
        # Pass 2: one save on each side, so the same save with another user id.
        left_rest = [item for item in left_group if id(item) not in used_icloud]
        right_rest = [item for item in right_group if id(item) not in used_ryujinx]
        if len(left_rest) == 1 and len(right_rest) == 1:
            used_icloud.add(id(left_rest[0]))
            used_ryujinx.add(id(right_rest[0]))
            pairs.append(_make_pair(left_rest[0], right_rest[0]))

    # Pass 3: the save type or save index differs, but the game has one save
    # on each side, so it is still the same game.
    left_over = [item for item in icloud_saves if id(item) not in used_icloud]
    right_over = [item for item in ryujinx_saves if id(item) not in used_ryujinx]
    icloud_by_title = group(left_over, "title_key")
    ryujinx_by_title = group(right_over, "title_key")
    for title in sorted(set(icloud_by_title) | set(ryujinx_by_title)):
        left_group = icloud_by_title.get(title, [])
        right_group = ryujinx_by_title.get(title, [])
        if len(left_group) == 1 and len(right_group) == 1:
            used_icloud.add(id(left_group[0]))
            used_ryujinx.add(id(right_group[0]))
            pairs.append(_make_pair(left_group[0], right_group[0]))

    # Whatever is left: a save on one side only, or a real duplicate.
    left_over = [item for item in icloud_saves if id(item) not in used_icloud]
    right_over = [item for item in ryujinx_saves if id(item) not in used_ryujinx]
    icloud_by_title = group(left_over, "title_key")
    ryujinx_by_title = group(right_over, "title_key")
    paired_titles = {pair.identity.title_id for pair in pairs}
    for title in sorted(set(icloud_by_title) | set(ryujinx_by_title)):
        left_group = icloud_by_title.get(title, [])
        right_group = ryujinx_by_title.get(title, [])
        if title in paired_titles:
            # A second save folder for a game that is already paired. It is a
            # leftover, not a second game, so it is reported and not listed.
            sample = (left_group or right_group)[0]
            problems.append(
                f"{sample.game_name}: a second save folder was found and was "
                "left alone. Only the paired copy is synced."
            )
            continue
        if len(left_group) > 1 or len(right_group) > 1:
            sample = (left_group or right_group)[0]
            problems.append(
                f"{sample.game_name} ({sample.identity.describe()}) appears more "
                "than once on one side; those saves were left untouched."
            )
            continue
        pairs.append(
            _make_pair(
                left_group[0] if left_group else None,
                right_group[0] if right_group else None,
            )
        )

    pairs.sort(key=lambda item: (item.game_name.lower(), item.identity.key))
    return pairs, problems


# iCloud does not overwrite a name it already has. It writes ``caption 2.jpg``
# next to ``caption.jpg``, or ``ExtraData0(1)`` next to its header. Those copies
# are not game data, and treating them as data made one side look newer than the
# other. A name only counts as such a copy when its plain partner is right there.
CONFLICT_NAME = re.compile(
    r"^(?P<base>.+?)(?: \(\d+\)|\(\d+\)| \d+)(?P<ext>\.[^.]*)?$"
)


def is_header_name(name: str) -> bool:
    """True for a save header, including a renamed one such as ExtraData0(1)."""
    return name.startswith("ExtraData")


def conflict_base(relative: str) -> str | None:
    """The plain name an iCloud conflict copy shadows, or None."""
    folder, _, name = relative.rpartition("/")
    match = CONFLICT_NAME.match(name)
    if match is None:
        return None
    base = f"{match.group('base')}{match.group('ext') or ''}"
    return f"{folder}/{base}" if folder else base


def drop_conflict_copies(files: dict[str, Path]) -> dict[str, Path]:
    """Remove iCloud copies whose plain partner is in the same folder."""
    names = set(files)
    return {
        relative: path
        for relative, path in files.items()
        if conflict_base(relative) not in names
    }


def content_files(save_dir: Path, icloud: bool = False) -> dict[str, Path]:
    """Game files inside a save, relative to the save-id folder.

    Commit directories ``0`` and ``1`` are included. The lock file and the
    ExtraData headers are not. With ``icloud``, copies that iCloud made to
    avoid overwriting a name are left out too.
    """
    files: dict[str, Path] = {}
    for path in save_dir.rglob("*"):
        if not path.is_file() or path.name in SKIP_NAMES or is_header_name(path.name):
            continue
        files[path.relative_to(save_dir).as_posix()] = path
    if icloud:
        files = drop_conflict_copies(files)
    return files


def has_content(location: SaveLocation) -> bool:
    """True when the save folder holds game files, not only a header.

    A folder with an ExtraData header and nothing else is not a save: it is a
    leftover from a folder that was made but never written. Treating it as a
    real copy made a game look present on a device that never ran it.
    """
    try:
        return any(True for _ in content_files(location.path))
    except OSError:
        return False


def hash_file(path: Path) -> str:
    if is_cloud_placeholder(path):
        raise CloudFileUnavailable(str(path))
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_tree(files: dict[str, Path]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for relative, path in sorted(files.items()):
        hashes[relative] = hash_file(path)
    return hashes


def hashes_match(left: dict[str, str], right: dict[str, str]) -> bool:
    return left == right
