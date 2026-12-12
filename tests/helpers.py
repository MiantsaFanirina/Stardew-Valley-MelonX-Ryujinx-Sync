"""Helpers that generate structurally valid Stardew Valley saves for tests."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from stardewsync.savefiles import build_manifest

SAVE_INFO_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<Farmer xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <name>{player}</name>
  <farmName>{farm}</farmName>
  <favoriteThing>Fishing</favoriteThing>
  <gameVersion>{version}</gameVersion>
  <savegameVersion>1.6</savegameVersion>
  <year>{year}</year>
  <season>{season}</season>
  <day>{day}</day>
  <millisecondsPlayed>{played}</millisecondsPlayed>
  <whichFarm>4</whichFarm>
</Farmer>
"""

SAVE_GAME_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<SaveGame xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <player><name>{player}</name><farmName>{farm}</farmName></player>
  <day>{day}</day><season>{season}</season><year>{year}</year>
  <millisecondsPlayed>{played}</millisecondsPlayed>
  <filler>{filler}</filler>
</SaveGame>
"""


def make_save(
    directory: Path,
    save_id: str | None = None,
    *,
    farm: str = "Sunrise",
    player: str = "Ada",
    year: int = 1,
    season: str = "spring",
    day: int = 1,
    played: int = 3_600_000,
    version: str = "1.6.15",
    filler: str = "x" * 256,
) -> Path:
    """Create a structurally valid save folder and return its path."""
    directory.mkdir(parents=True, exist_ok=True)
    sid = save_id or directory.name
    values = dict(
        farm=farm,
        player=player,
        year=year,
        season=season,
        day=day,
        played=played,
        version=version,
        filler=filler,
    )
    (directory / "SaveGameInfo").write_text(
        SAVE_INFO_TEMPLATE.format(**values), encoding="utf-8"
    )
    (directory / sid).write_text(
        SAVE_GAME_TEMPLATE.format(**values), encoding="utf-8"
    )
    return directory


def make_payload(
    save_dir: Path, *, save_id: str | None = None, include_version: bool = True
) -> dict[str, Any]:
    manifest = build_manifest(save_dir, save_id or save_dir.name)
    payload: dict[str, Any] = {
        "save_id": manifest.save_id,
        "files": [entry.to_dict() for entry in manifest.files.values()],
        "meta": manifest.meta.to_dict(),
        "savegameinfo_b64": base64.b64encode(
            (save_dir / "SaveGameInfo").read_bytes()
        ).decode(),
    }
    if include_version:
        payload["version"] = manifest.version_id
    return payload


def rewrite(save_dir: Path, **kwargs: Any) -> None:
    """Regenerate an existing save folder in place with new metadata."""
    make_save(save_dir, save_dir.name, **kwargs)
