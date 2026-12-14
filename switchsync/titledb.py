"""Name a save by its title id.

Ryujinx writes a name for every game it knows, but a save that arrives from
the phone has no name on the PC. Without a name the window can only show a
16-character id, which is why the wrong-looking game can appear.

This module keeps a small title-id list from the public Switch title database.
It is read from the cache only: the download runs when you press Rescan games,
never behind a normal scan.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

TITLEDB_URL = "https://raw.githubusercontent.com/blawar/titledb/master/US.en.json"
TIMEOUT_SECONDS = 30


def cache_path(base: Path) -> Path:
    return base / "titledb.json"


def load_names(base: Path) -> dict[str, str]:
    """Title id to name, from the cache. An empty map when there is no cache."""
    path = cache_path(base)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(key).lower(): str(value)
        for key, value in payload.items()
        if isinstance(value, str) and value
    }


def download(base: Path) -> int:
    """Refresh the cache. Returns how many names it holds (0 on failure)."""
    request = urllib.request.Request(TITLEDB_URL, headers={"User-Agent": "SwitchSync"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
        payload = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    names: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(value, dict):
            continue
        title = value.get("name")
        if isinstance(title, str) and title.strip():
            names[str(key).lower()] = title.strip()
    if not names:
        return 0
    target = cache_path(base)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(names, indent=0), encoding="utf-8")
        temporary.replace(target)
    except OSError:
        return 0
    return len(names)
