"""Discovery of Stardew Valley save folders for Ryujinx (and optionally the
native PC build)."""

from __future__ import annotations

import logging
import os
import string
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .savefiles import Manifest, SaveMeta, build_manifest, rank_key

log = logging.getLogger(__name__)

_AUTO_ROOT_CACHE_SECONDS = 60.0
_AUTO_ROOT_CACHE: dict[tuple[str, str, str], tuple[float, tuple[Path, ...]]] = {}
_PRUNED_DIRS = {
    "$recycle.bin",
    ".git",
    ".venv",
    "appdata",
    "node_modules",
    "program files",
    "program files (x86)",
    "programdata",
    "system volume information",
    "windows",
}


@dataclass
class DiscoveredSave:
    save_id: str
    path: Path
    source: str
    manifest: Manifest

    @property
    def meta(self) -> SaveMeta:
        return self.manifest.meta

    def to_dict(self) -> dict:
        return {
            "save_id": self.save_id,
            "path": str(self.path),
            "source": self.source,
            "version": self.manifest.version_id,
            "file_count": len(self.manifest.files),
            "total_size": self.manifest.total_size,
            "meta": self.manifest.meta.to_dict(),
            "rank": rank_key(self.manifest.meta),
        }


def _walk_title_dirs(root: Path, title_id: str, max_depth: int = 6):
    """Yield directories directly below a folder named ``title_id``."""
    if not root.is_dir():
        return
    base_depth = len(root.parts)
    for dirpath, dirnames, _ in os.walk(root):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        if depth > max_depth:
            dirnames[:] = []
            continue
        if current.name.lower() == title_id.lower():
            for child in list(dirnames):
                yield current / child
            dirnames[:] = []


def _known_ryujinx_roots(home: Path, appdata: str, localappdata: str) -> list[Path]:
    candidates = [
        Path(appdata) / "Ryujinx" / "bis" / "user" / "save" if appdata else None,
        Path(localappdata) / "Ryujinx" / "bis" / "user" / "save" if localappdata else None,
        Path(localappdata) / "Programs" / "Ryujinx" / "portable" / "bis" / "user" / "save"
        if localappdata
        else None,
        home / ".config" / "Ryujinx" / "bis" / "user" / "save",
        home / "Ryujinx" / "portable" / "bis" / "user" / "save",
        home / "Documents" / "Ryujinx" / "portable" / "bis" / "user" / "save",
        home / "Downloads" / "Ryujinx" / "portable" / "bis" / "user" / "save",
        home / "Desktop" / "Ryujinx" / "portable" / "bis" / "user" / "save",
    ]
    if home.anchor:
        drive_root = Path(home.anchor)
        candidates.extend(
            drive_root / program_files / "Ryujinx" / "portable" / "bis" / "user" / "save"
            for program_files in ("Program Files", "Program Files (x86)")
        )
    return [path for path in candidates if path is not None]


def _search_roots(home: Path) -> list[Path]:
    roots = [
        home / name
        for name in ("Ryujinx", "Games", "Emulators", "Emulation", "Switch", "Nintendo")
    ]
    containers = [home / name for name in ("Downloads", "Documents", "Desktop")]
    try:
        containers.extend(
            child / name
            for child in home.iterdir()
            if child.is_dir() and child.name.lower().startswith("onedrive")
            for name in ("Downloads", "Documents", "Desktop")
        )
    except OSError:
        pass
    likely_names = {"games", "emulators", "emulation", "switch", "nintendo"}
    for container in containers:
        try:
            roots.extend(
                child
                for child in container.iterdir()
                if child.is_dir()
                and ("ryujinx" in child.name.lower() or child.name.lower() in likely_names)
            )
        except OSError:
            continue

    home_drive = home.anchor.lower()
    if home.anchor:
        roots.extend(
            Path(home.anchor) / name
            for name in ("Ryujinx", "Emulators", "Games", "Emulation", "Switch")
        )
    for letter in string.ascii_uppercase:
        drive = Path(f"{letter}:\\")
        if drive.anchor.lower() == home_drive or not drive.is_dir():
            continue
        roots.extend(
            drive / name for name in ("Ryujinx", "Emulators", "Games", "Emulation", "Switch")
        )
    unique = {str(root.resolve()).casefold(): root for root in roots if root.is_dir()}
    return list(unique.values())


def _find_save_directories(root: Path, max_depth: int = 9) -> list[Path]:
    found: list[Path] = []
    base_depth = len(root.parts)
    for dirpath, dirnames, _ in os.walk(root):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        dirnames[:] = [name for name in dirnames if name.lower() not in _PRUNED_DIRS]
        if depth >= max_depth:
            dirnames[:] = []
        if current.name.lower() == "user" and current.parent.name.lower() == "bis":
            save_dir = current / "save"
            if save_dir.is_dir():
                found.append(save_dir)
            dirnames[:] = []
    return found


def _auto_ryujinx_roots() -> list[Path]:
    home = Path.home()
    appdata = os.environ.get("APPDATA", "")
    localappdata = os.environ.get("LOCALAPPDATA", "")
    cache_key = (str(home), appdata, localappdata)
    now = time.monotonic()
    cached = _AUTO_ROOT_CACHE.get(cache_key)
    if cached and now - cached[0] < _AUTO_ROOT_CACHE_SECONDS:
        return list(cached[1])

    candidates = _known_ryujinx_roots(home, appdata, localappdata)
    for search_root in _search_roots(home):
        candidates.extend(_find_save_directories(search_root))

    unique: dict[str, Path] = {}
    for candidate in candidates:
        if candidate.is_dir():
            unique[str(candidate.resolve()).casefold()] = candidate
    result = tuple(unique.values())
    _AUTO_ROOT_CACHE[cache_key] = (now, result)
    return list(result)


def _select_auto_ryujinx_root(settings: Settings) -> tuple[Path | None, list[Path]]:
    roots = _auto_ryujinx_roots()
    populated = [
        root
        for root in roots
        if next(_walk_title_dirs(root, settings.saves.title_id), None) is not None
    ]
    if len(populated) == 1:
        return populated[0], populated
    if len(populated) > 1:
        return None, populated
    if len(roots) == 1:
        return roots[0], roots
    return None, roots


def _farm_dirs(parent: Path) -> list[Path]:
    found: list[Path] = []
    try:
        entries = list(parent.iterdir())
    except OSError:
        return found
    for entry in entries:
        if entry.is_dir() and (entry / "SaveGameInfo").is_file():
            found.append(entry)
    return found


def candidate_roots(settings: Settings) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    if settings.saves.ryujinx_save_root:
        ryujinx = Path(settings.saves.ryujinx_save_root)
        if ryujinx.is_dir():
            roots.append(("ryujinx", ryujinx))
    else:
        ryujinx, candidates = _select_auto_ryujinx_root(settings)
        if ryujinx is not None:
            roots.append(("ryujinx", ryujinx))
        elif candidates:
            log.warning(
                "multiple Ryujinx save roots found; set saves.ryujinx_save_root to choose one: %s",
                ", ".join(str(path) for path in candidates),
            )
    native = Path(settings.saves.native_save_root) if settings.saves.native_save_root else None
    if native and native.is_dir():
        roots.append(("native", native))
    return roots


def discover_saves(
    settings: Settings, save_id: str | None = None, include_unvalidated: bool = False
) -> list[DiscoveredSave]:
    """Scan the configured roots. Unreadable or invalid folders are skipped."""
    results: dict[str, DiscoveredSave] = {}
    wanted = save_id or settings.saves.active_save_id or None

    for source, root in candidate_roots(settings):
        if source == "ryujinx":
            parents = list(_walk_title_dirs(root, settings.saves.title_id))
        else:
            parents = [root]
        for parent in parents:
            for farm in _farm_dirs(parent):
                if wanted and farm.name != wanted:
                    continue
                if not include_unvalidated and not _looks_complete(farm):
                    log.warning("skipping incomplete save folder %s", farm)
                    continue
                if farm.name in results:
                    continue
                try:
                    manifest = build_manifest(farm, farm.name)
                except OSError as exc:
                    log.warning("cannot read save %s: %s", farm, exc)
                    continue
                results[farm.name] = DiscoveredSave(
                    save_id=farm.name, path=farm, source=source, manifest=manifest
                )
    return sorted(results.values(), key=lambda s: rank_key(s.meta), reverse=True)


def _looks_like_save_game(head: bytes) -> bool:
    """A main save file is either plain XML or gzip-compressed XML."""
    if b"<SaveGame" in head:
        return True
    return head.startswith(b"\x1f\x8b")


def _looks_complete(farm: Path) -> bool:
    if not (farm / "SaveGameInfo").is_file():
        return False
    expected = farm / farm.name
    if expected.is_file():
        return True
    for entry in farm.iterdir():
        if entry.is_file() and entry.name != "SaveGameInfo" and entry.stat().st_size > 0:
            try:
                with open(entry, "rb") as fh:
                    if _looks_like_save_game(fh.read(4096)):
                        return True
            except OSError:
                return False
    return False


def select_active(settings: Settings, saves: list[DiscoveredSave] | None = None) -> DiscoveredSave | None:
    saves = saves if saves is not None else discover_saves(settings)
    if not saves:
        return None
    preferred = settings.saves.active_save_id
    if preferred:
        for save in saves:
            if save.save_id == preferred:
                return save
    return max(saves, key=lambda s: rank_key(s.meta))


def get_save(settings: Settings, save_id: str) -> DiscoveredSave | None:
    matches = discover_saves(settings, save_id=save_id)
    return matches[0] if matches else None


def pc_save_target(settings: Settings, save_id: str) -> Path:
    """Where a *new* save folder should be created on the PC.

    Used when the iPhone uploads the very first save and Ryujinx has never
    written one.  The Ryujinx profile id is auto-detected from existing save
    folders; the default profile of a fresh Ryujinx install is
    ``0000000000000001``.
    """
    native = settings.saves.native_save_root
    if settings.saves.ryujinx_save_root:
        ryujinx_root = Path(settings.saves.ryujinx_save_root)
    else:
        ryujinx_root, candidates = _select_auto_ryujinx_root(settings)
        if ryujinx_root is None:
            if native and Path(native).is_dir():
                return Path(native) / save_id
            if candidates:
                options = ", ".join(str(path) for path in candidates)
                raise ValueError(
                    "multiple Ryujinx save roots found; set saves.ryujinx_save_root "
                    f"to choose one: {options}"
                )
            raise FileNotFoundError(
                "Ryujinx save root was not found; install Ryujinx or set "
                "saves.ryujinx_save_root explicitly"
            )

    if native and Path(native).is_dir() and not ryujinx_root.is_dir():
        return Path(native) / save_id

    user_id = settings.saves.ryujinx_user_id
    if not user_id and ryujinx_root.is_dir():
        for candidate in sorted(ryujinx_root.iterdir()):
            if candidate.is_dir() and (candidate / settings.saves.title_id).is_dir():
                user_id = candidate.name
                break
    user_id = user_id or "0000000000000001"
    return (
        ryujinx_root
        / user_id
        / settings.saves.title_id
        / settings.saves.ryujinx_save_slot
        / save_id
    )
