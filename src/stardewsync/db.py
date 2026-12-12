"""SQLite persistence layer.

A single connection is shared between the FastAPI worker threads; access is
serialised with a re-entrant lock.  WAL mode keeps readers fast and makes an
abrupt shutdown safe.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    platform     TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    created_at   REAL NOT NULL,
    last_seen_at REAL,
    last_ip      TEXT,
    revoked      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pairing_codes (
    code        TEXT PRIMARY KEY,
    created_at  REAL NOT NULL,
    expires_at  REAL NOT NULL,
    used_at     REAL,
    used_by     TEXT
);

CREATE TABLE IF NOT EXISTS saves (
    save_id      TEXT PRIMARY KEY,
    farm_name    TEXT,
    player_name  TEXT,
    game_version TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    version_id    TEXT PRIMARY KEY,
    save_id       TEXT NOT NULL,
    device_id     TEXT NOT NULL,
    created_at    REAL NOT NULL,
    file_count    INTEGER NOT NULL,
    total_size    INTEGER NOT NULL,
    rank_key      TEXT NOT NULL DEFAULT '',
    manifest_json TEXT NOT NULL,
    path          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_versions_save ON versions(save_id, created_at);

CREATE TABLE IF NOT EXISTS sync_state (
    save_id    TEXT NOT NULL,
    device_id  TEXT NOT NULL,
    version_id TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (save_id, device_id)
);

CREATE TABLE IF NOT EXISTS history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           REAL NOT NULL,
    save_id      TEXT,
    action       TEXT NOT NULL,
    device_id    TEXT,
    from_version TEXT,
    to_version   TEXT,
    status       TEXT NOT NULL,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS idx_history_ts ON history(ts DESC);

CREATE TABLE IF NOT EXISTS conflicts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    ts             REAL NOT NULL,
    save_id        TEXT NOT NULL,
    pc_version     TEXT NOT NULL,
    remote_version TEXT NOT NULL,
    device_id      TEXT NOT NULL,
    resolution     TEXT,
    resolved_at    REAL,
    detail         TEXT
);

CREATE TABLE IF NOT EXISTS uploads (
    upload_id     TEXT PRIMARY KEY,
    device_id     TEXT NOT NULL,
    save_id       TEXT NOT NULL,
    expected_json TEXT NOT NULL,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    status        TEXT NOT NULL,
    path          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id    TEXT NOT NULL,
    version_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    applied_at REAL,
    status     TEXT NOT NULL,
    detail     TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


@dataclass
class Device:
    device_id: str
    name: str
    platform: str
    token_hash: str
    created_at: float
    last_seen_at: float | None = None
    last_ip: str | None = None
    revoked: bool = False

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Device":
        return cls(
            device_id=row["device_id"],
            name=row["name"],
            platform=row["platform"],
            token_hash=row["token_hash"],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            last_ip=row["last_ip"],
            revoked=bool(row["revoked"]),
        )


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self.path, check_same_thread=False, isolation_level=None, timeout=30
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)

    # -- plumbing ---------------------------------------------------------
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return _row_to_dict(row)

    def transaction(self):
        return _Transaction(self)

    # -- devices ----------------------------------------------------------
    def add_device(self, device_id: str, name: str, platform: str, token_hash: str) -> Device:
        now = time.time()
        self.execute(
            "INSERT INTO devices(device_id, name, platform, token_hash, created_at)"
            " VALUES (?,?,?,?,?)",
            (device_id, name, platform, token_hash, now),
        )
        return Device(device_id, name, platform, token_hash, now)

    def get_device(self, device_id: str) -> Device | None:
        row = self.query_one("SELECT * FROM devices WHERE device_id=?", (device_id,))
        return Database._device(row)

    def device_by_token_hash(self, token_hash: str) -> Device | None:
        row = self.query_one("SELECT * FROM devices WHERE token_hash=?", (token_hash,))
        return Database._device(row)

    @staticmethod
    def _device(row: dict[str, Any] | None) -> Device | None:
        if row is None:
            return None
        return Device(
            device_id=row["device_id"],
            name=row["name"],
            platform=row["platform"],
            token_hash=row["token_hash"],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            last_ip=row["last_ip"],
            revoked=bool(row["revoked"]),
        )

    def touch_device(self, device_id: str, ip: str | None = None) -> None:
        self.execute(
            "UPDATE devices SET last_seen_at=?, last_ip=? WHERE device_id=?",
            (time.time(), ip, device_id),
        )

    def list_devices(self) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM devices ORDER BY created_at")

    def revoke_device(self, device_id: str) -> None:
        self.execute("UPDATE devices SET revoked=1 WHERE device_id=?", (device_id,))

    def delete_device(self, device_id: str) -> None:
        self.execute("DELETE FROM devices WHERE device_id=?", (device_id,))

    # -- pairing ----------------------------------------------------------
    def create_pairing_code(self, code: str, ttl_seconds: int) -> float:
        now = time.time()
        expires = now + ttl_seconds
        self.execute(
            "INSERT INTO pairing_codes(code, created_at, expires_at) VALUES (?,?,?)",
            (code, now, expires),
        )
        return expires

    def consume_pairing_code(self, code: str, device_id: str) -> bool:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE pairing_codes SET used_at=?, used_by=?"
                " WHERE code=? AND used_at IS NULL AND expires_at > ?",
                (now, device_id, code, now),
            )
        return cur.rowcount == 1

    def expire_pairing_codes(self) -> None:
        self.execute("DELETE FROM pairing_codes WHERE expires_at < ?", (time.time() - 3600,))

    # -- saves / versions -------------------------------------------------
    def upsert_save(
        self, save_id: str, farm_name: str | None, player_name: str | None, game_version: str | None
    ) -> None:
        now = time.time()
        self.execute(
            """INSERT INTO saves(save_id, farm_name, player_name, game_version, created_at, updated_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(save_id) DO UPDATE SET
                 farm_name=excluded.farm_name,
                 player_name=excluded.player_name,
                 game_version=excluded.game_version,
                 updated_at=excluded.updated_at""",
            (save_id, farm_name, player_name, game_version, now, now),
        )

    def add_version(
        self,
        version_id: str,
        save_id: str,
        device_id: str,
        file_count: int,
        total_size: int,
        rank_key: str,
        manifest_json: str,
        path: str,
        created_at: float | None = None,
    ) -> None:
        self.execute(
            """INSERT OR REPLACE INTO versions(version_id, save_id, device_id, created_at,
               file_count, total_size, rank_key, manifest_json, path)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                version_id,
                save_id,
                device_id,
                time.time() if created_at is None else created_at,
                file_count,
                total_size,
                rank_key,
                manifest_json,
                path,
            ),
        )

    def touch_version(self, version_id: str) -> None:
        """Make ``version_id`` the canonical (newest) version of its save."""
        self.execute("UPDATE versions SET created_at=? WHERE version_id=?", (time.time(), version_id))

    def get_version(self, version_id: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM versions WHERE version_id=?", (version_id,))

    def latest_version(self, save_id: str) -> dict[str, Any] | None:
        return self.query_one(
            "SELECT * FROM versions WHERE save_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (save_id,),
        )

    def list_versions(self, save_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM versions WHERE save_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (save_id, limit),
        )

    def list_saves(self) -> list[dict[str, Any]]:
        return self.query(
            """SELECT s.*,
                      (SELECT COUNT(*) FROM versions v WHERE v.save_id = s.save_id) AS version_count
               FROM saves s ORDER BY s.updated_at DESC"""
        )

    # -- sync state -------------------------------------------------------
    def get_sync_state(self, save_id: str, device_id: str) -> dict[str, Any] | None:
        return self.query_one(
            "SELECT * FROM sync_state WHERE save_id=? AND device_id=?", (save_id, device_id)
        )

    def set_sync_state(self, save_id: str, device_id: str, version_id: str) -> None:
        self.execute(
            """INSERT INTO sync_state(save_id, device_id, version_id, updated_at)
               VALUES (?,?,?,?)
               ON CONFLICT(save_id, device_id) DO UPDATE SET
                 version_id=excluded.version_id, updated_at=excluded.updated_at""",
            (save_id, device_id, version_id, time.time()),
        )

    # -- history ----------------------------------------------------------
    def add_history(
        self,
        action: str,
        status: str,
        save_id: str | None = None,
        device_id: str | None = None,
        from_version: str | None = None,
        to_version: str | None = None,
        detail: Any = None,
    ) -> None:
        if detail is not None and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        self.execute(
            """INSERT INTO history(ts, save_id, action, device_id, from_version, to_version, status, detail)
               VALUES (?,?,?,?,?,?,?,?)""",
            (time.time(), save_id, action, device_id, from_version, to_version, status, detail),
        )

    def history(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,))

    # -- conflicts --------------------------------------------------------
    def add_conflict(
        self,
        save_id: str,
        pc_version: str,
        remote_version: str,
        device_id: str,
        detail: Any = None,
        resolution: str | None = None,
    ) -> int:
        if detail is not None and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        cur = self.execute(
            """INSERT INTO conflicts(ts, save_id, pc_version, remote_version, device_id, resolution, resolved_at, detail)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                time.time(),
                save_id,
                pc_version,
                remote_version,
                device_id,
                resolution,
                time.time() if resolution else None,
                detail,
            ),
        )
        return int(cur.lastrowid or 0)

    def resolve_conflict(self, conflict_id: int, resolution: str) -> None:
        self.execute(
            "UPDATE conflicts SET resolution=?, resolved_at=? WHERE id=?",
            (resolution, time.time(), conflict_id),
        )

    def list_conflicts(self, only_open: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM conflicts"
        if only_open:
            sql += " WHERE resolved_at IS NULL"
        sql += " ORDER BY id DESC LIMIT 100"
        return self.query(sql)

    def get_conflict(self, conflict_id: int) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM conflicts WHERE id=?", (conflict_id,))

    def find_open_conflict(self, save_id: str, remote_version: str | None = None) -> dict[str, Any] | None:
        if remote_version:
            return self.query_one(
                "SELECT * FROM conflicts WHERE save_id=? AND remote_version=?"
                " AND resolved_at IS NULL ORDER BY id DESC LIMIT 1",
                (save_id, remote_version),
            )
        return self.query_one(
            "SELECT * FROM conflicts WHERE save_id=? AND resolved_at IS NULL"
            " ORDER BY id DESC LIMIT 1",
            (save_id,),
        )

    # -- uploads ----------------------------------------------------------
    def save_upload(
        self,
        upload_id: str,
        device_id: str,
        save_id: str,
        expected_json: str,
        path: str,
        status: str = "open",
    ) -> None:
        now = time.time()
        self.execute(
            """INSERT INTO uploads(upload_id, device_id, save_id, expected_json, created_at, updated_at, status, path)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(upload_id) DO UPDATE SET updated_at=excluded.updated_at,
                                                   expected_json=excluded.expected_json,
                                                   path=excluded.path""",
            (upload_id, device_id, save_id, expected_json, now, now, status, path),
        )

    def get_upload(self, upload_id: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM uploads WHERE upload_id=?", (upload_id,))

    def set_upload_status(self, upload_id: str, status: str) -> None:
        self.execute(
            "UPDATE uploads SET status=?, updated_at=? WHERE upload_id=?",
            (status, time.time(), upload_id),
        )

    def stale_uploads(self, older_than_seconds: float) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM uploads WHERE status='open' AND updated_at < ?",
            (time.time() - older_than_seconds,),
        )

    # -- pending installs -------------------------------------------------
    def add_pending(self, save_id: str, version_id: str, detail: str) -> int:
        cur = self.execute(
            "INSERT INTO pending(save_id, version_id, created_at, status, detail) VALUES (?,?,?,?,?)",
            (save_id, version_id, time.time(), "queued", detail),
        )
        return int(cur.lastrowid or 0)

    def list_pending(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            return self.query("SELECT * FROM pending WHERE status=? ORDER BY id", (status,))
        return self.query("SELECT * FROM pending ORDER BY id DESC LIMIT 100")

    def set_pending_status(self, pending_id: int, status: str, detail: str | None = None) -> None:
        self.execute(
            "UPDATE pending SET status=?, detail=COALESCE(?, detail), applied_at=? WHERE id=?",
            (status, detail, time.time() if status == "applied" else None, pending_id),
        )

    # -- settings ---------------------------------------------------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.query_one("SELECT value FROM settings WHERE key=?", (key,))
        return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


class _Transaction:
    def __init__(self, db: Database) -> None:
        self.db = db

    def __enter__(self) -> Database:
        self.db._conn.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.db._conn.execute("COMMIT")
        else:
            self.db._conn.execute("ROLLBACK")
