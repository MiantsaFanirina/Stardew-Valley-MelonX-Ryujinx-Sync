"""Authentication, pairing and access-control tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from helpers import make_save

from stardewsync.api import create_app
from stardewsync.auth import token_digest
from stardewsync.config import replace


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_pairing_requires_valid_code(client):
    resp = client.post(
        "/api/v1/pair/claim", json={"code": "000000", "name": "x", "platform": "ios"}
    )
    assert resp.status_code == 403


def test_pairing_code_is_single_use(client, paired, settings):
    # Reusing the code from the fixture must fail: it was already consumed.
    from stardewsync.auth import AuthService
    from stardewsync.db import Database

    db = Database(settings.database_path)
    auth = AuthService(db, settings)
    code, _ = auth.create_pairing_code()
    first = client.post(
        "/api/v1/pair/claim", json={"code": code, "name": "A", "platform": "ios"}
    )
    second = client.post(
        "/api/v1/pair/claim", json={"code": code, "name": "B", "platform": "ios"}
    )
    assert first.status_code == 200
    assert second.status_code == 403
    db.close()


def test_expired_pairing_code_is_rejected(client, db):
    db.create_pairing_code("111222", ttl_seconds=-5)
    resp = client.post(
        "/api/v1/pair/claim", json={"code": "111222", "name": "x", "platform": "ios"}
    )
    assert resp.status_code == 403


def test_token_is_never_stored_in_plaintext(client, db):
    from stardewsync.auth import AuthService
    from stardewsync.config import load_settings

    auth = AuthService(db, load_settings())  # settings only used for TTL
    code, _ = auth.create_pairing_code()
    resp = client.post(
        "/api/v1/pair/claim", json={"code": code, "name": "x", "platform": "ios"}
    )
    token = resp.json()["token"]
    device = db.get_device(resp.json()["device_id"])
    assert device is not None
    assert device.token_hash != token
    assert device.token_hash == token_digest(token)


def test_paired_device_can_call_status(client, paired, no_game):
    resp = client.get("/api/v1/status", headers=paired)
    assert resp.status_code == 200
    body = resp.json()
    assert body["device_id"].startswith("dev_")


def test_revoked_device_is_rejected(client, paired, db):
    devices = db.list_devices()
    device_id = devices[0]["device_id"]
    assert client.post(f"/api/v1/admin/devices/{device_id}/revoke").status_code == 200
    assert client.get("/api/v1/status", headers=paired).status_code == 401


def test_admin_api_is_loopback_only(settings):
    settings = replace(settings, server=replace(settings.server, admin_local_only=True))
    app = create_app(settings)
    remote = TestClient(app, client=("203.0.113.9", 40000))
    assert remote.get("/api/v1/admin/state").status_code == 403
    assert remote.get("/").status_code == 403
    token = app.state.sync.db.get_setting("admin_token")
    assert remote.get(
        "/api/v1/admin/state", headers={"X-Admin-Token": token}
    ).status_code == 200
    wrong = TestClient(app, client=("203.0.113.9", 40000))
    assert wrong.get(
        "/api/v1/admin/state", headers={"X-Admin-Token": "wrong"}
    ).status_code == 403


def test_rate_limit_returns_429(settings):
    settings = replace(
        settings,
        auth=replace(
            settings.auth,
            rate_limit_per_minute=2,
            pairing_rate_limit_per_minute=2,
        ),
    )
    app = create_app(settings)
    test_client = TestClient(app)
    codes = [
        test_client.get("/api/v1/status").status_code for _ in range(3)
    ]
    assert codes[:2] == [401, 401]
    assert codes[2] == 429


def test_dashboard_renders_locally(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "StardewSync" in resp.text


def test_health_endpoint(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"


def test_upload_rejects_path_traversal(client, paired, tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    payload = {
        "save_id": "Farm_1",
        "files": [{"path": "../evil", "sha256": "0" * 64, "size": 4}],
        "meta": {},
    }
    resp = client.post(
        "/api/v1/sync/upload/begin",
        json={"save": payload, "mode": "sync"},
        headers=paired,
    )
    assert resp.status_code == 400


def test_declared_version_must_match_file_list(client, paired, tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    from helpers import make_payload

    payload = make_payload(save, save_id="Farm_1")
    payload["version"] = "f" * 64
    resp = client.post(
        "/api/v1/sync/plan", json={"save": payload}, headers=paired
    )
    assert resp.status_code == 409
