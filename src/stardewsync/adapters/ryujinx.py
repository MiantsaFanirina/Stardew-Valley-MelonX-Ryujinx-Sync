"""Adapter for Ryujinx's title/profile/save-slot wrapper."""

from __future__ import annotations

from pathlib import Path

from ..canonical import (
    CanonicalSave,
    build_canonical_archive,
    install_canonical_files,
    validate_canonical_archive,
)
from ..savefiles import InvalidSaveError, validate_save_dir


class RyujinxAdapter:
    def export(
        self,
        native_save_dir: str | Path,
        *,
        source_device: str = "windows-pc",
        parent_version_id: str | None = None,
        created_at: str | None = None,
    ) -> bytes:
        root = Path(native_save_dir)
        result = validate_save_dir(root)
        result.raise_if_invalid()
        return build_canonical_archive(
            root,
            source_emulator="ryujinx",
            source_device=source_device,
            parent_version_id=parent_version_id,
            created_at=created_at,
        )

    def import_archive(
        self,
        archive: bytes,
        native_save_dir: str | Path,
        *,
        backup_root: str | Path | None = None,
    ) -> dict[str, str | None]:
        package = validate_canonical_archive(archive)
        return install_canonical_files(package, native_save_dir, backup_root=backup_root)

    def decode(self, archive: bytes) -> CanonicalSave:
        return validate_canonical_archive(archive)
