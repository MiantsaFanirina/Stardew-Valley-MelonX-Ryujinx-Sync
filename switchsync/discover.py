"""Locate iCloud's switchsave folder and the Ryujinx user-data directory."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class DiscoveryError(Exception):
    """A required directory could not be found."""


@dataclass(frozen=True)
class Environment:
    icloud_switchsave: Path
    ryujinx_data: Path

    @property
    def icloud_saves(self) -> Path:
        return self.icloud_switchsave / "save"

    @property
    def ryujinx_saves(self) -> Path:
        return self.ryujinx_data / "bis" / "user" / "save"

    @property
    def ryujinx_games(self) -> Path:
        return self.ryujinx_data / "games"


def _existing_dir(path: Path) -> Path | None:
    try:
        if path.is_dir():
            return path
    except OSError:
        return None
    return None


def discover_icloud_switchsave() -> Path:
    home = Path.home()
    candidates = [
        home / "iCloudDrive" / "switchsave",
        home / "iCloud Drive" / "switchsave",
        home / "iCloudDrive" / "iCloudDrive" / "switchsave",
        Path(os.environ.get("USERPROFILE", "")) / "iCloudDrive" / "switchsave",
    ]
    for candidate in candidates:
        found = _existing_dir(candidate)
        if found is not None:
            return found
    raise DiscoveryError(
        "Could not find the iCloud switchsave folder. "
        "Set icloud_switchsave in config.json."
    )


def discover_ryujinx_data() -> Path:
    appdata = os.environ.get("APPDATA", "")
    candidates = []
    if appdata:
        candidates.append(Path(appdata) / "Ryujinx")
    candidates.append(Path.home() / "AppData" / "Roaming" / "Ryujinx")
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.append(Path(local) / "Ryujinx")
    for candidate in candidates:
        found = _existing_dir(candidate)
        if found is not None and (found / "bis" / "user" / "save").is_dir():
            return found
    raise DiscoveryError(
        "Could not find Ryujinx user data. Set ryujinx_data in config.json."
    )


def resolve_environment(
    icloud_switchsave: str = "",
    ryujinx_data: str = "",
) -> Environment:
    icloud = (
        Path(icloud_switchsave).expanduser()
        if icloud_switchsave
        else discover_icloud_switchsave()
    )
    ryujinx = (
        Path(ryujinx_data).expanduser() if ryujinx_data else discover_ryujinx_data()
    )
    if not icloud.is_dir():
        raise DiscoveryError(f"iCloud switchsave folder does not exist: {icloud}")
    if not (ryujinx / "bis" / "user" / "save").is_dir():
        raise DiscoveryError(f"Ryujinx save directory does not exist under {ryujinx}")
    return Environment(icloud_switchsave=icloud, ryujinx_data=ryujinx)
