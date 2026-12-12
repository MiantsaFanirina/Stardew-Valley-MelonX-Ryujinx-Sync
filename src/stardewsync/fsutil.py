"""Small, dependency-free filesystem helpers used by the sync engine."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import uuid
from pathlib import Path

CHUNK = 1024 * 1024


class UnsafePathError(ValueError):
    """Raised when a client-supplied relative path escapes its root."""


def sha256_file(path: str | Path, chunk_size: int = CHUNK) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_relpath(value: str) -> str:
    """Normalise a client supplied relative path and reject traversal."""
    if not value or value in {".", ".."}:
        raise UnsafePathError(f"invalid path: {value!r}")
    if "\\" in value:
        value = value.replace("\\", "/")
    if value.startswith("/") or (len(value) > 1 and value[1] == ":"):
        raise UnsafePathError(f"absolute path not allowed: {value!r}")
    parts = [p for p in value.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UnsafePathError(f"path traversal not allowed: {value!r}")
    if any("\x00" in p for p in parts):
        raise UnsafePathError("NUL byte in path")
    if not parts:
        raise UnsafePathError(f"invalid path: {value!r}")
    return "/".join(parts)


def safe_join(root: str | Path, relpath: str) -> Path:
    rel = safe_relpath(relpath)
    root_path = Path(root).resolve()
    candidate = (root_path / rel).resolve()
    if root_path != candidate and root_path not in candidate.parents:
        raise UnsafePathError(f"path escapes root: {relpath!r}")
    return candidate


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def copy_file_verified(src: str | Path, dst: str | Path, expected_sha: str | None = None) -> str:
    """Copy a file and return the SHA-256 of the destination."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex}.tmp")
    digest = hashlib.sha256()
    with open(src, "rb") as fh_in, open(tmp, "wb") as fh_out:
        while True:
            block = fh_in.read(CHUNK)
            if not block:
                break
            digest.update(block)
            fh_out.write(block)
        fh_out.flush()
        os.fsync(fh_out.fileno())
    os.replace(tmp, dst)
    actual = digest.hexdigest()
    if expected_sha and actual != expected_sha:
        try:
            dst.unlink()
        except OSError:
            pass
        raise ValueError(f"checksum mismatch copying {src.name}: {actual} != {expected_sha}")
    return actual


def replace_dir_atomic(target: str | Path, new_dir: str | Path, backup_dir: str | Path | None = None) -> None:
    """Swap ``new_dir`` into ``target`` with a rollback point.

    ``os.replace`` cannot replace a non-empty directory on Windows, so the
    existing directory is first renamed aside.  Any failure restores it.
    """
    target, new_dir = Path(target), Path(new_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f".{target.name}.{uuid.uuid4().hex}.new")
    moved_old = None
    try:
        shutil.move(str(new_dir), str(staged))
        if target.exists():
            if backup_dir is not None:
                moved_old = Path(backup_dir)
                if moved_old.exists():
                    raise FileExistsError(f"backup target already exists: {moved_old}")
            else:
                moved_old = target.with_name(f".{target.name}.{uuid.uuid4().hex}.old")
            shutil.move(str(target), str(moved_old))
        os.replace(staged, target)
    except Exception:
        if staged.exists() and not target.exists():
            shutil.move(str(staged), str(target))
        elif moved_old is not None and moved_old.exists() and not target.exists():
            shutil.move(str(moved_old), str(target))
        raise


def make_temp_dir(parent: str | Path, prefix: str = "tmp-") -> Path:
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=parent))


def remove_tree(path: str | Path) -> None:
    shutil.rmtree(str(path), ignore_errors=True)


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"
