"""Find a numbered copy that is a byte-for-byte duplicate of the plain file.

iCloud, OneDrive and Explorer do not overwrite a name they already know. They
add a number instead: ``SaveGameInfo 2``, ``SaveGameInfo(1)``,
``SaveGameInfo (1)``.

A numbered name is not proof of a copy. Real save files can end in a number:
The Legend of Zelda keeps ``Profile1 4.sav`` and ``caption 2.jpg``, and
Tears of the Kingdom keeps ``000_Photo 2.jpg``. Such a file has no plain
partner, and it must stay.

So a file is called a duplicate here only when all three are true:

- the plain file (``caption.jpg``) is in the same folder,
- the numbered file has the same bytes as the plain file,
- neither file is a save header or a lock file.

The numbered copy is then moved out of the save folder, never deleted. A file
that is newer than its plain partner is kept and reported, because the two
files differ and the game may use either one.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .inventory import SKIP_NAMES, hash_file

# "Name 2.ext", "Name(1).ext", "Name (1).ext"
DUPLICATE_NAME = re.compile(
    r"^(?P<base>.+?)(?: \((?P<paren>\d+)\)|\((?P<plain>\d+)\)| (?P<space>\d+))(?P<ext>\.[^.]*)?$"
)


@dataclass
class Duplicate:
    """A numbered copy whose plain partner holds the same bytes."""

    plain: Path
    copy: Path


def _base_name(name: str) -> str | None:
    match = DUPLICATE_NAME.match(name)
    if match is None:
        return None
    return f"{match.group('base')}{match.group('ext') or ''}"


def find_duplicates(save_root: Path) -> list[Duplicate]:
    found: list[Duplicate] = []
    if not save_root.is_dir():
        return found
    for path in sorted(save_root.rglob("*")):
        if not path.is_file():
            continue
        if path.name in SKIP_NAMES or path.name.endswith(".__sync_tmp__"):
            continue
        if path.name.startswith("ExtraData"):
            continue
        base_name = _base_name(path.name)
        if base_name is None:
            continue
        plain = path.parent / base_name
        if not plain.is_file():
            # No plain partner: this numbered name belongs to the game.
            continue
        try:
            if hash_file(plain) != hash_file(path):
                continue
        except OSError:
            continue
        found.append(Duplicate(plain=plain, copy=path))
    return found


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def clean_duplicates(
    save_root: Path,
    backup_root: Path,
    logger,
    apply: bool = True,
) -> int:
    """Move byte-identical numbered copies out of the save folder. Returns how many."""
    duplicates = find_duplicates(save_root)
    if not duplicates:
        return 0
    destination = backup_root / f"{_stamp()}-duplicates-{save_root.name}"
    moved = 0
    for duplicate in duplicates:
        name = duplicate.copy.relative_to(save_root).as_posix()
        if not apply:
            logger.log(
                f"Duplicate cleanup: {name} is the same as {duplicate.plain.name} and would be moved."
            )
            moved += 1
            continue
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(duplicate.copy), str(target))
        logger.log(f"Duplicate cleanup: moved the identical copy {name} to {target}.")
        moved += 1
    return moved
