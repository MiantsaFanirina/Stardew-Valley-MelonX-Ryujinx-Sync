"""Tests for the public local API and loopback-only administration."""

from __future__ import annotations

from fastapi.testclient import TestClient

from helpers import make_payload, make_save

from stardewsync.api import create_app
from stardewsync.config import replace


def test_status_is_accessible_without_credentials(client, no_game):
    response = client.get("/api/v1/status")

    assert response.status_code == 200
    assert response.json()["device_id"] == "public-client"


def test_legacy_pairing_endpoint_is_removed(client):
    response = client.post(
        "/api/v1/pair/claim",
        json={"code": "000000", "name": "x", "platform": "ios"},
    )
    assert response.status_code == 404


def test_admin_api_is_loopback_only(settings):
    settings = replace(settings, server=replace(settings.server, admin_local_only=True))
    app = create_app(settings)
    remote = TestClient(app, client=("203.0.113.9", 40000))
    assert remote.get("/api/v1/admin/state").status_code == 403
    assert remote.get("/").status_code == 403
    local = TestClient(app)
    assert local.get("/api/v1/admin/state").status_code == 200


def test_rate_limit_returns_429(settings):
    settings = replace(
        settings,
        api=replace(settings.api, rate_limit_per_minute=2),
    )
    app = create_app(settings)
    test_client = TestClient(app)
    codes = [test_client.get("/api/v1/status").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_dashboard_renders_locally(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "StardewSync" in response.text


def test_health_endpoint(client):
    assert client.get("/health").json()["status"] == "ok"


def test_upload_rejects_path_traversal(client):
    payload = {
        "save_id": "Farm_1",
        "files": [{"path": "../evil", "sha256": "0" * 64, "size": 4}],
        "meta": {},
    }
    response = client.post(
        "/api/v1/sync/upload/begin",
        json={"save": payload, "mode": "sync"},
    )
    assert response.status_code == 400


def test_declared_version_must_match_file_list(client, tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    payload = make_payload(save, save_id="Farm_1")
    payload["version"] = "f" * 64
    response = client.post("/api/v1/sync/plan", json={"save": payload})
    assert response.status_code == 409
