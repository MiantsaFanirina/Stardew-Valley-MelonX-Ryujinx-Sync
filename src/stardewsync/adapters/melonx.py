"""Adapter for MeloNX's Nintendo Switch save-data wrapper."""

from __future__ import annotations

import re
from pathlib import Path

from ..canonical import (
    build_canonical_archive,
    infer_farm_save_id,
    install_canonical_files,
    validate_canonical_archive,
)
from ..savefiles import InvalidSaveError, validate_save_dir
from ..canonical import CanonicalSave

_SAVE_DATA_ID = re.compile(r"^[0-9a-f]{16}$", re.IGNORECASE)


class MeloNXAdapter:
    def committed_save_dir(self, save_data_folder: str | Path) -> Path:
        root = Path(save_data_folder)
        if root.name in {"0", "1"}:
            if root.name != "0":
                raise InvalidSaveError("MeloNX working slot 1 is not a committed save")
            save_data_root = root.parent
            candidate = root
        else:
            save_data_root = root
            candidate = root / "0"
        if not _SAVE_DATA_ID.fullmatch(save_data_root.name):
            raise InvalidSaveError("MeloNX folder must be a 16-digit save-data ID")
        if not candidate.is_dir():
            raise InvalidSaveError("MeloNX committed save slot 0 was not found")
        result = validate_save_dir(candidate)
        result.raise_if_invalid()
        return candidate

    def export(
        self,
        save_data_folder: str | Path,
        *,
        source_device: str = "iphone",
        parent_version_id: str | None = None,
        created_at: str | None = None,
    ) -> bytes:
        root = self.committed_save_dir(save_data_folder)
        return build_canonical_archive(
            root,
            source_emulator="melonx",
            source_device=source_device,
            save_id=infer_farm_save_id(root),
            parent_version_id=parent_version_id,
            created_at=created_at,
        )

    def import_archive(
        self,
        archive: bytes,
        save_data_folder: str | Path,
        *,
        backup_root: str | Path | None = None,
    ) -> dict[str, str | None]:
        package = validate_canonical_archive(archive)
        root = Path(save_data_folder)
        target = root if root.name == "0" else root / "0"
        if target.parent.name and not _SAVE_DATA_ID.fullmatch(target.parent.name):
            raise ValueError("MeloNX destination must be the selected 16-digit save-data folder")
        return install_canonical_files(package, target, backup_root=backup_root)

    def decode(self, archive: bytes) -> CanonicalSave:
        return validate_canonical_archive(archive)
