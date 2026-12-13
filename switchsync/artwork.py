"""Game artwork from SteamGridDB, cached on the PC.

The window asks for a cover by game title. The title is looked up once on
SteamGridDB, the best 600x900 grid image is downloaded and kept in
``state/artwork``, so the next window opens with no network call.

No API key means no network call at all: the window draws a plain tile with
the game's initials instead. Every failure is quiet for the same reason - an
artwork lookup must never stop a save from syncing.
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_ROOT = "https://www.steamgriddb.com/api/v2"
API_KEY_URL = "https://www.steamgriddb.com/profile/preferences/api"
TIMEOUT_SECONDS = 10

# Cover shape on SteamGridDB that matches the card in the window.
GRID_SIZE = (600, 900)


def _cache_name(game_name: str) -> str:
    digest = hashlib.sha1(game_name.strip().lower().encode("utf-8")).hexdigest()
    return digest[:20]


def cache_root(base: Path) -> Path:
    return base / "artwork"


def cached_cover(base: Path, game_name: str) -> Path | None:
    """A cover already downloaded for this title, if there is one."""
    folder = cache_root(base)
    name = _cache_name(game_name)
    for suffix in (".img", ".png", ".jpg", ".jpeg", ".webp"):
        path = folder / f"{name}{suffix}"
        if path.is_file():
            return path
    return None


def _request(url: str, key: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {key}",
            "User-Agent": "SwitchSync",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def _search_game(name: str, key: str) -> dict | None:
    term = urllib.parse.quote(name.strip())
    try:
        payload = _request(f"{API_ROOT}/search/autocomplete/{term}", key)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    data = payload.get("data") or []
    if not isinstance(data, list) or not data:
        return None
    wanted = name.strip().lower()
    for item in data:
        if str(item.get("name", "")).strip().lower() == wanted:
            return item
    return data[0]


def _grid_url(game_id: int, key: str) -> str:
    query = f"dimensions={GRID_SIZE[0]}x{GRID_SIZE[1]}&types=static&nsfw=false&humor=false"
    try:
        payload = _request(f"{API_ROOT}/grids/game/{game_id}?{query}", key)
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    data = payload.get("data") or []
    for item in data:
        url = item.get("url")
        if isinstance(url, str) and url:
            return url
    return ""


def _download(url: str, target: Path) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": "SwitchSync"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read()
    except (urllib.error.URLError, OSError):
        return False
    if not payload:
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_bytes(payload)
        temporary.replace(target)
    except OSError:
        return False
    return True


def fetch_cover(base: Path, game_name: str, key: str) -> Path | None:
    """Download one cover. Returns the cached file, or None."""
    if not key.strip() or not game_name.strip():
        return None
    existing = cached_cover(base, game_name)
    if existing is not None:
        return existing
    found = _search_game(game_name, key)
    if not found:
        return None
    try:
        game_id = int(found.get("id"))
    except (TypeError, ValueError):
        return None
    url = _grid_url(game_id, key)
    if not url:
        return None
    target = cache_root(base) / f"{_cache_name(game_name)}.img"
    if not _download(url, target):
        return None
    return target


def fetch_covers(base: Path, game_names: list[str], key: str) -> int:
    """Fetch every missing cover. Returns how many were added."""
    added = 0
    for name in game_names:
        if cached_cover(base, name) is not None:
            continue
        if fetch_cover(base, name, key) is not None:
            added += 1
    return added
