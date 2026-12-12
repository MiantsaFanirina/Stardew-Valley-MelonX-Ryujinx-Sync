"""Backup creation, verification, pruning and installer rollback."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from helpers import make_save

import stardewsync.backup as backup_module
from stardewsync.backup import BackupManager, SaveInstaller
from stardewsync.gameguard import GameGuard
from stardewsync.savefiles import build_manifest
from stardewsync.store import VersionStore


def test_backup_roundtrip_and_verification(tmp_path: Path, settings):
    save = make_save(tmp_path / "live" / "Farm_1")
    manager = BackupManager(settings)
    info = manager.create("Farm_1", save, "manual")
    assert info.file_count == 2
    assert (info.path / "manifest.json").is_file()
    assert manager.verify(info.backup_id) == (True, [])
    assert [b.backup_id for b in manager.list("Farm_1")] == [info.backup_id]

    # Corrupting a backed-up file must be detected.
    target = next(p for p in info.path.iterdir() if p.is_file() and p.name != "manifest.json")
    target.write_bytes(b"tampered")
    ok, problems = manager.verify(info.backup_id)
    assert not ok and problems


def test_backup_prune_keeps_newest(tmp_path: Path, settings):
    manager = BackupManager(settings)
    settings = replace(
        settings, backup=replace(settings.backup, keep_count=2, keep_days=3650)
    )
    manager = BackupManager(settings)
    ids = []
    for day in (1, 2, 3):
        save = make_save(tmp_path / f"v{day}" / "Farm_1", day=day)
        ids.append(manager.create("Farm_1", save, f"step-{day}").backup_id)
    removed = manager.prune()
    assert len(removed) == 1
    remaining = {b.backup_id for b in manager.list("Farm_1")}
    assert len(remaining) == 2


def test_installer_rolls_back_when_copy_fails(tmp_path: Path, settings, monkeypatch):
    save = make_save(tmp_path / "live" / "Farm_1", day=2)
    original = {
        p.name: p.read_bytes() for p in save.iterdir() if p.is_file()
    }
    store = VersionStore(settings)
    incoming = make_save(tmp_path / "incoming" / "Farm_1", day=9)
    manifest = build_manifest(incoming)
    store.commit(incoming, manifest)

    calls = {"n": 0}
    real_copy = backup_module.copy_file_verified

    def flaky(src, dst, expected_sha=None):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated disk failure")
        return real_copy(src, dst, expected_sha)

    monkeypatch.setattr(backup_module, "copy_file_verified", flaky)
    guard = GameGuard(
        replace(settings, sync=replace(settings.sync, settle_seconds=0.0)),
        process_probe=lambda: [],
    )
    installer = SaveInstaller(settings, BackupManager(settings), guard)
    with pytest.raises(OSError):
        installer.install(store.dir_for("Farm_1", manifest.version_id), manifest, save)

    # The live folder must still contain exactly the previous save.
    after = {p.name: p.read_bytes() for p in save.iterdir() if p.is_file()}
    assert after == original
    assert not [p for p in save.parent.iterdir() if p.name.startswith(".")]


def test_installer_refuses_while_game_runs(tmp_path: Path, settings):
    save = make_save(tmp_path / "live" / "Farm_1")
    incoming = make_save(tmp_path / "incoming" / "Farm_1", day=6)
    manifest = build_manifest(incoming)
    store = VersionStore(settings)
    store.commit(incoming, manifest)

    guard = GameGuard(settings, process_probe=lambda: ["Ryujinx.exe"])
    installer = SaveInstaller(settings, BackupManager(settings), guard)
    from stardewsync.backup import GameRunningError

    with pytest.raises(GameRunningError):
        installer.install(store.dir_for("Farm_1", manifest.version_id), manifest, save)
    assert not (save / "SaveGameInfo").read_text().count("day>6<")


def test_version_store_roundtrip(tmp_path: Path, settings):
    save = make_save(tmp_path / "Farm_1", day=4)
    store = VersionStore(settings)
    manifest = build_manifest(save)
    target = store.commit(save, manifest)
    assert (target / "SaveGameInfo").is_file()
    assert store.exists("Farm_1", manifest.version_id)
    assert store.load_manifest("Farm_1", manifest.version_id).version_id == manifest.version_id
    assert store.verify("Farm_1", manifest.version_id) == (True, [])

    exported = tmp_path / "exported" / "Farm_1"
    store.export_to("Farm_1", manifest.version_id, exported)
    assert build_manifest(exported).version_id == manifest.version_id
