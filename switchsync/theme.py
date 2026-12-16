"""Design tokens for the SwitchSync window.

One dark palette, one type scale, one spacing scale, one rounding scale.
Every screen and every custom widget reads from here, so the whole app
changes from this single file.

The look is deliberately close to the desktop tools this app lives beside:
Linear for the quiet density, Raycast for the compact controls, Fluent 2 for
the accessible hit areas and focus states. Text uses four tones only, so a
label never picks a colour at random:

    TEXT       primary reading and headings
    SECONDARY  supporting sentences
    MUTED      metadata, labels, table headers
    FAINT      placeholders, disabled, hints

Semantic colours (green, amber, red, blue) are reserved for state pills and
status icons, never for ordinary text.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

# ------------------------------------------------------------------ palette

BG = "#0A0B10"  # the window canvas
BG_SOFT = "#0D1016"  # page background behind cards
SIDEBAR = "#0B0D13"  # navigation rail
CARD = "#12161D"  # cards, panels, inputs
CARD_ALT = "#171C25"  # raised rows, hovered cards
CARD_HOVER = "#1B2130"
BORDER = "#232A36"  # 1 px hairlines
BORDER_STRONG = "#343D4D"  # hovered borders, separators that need weight

TEXT = "#F3F5F8"
SECONDARY = "#C2C9D6"
MUTED = "#909AAA"
FAINT = "#6A7383"

ACCENT = "#6F86FF"
ACCENT_HOVER = "#8A9DFF"
ACCENT_PRESSED = "#5A6FE0"
ACCENT_SOFT = "#18203A"
ACCENT_TEXT = "#C2CCFF"

GREEN = "#57D38C"
GREEN_SOFT = "#11261C"
AMBER = "#EFB45A"
AMBER_SOFT = "#2A2112"
RED = "#F06B7F"
RED_SOFT = "#2A1419"
BLUE = "#6AAEFF"
BLUE_SOFT = "#111F33"
VIOLET = "#B78CFF"
VIOLET_SOFT = "#211735"

TERMINAL_BG = "#0A0D12"
TERMINAL_FG = "#C0CAD8"

# Spacing, in logical pixels. Use px() for real coordinates.
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_XXL = 32

RADIUS_XS = 4
RADIUS_SM = 6
RADIUS_MD = 8
RADIUS_LG = 12
RADIUS_XL = 16

SIDEBAR_WIDTH = 238
CONTENT_MAX = 1320

# ------------------------------------------------------------------- runtime

UI_SCALE = 1.0

FONT = "Segoe UI"
FONT_DISPLAY = "Segoe UI"
FONT_MONO = "Consolas"
ICON_FONT = ""

_FAMILIES: set[str] = set()


def px(value: float) -> int:
    """A logical pixel measured in device pixels for the current monitor."""
    return max(1, int(round(value * UI_SCALE)))


def font(size: float, weight: str = "normal", display: bool = False) -> tuple:
    family = FONT_DISPLAY if display else FONT
    return (family, int(round(size)) if size >= 1 else size, weight)


def mono(size: float, weight: str = "normal") -> tuple:
    return (FONT_MONO, int(round(size)), weight)


def icon(size: float) -> tuple:
    return (ICON_FONT or FONT, int(round(size)))


def init(root: tk.Misc) -> float:
    """Pick the best families this Windows build has, and the UI scale."""
    global UI_SCALE, FONT, FONT_DISPLAY, FONT_MONO, _FAMILIES
    try:
        _FAMILIES = set(tkfont.families(root))
    except Exception:
        _FAMILIES = set()

    def first(*names: str) -> str:
        for name in names:
            if name in _FAMILIES:
                return name
        return names[-1]

    # Prefer modern, readable UI sans fonts when installed; fall back to Segoe.
    FONT = first(
        "Segoe UI Variable Text",
        "Geist",
        "Inter",
        "IBM Plex Sans",
        "Noto Sans",
        "Segoe UI",
    )
    FONT_DISPLAY = first(
        "Segoe UI Variable Display",
        "Geist",
        "Inter",
        "IBM Plex Sans",
        "Segoe UI Variable Text",
        "Segoe UI Semibold",
        "Segoe UI",
    )
    FONT_MONO = first("Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas")
    try:
        UI_SCALE = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except Exception:
        UI_SCALE = 1.0
    return UI_SCALE


def has_family(name: str) -> bool:
    return name in _FAMILIES


def rounded_points(
    x1: float, y1: float, x2: float, y2: float, radius: float, steps: int = 8
) -> list[float]:
    """Coordinates for a smooth rounded rectangle polygon."""
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    if radius <= 0:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    points: list[float] = []
    # Canvas coordinates: y increases downward, so corners use screen angles.
    corners = (
        (x2 - radius, y1 + radius, -90, 0),    # top right
        (x2 - radius, y2 - radius, 0, 90),     # bottom right
        (x1 + radius, y2 - radius, 90, 180),   # bottom left
        (x1 + radius, y1 + radius, 180, 270),  # top left
    )
    import math

    for cx, cy, start, end in corners:
        for index in range(steps + 1):
            angle = math.radians(start + (end - start) * index / steps)
            points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def mix(first: str, second: str, amount: float) -> str:
    """Blend two #rrggbb colours. amount 0 -> first, 1 -> second."""
    amount = max(0.0, min(1.0, amount))
    a = first.lstrip("#")
    b = second.lstrip("#")
    try:
        ar, ag, ab = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
        br, bg, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    except (ValueError, IndexError):
        return first
    return "#%02x%02x%02x" % (
        int(ar + (br - ar) * amount),
        int(ag + (bg - ag) * amount),
        int(ab + (bb - ab) * amount),
    )


def asset(name: str) -> Path | None:
    """Find a bundled asset in a source run or inside a PyInstaller build."""
    import sys

    roots = []
    base = getattr(sys, "_MEIPASS", "")
    if base:
        roots.append(Path(base))
    roots.append(Path(__file__).resolve().parent.parent / "assets")
    for root in roots:
        path = root / name
        if path.is_file():
            return path
    return None


__all__ = [
    "BG",
    "BG_SOFT",
    "SIDEBAR",
    "CARD",
    "CARD_ALT",
    "CARD_HOVER",
    "BORDER",
    "BORDER_STRONG",
    "TEXT",
    "SECONDARY",
    "MUTED",
    "FAINT",
    "ACCENT",
    "ACCENT_HOVER",
    "ACCENT_PRESSED",
    "ACCENT_SOFT",
    "ACCENT_TEXT",
    "GREEN",
    "GREEN_SOFT",
    "AMBER",
    "AMBER_SOFT",
    "RED",
    "RED_SOFT",
    "BLUE",
    "BLUE_SOFT",
    "VIOLET",
    "VIOLET_SOFT",
    "TERMINAL_BG",
    "TERMINAL_FG",
    "SPACE_XS",
    "SPACE_SM",
    "SPACE_MD",
    "SPACE_LG",
    "SPACE_XL",
    "SPACE_XXL",
    "RADIUS_XS",
    "RADIUS_SM",
    "RADIUS_MD",
    "RADIUS_LG",
    "RADIUS_XL",
    "SIDEBAR_WIDTH",
    "CONTENT_MAX",
    "UI_SCALE",
    "FONT",
    "FONT_DISPLAY",
    "FONT_MONO",
    "ICON_FONT",
    "px",
    "font",
    "mono",
    "icon",
    "init",
    "has_family",
    "rounded_points",
    "mix",
    "asset",
]
