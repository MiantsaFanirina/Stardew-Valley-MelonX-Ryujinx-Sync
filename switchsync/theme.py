"""Dark design tokens for the SwitchSync window.

One palette, one spacing scale, one font. Every screen reads its colours from
here, so a change lands in one place. The look follows Linear and Fluent 2:
content first, a quiet sidebar, one accent for the single primary action.
"""

from __future__ import annotations

FONT = "Segoe UI"
MONO = "Consolas"

# surfaces
BG = "#0b0d10"  # page background
CARD = "#14171c"  # cards, inputs, table surface
CARD_ALT = "#191d24"  # raised rows, hover
BORDER = "#252a33"  # 1 px card and input borders

# text
TEXT = "#e6e9ef"
MUTED = "#98a1b0"
FAINT = "#6a7381"

# one primary colour
ACCENT = "#6f7cff"
ACCENT_DARK = "#8b95ff"
ACCENT_SOFT = "#232a45"

# sidebar, dim on purpose
SIDEBAR = "#08090b"
SIDEBAR_HOVER = "#14171c"
SIDEBAR_ACTIVE = "#1b1f27"
SIDEBAR_TEXT = "#98a1b0"
SIDEBAR_FAINT = "#565e6a"
SIDEBAR_ACCENT = "#6f7cff"

# states
GREEN = "#46d39a"
GREEN_BG = "#12261f"
AMBER = "#e6b054"
AMBER_BG = "#2a2315"
RED = "#f0736a"
RED_BG = "#2b1719"
BLUE = "#6aa8ff"
BLUE_BG = "#141f2e"
SLATE_BG = "#1b1f27"

TERMINAL_BG = "#07090c"
TERMINAL_FG = "#c8d1dc"

# 8 px spacing scale
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_XXL = 32

RADIUS = 4  # Tk has no rounded corners; kept for reference in layouts

__all__ = [
    "FONT",
    "MONO",
    "BG",
    "CARD",
    "CARD_ALT",
    "BORDER",
    "TEXT",
    "MUTED",
    "FAINT",
    "ACCENT",
    "ACCENT_DARK",
    "ACCENT_SOFT",
    "SIDEBAR",
    "SIDEBAR_HOVER",
    "SIDEBAR_ACTIVE",
    "SIDEBAR_TEXT",
    "SIDEBAR_FAINT",
    "SIDEBAR_ACCENT",
    "GREEN",
    "GREEN_BG",
    "AMBER",
    "AMBER_BG",
    "RED",
    "RED_BG",
    "BLUE",
    "BLUE_BG",
    "SLATE_BG",
    "TERMINAL_BG",
    "TERMINAL_FG",
    "SPACE_XS",
    "SPACE_SM",
    "SPACE_MD",
    "SPACE_LG",
    "SPACE_XL",
    "SPACE_XXL",
    "RADIUS",
]
