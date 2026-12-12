"""Configuration loading.

Configuration is a TOML file (``config/stardewsync.toml``). Every value has a
safe default so the server can boot with no configuration at all.  Paths may
contain ``~`` or Windows environment variables such as ``%APPDATA%``.
"""

from __future__ import annotations

import os
import secrets
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


def _expand(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(value))


DEFAULT_TITLE_ID = "0100e65002bb8000"  # Stardew Valley (Switch)


@dataclass(frozen=True)
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8443
    public_url: str = ""  # e.g. https://sync.example.net:8443
    tls_cert: str = ""
    tls_key: str = ""
    max_upload_mb: int = 256
    max_save_files: int = 500
    trust_proxy_headers: bool = False
    # Requests from these hosts may use the admin API without a token.
    admin_local_only: bool = True


@dataclass(frozen=True)
class SavesConfig:
    title_id: str = DEFAULT_TITLE_ID
    ryujinx_save_root: str = "%APPDATA%/Ryujinx/bis/user/save"
    # Optional second location, e.g. %APPDATA%/StardewValley/Saves for the
    # native PC build. Empty string disables it.
    native_save_root: str = ""
    active_save_id: str = ""
    # Ryujinx profile id, auto-detected when empty.
    ryujinx_user_id: str = ""
    # Slot folder inside the title directory (Ryujinx uses "0").
    ryujinx_save_slot: str = "0"
    # Ignore saves whose newest file is still being written for N seconds.
    quiet_seconds: float = 8.0


@dataclass(frozen=True)
class SyncConfig:
    # "newest" -> when both sides changed independently, automatically take the
    # strictly newer save (by in-game date) and keep the loser as a backup.
    # "preserve" -> never auto-resolve, always report the conflict.
    conflict_policy: str = "newest"
    install_on_upload: bool = True
    verify_after_install: bool = True
    # A save must not change for this long before the PC copy is read/written.
    settle_seconds: float = 3.0


@dataclass(frozen=True)
class BackupConfig:
    keep_count: int = 40
    keep_days: int = 30


@dataclass(frozen=True)
class AuthConfig:
    token_ttl_days: int = 0  # 0 = never expires
    pairing_code_ttl_seconds: int = 600
    rate_limit_per_minute: int = 120
    pairing_rate_limit_per_minute: int = 10


@dataclass(frozen=True)
class PathsConfig:
    root: Path
    data: Path
    backups: Path
    logs: Path
    config: Path

    def ensure(self) -> None:
        for path in (self.data, self.backups, self.logs, self.config):
            path.mkdir(parents=True, exist_ok=True)
        for sub in (
            "versions",
            "staging",
            "conflicts",
            "pending",
        ):
            (self.data / sub).mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Settings:
    paths: PathsConfig
    server: ServerConfig = field(default_factory=ServerConfig)
    saves: SavesConfig = field(default_factory=SavesConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    backup: BackupConfig = field(default_factory=BackupConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    database_path: Path = Path("data/stardewsync.sqlite3")
    log_level: str = "INFO"

    @property
    def public_url(self) -> str:
        if self.server.public_url:
            return self.server.public_url.rstrip("/")
        scheme = "https" if self.server.tls_cert else "http"
        return f"{scheme}://127.0.0.1:{self.server.port}"

    def with_paths(self, **changes: Any) -> "Settings":
        return replace(self, paths=replace(self.paths, **changes))


def project_root() -> Path:
    """Directory that holds config/, data/, backups/ and logs/."""
    env = os.environ.get("STARDEW_SYNC_HOME")
    if env:
        return Path(_expand(env)).resolve()
    # src/stardewsync/config.py -> repo root
    return Path(__file__).resolve().parents[2]


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    return value if isinstance(value, dict) else {}


def _pick(section: dict[str, Any], cls: type, **overrides: Any) -> Any:
    allowed = set(cls.__dataclass_fields__.keys())
    kwargs = {k: v for k, v in section.items() if k in allowed}
    kwargs.update({k: v for k, v in overrides.items() if v is not None})
    return cls(**kwargs)


def load_settings(config_path: str | Path | None = None) -> Settings:
    root = project_root()
    path = Path(config_path) if config_path else root / "config" / "stardewsync.toml"
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as fh:
            raw = tomllib.load(fh)

    paths_cfg = _section(raw, "paths")
    data_dir = Path(_expand(str(paths_cfg.get("data", root / "data")))).resolve()
    backups_dir = Path(_expand(str(paths_cfg.get("backups", root / "backups")))).resolve()
    logs_dir = Path(_expand(str(paths_cfg.get("logs", root / "logs")))).resolve()
    paths = PathsConfig(
        root=root,
        data=data_dir,
        backups=backups_dir,
        logs=logs_dir,
        config=path.parent,
    )

    db_path = Path(
        _expand(str(raw.get("database", {}).get("path", data_dir / "stardewsync.sqlite3")))
    ).resolve()

    saves_raw = dict(_section(raw, "saves"))
    if saves_raw.get("ryujinx_save_root"):
        saves_raw["ryujinx_save_root"] = _expand(str(saves_raw["ryujinx_save_root"]))
    if saves_raw.get("native_save_root"):
        saves_raw["native_save_root"] = _expand(str(saves_raw["native_save_root"]))

    settings = Settings(
        paths=paths,
        server=_pick(_section(raw, "server"), ServerConfig),
        saves=_pick(saves_raw, SavesConfig),
        sync=_pick(_section(raw, "sync"), SyncConfig),
        backup=_pick(_section(raw, "backup"), BackupConfig),
        auth=_pick(_section(raw, "auth"), AuthConfig),
        database_path=db_path,
        log_level=str(raw.get("logging", {}).get("level", "INFO")).upper(),
    )
    return settings


def new_secret() -> str:
    return secrets.token_urlsafe(32)


# Environment overrides used by the test-suite and by the installer.
def apply_env_overrides(settings: Settings) -> Settings:
    port = os.environ.get("STARDEW_SYNC_PORT")
    if port:
        settings = replace(settings, server=replace(settings.server, port=int(port)))
    host = os.environ.get("STARDEW_SYNC_HOST")
    if host:
        settings = replace(settings, server=replace(settings.server, host=host))
    return settings
