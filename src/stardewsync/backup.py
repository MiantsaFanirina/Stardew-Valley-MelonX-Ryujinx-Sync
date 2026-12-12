"""Backup and recovery of save folders.

Every write to the live save directory is preceded by a verified backup so the
system can always roll back.  Backups are plain folders plus a ``manifest.json``
with SHA-256 hashes, so they can also be restored by hand.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Settings
from .fsutil import copy_file_verified, human_size, make_temp_dir, remove_tree, replace_dir_atomic
from .savefiles import Manifest, build_manifest, iter_save_files, validate_save_dir

log = logging.getLogger(__name__)

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _slug(value: str) -> str:
    return _SAFE.sub("_", value)[:60] or "backup"


@dataclass
class BackupInfo:
    backup_id: str
    save_id: str
    version_id: str
    created_at: float
    reason: str
    file_count: int
    total_size: int
    meta: dict[str, Any]
    path: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "save_id": self.save_id,
            "version_id": self.version_id,
            "created_at": self.created_at,
            "created_at_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.created_at)),
            "reason": self.reason,
            "file_count": self.file_count,
            "total_size": self.total_size,
            "total_size_human": human_size(self.total_size),
            "meta": self.meta,
            "path": str(self.path),
        }


class BackupManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.paths.backups

    def _save_root(self, save_id: str) -> Path:
        return self.root / _slug(save_id)

    def create(
        self,
        save_id: str,
        source_dir: str | Path,
        reason: str,
        manifest: Manifest | None = None,
    ) -> BackupInfo:
        source = Path(source_dir)
        manifest = manifest or build_manifest(source, save_id)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        backup_id = f"{stamp}_{manifest.version_id[:12]}_{_slug(reason)}"
        target = self._save_root(save_id) / backup_id
        if target.exists():
            backup_id = f"{backup_id}_{int(time.time() * 1000) % 1000:03d}"
            target = self._save_root(save_id) / backup_id

        tmp = make_temp_dir(self._save_root(save_id), prefix=".backup-")
        try:
            for rel, absolute in iter_save_files(source):
                copy_file_verified(absolute, tmp / rel)
            record = {
                "backup_id": backup_id,
                "save_id": save_id,
                "version_id": manifest.version_id,
                "created_at": time.time(),
                "reason": reason,
                "files": [manifest.files[k].to_dict() for k in sorted(manifest.files)],
                "meta": manifest.meta.to_dict(),
                "total_size": manifest.total_size,
            }
            (tmp / "manifest.json").write_text(
                json.dumps(record, indent=2, sort_keys=True), encoding="utf-8"
            )
            tmp.replace(target)
        except Exception:
            remove_tree(tmp)
            raise
        log.info("backup %s created from %s (%s)", backup_id, source, reason)
        return self._info_from_dir(target)

    def _info_from_dir(self, path: Path) -> BackupInfo:
        data = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        return BackupInfo(
            backup_id=data["backup_id"],
            save_id=data["save_id"],
            version_id=data["version_id"],
            created_at=float(data["created_at"]),
            reason=data.get("reason", ""),
            file_count=len(data.get("files", [])),
            total_size=int(data.get("total_size", 0)),
            meta=data.get("meta", {}),
            path=path,
        )

    def list(self, save_id: str | None = None) -> list[BackupInfo]:
        if not self.root.is_dir():
            return []
        roots = [self._save_root(save_id)] if save_id else [p for p in self.root.iterdir() if p.is_dir()]
        infos: list[BackupInfo] = []
        for root in roots:
            if not root.is_dir():
                continue
            for entry in root.iterdir():
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
                if not (entry / "manifest.json").is_file():
                    continue
                try:
                    infos.append(self._info_from_dir(entry))
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(infos, key=lambda i: i.created_at, reverse=True)

    def get(self, backup_id: str) -> BackupInfo | None:
        if not self.root.is_dir():
            return None
        for save_root in self.root.iterdir():
            candidate = save_root / backup_id
            if candidate.is_dir() and (candidate / "manifest.json").is_file():
                return self._info_from_dir(candidate)
        return None

    def load_manifest(self, backup_id: str) -> Manifest:
        info = self.get(backup_id)
        if info is None:
            raise FileNotFoundError(f"backup not found: {backup_id}")
        data = json.loads((info.path / "manifest.json").read_text(encoding="utf-8"))
        payload = {
            "save_id": data["save_id"],
            "version": data["version_id"],
            "files": data.get("files", []),
            "meta": data.get("meta", {}),
        }
        return Manifest.from_dict(payload)

    def verify(self, backup_id: str) -> tuple[bool, list[str]]:
        info = self.get(backup_id)
        if info is None:
            return False, ["backup not found"]
        from .fsutil import sha256_file

        problems: list[str] = []
        data = json.loads((info.path / "manifest.json").read_text(encoding="utf-8"))
        for item in data.get("files", []):
            path = info.path / item["path"]
            if not path.is_file():
                problems.append(f"missing {item['path']}")
                continue
            actual = sha256_file(path)
            if actual != item["sha256"]:
                problems.append(f"corrupt {item['path']}")
        return (not problems, problems)

    def prune(self, keep_count: int | None = None, keep_days: int | None = None) -> list[str]:
        keep_count = self.settings.backup.keep_count if keep_count is None else keep_count
        keep_days = self.settings.backup.keep_days if keep_days is None else keep_days
        removed: list[str] = []
        cutoff = time.time() - keep_days * 86400
        by_save: dict[str, list[BackupInfo]] = {}
        for info in self.list():
            by_save.setdefault(info.save_id, []).append(info)
        for infos in by_save.values():
            infos.sort(key=lambda i: i.created_at, reverse=True)
            for index, info in enumerate(infos):
                if index < keep_count and info.created_at >= cutoff:
                    continue
                remove_tree(info.path)
                removed.append(info.backup_id)
        if removed:
            log.info("pruned %d old backups", len(removed))
        return removed


class SaveInstaller:
    """Verified, atomic installation of a save folder into the live directory."""

    def __init__(self, settings: Settings, backups: BackupManager, guard) -> None:
        self.settings = settings
        self.backups = backups
        self.guard = guard

    def install(
        self,
        source_dir: str | Path,
        manifest: Manifest,
        target_dir: str | Path,
        reason: str = "install",
        allow_unsafe: bool = False,
    ) -> dict[str, Any]:
        source = Path(source_dir)
        target = Path(target_dir)

        validation = validate_save_dir(source, manifest.save_id)
        validation.raise_if_invalid()

        ok, why = self.guard.is_safe(target if target.exists() else None)
        if not ok and not allow_unsafe:
            raise GameRunningError(why)

        previous = None
        if target.exists():
            previous = self.backups.create(manifest.save_id, target, f"pre-{reason}")

        staging_parent = target.parent if target.parent.exists() else self.settings.paths.data
        fresh = make_temp_dir(staging_parent, prefix=f".{target.name}.incoming-")
        try:
            for rel, entry in manifest.files.items():
                copy_file_verified(source / rel, fresh / rel, entry.sha256)
            check = build_manifest(fresh, manifest.save_id)
            if check.version_id != manifest.version_id:
                raise ValueError(
                    f"staged copy does not match manifest ({check.version_id} != {manifest.version_id})"
                )
            old_backup = self.settings.paths.data / "pending" / f"{target.name}.old-{int(time.time())}"
            old_backup.parent.mkdir(parents=True, exist_ok=True)
            replace_dir_atomic(target, fresh, backup_dir=old_backup if target.exists() else None)
            remove_tree(old_backup)
            if self.settings.sync.verify_after_install:
                installed = build_manifest(target, manifest.save_id)
                if installed.version_id != manifest.version_id:
                    raise ValueError("post-install verification failed")
        except Exception:
            remove_tree(fresh)
            raise

        return {
            "installed": True,
            "target": str(target),
            "version": manifest.version_id,
            "previous_backup": previous.backup_id if previous else None,
        }


class GameRunningError(RuntimeError):
    """Raised when the emulator is holding the save folder."""
