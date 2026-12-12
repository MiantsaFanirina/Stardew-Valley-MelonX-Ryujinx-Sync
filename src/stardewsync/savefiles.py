"""Stardew Valley save inspection.

A Stardew Valley farm folder contains plain XML:

* ``SaveGameInfo`` -- a ``<Farmer>`` element with name, farm name, game
  version and the in-game calendar date (year/season/day) plus
  ``millisecondsPlayed``.
* ``<FarmName>_<uniqueId>`` -- the ``<SaveGame>`` element with the whole farm.

Both files are required and both are copied verbatim.  Switch saves written by
Ryujinx/MeloNX use exactly the same layout, so no conversion is needed.
"""

from __future__ import annotations

import hashlib
import json
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .fsutil import safe_relpath, sha256_file

SEASONS = {"spring": 0, "summer": 1, "fall": 2, "winter": 3}

# Ryujinx container bookkeeping that is not part of the game's save data.
EXCLUDED_NAMES = {".lock", "ExtraData0", "ExtraData1", ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = (".tmp", ".partial", "~")


@dataclass(frozen=True)
class FileEntry:
    path: str
    sha256: str
    size: int
    mtime_ns: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
        }


@dataclass
class SaveMeta:
    save_id: str = ""
    farm_name: str | None = None
    player_name: str | None = None
    game_version: str | None = None
    year: int = 0
    season: int = 0
    day: int = 0
    milliseconds_played: int = 0
    unique_id: str | None = None
    mtime_ns: int = 0

    @property
    def in_game_day(self) -> int:
        return self.year * 112 + self.season * 28 + self.day

    @property
    def label(self) -> str:
        names = [p for p in (self.farm_name, self.player_name) if p]
        who = " / ".join(names) if names else self.save_id
        return f"{who} (Y{self.year} {['Spring','Summer','Fall','Winter'][self.season]} {self.day})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "save_id": self.save_id,
            "farm_name": self.farm_name,
            "player_name": self.player_name,
            "game_version": self.game_version,
            "year": self.year,
            "season": self.season,
            "season_name": ["spring", "summer", "fall", "winter"][self.season],
            "day": self.day,
            "in_game_day": self.in_game_day,
            "milliseconds_played": self.milliseconds_played,
            "unique_id": self.unique_id,
            "mtime_ns": self.mtime_ns,
            "label": self.label,
        }


@dataclass
class Manifest:
    save_id: str
    version_id: str
    files: dict[str, FileEntry]
    meta: SaveMeta
    total_size: int = 0

    def __post_init__(self) -> None:
        if not self.total_size:
            self.total_size = sum(f.size for f in self.files.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "save_id": self.save_id,
            "version": self.version_id,
            "files": [self.files[k].to_dict() for k in sorted(self.files)],
            "meta": self.meta.to_dict(),
            "total_size": self.total_size,
            "file_count": len(self.files),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Manifest":
        files = {}
        for item in data.get("files", []):
            rel = safe_relpath(item["path"])
            files[rel] = FileEntry(
                path=rel,
                sha256=str(item["sha256"]).lower(),
                size=int(item["size"]),
                mtime_ns=int(item.get("mtime_ns", 0)),
            )
        meta_data = data.get("meta", {}) or {}
        meta = SaveMeta(
            save_id=data.get("save_id", meta_data.get("save_id", "")),
            farm_name=meta_data.get("farm_name"),
            player_name=meta_data.get("player_name"),
            game_version=meta_data.get("game_version"),
            year=int(meta_data.get("year", 0)),
            season=int(meta_data.get("season", 0)),
            day=int(meta_data.get("day", 0)),
            milliseconds_played=int(meta_data.get("milliseconds_played", 0)),
            unique_id=meta_data.get("unique_id"),
            mtime_ns=int(meta_data.get("mtime_ns", 0)),
        )
        return cls(
            save_id=data.get("save_id", ""),
            version_id=data["version"],
            files=files,
            meta=meta,
            total_size=int(data.get("total_size", 0)),
        )


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    meta: SaveMeta | None = None

    def raise_if_invalid(self) -> None:
        if not self.ok:
            raise InvalidSaveError("; ".join(self.errors) or "invalid save")


class InvalidSaveError(ValueError):
    """The uploaded folder is not a valid Stardew Valley save."""


def is_excluded(name: str) -> bool:
    return name in EXCLUDED_NAMES or name.startswith(".") or name.endswith(EXCLUDED_SUFFIXES)


def iter_save_files(root: str | Path) -> list[tuple[str, Path]]:
    """Return (relative path, absolute path) for every save data file."""
    root_path = Path(root)
    results: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = sorted(d for d in dirnames if not is_excluded(d))
        for name in sorted(filenames):
            if is_excluded(name):
                continue
            absolute = Path(dirpath) / name
            if not absolute.is_file():
                continue
            rel = absolute.relative_to(root_path).as_posix()
            results.append((safe_relpath(rel), absolute))
    return results


def compute_version_id(files: dict[str, FileEntry]) -> str:
    payload = json.dumps(
        [[rel, files[rel].sha256, files[rel].size] for rel in sorted(files)],
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _text(element: ET.Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return value or None


def _child_text(root: ET.Element, *names: str) -> str | None:
    for name in names:
        for child in root:
            if child.tag.lower() == name.lower():
                value = _text(child)
                if value is not None:
                    return value
    return None


def _int(value: str | None, default: int = 0) -> int:
    try:
        return int(float(value)) if value is not None else default
    except (TypeError, ValueError):
        return default


def parse_savegameinfo(data: bytes, save_id: str = "") -> SaveMeta:
    root = ET.fromstring(data)
    if root.tag.lower() not in {"farmer", "savegameinfo"}:
        raise InvalidSaveError(f"SaveGameInfo has unexpected root element <{root.tag}>")

    # In some versions the farmer element is wrapped in <SaveGameInfo>.
    farmer = root
    if root.tag.lower() == "savegameinfo":
        for child in root:
            if child.tag.lower() == "farmer":
                farmer = child
                break

    season_text = (_child_text(farmer, "season", "Season") or "spring").lower()
    version = _child_text(farmer, "gameVersion", "game_version")
    unique = save_id.rsplit("_", 1)[-1] if "_" in save_id else None
    return SaveMeta(
        save_id=save_id,
        farm_name=_child_text(farmer, "farmName", "farm_name"),
        player_name=_child_text(farmer, "name", "playerName"),
        game_version=version,
        year=_int(_child_text(farmer, "year")),
        season=SEASONS.get(season_text, 0),
        day=_int(_child_text(farmer, "day")),
        milliseconds_played=_int(_child_text(farmer, "millisecondsPlayed", "millisecondsPlayedUInt")),
        unique_id=unique,
    )


def _looks_like_save_game(head: bytes) -> bool:
    """A main save file is either plain XML or gzip-compressed XML."""
    return b"<SaveGame" in head or head.startswith(b"\x1f\x8b")


def validate_save_dir(root: str | Path, save_id: str | None = None, max_file_mb: int = 256) -> ValidationResult:
    root = Path(root)
    errors: list[str] = []
    warnings: list[str] = []
    meta: SaveMeta | None = None

    if not root.is_dir():
        return ValidationResult(False, [f"save folder does not exist: {root}"])

    files = iter_save_files(root)
    if not files:
        return ValidationResult(False, ["save folder is empty"])

    info_path = root / "SaveGameInfo"
    if not info_path.is_file():
        errors.append("missing SaveGameInfo")
    else:
        try:
            raw = info_path.read_bytes()
            if len(raw) == 0:
                errors.append("SaveGameInfo is empty")
            elif len(raw) > 2 * 1024 * 1024:
                errors.append("SaveGameInfo is implausibly large")
            else:
                meta = parse_savegameinfo(raw, save_id or root.name)
        except ET.ParseError as exc:
            errors.append(f"SaveGameInfo is not valid XML: {exc}")
        except InvalidSaveError as exc:
            errors.append(str(exc))

    main_candidates = [rel for rel, _ in files if rel != "SaveGameInfo" and "/" not in rel]
    main_path = None
    if save_id or root.name:
        expected = save_id or root.name
        if (root / expected).is_file():
            main_path = root / expected
    if main_path is None:
        for rel in main_candidates:
            candidate = root / rel
            try:
                head = candidate.read_bytes()[:4096]
            except OSError as exc:
                errors.append(f"cannot read {rel}: {exc}")
                continue
            if _looks_like_save_game(head):
                main_path = candidate
                break
    if main_path is None:
        errors.append("missing main <SaveGame> file (farm file)")

    for rel, absolute in files:
        size = absolute.stat().st_size
        if size == 0:
            errors.append(f"{rel} is empty")
        elif size > max_file_mb * 1024 * 1024:
            errors.append(f"{rel} exceeds {max_file_mb} MB")
        if rel != "SaveGameInfo":
            try:
                with open(absolute, "rb") as fh:
                    head = fh.read(2048)
                if b"\x00" in head:
                    warnings.append(f"{rel} contains NUL bytes in its header")
            except OSError as exc:
                errors.append(f"cannot read {rel}: {exc}")

    if meta is not None:
        meta.mtime_ns = max((p.stat().st_mtime_ns for _, p in files), default=0)
        meta.save_id = save_id or root.name
        if meta.game_version is None:
            warnings.append("SaveGameInfo has no gameVersion")

    return ValidationResult(not errors, errors, warnings, meta)


def build_manifest(root: str | Path, save_id: str | None = None) -> Manifest:
    root = Path(root)
    sid = save_id or root.name
    files: dict[str, FileEntry] = {}
    for rel, absolute in iter_save_files(root):
        stat = absolute.stat()
        files[rel] = FileEntry(
            path=rel,
            sha256=sha256_file(absolute),
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
        )
    meta = SaveMeta(save_id=sid)
    info = root / "SaveGameInfo"
    if info.is_file():
        try:
            meta = parse_savegameinfo(info.read_bytes(), sid)
        except (ET.ParseError, InvalidSaveError):
            pass
    meta.save_id = sid
    meta.mtime_ns = max((f.mtime_ns for f in files.values()), default=0)
    return Manifest(save_id=sid, version_id=compute_version_id(files), files=files, meta=meta)


def rank_key(meta: SaveMeta | dict[str, Any]) -> list[int]:
    """Ordering used to decide which save is newest.

    In-game progress beats wall-clock time: a farm that reached Y3 Summer 12
    is newer than one at Y3 Summer 5, regardless of file timestamps.  Time
    played and the game version break ties; if everything is equal the saves
    are considered equally new and the conflict can only be resolved by a
    human.
    """
    if isinstance(meta, SaveMeta):
        year, season, day = meta.year, meta.season, meta.day
        played = meta.milliseconds_played
        version = meta.game_version
    else:
        year = int(meta.get("year", 0))
        season = int(meta.get("season", 0))
        day = int(meta.get("day", 0))
        played = int(meta.get("milliseconds_played", 0))
        version = meta.get("game_version")

    version_parts = [0, 0, 0]
    if version:
        for i, piece in enumerate(str(version).split(".")[:3]):
            try:
                version_parts[i] = int(piece)
            except ValueError:
                version_parts[i] = 0
    return [year * 112 + season * 28 + day, played, *version_parts]


def describe_rank(key: list[int] | None) -> str:
    if not key:
        return "unknown"
    day = key[0]
    return f"day {day} (Y{day // 112 + 1 if day else 0})"
