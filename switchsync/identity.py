"""Identify a Switch save by the title stored inside it, not by its folder name.

MelonX and Ryujinx each assign their own save-data id (the folder name
``000000000000000a`` and so on). Those ids are allocated independently, so the
same folder name can be a different game on each side.

Both emulators store a 512-byte Nintendo save-data header named ``ExtraData0``
and ``ExtraData1``. The first fields of that header are the standard
SaveDataAttribute:

- offset 0x00, 8 bytes, little-endian: title id (program id)
- offset 0x08, 16 bytes: user id
- offset 0x20, 1 byte: save type (account, device, bcat, ...)
- offset 0x22, 2 bytes, little-endian: save index

One game can own more than one save. Animal Crossing, for example, has a
device save and a BCAT save with the same title id and different types. The
identity used for pairing is title id + save type + save index + user id.

iCloud sometimes renames a header when two copies collide, for example
``ExtraData0(1)``. The header is still valid inside, so the plain name is
looked up first, then those renamed copies. A copy that matches the save is
renamed back to the plain name.
"""

from __future__ import annotations

import shutil
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

EXTRA_DATA_SIZE = 0x200
ATTRIBUTE_SIZE = 0x40
HEADER_NAMES = ("ExtraData0", "ExtraData1")

SAVE_TYPE_NAMES = {
    0: "System",
    1: "Account",
    2: "Bcat",
    3: "Device",
    4: "Temporary",
    5: "Cache",
    6: "SystemBcat",
}


class SaveIdentityError(Exception):
    """ExtraData is missing, truncated, or does not contain a title id."""


@dataclass(frozen=True)
class SaveIdentity:
    title_id: str
    user_id: str
    save_type: int
    save_index: int

    @property
    def pair_key(self) -> str:
        """Title, save type and save index, without the user id.

        MelonX and Ryujinx each create their own user id for the same person,
        so a save that exists on both sides often carries a different user id
        there. The game and the save slot are the same save; the user id only
        tells two profiles apart.
        """
        return f"{self.title_id}|{self.save_type}|{self.save_index}"

    @property
    def title_key(self) -> str:
        return self.title_id

    @property
    def key(self) -> str:
        return f"{self.title_id}|{self.save_type}|{self.save_index}|{self.user_id}"

    @property
    def save_type_name(self) -> str:
        return SAVE_TYPE_NAMES.get(self.save_type, f"Type{self.save_type}")

    def describe(self) -> str:
        return (
            f"{self.title_id} {self.save_type_name} index {self.save_index}"
        )


def parse_extra_data(data: bytes) -> SaveIdentity:
    if len(data) < ATTRIBUTE_SIZE:
        raise SaveIdentityError(
            f"ExtraData is {len(data)} bytes; a save header is {EXTRA_DATA_SIZE} bytes"
        )
    program_id = struct.unpack_from("<Q", data, 0)[0]
    if program_id == 0:
        raise SaveIdentityError("ExtraData does not contain a title id")
    user_id = data[0x08:0x18].hex()
    save_type = data[0x20]
    save_index = struct.unpack_from("<H", data, 0x22)[0]
    return SaveIdentity(
        title_id=f"{program_id:016x}",
        user_id=user_id,
        save_type=save_type,
        save_index=save_index,
    )


def header_candidates(save_dir: Path, name: str) -> list[Path]:
    """The plain header first, then any renamed copy such as ``ExtraData0(1)``."""
    plain = save_dir / name
    found: list[Path] = [plain] if plain.is_file() else []
    try:
        children = sorted(save_dir.iterdir(), key=lambda item: item.name)
    except OSError:
        return found
    for path in children:
        if not path.is_file() or path.name == name:
            continue
        if not path.name.startswith(name) or path.name.endswith(".__sync_tmp__"):
            continue
        found.append(path)
    return found


def _parse(path: Path) -> SaveIdentity | None:
    try:
        return parse_extra_data(path.read_bytes())
    except (OSError, SaveIdentityError):
        return None


def _quarantine(path: Path, root: Path, save_id: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = root / f"{stamp}-{save_id}" / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(target))
    return target


def _mismatch_message(save_dir: Path, parsed: dict[str, list[tuple[Path, SaveIdentity | None]]]) -> str:
    described = []
    for name, entries in parsed.items():
        for path, identity in entries:
            if identity is not None:
                described.append(f"{path.name} is {identity.describe()}")
    return f"{save_dir.name} headers do not name the same save: {'; '.join(described)}"


def repair_headers(
    save_dir: Path,
    parsed: dict[str, list[tuple[Path, SaveIdentity | None]]],
    identity: SaveIdentity,
    quarantine_root: Path | None,
) -> list[Path]:
    """Give every matching header its plain name. Returns the paths it renamed."""
    renamed: list[Path] = []
    for name, entries in parsed.items():
        plain = save_dir / name
        if any(path == plain and value == identity for path, value in entries):
            continue
        matching = [
            path for path, value in entries if value == identity and path != plain
        ]
        if not matching:
            continue
        chosen = matching[0]
        if plain.is_file():
            if quarantine_root is None:
                continue
            _quarantine(plain, quarantine_root, save_dir.name)
        chosen.rename(plain)
        renamed.append(plain)
    return renamed


def read_save_identity(
    save_dir: Path,
    repair: bool = False,
    quarantine_root: Path | None = None,
) -> SaveIdentity:
    """Read the title identity from a save folder.

    ExtraData0 and ExtraData1 are the two commit headers. They must name the
    same save. A mismatch means the folder is not safe to synchronize.

    With ``repair``, a renamed header that names the save is put back under its
    plain name, and any header it replaced is moved to ``quarantine_root``.
    """
    parsed = {name: [(path, _parse(path)) for path in header_candidates(save_dir, name)] for name in HEADER_NAMES}
    valid = [identity for entries in parsed.values() for _path, identity in entries if identity is not None]
    if not valid:
        primary = save_dir / "ExtraData0"
        if not primary.is_file() and not header_candidates(save_dir, "ExtraData0"):
            raise SaveIdentityError(f"missing {primary}")
        raise SaveIdentityError(f"{save_dir.name} ExtraData does not contain a title id")
    identities = {identity for identity in valid}
    if len(identities) > 1:
        raise SaveIdentityError(_mismatch_message(save_dir, parsed))
    identity = valid[0]
    if repair:
        repair_headers(save_dir, parsed, identity, quarantine_root)
    return identity
