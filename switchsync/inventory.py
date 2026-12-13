"""Read save folders, name their games, and hash the files that matter."""

from __future__ import annotations

import ctypes
import hashlib
import json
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


def pair_saves(
    icloud_saves: list[SaveLocation],
    ryujinx_saves: list[SaveLocation],
) -> tuple[list[PairedSave], list[str]]:
    """Pair saves by identity. Duplicate identities are reported and skipped."""
    problems: list[str] = []
    grouped: dict[str, dict[str, list[SaveLocation]]] = {
        "icloud": defaultdict(list),
        "ryujinx": defaultdict(list),
    }
    for location in icloud_saves:
        grouped["icloud"][location.identity.key].append(location)
    for location in ryujinx_saves:
        grouped["ryujinx"][location.identity.key].append(location)

    keys = set(grouped["icloud"]) | set(grouped["ryujinx"])
    pairs: list[PairedSave] = []
    for key in sorted(keys):
        icloud_group = grouped["icloud"].get(key, [])
        ryujinx_group = grouped["ryujinx"].get(key, [])
        present = icloud_group + ryujinx_group
        identity = present[0].identity
        named = [item.game_name for item in present if item.game_name != identity.title_id]
        game_name = named[0] if named else identity.title_id
        if len(icloud_group) > 1 or len(ryujinx_group) > 1:
            problems.append(
                f"{game_name} ({identity.describe()}) appears more than once "
                "on one side; that save was left untouched."
            )
            continue
        pairs.append(
            PairedSave(
                identity=identity,
                game_name=game_name,
                icloud=icloud_group[0] if icloud_group else None,
                ryujinx=ryujinx_group[0] if ryujinx_group else None,
            )
        )
    return pairs, problems


def content_files(save_dir: Path) -> dict[str, Path]:
    """Game files inside a save, relative to the save-id folder.

    Commit directories ``0`` and ``1`` are included. The lock file and the
    ExtraData headers are not.
    """
    files: dict[str, Path] = {}
    for path in save_dir.rglob("*"):
        if not path.is_file() or path.name in SKIP_NAMES or path.name in HEADER_NAMES:
            continue
        files[path.relative_to(save_dir).as_posix()] = path
    return files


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
