"""Shared fixtures: generated Stardew Valley saves and a configured app."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from helpers import make_save, make_payload  # noqa: F401  (re-exported for tests)

from stardewsync.api import create_app
from stardewsync.config import (
    AuthConfig,
    BackupConfig,
    DEFAULT_TITLE_ID,
    PathsConfig,
    SavesConfig,
    ServerConfig,
    Settings,
    SyncConfig,
)
from stardewsync.savefiles import build_manifest


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    paths = PathsConfig(
        root=tmp_path,
        data=tmp_path / "data",
        backups=tmp_path / "backups",
        logs=tmp_path / "logs",
        config=tmp_path / "config",
    )
    paths.ensure()
    ryujinx = tmp_path / "ryujinx"
    (ryujinx / "0000000000000001" / DEFAULT_TITLE_ID / "0").mkdir(parents=True)
    return Settings(
        paths=paths,
        server=ServerConfig(port=0, admin_local_only=True),
        saves=SavesConfig(ryujinx_save_root=str(ryujinx), quiet_seconds=0.0),
        sync=SyncConfig(conflict_policy="newest", settle_seconds=0.0),
        backup=BackupConfig(keep_count=20, keep_days=30),
        auth=AuthConfig(rate_limit_per_minute=10_000, pairing_rate_limit_per_minute=10_000),
        database_path=paths.data / "test.sqlite3",
    )


@pytest.fixture()
def pc_root(settings: Settings) -> Path:
    return (
        Path(settings.saves.ryujinx_save_root)
        / "0000000000000001"
        / DEFAULT_TITLE_ID
        / "0"
    )


@pytest.fixture()
def app(settings: Settings):
    application = create_app(settings)
    with TestClient(application) as client:
        application.state.sync.client = client
        yield application


@pytest.fixture()
def client(app) -> TestClient:
    return app.state.sync.client


@pytest.fixture()
def engine(app):
    return app.state.sync.engine


@pytest.fixture()
def db(app):
    return app.state.sync.db


@pytest.fixture()
def no_game(engine):
    engine.guard._cache = None
    engine.guard._process_probe = lambda: []
    yield
    engine.guard._cache = None
    engine.guard._process_probe = lambda: []


@pytest.fixture()
def paired(client, db, settings) -> dict[str, str]:
    from stardewsync.auth import AuthService

    auth = AuthService(db, settings)
    code, _ = auth.create_pairing_code()
    resp = client.post(
        "/api/v1/pair/claim",
        json={"code": code, "name": "Test iPhone", "platform": "ios"},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def upload_save(
    client, headers, save_dir: Path, *, mode: str = "sync", save_id: str | None = None
):
    payload = make_payload(save_dir, save_id=save_id)
    begin = client.post(
        "/api/v1/sync/upload/begin",
        json={"save": payload, "mode": mode},
        headers=headers,
    )
    assert begin.status_code == 200, begin.text
    session = begin.json()
    for item in session["missing"]:
        data = (save_dir / item["path"]).read_bytes()
        put = client.put(
            f"/api/v1/sync/upload/{session['upload_id']}/file",
            params={"path": item["path"]},
            content=data,
            headers={**headers, "X-Content-Sha256": item["sha256"]},
        )
        assert put.status_code == 200, put.text
    done = client.post(
        f"/api/v1/sync/upload/{session['upload_id']}/complete", headers=headers
    )
    assert done.status_code == 200, done.text
    return done.json()


def plan(client, headers, save_dir: Path, *, save_id: str | None = None):
    resp = client.post(
        "/api/v1/sync/plan",
        json={"save": make_payload(save_dir, save_id=save_id)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def download_all(client, headers, plan_response) -> dict[str, bytes]:
    files = {}
    for item in plan_response["download"]["files"]:
        resp = client.get(item["url"], headers=headers)
        assert resp.status_code == 200, resp.text
        assert hashlib.sha256(resp.content).hexdigest() == item["sha256"]
        files[item["path"]] = resp.content
    return files


def simulate_game_running(engine, running: bool = True) -> None:
    engine.guard._cache = None
    engine.guard._process_probe = lambda: (["Ryujinx"] if running else [])


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }
