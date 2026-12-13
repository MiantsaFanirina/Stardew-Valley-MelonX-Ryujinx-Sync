"""Persisted hashes for the last synchronized version of each save."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SaveBaseline:
    identity_key: str
    title_id: str
    game_name: str
    icloud_save_id: str
    ryujinx_save_id: str
    icloud_files: dict[str, str]
    ryujinx_files: dict[str, str]
    last_sync_utc: str = ""
    direction: str = ""
    status: str = "baselined"

    def to_dict(self) -> dict:
        return {
            "identity_key": self.identity_key,
            "title_id": self.title_id,
            "game_name": self.game_name,
            "icloud_save_id": self.icloud_save_id,
            "ryujinx_save_id": self.ryujinx_save_id,
            "icloud_files": self.icloud_files,
            "ryujinx_files": self.ryujinx_files,
            "last_sync_utc": self.last_sync_utc,
            "direction": self.direction,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "SaveBaseline":
        return cls(
            identity_key=payload["identity_key"],
            title_id=payload["title_id"],
            game_name=payload.get("game_name", payload["title_id"]),
            icloud_save_id=payload.get("icloud_save_id", ""),
            ryujinx_save_id=payload.get("ryujinx_save_id", ""),
            icloud_files=dict(payload.get("icloud_files", {})),
            ryujinx_files=dict(payload.get("ryujinx_files", {})),
            last_sync_utc=payload.get("last_sync_utc", ""),
            direction=payload.get("direction", ""),
            status=payload.get("status", ""),
        )


@dataclass
class SyncState:
    saves: dict[str, SaveBaseline] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"saves": {key: value.to_dict() for key, value in self.saves.items()}}

    @classmethod
    def from_dict(cls, payload: dict) -> "SyncState":
        saves = {
            key: SaveBaseline.from_dict(value)
            for key, value in payload.get("saves", {}).items()
        }
        return cls(saves=saves)


def load_state(path: Path) -> SyncState:
    if not path.is_file():
        return SyncState()
    return SyncState.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_state(path: Path, state: SyncState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
