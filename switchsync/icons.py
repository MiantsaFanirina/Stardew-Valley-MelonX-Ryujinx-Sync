"""Real interface icons from the Lucide icon set.

The Lucide font is shipped inside the app (assets/fonts/lucide.ttf) and loaded
privately for this process, so icons are crisp at any DPI and match the
outline style used by the reference desktop apps in the design brief.

If the font cannot be loaded, ``available()`` is False and buttons simply draw
their labels; the interface never shows a missing-glyph box.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from . import theme

# name -> codepoint in the Lucide font (generated from lucide.css)
ICONS: dict[str, int] = {
    "house": 0xE0F5,
    "library": 0xE100,
    "activity": 0xE038,
    "archive": 0xE041,
    "settings": 0xE154,
    "circle-question-mark": 0xE082,
    "power": 0xE140,
    "search": 0xE151,
    "x": 0xE1B2,
    "minus": 0xE11C,
    "maximize": 0xE113,
    "copy": 0xE09E,
    "refresh-cw": 0xE145,
    "arrow-down-to-line": 0xE459,
    "arrow-up-from-line": 0xE45E,
    "folder-open": 0xE247,
    "folder": 0xE0D7,
    "check": 0xE06C,
    "chevron-right": 0xE06F,
    "chevron-down": 0xE06D,
    "chevron-left": 0xE06E,
    "loader-circle": 0xE10A,
    "external-link": 0xE0B9,
    "hard-drive": 0xE0ED,
    "cloud": 0xE088,
    "cloud-download": 0xE089,
    "cloud-upload": 0xE091,
    "gamepad": 0xE0DF,
    "shield-check": 0xE1FF,
    "history": 0xE1F5,
    "download": 0xE0B2,
    "upload": 0xE19E,
    "circle-check": 0xE226,
    "circle-alert": 0xE077,
    "triangle-alert": 0xE193,
    "info": 0xE0F9,
    "rotate-ccw": 0xE148,
    "play": 0xE13C,
    "pause": 0xE12E,
    "database": 0xE0AD,
    "clock": 0xE087,
    "arrow-right": 0xE049,
    "arrow-left": 0xE048,
    "arrow-up-right": 0xE04D,
    "monitor": 0xE11D,
    "smartphone": 0xE163,
    "sparkles": 0xE416,
    "image": 0xE0F6,
    "key-round": 0xE4A7,
    "link": 0xE102,
    "server": 0xE153,
    "wifi": 0xE1AE,
    "circle-dot": 0xE349,
    "ellipsis": 0xE0B6,
    "list-filter": 0xE464,
    "save": 0xE14D,
    "refresh-ccw": 0xE144,
    "zap": 0xE1B4,
    "plug": 0xE383,
    "circle-stop": 0xE083,
    "trash-2": 0xE18E,
    "eye": 0xE0BA,
    "check-check": 0xE392,
    "unplug": 0xE461,
    "timer": 0xE1E0,
    "gauge": 0xE1BF,
    "palette": 0xE1DD,
    "app-window": 0xE42A,
    "bell": 0xE059,
    "life-buoy": 0xE101,
    "folder-sync": 0xE4CD,
    "sliders-horizontal": 0xE29A,
    "scan-line": 0xE258,
    "rocket": 0xE286,
    "wand-sparkles": 0xE35B,
    "panel-left": 0xE12A,
    "panel-left-close": 0xE21C,
    "command": 0xE09A,
    "circle-play": 0xE080,
    "circle-pause": 0xE07F,
    "menu": 0xE115,
    "mouse-pointer-2": 0xE1C3,
    "calendar": 0xE055,
    "filter": 0xE0DE,
    "layers": 0xE529,
    "type": 0xE1AD,
    "palette-2": 0xE1DD,
    "square-arrow-out-up-right": 0xE5AF,
}

_LOADED = False


def _font_path() -> Path | None:
    for root in (
        Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None,
        Path(__file__).resolve().parent.parent / "assets" / "fonts",
        Path(__file__).resolve().parent / "assets",
    ):
        if root is None:
            continue
        path = root / "lucide.ttf"
        if path.is_file():
            return path
    return None


def load() -> bool:
    """Register the bundled Lucide font for this process. Call before Tk."""
    global _LOADED
    if _LOADED:
        return True
    path = _font_path()
    if path is None:
        return False
    try:
        added = ctypes.windll.gdi32.AddFontResourceExW(str(path), 0x10, 0)
        _LOADED = bool(added)
    except Exception:
        _LOADED = False
    return _LOADED


def available() -> bool:
    return bool(theme.ICON_FONT)


def glyph(name: str) -> str:
    code = ICONS.get(name)
    if not code or not available():
        return ""
    return chr(code)
