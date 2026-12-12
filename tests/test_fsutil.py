"""Unit tests for filesystem primitives."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from stardewsync.fsutil import (
    UnsafePathError,
    atomic_write_bytes,
    copy_file_verified,
    human_size,
    replace_dir_atomic,
    safe_join,
    safe_relpath,
    sha256_bytes,
    sha256_file,
)


@pytest.mark.parametrize(
    "bad",
    ["", ".", "..", "../x", "/etc/passwd", "C:/windows", "a/../../b", "nul\x00byte"],
)
def test_safe_relpath_rejects_unsafe(bad: str):
    with pytest.raises(UnsafePathError):
        safe_relpath(bad)


def test_safe_relpath_normalises():
    assert safe_relpath("a\\b\\c") == "a/b/c"
    assert safe_relpath("./folder/./file") == "folder/file"


def test_safe_join_blocks_escape(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(UnsafePathError):
        safe_join(root, "../outside")
    assert safe_join(root, "inside/file") == (root / "inside/file").resolve()


def test_sha256_matches_hashlib(tmp_path: Path):
    path = tmp_path / "file.bin"
    data = b"hello stardew" * 1000
    path.write_bytes(data)
    assert sha256_file(path) == hashlib.sha256(data).hexdigest()
    assert sha256_bytes(data) == hashlib.sha256(data).hexdigest()


def test_atomic_write_replaces_existing(tmp_path: Path):
    target = tmp_path / "a" / "b.txt"
    atomic_write_bytes(target, b"one")
    atomic_write_bytes(target, b"two")
    assert target.read_bytes() == b"two"
    assert not list(target.parent.glob("*.tmp"))


def test_copy_file_verified_checksum_mismatch_removes_partial(tmp_path: Path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"payload")
    dst = tmp_path / "dst.bin"
    with pytest.raises(ValueError):
        copy_file_verified(src, dst, expected_sha="0" * 64)
    assert not dst.exists()


def test_replace_dir_atomic_swaps_and_keeps_backup(tmp_path: Path):
    target = tmp_path / "live"
    target.mkdir()
    (target / "file").write_text("old")
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    (fresh / "file").write_text("new")
    backup = tmp_path / "old-backup"
    replace_dir_atomic(target, fresh, backup_dir=backup)
    assert (target / "file").read_text() == "new"
    assert (backup / "file").read_text() == "old"
    assert not fresh.exists()


def test_replace_dir_atomic_leaves_target_when_source_missing(tmp_path: Path):
    target = tmp_path / "live"
    target.mkdir()
    (target / "file").write_text("keep me")
    with pytest.raises(FileNotFoundError):
        replace_dir_atomic(target, tmp_path / "does-not-exist")
    assert (target / "file").read_text() == "keep me"


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"
