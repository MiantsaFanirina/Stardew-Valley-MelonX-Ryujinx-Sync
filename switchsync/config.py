"""Load and save the JSON configuration."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

if getattr(sys, "frozen", False):
    # In the built SwitchSync.exe, keep config, state, logs and backups next to the exe.
    APP_ROOT = Path(sys.executable).resolve().parent
else:
    APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = APP_ROOT / "config.json"


@dataclass
class Config:
    icloud_switchsave: str = ""
    ryujinx_data: str = ""
    ryujinx_process_names: list[str] = field(
        default_factory=lambda: ["Ryujinx.exe", "Ryujinx.Ava.exe"]
    )
    open_delay_seconds: float = 8
    close_delay_seconds: float = 5
    poll_interval_seconds: float = 3
    idle_check_seconds: float = 15
    backup_history: int = 5
    sync_title_ids: list[str] = field(default_factory=list)
    state_file: str = "state/sync_state.json"
    log_file: str = "logs/sync.log"
    backup_dir: str = "backups"
    stop_file: str = "state/stop.request"
    minimum_free_bytes: int = 200 * 1024 * 1024
    steamgriddb_api_key: str = ""
    use_titledb: bool = True
    show_only_both: bool = True

    def path(self, relative: str) -> Path:
        candidate = Path(relative)
        if candidate.is_absolute():
            return candidate
        return APP_ROOT / candidate

    @property
    def allowed_title_ids(self) -> set[str] | None:
        cleaned = {item.strip().lower() for item in self.sync_title_ids if item.strip()}
        return cleaned or None


def load_config(path: Path | None = None) -> Config:
    config_path = path or DEFAULT_CONFIG_PATH
    if not config_path.is_file():
        return Config()
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    known = {
        item.name: raw[item.name]
        for item in fields(Config)
        if item.name in raw
    }
    return Config(**known)


def save_config(config: Config, path: Path | None = None) -> Path:
    """Write the configuration as readable JSON next to the program."""
    config_path = path or DEFAULT_CONFIG_PATH
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = config_path.with_suffix(config_path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(config_path)
    return config_path
