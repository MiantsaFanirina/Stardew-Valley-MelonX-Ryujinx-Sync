"""Content-addressed storage for every save version the server has seen.

Layout::

    data/versions/<save_id>/<version_id>/manifest.json
    data/versions/<save_id>/<version_id>/files/<original files>

Nothing is ever overwritten in place, so every version remains downloadable
and restorable.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .config import Settings
from .fsutil import copy_file_verified, remove_tree, sha256_file
from .savefiles import Manifest, build_manifest, iter_save_files

log = logging.getLogger(__name__)


class VersionStore:
    def __init__(self, settings: Settings) -> None:
        self.root = settings.paths.data / "versions"

    def meta_dir(self, save_id: str, version_id: str) -> Path:
        return self.root / save_id / version_id

    def dir_for(self, save_id: str, version_id: str) -> Path:
        return self.meta_dir(save_id, version_id) / "files"

    def exists(self, save_id: str, version_id: str) -> bool:
        return (self.meta_dir(save_id, version_id) / "manifest.json").is_file()

    def commit(self, source_dir: str | Path, manifest: Manifest, move: bool = False) -> Path:
        """Store ``source_dir`` as ``manifest.version_id``. Idempotent."""
        meta = self.meta_dir(manifest.save_id, manifest.version_id)
        if (meta / "manifest.json").is_file():
            if move:
                remove_tree(source_dir)
            return self.dir_for(manifest.save_id, manifest.version_id)
        meta.parent.mkdir(parents=True, exist_ok=True)
        staging = meta.with_name(f".{manifest.version_id}.tmp")
        remove_tree(staging)
        files_dir = staging / "files"
        files_dir.mkdir(parents=True)
        try:
            for rel, absolute in iter_save_files(source_dir):
                if rel not in manifest.files:
                    continue
                copy_file_verified(absolute, files_dir / rel, manifest.files[rel].sha256)
            (staging / "manifest.json").write_text(
                json.dumps(manifest.to_dict(), indent=2, sort_keys=True), encoding="utf-8"
            )
            staging.replace(meta)
            if move:
                remove_tree(source_dir)
        except Exception:
            remove_tree(staging)
            raise
        log.info(
            "stored version %s of %s (%d files)",
            manifest.version_id[:12],
            manifest.save_id,
            len(manifest.files),
        )
        return self.dir_for(manifest.save_id, manifest.version_id)

    def load_manifest(self, save_id: str, version_id: str) -> Manifest:
        path = self.meta_dir(save_id, version_id) / "manifest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return Manifest.from_dict(data)

    def verify(self, save_id: str, version_id: str) -> tuple[bool, list[str]]:
        meta = self.meta_dir(save_id, version_id)
        if not (meta / "manifest.json").is_file():
            return False, ["version not found"]
        manifest = Manifest.from_dict(json.loads((meta / "manifest.json").read_text(encoding="utf-8")))
        problems: list[str] = []
        for rel, entry in manifest.files.items():
            path = self.dir_for(save_id, version_id) / rel
            if not path.is_file():
                problems.append(f"missing {rel}")
            elif sha256_file(path) != entry.sha256:
                problems.append(f"corrupt {rel}")
        return (not problems, problems)

    def export_to(self, save_id: str, version_id: str, destination: str | Path) -> Manifest:
        manifest = self.load_manifest(save_id, version_id)
        destination = Path(destination)
        remove_tree(destination)
        destination.mkdir(parents=True)
        for rel, entry in manifest.files.items():
            copy_file_verified(self.dir_for(save_id, version_id) / rel, destination / rel, entry.sha256)
        check = build_manifest(destination, save_id)
        if check.version_id != version_id:
            raise ValueError("exported version failed verification")
        return check

    def list_save_versions(self, save_id: str) -> list[str]:
        directory = self.root / save_id
        if not directory.is_dir():
            return []
        return sorted(
            (p.name for p in directory.iterdir() if (p / "manifest.json").is_file()), reverse=True
        )

    def stats(self) -> dict[str, Any]:
        count = 0
        size = 0
        if self.root.is_dir():
            for path in self.root.rglob("*"):
                if path.is_file():
                    count += 1
                    try:
                        size += path.stat().st_size
                    except OSError:
                        pass
        return {"files": count, "bytes": size}
