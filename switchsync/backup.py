"""Copy a save through a temporary file, then keep a restorable backup."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .inventory import SKIP_NAMES, drop_conflict_copies, hash_file, is_cloud_placeholder


class SyncIOError(Exception):
    """A copy, backup, or verification failed. The destination was restored when possible."""


def _sha256(path: Path) -> str:
    return hash_file(path)


def copy_verified(source: Path, destination: Path) -> str:
    """Copy one file via a temporary name and publish it only after the hash matches."""
    if is_cloud_placeholder(source):
        raise SyncIOError(f"iCloud file is not downloaded: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".__sync_tmp__")
    expected = _sha256(source)
    try:
        with source.open("rb") as src, temporary.open("wb") as dst:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        actual = _sha256(temporary)
        if actual != expected:
            temporary.unlink(missing_ok=True)
            raise SyncIOError(f"hash mismatch while copying {source.name}")
        temporary.replace(destination)
    except SyncIOError:
        raise
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise SyncIOError(str(exc)) from exc
    confirmed = _sha256(destination)
    if confirmed != expected:
        raise SyncIOError(f"hash mismatch after publishing {destination}")
    return confirmed


def snapshot_save(save_dir: Path, backup_dir: Path) -> Path:
    """Copy the current save into backup_dir before it is replaced."""
    target = backup_dir
    if target.exists():
        raise SyncIOError(f"backup already exists: {target}")
    target.mkdir(parents=True)
    for path in save_dir.rglob("*"):
        relative = path.relative_to(save_dir)
        destination = target / relative
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        if path.name in SKIP_NAMES or path.name.endswith(".__sync_tmp__"):
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        if _sha256(destination) != _sha256(path):
            raise SyncIOError(f"backup hash mismatch for {relative}")
    return target


def files_to_transfer(save_dir: Path, icloud: bool = False) -> dict[str, Path]:
    """Payload files plus ExtraData headers. The lock file stays where it is.

    With ``icloud``, the copies iCloud makes instead of overwriting a name are
    left out, so they are never copied onto the PC as if they were game data.
    """
    selected: dict[str, Path] = {}
    for path in save_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.name in SKIP_NAMES or path.name.endswith(".__sync_tmp__"):
            continue
        selected[path.relative_to(save_dir).as_posix()] = path
    if icloud:
        return drop_conflict_copies(selected)
    return selected


def apply_snapshot(snapshot: Path, save_dir: Path) -> None:
    """Put a backup back into the live save folder."""
    live_files = files_to_transfer(save_dir)
    snapshot_files = {
        path.relative_to(snapshot).as_posix()
        for path in snapshot.rglob("*")
        if path.is_file()
    }
    for relative in live_files:
        if relative not in snapshot_files:
            live_files[relative].unlink(missing_ok=True)
    for path in snapshot.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(snapshot)
        copy_verified(path, save_dir / relative)


def prune_history(backup_root: Path, game_slug: str, keep: int) -> None:
    if keep < 1 or not backup_root.is_dir():
        return
    folders = sorted(
        path for path in backup_root.iterdir() if path.is_dir() and path.name.endswith(game_slug)
    )
    # Backups are stored as <utc>-<slug>, so lexicographic order is chronological.
    for obsolete in folders[:-keep]:
        shutil.rmtree(obsolete, ignore_errors=True)


def new_backup_dir(backup_root: Path, game_slug: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return backup_root / f"{stamp}-{game_slug}"


def free_bytes(path: Path) -> int:
    usage = shutil.disk_usage(path if path.exists() else path.parent)
    return usage.free

