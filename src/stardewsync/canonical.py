"""Versioned, emulator-independent save packages."""

from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .fsutil import replace_dir_atomic, safe_join, safe_relpath, sha256_bytes
from .savefiles import (
    FileEntry,
    InvalidSaveError,
    Manifest,
    build_manifest,
    compute_version_id,
    iter_save_files,
    validate_save_dir,
)

FORMAT_NAME = "stardewsync.canonical-save"
FORMAT_VERSION = 1
MAX_CANONICAL_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_CANONICAL_EXPANDED_BYTES = 512 * 1024 * 1024
MAX_CANONICAL_FILES = 500
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^[0-9a-f]{64}$")
_FARM_SAVE_FILE = re.compile(r"^.+_\d+$")


@dataclass(frozen=True)
class CanonicalSave:
    manifest: dict[str, Any]
    metadata: dict[str, Any]
    files: dict[str, bytes]

    @property
    def save_id(self) -> str:
        return str(self.manifest["save_id"])

    @property
    def version_id(self) -> str:
        return str(self.manifest["version_id"])


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _timestamp(value: str | None = None) -> str:
    if value is not None:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be an ISO-8601 datetime") from exc
        if parsed.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _validate_save_files(root: Path, save_id: str) -> Manifest:
    result = validate_save_dir(root, save_id)
    result.raise_if_invalid()
    return build_manifest(root, save_id)


def infer_farm_save_id(save_dir: str | Path) -> str:
    root = Path(save_dir)
    candidates = sorted(
        entry.name
        for entry in root.iterdir()
        if entry.is_file() and entry.name != "SaveGameInfo" and _FARM_SAVE_FILE.fullmatch(entry.name)
    )
    if len(candidates) != 1:
        raise InvalidSaveError("save folder must contain exactly one Stardew farm file")
    return candidates[0]


def build_canonical_archive(
    save_dir: str | Path,
    *,
    source_emulator: str,
    source_device: str,
    save_id: str | None = None,
    parent_version_id: str | None = None,
    created_at: str | None = None,
) -> bytes:
    root = Path(save_dir)
    save_id = save_id or (root.name if root.name not in {"0", "1"} else infer_farm_save_id(root))
    manifest = _validate_save_files(root, save_id)
    files = {
        rel: path.read_bytes()
        for rel, path in iter_save_files(root)
    }
    return build_canonical_archive_from_files(
        save_id,
        files,
        source_emulator=source_emulator,
        source_device=source_device,
        parent_version_id=parent_version_id,
        created_at=created_at,
        metadata=manifest.meta.to_dict(),
    )


def build_canonical_archive_from_files(
    save_id: str,
    files: dict[str, bytes],
    *,
    source_emulator: str,
    source_device: str,
    parent_version_id: str | None = None,
    created_at: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> bytes:
    if not save_id or len(save_id) > 120 or any(ch in save_id for ch in '/\\:*?"<>|'):
        raise ValueError("invalid save identifier")
    if source_emulator not in {"melonx", "ryujinx"}:
        raise ValueError("source_emulator must be melonx or ryujinx")
    if not source_device or len(source_device) > 80:
        raise ValueError("source_device must be a non-empty label of at most 80 characters")
    if parent_version_id is not None and not _VERSION.fullmatch(parent_version_id):
        raise ValueError("parent_version_id must be a SHA-256 version identifier")
    if not files or len(files) > MAX_CANONICAL_FILES:
        raise ValueError("canonical save must contain between 1 and 500 files")

    normalized: dict[str, bytes] = {}
    entries: dict[str, FileEntry] = {}
    expanded_size = 0
    folded_paths: set[str] = set()
    for path, content in files.items():
        relative = safe_relpath(path)
        if relative != path or relative.casefold() in folded_paths:
            raise ValueError("canonical file paths must be normalized and unique")
        if not isinstance(content, bytes):
            raise TypeError("canonical file contents must be bytes")
        folded_paths.add(relative.casefold())
        expanded_size += len(content)
        if expanded_size > MAX_CANONICAL_EXPANDED_BYTES:
            raise ValueError("canonical save exceeds the expanded size limit")
        normalized[relative] = content
        entries[relative] = FileEntry(
            path=relative,
            sha256=sha256_bytes(content),
            size=len(content),
            mtime_ns=0,
        )

    with tempfile.TemporaryDirectory(prefix="stardewsync-canonical-") as directory:
        root = Path(directory)
        for relative, content in normalized.items():
            path = safe_join(root, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        manifest = _validate_save_files(root, save_id)

    version_id = compute_version_id(entries)
    if manifest.version_id != version_id:
        raise ValueError("save content changed while building the canonical package")

    created = _timestamp(created_at)
    farm_identifier = save_id.rsplit("_", 1)[-1] if "_" in save_id else save_id
    metadata_value = metadata or manifest.meta.to_dict()
    modified_ns = metadata_value.get("mtime_ns", 0)
    modified = (
        datetime.fromtimestamp(modified_ns / 1_000_000_000, timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
        if modified_ns > 0
        else created
    )
    source_info = {
        "device": source_device,
        "emulator": source_emulator,
        "source_format_version": None,
    }
    canonical_manifest = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "save_id": save_id,
        "farm_identifier": farm_identifier,
        "source": source_info,
        "version_id": version_id,
        "parent_version_id": parent_version_id,
        "created_at": created,
        "modified_at": modified,
        "files": [
            {
                "path": relative,
                "size": entries[relative].size,
                "sha256": entries[relative].sha256,
            }
            for relative in sorted(entries)
        ],
    }
    canonical_metadata = metadata_value
    canonical_metadata = dict(canonical_metadata)
    canonical_metadata["save_id"] = save_id
    manifest_bytes = _json_bytes(canonical_manifest)
    metadata_bytes = _json_bytes(canonical_metadata)
    integrity = {
        "algorithm": "sha256",
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "files": canonical_manifest["files"],
    }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        fixed_time = (1980, 1, 1, 0, 0, 0)
        for name, content in (
            ("manifest.json", manifest_bytes),
            ("metadata.json", metadata_bytes),
            ("integrity.json", _json_bytes(integrity)),
            *(
                (f"save-data/{relative}", normalized[relative])
                for relative in sorted(normalized)
            ),
        ):
            info = zipfile.ZipInfo(name, date_time=fixed_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

    result = buffer.getvalue()
    if len(result) > MAX_CANONICAL_ARCHIVE_BYTES:
        raise ValueError("canonical package exceeds the compressed size limit")
    return result


def validate_canonical_archive(data: bytes) -> CanonicalSave:
    if not data or len(data) > MAX_CANONICAL_ARCHIVE_BYTES:
        raise ValueError("canonical archive is empty or exceeds the size limit")

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("invalid canonical ZIP archive") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_CANONICAL_FILES + 3:
            raise ValueError("canonical archive contains too many entries")
        entries: dict[str, bytes] = {}
        folded_paths: set[str] = set()
        expanded_size = 0
        for info in infos:
            if info.is_dir():
                raise ValueError("canonical archive must not contain directory entries")
            relative = safe_relpath(info.filename)
            if relative != info.filename or relative.casefold() in folded_paths:
                raise ValueError("canonical archive contains duplicate or non-normalized paths")
            file_type = (info.external_attr >> 16) & 0o170000
            if file_type == 0o120000:
                raise ValueError("symbolic links are not allowed in canonical archives")
            folded_paths.add(relative.casefold())
            expanded_size += info.file_size
            if info.file_size < 0 or expanded_size > MAX_CANONICAL_EXPANDED_BYTES:
                raise ValueError("canonical archive exceeds the expanded size limit")
            try:
                content = archive.read(info)
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                raise ValueError(f"cannot read canonical entry {relative}") from exc
            if len(content) != info.file_size:
                raise ValueError(f"canonical entry size mismatch: {relative}")
            entries[relative] = content

    required = {"manifest.json", "metadata.json", "integrity.json"}
    if not required.issubset(entries):
        raise ValueError("canonical archive is missing a required metadata file")

    manifest = _decode_json(entries["manifest.json"], "manifest.json")
    metadata = _decode_json(entries["metadata.json"], "metadata.json")
    integrity = _decode_json(entries["integrity.json"], "integrity.json")
    if manifest.get("format") != FORMAT_NAME or manifest.get("format_version") != FORMAT_VERSION:
        raise ValueError("unsupported canonical format")
    save_id = manifest.get("save_id")
    if not isinstance(save_id, str) or not save_id or len(save_id) > 120:
        raise ValueError("invalid canonical save identifier")
    if metadata.get("save_id") != save_id:
        raise ValueError("metadata save identifier does not match the manifest")
    if not isinstance(manifest.get("source"), dict):
        raise ValueError("canonical source metadata is missing")
    if manifest["source"].get("emulator") not in {"melonx", "ryujinx"}:
        raise ValueError("unsupported source emulator")
    if not isinstance(manifest.get("created_at"), str) or not isinstance(manifest.get("modified_at"), str):
        raise ValueError("canonical timestamps are missing")
    _timestamp(manifest["created_at"])
    _timestamp(manifest["modified_at"])

    listed_files = manifest.get("files")
    if not isinstance(listed_files, list) or not 1 <= len(listed_files) <= MAX_CANONICAL_FILES:
        raise ValueError("canonical file manifest is invalid")
    file_data: dict[str, bytes] = {}
    file_entries: dict[str, FileEntry] = {}
    for item in listed_files:
        if not isinstance(item, dict):
            raise ValueError("canonical file entry is invalid")
        relative = item.get("path")
        size = item.get("size")
        digest = item.get("sha256")
        if (
            not isinstance(relative, str)
            or not relative
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or not isinstance(digest, str)
            or not _SHA256.fullmatch(digest)
        ):
            raise ValueError("canonical file entry is invalid")
        save_relative = safe_relpath(relative)
        if save_relative in file_data:
            raise ValueError("canonical file manifest contains duplicates")
        content = entries.get(f"save-data/{save_relative}")
        if content is None or len(content) != size or sha256_bytes(content) != digest:
            raise ValueError(f"canonical file failed integrity validation: {save_relative}")
        file_data[save_relative] = content
        file_entries[save_relative] = FileEntry(save_relative, digest, size, 0)

    expected_archive_entries = required | {
        f"save-data/{relative}" for relative in file_data
    }
    if set(entries) != expected_archive_entries:
        raise ValueError("canonical archive contains unlisted or unexpected entries")
    version_id = manifest.get("version_id")
    if not isinstance(version_id, str) or not _VERSION.fullmatch(version_id):
        raise ValueError("canonical version identifier is invalid")
    if compute_version_id(file_entries) != version_id:
        raise ValueError("canonical version identifier does not match its files")

    if integrity.get("algorithm") != "sha256":
        raise ValueError("unsupported integrity algorithm")
    if integrity.get("manifest_sha256") != sha256_bytes(entries["manifest.json"]):
        raise ValueError("canonical manifest integrity check failed")
    if integrity.get("files") != listed_files:
        raise ValueError("integrity file list does not match the manifest")

    with tempfile.TemporaryDirectory(prefix="stardewsync-verify-") as directory:
        root = Path(directory)
        for relative, content in file_data.items():
            path = safe_join(root, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        validation = validate_save_dir(root, save_id)
        validation.raise_if_invalid()

    return CanonicalSave(manifest=manifest, metadata=metadata, files=file_data)


def _decode_json(data: bytes, name: str) -> dict[str, Any]:
    try:
        result = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{name} is not valid JSON") from exc
    if not isinstance(result, dict):
        raise ValueError(f"{name} must be a JSON object")
    return result


def canonical_to_raw_archive(package: CanonicalSave) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative in sorted(package.files):
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, package.files[relative], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buffer.getvalue()


def read_native_save_archive(data: bytes) -> tuple[str, dict[str, bytes], dict[str, Any]]:
    if not data or len(data) > MAX_CANONICAL_ARCHIVE_BYTES:
        raise ValueError("native save archive is empty or exceeds the size limit")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("invalid native save ZIP archive") from exc

    files: dict[str, bytes] = {}
    folded_paths: set[str] = set()
    expanded_size = 0
    with archive:
        infos = archive.infolist()
        if not infos or len(infos) > MAX_CANONICAL_FILES:
            raise ValueError("native save archive has an invalid number of files")
        for info in infos:
            if info.is_dir():
                raise ValueError("native save archive must not contain directory entries")
            relative = safe_relpath(info.filename)
            if relative != info.filename or relative.casefold() in folded_paths:
                raise ValueError("native save archive contains duplicate or unsafe paths")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("symbolic links are not allowed in native save archives")
            folded_paths.add(relative.casefold())
            expanded_size += info.file_size
            if info.file_size < 0 or expanded_size > MAX_CANONICAL_EXPANDED_BYTES:
                raise ValueError("native save archive exceeds the expanded size limit")
            try:
                content = archive.read(info)
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                raise ValueError(f"cannot read native save entry {relative}") from exc
            if len(content) != info.file_size:
                raise ValueError(f"native save entry size mismatch: {relative}")
            files[relative] = content

    with tempfile.TemporaryDirectory(prefix="stardewsync-native-") as directory:
        root = Path(directory)
        for relative, content in files.items():
            path = safe_join(root, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        save_id = infer_farm_save_id(root)
        manifest = _validate_save_files(root, save_id)
        return save_id, files, manifest.meta.to_dict()


def install_canonical_files(
    package: CanonicalSave,
    target_dir: str | Path,
    *,
    backup_root: str | Path | None = None,
) -> dict[str, str | None]:
    target = Path(target_dir)
    if target.exists() and (target.is_symlink() or not target.is_dir()):
        raise ValueError("native save target must be a regular directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.canonical-", dir=target.parent))
    backup: Path | None = None
    try:
        for relative, content in package.files.items():
            path = safe_join(staging, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        result = validate_save_dir(staging, package.save_id)
        result.raise_if_invalid()
        check = build_manifest(staging, package.save_id)
        if check.version_id != package.version_id:
            raise ValueError("staged native save does not match the canonical version")

        if target.exists():
            root = Path(backup_root) if backup_root is not None else target.parent / ".stardewsync-backups"
            root.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
            backup = root / f"{target.name}-{stamp}-{package.version_id[:12]}"
            if backup.exists():
                backup = root / f"{target.name}-{stamp}-{package.version_id[:12]}-{time.time_ns()}"
        replace_dir_atomic(target, staging, backup_dir=backup if target.exists() else None)

        installed = validate_save_dir(target, package.save_id)
        installed.raise_if_invalid()
        if build_manifest(target, package.save_id).version_id != package.version_id:
            raise ValueError("installed native save failed verification")
    except Exception:
        if backup is not None and backup.exists():
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(backup), str(target))
        elif target.exists():
            shutil.rmtree(target)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    return {
        "target": str(target),
        "version": package.version_id,
        "backup": str(backup) if backup and backup.exists() else None,
    }
