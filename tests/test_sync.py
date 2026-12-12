"""End-to-end synchronization tests through the real HTTP API."""

from __future__ import annotations

import dataclasses
import io
import shutil
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import (
    download_all,
    plan,
    simulate_game_running,
    tree_bytes,
    upload_save,
)
from helpers import make_payload, make_save

from stardewsync.api import create_app
from stardewsync.discovery import discover_saves
from stardewsync.savefiles import build_manifest

SID = "Sunrise_777"


def seed_pc(client, pc_root: Path, **kwargs) -> Path:
    save = make_save(pc_root / SID, SID, **kwargs)
    client.post("/api/v1/admin/poll")
    return save


def remote_copy(tmp_path: Path, source: Path) -> Path:
    target = tmp_path / "iphone" / source.name
    shutil.copytree(source, target)
    return target


def test_first_sync_uploads_and_installs(client, paired, pc_root, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID, day=4)

    resp = plan(client, paired, remote)
    assert resp["action"] == "upload"

    result = upload_save(client, paired, remote)
    assert result["action"] == "uploaded"
    assert result["installed"] is True
    assert result["version"] == build_manifest(remote).version_id

    installed = pc_root / SID
    assert installed.is_dir()
    assert tree_bytes(installed) == tree_bytes(remote)


def test_identical_saves_are_a_noop(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=8)
    remote = remote_copy(tmp_path, pc_save)

    resp = plan(client, paired, remote)
    assert resp["action"] == "noop"

    # A second call must stay a noop and must not create a new version.
    assert plan(client, paired, remote)["action"] == "noop"


def test_newer_pc_save_is_downloaded(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    # The PC was played further.
    make_save(pc_save, SID, day=9, played=9_000_000)
    client.post("/api/v1/admin/poll")

    resp = plan(client, paired, remote)
    assert resp["action"] == "download"
    assert resp["download"]["version"] == build_manifest(pc_save).version_id
    files = download_all(client, paired, resp)
    assert files == tree_bytes(pc_save)


def test_newer_iphone_save_is_uploaded(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(remote, SID, day=10, played=10_000_000)
    assert plan(client, paired, remote)["action"] == "upload"
    result = upload_save(client, paired, remote)
    assert result["installed"] is True
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)


def test_equal_rank_conflict_preserves_both_and_resolves_remote(
    client, paired, pc_root, tmp_path, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=3, played=5_000)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(pc_save, SID, day=3, played=5_000, filler="P" * 300)
    make_save(remote, SID, day=3, played=5_000, filler="R" * 300)
    client.post("/api/v1/admin/poll")

    resp = plan(client, paired, remote)
    assert resp["action"] == "conflict"
    assert resp["upload"]["mode"] == "preserve"
    pc_bytes = tree_bytes(pc_save)

    result = upload_save(client, paired, remote, mode="preserve")
    assert result["action"] == "conflict"
    assert result["installed"] is False
    # Never overwrite the live save while the conflict is unresolved, and both
    # the PC copy and the phone copy are preserved as versions.
    assert tree_bytes(pc_save) == pc_bytes
    stored = {v["version_id"] for v in db.list_versions(SID)}
    assert build_manifest(pc_save).version_id in stored
    assert build_manifest(remote).version_id in stored

    conflict_id = result["conflict"]["id"]
    resolved = client.post(
        f"/api/v1/admin/conflicts/{conflict_id}/resolve",
        json={"choice": "remote"},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["installed"] is True
    assert tree_bytes(pc_save) == tree_bytes(remote)

    assert plan(client, paired, remote)["action"] == "noop"


def test_conflict_resolved_to_pc_forces_download(
    client, paired, pc_root, tmp_path, no_game
):
    pc_save = seed_pc(client, pc_root, day=3, played=5_000)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(pc_save, SID, day=3, played=5_000, filler="P" * 300)
    make_save(remote, SID, day=3, played=5_000, filler="R" * 300)
    client.post("/api/v1/admin/poll")
    resp = plan(client, paired, remote)
    result = upload_save(client, paired, remote, mode="preserve")

    resolved = client.post(
        f"/api/v1/admin/conflicts/{result['conflict']['id']}/resolve",
        json={"choice": "pc"},
    )
    assert resolved.status_code == 200, resolved.text

    after = plan(client, paired, remote)
    assert after["action"] == "download"
    assert after["download"]["version"] == build_manifest(pc_save).version_id
    files = download_all(client, paired, after)
    assert files == tree_bytes(pc_save)

    # The Shortcut writes the downloaded files into the MeloNX save folder,
    # then acknowledges. The next plan must be a noop.
    for rel, data in files.items():
        (remote / rel).write_bytes(data)
    client.post(
        "/api/v1/sync/ack",
        json={"save_id": SID, "version": after["download"]["version"]},
        headers=paired,
    )
    assert plan(client, paired, remote)["action"] == "noop"


def test_auto_newest_prefers_newer_iphone_save(
    client, paired, pc_root, tmp_path, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(pc_save, SID, day=4, filler="P" * 300)
    make_save(remote, SID, day=7, filler="R" * 300)
    client.post("/api/v1/admin/poll")

    resp = plan(client, paired, remote)
    assert resp["action"] == "upload"
    assert resp["auto_conflict"]["resolved"] == "remote"
    result = upload_save(client, paired, remote)
    assert result["installed"] is True
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)

    conflict = db.get_conflict(resp["auto_conflict"]["id"])
    assert conflict is not None and conflict["resolved_at"] is not None


def test_auto_newest_prefers_newer_pc_save(client, paired, pc_root, tmp_path, no_game, db):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(pc_save, SID, day=9, filler="P" * 300)
    make_save(remote, SID, day=5, filler="R" * 300)
    client.post("/api/v1/admin/poll")

    resp = plan(client, paired, remote)
    assert resp["action"] == "download"
    assert resp["auto_conflict"]["resolved"] == "pc"
    files = download_all(client, paired, resp)
    assert files == tree_bytes(pc_save)
    conflict = db.get_conflict(resp["auto_conflict"]["id"])
    assert conflict is not None and conflict["resolved_at"] is not None


def test_preserve_policy_never_auto_resolves(settings, pc_root):
    settings = dataclasses.replace(
        settings, sync=dataclasses.replace(settings.sync, conflict_policy="preserve")
    )
    app = create_app(settings)
    with TestClient(app) as client:
        engine = app.state.sync.engine
        engine.guard._cache = None
        engine.guard._process_probe = lambda: []
        from stardewsync.auth import AuthService

        auth = AuthService(app.state.sync.db, settings)
        code, _ = auth.create_pairing_code()
        token = client.post(
            "/api/v1/pair/claim",
            json={"code": code, "name": "iphone", "platform": "ios"},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        pc_save = seed_pc(client, pc_root, day=2)
        remote = remote_copy(Path(settings.paths.root), pc_save)
        assert plan(client, headers, remote)["action"] == "noop"

        make_save(pc_save, SID, day=4)
        make_save(remote, SID, day=9)
        client.post("/api/v1/admin/poll")

        resp = plan(client, headers, remote)
        assert resp["action"] == "conflict"
        assert resp["upload"]["mode"] == "preserve"
        result = upload_save(client, headers, remote, mode="preserve")
        assert result["installed"] is False
        assert tree_bytes(pc_save) != tree_bytes(remote)


def test_interrupted_upload_resumes(client, paired, pc_root, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID, day=5)
    resp = plan(client, paired, remote)
    session = resp["upload"]
    assert session["missing_count"] == 2

    first = session["missing"][0]
    put = client.put(
        f"/api/v1/sync/upload/{session['upload_id']}/file",
        params={"path": first["path"]},
        content=(remote / first["path"]).read_bytes(),
        headers={**paired, "X-Content-Sha256": first["sha256"]},
    )
    assert put.status_code == 200

    # The connection "drops"; the next plan must see the already-uploaded file.
    resumed = plan(client, paired, remote)
    assert resumed["upload"]["missing_count"] == 1
    assert resumed["upload"]["uploaded_count"] == 1
    assert resumed["upload"]["upload_id"] == session["upload_id"]

    result = upload_save(client, paired, remote)
    assert result["installed"] is True
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)


def test_upload_checksum_mismatch_is_rejected(client, paired, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID)
    session = plan(client, paired, remote)["upload"]
    item = session["missing"][0]
    resp = client.put(
        f"/api/v1/sync/upload/{session['upload_id']}/file",
        params={"path": item["path"]},
        content=b"corrupted",
        headers={**paired, "X-Content-Sha256": "0" * 64},
    )
    assert resp.status_code == 400

    # The correct content still succeeds afterwards.
    put = client.put(
        f"/api/v1/sync/upload/{session['upload_id']}/file",
        params={"path": item["path"]},
        content=(remote / item["path"]).read_bytes(),
        headers={**paired, "X-Content-Sha256": item["sha256"]},
    )
    assert put.status_code == 200


def test_upload_rejects_unknown_file(client, paired, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID)
    session = plan(client, paired, remote)["upload"]
    resp = client.put(
        f"/api/v1/sync/upload/{session['upload_id']}/file",
        params={"path": "evil.exe"},
        content=b"nope",
        headers=paired,
    )
    assert resp.status_code == 400


def test_upload_session_is_private_to_device(client, paired, tmp_path, no_game, db, settings):
    remote = make_save(tmp_path / "iphone" / SID, SID)
    session = plan(client, paired, remote)["upload"]
    item = session["missing"][0]

    from stardewsync.auth import AuthService

    other = AuthService(db, settings).create_device("Other", "ios")
    headers = {"Authorization": f"Bearer {other.token}"}
    resp = client.put(
        f"/api/v1/sync/upload/{session['upload_id']}/file",
        params={"path": item["path"]},
        content=(remote / item["path"]).read_bytes(),
        headers=headers,
    )
    assert resp.status_code == 400


def test_corrupt_save_is_rejected_without_touching_pc(
    client, paired, pc_root, tmp_path, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=2)
    before = tree_bytes(pc_save)

    broken = make_save(tmp_path / "iphone" / SID, SID, day=99)
    (broken / "SaveGameInfo").write_text("<Farmer><broken>", encoding="utf-8")
    payload = make_payload(broken)
    payload.pop("savegameinfo_b64")  # force server-side structural validation

    begin = client.post(
        "/api/v1/sync/upload/begin",
        json={"save": payload, "mode": "sync"},
        headers=paired,
    )
    assert begin.status_code == 200, begin.text
    session = begin.json()
    for item in session["missing"]:
        put = client.put(
            f"/api/v1/sync/upload/{session['upload_id']}/file",
            params={"path": item["path"]},
            content=(broken / item["path"]).read_bytes(),
            headers={**paired, "X-Content-Sha256": item["sha256"]},
        )
        assert put.status_code == 200
    done = client.post(
        f"/api/v1/sync/upload/{session['upload_id']}/complete", headers=paired
    )
    assert done.status_code == 422
    assert tree_bytes(pc_save) == before
    assert db.latest_version(SID)["version_id"] != build_manifest(broken).version_id


def test_missing_main_file_is_rejected(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=2)
    before = tree_bytes(pc_save)

    broken = make_save(tmp_path / "iphone" / SID, SID)
    (broken / SID).unlink()
    payload = make_payload(broken)
    payload.pop("savegameinfo_b64", None)
    begin = client.post(
        "/api/v1/sync/upload/begin",
        json={"save": payload, "mode": "sync"},
        headers=paired,
    )
    assert begin.status_code == 200, begin.text
    session = begin.json()
    for item in session["missing"]:
        client.put(
            f"/api/v1/sync/upload/{session['upload_id']}/file",
            params={"path": item["path"]},
            content=(broken / item["path"]).read_bytes(),
            headers={**paired, "X-Content-Sha256": item["sha256"]},
        )
    done = client.post(
        f"/api/v1/sync/upload/{session['upload_id']}/complete", headers=paired
    )
    assert done.status_code == 422
    assert tree_bytes(pc_save) == before


def test_game_running_defers_install_until_closed(
    client, paired, pc_root, tmp_path, engine, no_game
):
    pc_save = seed_pc(client, pc_root, day=2)
    before = tree_bytes(pc_save)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(remote, SID, day=6, filler="R" * 300)
    assert plan(client, paired, remote)["action"] == "upload"

    simulate_game_running(engine, True)
    try:
        result = upload_save(client, paired, remote)
    finally:
        simulate_game_running(engine, False)

    assert result["installed"] is False
    assert result["pending"] is not None
    assert tree_bytes(pc_save) == before

    polled = client.post("/api/v1/admin/poll").json()
    assert len(polled["applied"]) == 1
    assert tree_bytes(pc_save) == tree_bytes(remote)

    # No further work is pending and both sides agree.
    assert plan(client, paired, remote)["action"] == "noop"


def test_upload_plan_cannot_overwrite_a_pc_save_changed_during_transfer(
    client, paired, pc_root, tmp_path, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(remote, SID, day=10)
    upload_plan = plan(client, paired, remote)
    assert upload_plan["action"] == "upload"
    session = upload_plan["upload"]

    make_save(pc_save, SID, day=8)
    client.post("/api/v1/admin/poll")
    pc_bytes = tree_bytes(pc_save)

    for item in session["missing"]:
        response = client.put(
            f"/api/v1/sync/upload/{session['upload_id']}/file",
            params={"path": item["path"]},
            content=(remote / item["path"]).read_bytes(),
            headers={**paired, "X-Content-Sha256": item["sha256"]},
        )
        assert response.status_code == 200, response.text
    result = client.post(
        f"/api/v1/sync/upload/{session['upload_id']}/complete",
        headers=paired,
    )

    assert result.status_code == 200, result.text
    assert result.json()["action"] == "conflict"
    assert tree_bytes(pc_save) == pc_bytes
    assert db.find_open_conflict(SID, build_manifest(remote).version_id) is not None


def test_queued_upload_conflicts_if_pc_save_changes_before_install(
    client, paired, pc_root, tmp_path, engine, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(remote, SID, day=7)
    assert plan(client, paired, remote)["action"] == "upload"
    simulate_game_running(engine, True)
    try:
        result = upload_save(client, paired, remote)
    finally:
        simulate_game_running(engine, False)

    assert result["installed"] is False
    make_save(pc_save, SID, day=5)
    polled = client.post("/api/v1/admin/poll").json()

    assert polled["applied"] == []
    assert tree_bytes(pc_save) != tree_bytes(remote)
    conflict = db.find_open_conflict(SID, result["version"])
    assert conflict is not None
    assert conflict["pc_version"] == build_manifest(pc_save).version_id
    assert db.list_pending()[0]["status"] == "conflict"


def test_backup_created_before_install_and_can_be_restored(
    client, paired, pc_root, tmp_path, no_game, db
):
    pc_save = seed_pc(client, pc_root, day=2)
    v1_version = build_manifest(pc_save).version_id
    v1_bytes = tree_bytes(pc_save)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(remote, SID, day=6, filler="R" * 300)
    upload_save(client, paired, remote)
    assert tree_bytes(pc_save) == tree_bytes(remote)

    backups = client.get("/api/v1/admin/backups").json()["backups"]
    original = [b for b in backups if b["version_id"] == v1_version]
    assert original, "a pre-install backup of the previous live save must exist"
    backup_id = original[0]["backup_id"]
    backup_dir = Path(original[0]["path"])
    backup_files = {
        p.relative_to(backup_dir).as_posix(): p.read_bytes()
        for p in backup_dir.rglob("*")
        if p.is_file() and p.name != "manifest.json"
    }
    assert backup_files == v1_bytes

    # Prove the backup is a real rollback point.
    restored = client.post(
        "/api/v1/admin/backups/restore", json={"backup_id": backup_id}
    )
    assert restored.status_code == 200, restored.text
    assert tree_bytes(pc_save) == v1_bytes
    assert any(h["action"] == "restore" for h in client.get("/api/v1/admin/history").json()["history"])


def test_restart_persists_versions_devices_and_backups(settings, pc_root, tmp_path):
    from stardewsync.auth import AuthService

    remote = make_save(tmp_path / "iphone" / SID, SID, day=3)
    make_save(pc_root / SID, SID, day=1)
    app1 = create_app(settings)
    with TestClient(app1) as client:
        app1.state.sync.engine.guard._cache = None
        app1.state.sync.engine.guard._process_probe = lambda: []
        code, _ = AuthService(app1.state.sync.db, settings).create_pairing_code()
        token = client.post(
            "/api/v1/pair/claim",
            json={"code": code, "name": "iphone", "platform": "ios"},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        result = upload_save(client, headers, remote)
        version = result["version"]
    app1.state.sync.db.close()

    app2 = create_app(settings)
    with TestClient(app2) as client:
        engine = app2.state.sync.engine
        engine.guard._cache = None
        engine.guard._process_probe = lambda: []
        assert client.get("/health").json()["status"] == "ok"
        state = client.get("/api/v1/admin/state").json()
        assert any(v["version_id"] == version for v in state["versions"])
        assert len(state["devices"]) == 1
        assert state["backups"]
        # The installed save survived with identical bytes.
        assert tree_bytes(pc_root / SID) == tree_bytes(remote)
        status = client.get("/api/v1/status", headers=headers).json()
        assert status["device_id"].startswith("dev_")
    app2.state.sync.db.close()


def test_pending_install_survives_restart(settings, pc_root, tmp_path):
    from stardewsync import gameguard
    from stardewsync.auth import AuthService

    pc_save = make_save(pc_root / SID, SID, day=2)
    remote = tmp_path / "iphone" / SID
    shutil.copytree(pc_save, remote)

    app1 = create_app(settings)
    with TestClient(app1) as client:
        engine = app1.state.sync.engine
        engine.guard._cache = None
        engine.guard._process_probe = lambda: []
        code, _ = AuthService(app1.state.sync.db, settings).create_pairing_code()
        headers = {
            "Authorization": "Bearer "
            + client.post(
                "/api/v1/pair/claim",
                json={"code": code, "name": "iphone", "platform": "ios"},
            ).json()["token"]
        }
        client.post("/api/v1/admin/poll")
        assert plan(client, headers, remote)["action"] == "noop"
        make_save(remote, SID, day=7, filler="R" * 300)

        simulate_game_running(engine, True)
        try:
            result = upload_save(client, headers, remote)
        finally:
            simulate_game_running(engine, False)
        assert result["installed"] is False
        assert app1.state.sync.db.list_pending(status="queued")
    app1.state.sync.db.close()

    before = tree_bytes(pc_save)

    # The service restarts while Ryujinx is still running: the queued install
    # must survive and must not touch the live save.
    original_probe = gameguard.running_processes
    gameguard.running_processes = lambda names=None: ["Ryujinx"]
    try:
        app2 = create_app(settings)
        with TestClient(app2) as client:
            engine = app2.state.sync.engine
            engine.guard._cache = None
            assert tree_bytes(pc_save) == before
            assert app2.state.sync.db.list_pending(status="queued")

            # Ryujinx closes; the next poll installs the queued save.
            gameguard.running_processes = lambda names=None: []
            engine.guard._cache = None
            applied = client.post("/api/v1/admin/poll").json()["applied"]
            assert applied
            assert tree_bytes(pc_save) == tree_bytes(remote)
        app2.state.sync.db.close()
    finally:
        gameguard.running_processes = original_probe


def test_discovery_finds_and_ranks_saves(client, pc_root, settings):
    seed_pc(client, pc_root, day=2)
    other = make_save(pc_root / "River_888", "River_888", day=40, farm="River", player="Bea")
    client.post("/api/v1/admin/poll")

    saves = discover_saves(settings)
    ids = {s.save_id for s in saves}
    assert {SID, "River_888"} <= ids
    assert saves[0].save_id == "River_888"
    assert saves[0].manifest.version_id == build_manifest(other).version_id

    # A folder without SaveGameInfo is ignored.
    (pc_root / "Broken_1").mkdir()
    assert "Broken_1" not in {s.save_id for s in discover_saves(settings)}


def test_download_rejects_unknown_and_unsafe_paths(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"
    make_save(pc_save, SID, day=9)
    client.post("/api/v1/admin/poll")
    resp = plan(client, paired, remote)
    version = resp["download"]["version"]

    assert client.get("/api/v1/sync/download/deadbeef/x", headers=paired).status_code == 404
    assert (
        client.get(
            f"/api/v1/sync/download/{version}/not-in-manifest.xml", headers=paired
        ).status_code
        == 404
    )
    traversal = client.get(
        f"/api/v1/sync/download/{version}/..%2F..%2Fsecret", headers=paired
    )
    assert traversal.status_code in {400, 404}


def test_interrupted_download_can_be_retried(client, paired, pc_root, tmp_path, no_game):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"
    make_save(pc_save, SID, day=11)
    client.post("/api/v1/admin/poll")

    resp = plan(client, paired, remote)
    files = resp["download"]["files"]
    assert len(files) == 2

    first = files[0]
    got = client.get(first["url"], headers=paired)
    assert got.status_code == 200
    import hashlib

    assert hashlib.sha256(got.content).hexdigest() == first["sha256"]

    # Retry everything (as a resumed Shortcut would) and concatenate.
    downloaded = download_all(client, paired, resp)
    assert downloaded == tree_bytes(pc_save)


def test_bundle_download_is_a_plain_zip(client, paired, pc_root, tmp_path, no_game):
    import io
    import zipfile

    pc_save = seed_pc(client, pc_root, day=2)
    resp = client.get(f"/api/v1/bundle/latest?save_id={SID}", headers=paired)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert resp.headers["x-stardewsync-version"] == build_manifest(pc_save).version_id
    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        names = set(archive.namelist())
        assert names == {"SaveGameInfo", SID}
        assert archive.read(SID) == (pc_save / SID).read_bytes()


def test_bundle_upload_seeds_pc_without_client_hashing(
    client, paired, pc_root, no_game
):
    remote = make_save(
        Path(client.app.state.sync.settings.paths.root) / "iphone" / SID, SID, day=4
    )
    files = [
        (
            "files",
            (name, (remote / name).read_bytes(), "application/octet-stream"),
        )
        for name in ("SaveGameInfo", SID)
    ]
    resp = client.post(
        "/api/v1/bundle/upload",
        files=files,
        data={"save_id": SID},
        headers=paired,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "uploaded"
    assert body["installed"] is True
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)


def _zip_save(save_dir: Path, *, include_root: bool = False) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(save_dir.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(save_dir.parent if include_root else save_dir)
            archive.write(path, relative.as_posix())
    return buffer.getvalue()


def test_shortcut_archive_sync_uploads_and_installs(client, paired, pc_root, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID, day=6)
    response = client.post(
        "/api/v1/bundle/sync",
        content=_zip_save(remote),
        headers={**paired, "Content-Type": "application/zip"},
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["action"] == "uploaded"
    assert result["installed"] is True
    assert result["save_id"] == SID
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)


def test_shortcut_archive_sync_accepts_wrapped_save_folder(client, paired, pc_root, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID, day=6)
    response = client.post(
        "/api/v1/bundle/sync",
        content=_zip_save(remote, include_root=True),
        headers={**paired, "Content-Type": "application/zip"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["action"] == "uploaded"
    assert tree_bytes(pc_root / SID) == tree_bytes(remote)


def test_shortcut_archive_sync_returns_pc_version_when_newer(
    client, paired, pc_root, tmp_path, no_game
):
    pc_save = seed_pc(client, pc_root, day=10)
    remote = make_save(tmp_path / "iphone" / SID, SID, day=5)
    response = client.post(
        "/api/v1/bundle/sync",
        content=_zip_save(remote),
        headers={**paired, "Content-Type": "application/zip"},
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["action"] == "download"
    assert result["download_version"] == build_manifest(pc_save).version_id
    assert result["download_url"].endswith(f"save_id={SID}")
    assert tree_bytes(pc_save) != tree_bytes(remote)


def test_shortcut_archive_sync_rejects_traversal(client, paired, no_game):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../outside.txt", "nope")
    response = client.post(
        "/api/v1/bundle/sync",
        content=buffer.getvalue(),
        headers={**paired, "Content-Type": "application/zip"},
    )

    assert response.status_code == 400
    assert "unsafe archive path" in response.json()["detail"]


def test_shortcut_archive_sync_rejects_case_insensitive_duplicate_paths(client, paired, no_game):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SaveGameInfo", "first")
        archive.writestr("savegameinfo", "second")
    response = client.post(
        "/api/v1/bundle/sync",
        content=buffer.getvalue(),
        headers={**paired, "Content-Type": "application/zip"},
    )

    assert response.status_code == 400
    assert "duplicate archive path" in response.json()["detail"]


def test_bundle_upload_refuses_to_overwrite_newer_pc(
    client, paired, pc_root, tmp_path, no_game
):
    pc_save = seed_pc(client, pc_root, day=2)
    remote = remote_copy(tmp_path, pc_save)
    assert plan(client, paired, remote)["action"] == "noop"

    make_save(pc_save, SID, day=12, filler="P" * 300)
    make_save(remote, SID, day=5, filler="R" * 300)
    client.post("/api/v1/admin/poll")
    before = tree_bytes(pc_save)

    files = [
        ("files", (name, (remote / name).read_bytes(), "application/octet-stream"))
        for name in ("SaveGameInfo", SID)
    ]
    resp = client.post(
        "/api/v1/bundle/upload", files=files, data={"save_id": SID}, headers=paired
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["action"] == "download"
    assert tree_bytes(pc_save) == before


def test_bundle_upload_rejects_corrupt_save(client, paired, tmp_path, no_game):
    broken = make_save(tmp_path / "iphone" / SID, SID)
    (broken / "SaveGameInfo").write_text("<Farmer><broken>", encoding="utf-8")
    files = [
        ("files", (name, (broken / name).read_bytes(), "application/octet-stream"))
        for name in ("SaveGameInfo", SID)
    ]
    resp = client.post(
        "/api/v1/bundle/upload", files=files, data={"save_id": SID}, headers=paired
    )
    assert resp.status_code == 422


def test_savegameinfo_payload_is_validated(client, paired, tmp_path, no_game):
    remote = make_save(tmp_path / "iphone" / SID, SID)
    payload = make_payload(remote)
    payload["savegameinfo_b64"] = "!!!not-base64!!!"
    resp = client.post(
        "/api/v1/sync/plan", json={"save": payload}, headers=paired
    )
    assert resp.status_code == 400
