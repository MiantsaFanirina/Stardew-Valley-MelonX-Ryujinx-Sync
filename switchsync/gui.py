"""The SwitchSync window.

One shell with a navigation sidebar and six pages: Home, Library, Activity,
Backups, Settings and Help. It answers three questions in order: is sync
running, which game am I looking at, and what can I do with it.

Everything visual comes from :mod:`switchsync.theme` and
:mod:`switchsync.widgets`, so the palette, type scale, rounding and spacing are
identical on every screen. Icons are the real Lucide outline set, shipped with
the app.

The window never copies a save itself. It asks the same engine the command line
and the hidden watcher use, so every action keeps the usual backup and
verification rules.
"""

from __future__ import annotations

import os
import math
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import filedialog, ttk

try:
    import pystray
    from PIL import Image, ImageOps
    from PIL import ImageTk

    _TRAY_AVAILABLE = True
except Exception:  # pragma: no cover - tray is optional
    pystray = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]
    _TRAY_AVAILABLE = False

from . import __version__
from . import dialogs, icons, theme, titledb
from .artwork import (
    API_KEY_URL,
    api_key,
    cached_cover,
    cached_icon,
    fetch_covers,
)
from .cli import force_pair, run_event, sync_now
from .config import Config, save_config
from .discover import DiscoveryError, discover_icloud_switchsave, discover_ryujinx_data
from .engine import CLOSE, OPEN
from .gamecards import (
    COVER_HEIGHT,
    COVER_WIDTH,
    GameCardGrid,
    SYNCED_STATES,
    state_colours,
    state_label,
)
from .logging_setup import Logger
from .process import acquire_single_instance, ryujinx_is_running, single_instance_exists
from .startup import (
    install_task,
    start_service,
    stop_service,
    task_exists,
    task_state,
    uninstall_task,
)
from .status import (
    GameStatus,
    Snapshot,
    collect_snapshot,
    list_backups,
    local_time,
    read_log_tail,
)
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    ACCENT_TEXT,
    AMBER,
    BG,
    BG_SOFT,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_ALT,
    FAINT,
    GREEN,
    MUTED,
    RED,
    RED_SOFT,
    SECONDARY,
    SIDEBAR,
    SIDEBAR_WIDTH,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XL,
    SPACE_XS,
    SPACE_XXL,
    TERMINAL_BG,
    TERMINAL_FG,
    TEXT,
)
from .widgets import (
    BusyBar,
    Button,
    Card,
    CheckRow,
    EmptyState,
    LinkButton,
    NumberInput,
    Pill,
    ScrollArea,
    SearchField,
    SectionHeader,
    TextInput,
    ToastManager,
    draw_round_rect,
    hline,
    label as raw_label,
)

SHORTCUT_LINKS = (
    (
        "AutoSyncMelonX",
        "Runs when MelonX opens. It brings the newest save from iCloud "
        "(`switchsave`) onto the phone before play.",
        "https://www.icloud.com/shortcuts/c886abf067454190a38b3d2f8f49ef68",
    ),
    (
        "AutoUploadMelonX",
        "Runs when MelonX closes. It sends the phone save to iCloud so the PC "
        "can pick it up.",
        "https://www.icloud.com/shortcuts/e7b05fccf32f4676a5d094bf49b20fb7",
    ),
)

PAGES = (
    ("home", "Home", "house"),
    ("library", "Library", "library"),
    ("activity", "Activity", "activity"),
    ("backups", "Backups", "archive"),
    ("settings", "Settings", "settings"),
    ("help", "Help", "circle-question-mark"),
)

PAGE_BLURB = {
    "home": "The state of your saves, at a glance.",
    "library": "Every save found on this PC and in iCloud.",
    "activity": "Everything SwitchSync has done, newest last.",
    "backups": "A copy of every save before it was replaced.",
    "settings": "Folders, timings and the hidden watcher.",
    "help": "How to get the phone and the PC in step.",
}

_PAGE_ICON = {key: icon for key, _text, icon in PAGES}


def icon_for_page(name: str) -> str:
    return _PAGE_ICON.get(name, "circle-dot")


def _label(
    parent: tk.Misc,
    text: str,
    *,
    size: float = 10,
    bold: bool = False,
    color: str = TEXT,
    bg: str | None = None,
    anchor: str = "w",
    justify: str = "left",
    wrap: int = 0,
    display: bool = False,
) -> tk.Label:
    return raw_label(
        parent,
        text,
        size=size,
        weight="bold" if bold else "normal",
        color=color,
        bg=bg,
        anchor=anchor,
        justify=justify,
        wrap=wrap,
        display=display,
    )


def _short_path(path: str, limit: int = 52) -> str:
    if not path:
        return "-"
    if len(path) <= limit:
        return path
    return "…" + path[-(limit - 1) :]


def _human_direction(direction: str) -> str:
    return {
        "icloud_to_ryujinx": "iCloud → PC",
        "ryujinx_to_icloud": "PC → iCloud",
        "none": "no copy needed",
    }.get(direction, direction or "-")


def _initials(name: str) -> str:
    words = [word for word in name.replace("-", " ").split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _status_look(state: str) -> tuple[str, str, str]:
    fill, fg = state_colours(state)
    return fill, fg, state_label(state)


def _dark_titlebar(window: tk.Misc) -> None:
    """Ask Windows 10/11 for the dark title bar that matches the window."""
    try:
        import ctypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        enabled = ctypes.c_int(1)
        for attribute in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
        # COLORREF is 0x00BBGGRR.
        caption = ctypes.c_int(0x000E0A09)
        border = ctypes.c_int(0x00202632)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption)
        )
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 34, ctypes.byref(border), ctypes.sizeof(border)
        )
    except Exception:
        pass


class NavItem(tk.Canvas):
    """A sidebar destination: real icon, label, and an active marker."""

    def __init__(
        self,
        parent: tk.Misc,
        icon: str,
        text: str,
        command: Callable[[], None],
        *,
        danger: bool = False,
        active: bool = False,
    ) -> None:
        super().__init__(
            parent,
            height=theme.px(40),
            bg=SIDEBAR,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=True,
        )
        self.icon_name = icon
        self.text = text
        self.command = command
        self.danger = danger
        self.active = active
        self.hovering = False
        self.focused = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<Return>", self._key)
        self.bind("<space>", self._key)

    def set_active(self, active: bool) -> None:
        if self.active != active:
            self.active = active
            self._draw()

    def _enter(self, _event: object = None) -> None:
        self.hovering = True
        self._draw()

    def _leave(self, _event: object = None) -> None:
        self.hovering = False
        self._draw()

    def _focus_in(self, _event: object = None) -> None:
        self.focused = True
        self._draw()

    def _focus_out(self, _event: object = None) -> None:
        self.focused = False
        self._draw()

    def _click(self, _event: object = None) -> None:
        self.focus_set()
        self.command()

    def _key(self, _event: object = None) -> str:
        self.command()
        return "break"

    def _draw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        if width <= 1:
            width = theme.px(SIDEBAR_WIDTH - 24)
        height = theme.px(40)
        if self.active:
            draw_round_rect(
                self, 0, 0, width, height, theme.px(9), CARD_ALT, CARD_ALT
            )
            draw_round_rect(
                self, 0, theme.px(10), theme.px(3), height - theme.px(10),
                theme.px(1.5), ACCENT, ACCENT,
            )
        elif self.hovering:
            fill = theme.mix(SIDEBAR, CARD_ALT, 0.65)
            draw_round_rect(self, 0, 0, width, height, theme.px(9), fill, fill)
        if self.danger:
            if self.active or self.hovering:
                fg = RED
                icon_fg = RED
            else:
                fg = MUTED
                icon_fg = FAINT
        elif self.active:
            fg = TEXT
            icon_fg = ACCENT_TEXT
        else:
            fg = SECONDARY if self.hovering else MUTED
            icon_fg = MUTED
        x = theme.px(12)
        char = icons.glyph(self.icon_name) if icons.available() else ""
        if char:
            self.create_text(
                x,
                height / 2,
                text=char,
                fill=icon_fg,
                font=theme.icon(11),
                anchor="w",
            )
            x += theme.px(22) + theme.px(10)
        self.create_text(
            x,
            height / 2,
            text=self.text,
            fill=fg,
            font=theme.font(10, "bold" if self.active else "normal"),
            anchor="w",
        )
        if self.focused:
            draw_round_rect(
                self, 1, 1, width - 1, height - 1, theme.px(9), "",
                ACCENT, max(1, theme.px(1)),
            )


_BRAND_CACHE: dict[int, object] = {}


def _brand_image(side: int) -> object | None:
    """The same tile as the app icon, fitted for the sidebar."""
    cached = _BRAND_CACHE.get(side)
    if cached is not None:
        return cached
    if Image is None or ImageOps is None or ImageTk is None:
        return None
    path = theme.asset("switchsync.png")
    if path is None:
        return None
    try:
        with Image.open(path) as source:
            fitted = ImageOps.fit(
                source.convert("RGBA"), (side, side), Image.LANCZOS
            )
        photo = ImageTk.PhotoImage(fitted)
    except Exception:
        return None
    _BRAND_CACHE[side] = photo
    return photo


class BrandMark(tk.Canvas):
    """The app mark: the icon tile, vector-drawn if the asset is missing."""

    def __init__(self, parent: tk.Misc, size: int = 34, bg: str = SIDEBAR) -> None:
        side = theme.px(size)
        super().__init__(
            parent, width=side, height=side, bg=bg,
            highlightthickness=0, bd=0, takefocus=False,
        )
        image = _brand_image(side)
        if image is not None:
            self._photo = image
            self.create_image(side / 2, side / 2, image=image)
            return

        draw_round_rect(
            self, 0, 0, side, side, side * 0.228, ACCENT_SOFT, "#33407A",
            max(1, theme.px(1)),
        )
        centre = side / 2
        rx = side * 0.192
        ry = side * 0.162
        coords: list[float] = []
        upper_y = centre - ry
        lower_y = centre + ry
        for index in range(49):
            angle = math.radians(-68.0 - 196.0 * index / 48)
            coords.extend(
                (centre + rx * math.cos(angle), upper_y + ry * math.sin(angle))
            )
        for index in range(49):
            angle = math.radians(-90.0 + 196.0 * index / 48)
            coords.extend(
                (centre + rx * math.cos(angle), lower_y + ry * math.sin(angle))
            )
        self.create_line(
            *coords,
            fill=ACCENT_TEXT,
            width=max(2, int(side * 0.112)),
            capstyle="round",
            joinstyle="round",
        )


# ------------------------------------------------------------------------- app


class SwitchSyncApp:
    def __init__(self, root: tk.Tk, config: Config, config_path: Path | None = None) -> None:
        self.root = root
        self.config = config
        self.config_path = config_path
        self.snapshot = Snapshot(error="Loading the save folders…")
        self.selected_key = ""
        self.current_page = "home"
        self.busy_label: str | None = None
        self.results: queue.Queue = queue.Queue()
        self.tree_ids: dict[str, GameStatus] = {}
        self.last_games_refresh = 0.0
        self.last_log_refresh = 0.0
        self.last_task_check = 0.0
        self.task_exists_cache = False
        self.service_running = False
        self.ryujinx_running = False
        self.closing = False
        self.setting_startup = False
        self.service_busy = False
        self.var_background = tk.BooleanVar(value=False)
        self.games_filter = "all"
        self.log_content = ""
        self.pages: dict[str, tk.Frame] = {}
        self.nav_items: dict[str, NavItem] = {}
        self.filter_buttons: dict[str, Button] = {}
        self.chips: dict[str, Pill] = {}
        self.backup_rows: list[str] = []
        self.tray_icon = None
        self._saved_geometry: str | None = None
        self._tray_notice_shown = False
        self._covers: dict[str, object] = {}
        self._covers_large: dict[str, object] = {}
        self._icons: dict[str, object] = {}
        self._art_queue: queue.Queue = queue.Queue()
        self._artwork_running = False
        self._brand_photo: object = None
        self._resize_after: str | None = None

        theme.init(self.root)
        self.toasts = ToastManager(self.root)
        self._configure_window()
        self._build_styles()
        self._page_built = {key: False for key, _text, _icon in PAGES}
        self._page_builders = {
            "home": self._build_home,
            "library": self._build_library,
            "activity": self._build_activity,
            "backups": self._build_backups,
            "settings": self._build_settings,
            "help": self._build_help,
        }
        self._build_shell()
        # Build landing page first for fast startup, then build others in background.
        self._ensure_page("home")
        self.show_page("home")
        self._refresh_live()
        self.refresh_games(quiet=True)
        self.root.after(150, self._build_remaining_pages)
        self._tick()
        self.results_after = self.root.after(100, self._drain_results)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._on_root_configure)
        if _TRAY_AVAILABLE:
            self._start_tray()

    # ------------------------------------------------------------------ shell

    def _configure_window(self) -> None:
        self.root.title(f"SwitchSync {__version__}")
        self.root.configure(bg=BG)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        # Scaled geometry can be larger than a 1080p screen at 150% or 200%.
        # Fit the first window, and the resize floor, inside the display.
        width = min(theme.px(1320), max(880, screen_w - theme.px(48)))
        height = min(theme.px(860), max(620, screen_h - theme.px(88)))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(
            min(theme.px(960), width),
            min(theme.px(620), height),
        )
        self.root.update_idletasks()
        _dark_titlebar(self.root)
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / "switchsync.ico",
            Path(__file__).resolve().parent.parent / "assets" / "switchsync.ico",
        ]
        for icon in candidates:
            try:
                if icon.is_file():
                    self.root.iconbitmap(default=str(icon))
                    break
            except Exception:
                continue

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Backups.Treeview",
            background=CARD,
            fieldbackground=CARD,
            foreground=SECONDARY,
            rowheight=theme.px(36),
            borderwidth=0,
            font=theme.font(9.5),
        )
        style.configure(
            "Backups.Treeview.Heading",
            background=CARD,
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            font=theme.font(8.5, "bold"),
            padding=(theme.px(10), theme.px(10)),
        )
        style.map(
            "Backups.Treeview",
            background=[("selected", ACCENT_SOFT)],
            foreground=[("selected", TEXT)],
        )
        style.map(
            "Backups.Treeview.Heading",
            background=[("active", CARD_ALT)],
        )
        style.layout("Backups.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        for name in ("Thin.Vertical.TScrollbar", "Thin.Horizontal.TScrollbar"):
            style.configure(
                name,
                gripcount=0,
                background=BORDER,
                darkcolor=BG_SOFT,
                lightcolor=BG_SOFT,
                troughcolor=BG_SOFT,
                bordercolor=BG_SOFT,
                arrowcolor=MUTED,
                borderwidth=0,
                arrowsize=theme.px(10),
            )
            style.map(
                name,
                background=[("active", BORDER_STRONG), ("!active", BORDER)],
                arrowcolor=[("active", TEXT)],
            )
        style.configure(
            "Thin.Vertical.TScrollbar",
            width=theme.px(9),
        )

    def _build_shell(self) -> None:
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        self._build_sidebar(body)

        hairline = tk.Frame(body, bg=BORDER, width=max(1, theme.px(1)))
        hairline.pack(side="left", fill="y")
        hairline.pack_propagate(False)

        main = tk.Frame(body, bg=BG_SOFT)
        main.pack(side="left", fill="both", expand=True)
        self._build_topbar(main)

        self.busy_bar = BusyBar(main, bg=BG_SOFT)
        self.content = tk.Frame(main, bg=BG_SOFT)
        self.content.pack(fill="both", expand=True)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        footer = tk.Frame(main, bg=BG_SOFT)
        footer.pack(side="bottom", fill="x")
        tk.Frame(footer, bg=BORDER, height=max(1, theme.px(1))).pack(fill="x")
        row = tk.Frame(footer, bg=BG_SOFT)
        row.pack(fill="x", padx=theme.px(SPACE_XL), pady=theme.px(7))
        self.status_bar = _label(
            row, "Ready.", size=9, color=MUTED, bg=BG_SOFT
        )
        self.status_bar.pack(side="left", fill="x", expand=True)
        _label(
            row,
            "Close hides to the tray · Exit from the sidebar",
            size=8.5,
            color=FAINT,
            bg=BG_SOFT,
        ).pack(side="right")

    def _build_sidebar(self, parent: tk.Misc) -> None:
        rail = tk.Frame(parent, bg=SIDEBAR, width=theme.px(SIDEBAR_WIDTH))
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)

        brand = tk.Frame(rail, bg=SIDEBAR)
        brand.pack(fill="x", padx=theme.px(SPACE_LG), pady=(theme.px(18), theme.px(20)))
        BrandMark(brand, 34, SIDEBAR).pack(side="left")
        words = tk.Frame(brand, bg=SIDEBAR)
        words.pack(side="left", padx=(theme.px(10), 0))
        _label(
            words, "SwitchSync", size=12.5, bold=True, color=TEXT, bg=SIDEBAR,
            display=True,
        ).pack(anchor="w")
        _label(
            words, f"Version {__version__}", size=8.5, color=FAINT, bg=SIDEBAR
        ).pack(anchor="w", pady=(theme.px(1), 0))

        nav = tk.Frame(rail, bg=SIDEBAR)
        nav.pack(fill="x", padx=theme.px(SPACE_MD))
        _label(
            nav, "WORKSPACE", size=7.5, bold=True, color=FAINT, bg=SIDEBAR
        ).pack(anchor="w", padx=theme.px(SPACE_SM), pady=(0, theme.px(6)))
        for key, text, icon in PAGES[:4]:
            item = NavItem(nav, icon, text, lambda name=key: self.show_page(name))
            item.pack(fill="x", pady=theme.px(1))
            self.nav_items[key] = item

        gap = tk.Frame(nav, bg=SIDEBAR, height=theme.px(14))
        gap.pack(fill="x")
        gap.pack_propagate(False)
        _label(
            nav, "SYSTEM", size=7.5, bold=True, color=FAINT, bg=SIDEBAR
        ).pack(anchor="w", padx=theme.px(SPACE_SM), pady=(0, theme.px(6)))
        for key, text, icon in PAGES[4:]:
            item = NavItem(nav, icon, text, lambda name=key: self.show_page(name))
            item.pack(fill="x", pady=theme.px(1))
            self.nav_items[key] = item

        bottom = tk.Frame(rail, bg=SIDEBAR)
        bottom.pack(side="bottom", fill="x", padx=theme.px(SPACE_MD), pady=theme.px(SPACE_MD))

        status = tk.Frame(bottom, bg=SIDEBAR)
        status.pack(fill="x", padx=theme.px(SPACE_SM), pady=(0, theme.px(10)))
        self.side_dot = tk.Label(
            status, text="●", bg=SIDEBAR, fg=FAINT, font=theme.font(7)
        )
        self.side_dot.pack(side="left", anchor="n", pady=theme.px(3))
        side_words = tk.Frame(status, bg=SIDEBAR)
        side_words.pack(side="left", padx=(theme.px(7), 0), fill="x", expand=True)
        self.side_state = _label(
            side_words, "Background sync", size=9, bold=True, color=SECONDARY,
            bg=SIDEBAR,
        )
        self.side_state.pack(anchor="w")
        self.side_sub = _label(
            side_words, "Checking…", size=8, color=FAINT, bg=SIDEBAR
        )
        self.side_sub.pack(anchor="w")

        hline(bottom, bg=theme.mix(SIDEBAR, BORDER, 0.7))

        NavItem(
            bottom, "panel-left-close", "Hide to tray", self._hide_or_minimize
        ).pack(fill="x", pady=theme.px(1))
        NavItem(
            bottom, "power", "Exit SwitchSync", self._exit_app, danger=True
        ).pack(fill="x", pady=theme.px(1))

    def _build_topbar(self, parent: tk.Misc) -> None:
        bar = tk.Frame(parent, bg=BG_SOFT, height=theme.px(58))
        bar.pack(fill="x")
        bar.pack_propagate(False)
        left = tk.Frame(bar, bg=BG_SOFT)
        left.pack(side="left", fill="x", expand=True, padx=(theme.px(SPACE_XL), 0))
        self.topbar_icon = tk.Label(
            left, text="", bg=BG_SOFT, fg=ACCENT_TEXT, font=theme.icon(13)
        )
        self.topbar_icon.pack(side="left", padx=(0, theme.px(9)))
        self.topbar_title = _label(
            left, "Home", size=12, bold=True, color=TEXT, bg=BG_SOFT
        )
        self.topbar_title.pack(side="left")
        self.topbar_note = _label(
            left, "", size=8.5, color=FAINT, bg=BG_SOFT
        )
        self.topbar_note.pack(side="left", padx=(theme.px(10), 0))

        right = tk.Frame(bar, bg=BG_SOFT)
        right.pack(side="right", padx=(0, theme.px(SPACE_XL)))
        for key in ("icloud", "ryujinx", "watcher"):
            pill = Pill(
                right,
                "",
                fg=SECONDARY,
                fill=CARD,
                border=BORDER,
                dot=FAINT,
                size=8.5,
                height=24,
                bg=BG_SOFT,
            )
            pill.pack(side="left", padx=(theme.px(6), 0))
            self.chips[key] = pill

        tk.Frame(parent, bg=BORDER, height=max(1, theme.px(1))).pack(fill="x")

    def _page_header(
        self,
        parent: tk.Misc,
        title: str,
        subtitle: str,
        actions: Callable[[tk.Frame], None] | None = None,
    ) -> tk.Frame:
        header = tk.Frame(parent, bg=BG_SOFT)
        left = tk.Frame(header, bg=BG_SOFT)
        left.pack(side="left", fill="x", expand=True)
        _label(
            left, title, size=22, bold=True, color=TEXT, bg=BG_SOFT,
            display=True,
        ).pack(anchor="w")
        _label(
            left, subtitle, size=10, color=MUTED, bg=BG_SOFT, wrap=760
        ).pack(anchor="w", pady=(theme.px(2), 0))
        if actions is not None:
            holder = tk.Frame(header, bg=BG_SOFT)
            holder.pack(side="right", padx=(theme.px(16), 0))
            actions(holder)
        return header

    def _ensure_page(self, name: str) -> None:
        if self._page_built.get(name):
            return
        builder = self._page_builders.get(name)
        if builder is None:
            return
        builder()
        self._page_built[name] = True

    def _build_remaining_pages(self) -> None:
        if self.closing:
            return
        for key, _text, _icon in PAGES:
            if not self._page_built.get(key):
                self._ensure_page(key)
                # Yield to event loop so UI stays responsive.
                self.root.after(1, self._build_remaining_pages)
                return

    def show_page(self, name: str) -> None:
        if name not in self._page_builders:
            return
        self._ensure_page(name)
        if name == self.current_page and self.pages[name].winfo_ismapped():
            return
        self.current_page = name
        target = self.pages[name]
        # Swap pages in one go using grid (single container cell) to avoid
        # visible re-pack artifacts while switching tabs.
        for key, page in self.pages.items():
            if key == name:
                if not page.winfo_manager():
                    page.grid(row=0, column=0, sticky="nsew")
                else:
                    page.tkraise()
            elif page.winfo_manager():
                page.grid_remove()
        for key, _text, _icon in PAGES:
            item = self.nav_items.get(key)
            if item is not None:
                item.set_active(key == name)
        if icons.available():
            self.topbar_icon.configure(text=icons.glyph(icon_for_page(name)))
        self.topbar_title.configure(
            text=dict((key, text) for key, text, _icon in PAGES).get(name, name)
        )
        self.topbar_note.configure(text=PAGE_BLURB.get(name, ""))
        # Defer page-specific refresh so the navigation paints immediately.
        self.root.after_idle(lambda n=name: self._after_page_show(n))

    def _after_page_show(self, name: str) -> None:
        if self.closing or name != self.current_page:
            return
        if name == "backups":
            self.refresh_backups()
        elif name == "activity":
            self.refresh_log(force=False)
        elif name == "settings":
            self._load_settings_into_form()
            self._refresh_startup_status()
        elif name in {"home", "library"}:
            self._update_detail()

    def _set_status(self, message: str) -> None:
        self.status_bar.configure(text=message)

    # ------------------------------------------------------------- async work

    def _run_async(
        self,
        label: str,
        task: Callable[[], object],
        on_done: Callable[[object], None] | None,
        quiet: bool = False,
        force: bool = False,
    ) -> None:
        """Run a task off the UI thread, with one shared busy indicator."""
        if self.busy_label is not None and not force:
            if not quiet:
                self._set_status(f"Please wait - {self.busy_label} is still running.")
            return
        if not force:
            self.busy_label = label
            try:
                self.root.configure(cursor="watch")
            except Exception:
                pass
            try:
                self.busy_bar.pack(side="top", fill="x", before=self.content)
                self.busy_bar.start()
            except Exception:
                pass
            self._set_busy_state(True, label)
            if not quiet:
                self._set_status(label + "...")

        def worker() -> None:
            try:
                result = task()
            except Exception as exc:  # shown on the UI thread
                self.results.put((label, None, exc, on_done, force))
            else:
                self.results.put((label, result, None, on_done, force))

        threading.Thread(target=worker, daemon=True).start()

    def _busy_done(self) -> None:
        self.busy_label = None
        try:
            self.root.configure(cursor="")
        except Exception:
            pass
        try:
            self.busy_bar.stop()
            self.busy_bar.pack_forget()
        except Exception:
            pass
        self._set_busy_state(False)

    def _drain_results(self) -> None:
        try:
            while True:
                label, result, error, on_done, force = self.results.get_nowait()
                if not force:
                    self._busy_done()
                if error is not None:
                    self._set_status(f"{label} failed: {error}")
                    dialogs.showerror("SwitchSync", f"{label} failed.\n\n{error}")
                elif on_done is not None:
                    try:
                        on_done(result)
                    except Exception as exc:
                        self._set_status(f"{label} failed: {exc}")
                        dialogs.showerror("SwitchSync", f"{label} failed.\n\n{exc}")
                else:
                    self._set_status(f"{label} finished.")
                    self._toast(f"{label} finished.")
        except queue.Empty:
            pass
        self.results_after = self.root.after(100, self._drain_results)

    def _set_busy_state(self, busy: bool, label: str | None = None) -> None:
        # Global actions
        for name in ("btn_sync", "btn_check", "btn_start"):
            btn = getattr(self, name, None)
            if btn is not None:
                try:
                    if name == "btn_sync":
                        btn.set_enabled((not busy) and (not self.ryujinx_running))
                    elif name == "btn_start":
                        btn.set_enabled((not busy) and (not self.service_running))
                    else:
                        btn.set_enabled(not busy)
                except Exception:
                    pass
        # Toggle rows show a small spinner + disabled while the action runs
        for attr, labels in (
            ("check_background", {"Changing background sync", "Starting background sync", "Stopping background sync"}),
            ("check_startup", {"Installing startup", "Removing startup"}),
        ):
            row = getattr(self, attr, None)
            toggle = getattr(row, "toggle", None)
            if toggle is None:
                continue
            is_this = busy and label in labels
            try:
                toggle.set_busy(is_this)
                toggle.set_enabled(not busy or is_this)
            except Exception:
                pass
        # Also gate the setting save/restart controls during work
        for name in ("btn_restart",):
            btn = getattr(self, name, None)
            if btn is not None:
                try:
                    btn.set_enabled(not busy)
                except Exception:
                    pass
        if busy and label:
            self._set_status(label + "...")

    # ------------------------------------------------------------------- home

    def _build_home(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["home"] = page
        scroll = ScrollArea(page, bg=BG_SOFT)
        scroll.pack(fill="both", expand=True)
        body = scroll.inner
        self.home_scroll = scroll

        header = self._page_header(
            body,
            "Home",
            "One save, two devices. SwitchSync keeps them together.",
        )
        header.pack(
            fill="x", padx=theme.px(SPACE_XL),
            pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )

        self.banner = tk.Frame(body, bg=RED_SOFT)
        self.banner.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        banner_row = tk.Frame(self.banner, bg=RED_SOFT)
        banner_row.pack(fill="x", padx=theme.px(SPACE_LG), pady=theme.px(10))
        tk.Label(
            banner_row,
            text=icons.glyph("triangle-alert") if icons.available() else "",
            bg=RED_SOFT, fg=RED, font=theme.icon(12),
        ).pack(side="left", padx=(0, theme.px(8)))
        self.banner_label = _label(
            banner_row, "", size=9.5, color=RED, bg=RED_SOFT, wrap=900
        )
        self.banner_label.pack(side="left", fill="x", expand=True)
        self.banner.pack_forget()

        self.home_body = tk.Frame(body, bg=BG_SOFT)
        self.home_body.pack(fill="x", padx=theme.px(SPACE_XL))
        self.home_body.grid_columnconfigure(0, weight=3)
        self.home_body.grid_columnconfigure(1, weight=2)
        self._home_mode = ""
        self.home_body.bind(
            "<Configure>",
            lambda event: self._reflow_home(event.width),
            add="+",
        )

        # -- selected game
        self.hero_card = Card(
            self.home_body,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=SPACE_LG,
            bg=BG_SOFT,
        )
        self.hero_card.grid(
            row=0, column=0, sticky="nsew", padx=(0, theme.px(SPACE_MD))
        )
        hero = self.hero_card.body
        head = tk.Frame(hero, bg=CARD)
        head.pack(fill="x")
        _label(
            head, "SELECTED GAME", size=7.5, bold=True, color=FAINT, bg=CARD
        ).pack(side="left")
        self.hero_pill = Pill(
            head, "-", fg=MUTED, fill=CARD_ALT, dot="", size=8.5, height=22, bg=CARD
        )
        self.hero_pill.pack(side="right")

        hero_row = tk.Frame(hero, bg=CARD)
        hero_row.pack(fill="both", expand=True, pady=(theme.px(SPACE_MD), 0))
        self.hero_cover = tk.Label(
            hero_row,
            bg=CARD_ALT,
            fg=FAINT,
            font=theme.font(22, "bold"),
            width=10,
            height=10,
        )
        self.hero_cover.pack(side="left", anchor="n")
        hero_info = tk.Frame(hero_row, bg=CARD)
        hero_info.pack(
            side="left", fill="both", expand=True, padx=(theme.px(SPACE_LG), 0)
        )

        self.hero_icon = tk.Label(hero_info, bg=CARD)
        self.hero_icon.pack(anchor="w")
        self.hero_name = _label(
            hero_info, "No game selected", size=16, bold=True, bg=CARD,
            wrap=360, display=True,
        )
        self.hero_name.pack(anchor="w", pady=(theme.px(2), 0))
        self.hero_meta = _label(
            hero_info, "", size=8.5, color=FAINT, bg=CARD, wrap=360
        )
        self.hero_meta.pack(anchor="w", pady=(theme.px(4), 0))
        self.hero_text = _label(
            hero_info, "", size=9.5, color=SECONDARY, bg=CARD, wrap=360
        )
        self.hero_text.pack(anchor="w", pady=(theme.px(8), 0), fill="x")

        gates = tk.Frame(hero_info, bg=CARD)
        gates.pack(fill="x", pady=(theme.px(10), 0))
        self.hero_cloud_icon, self.hero_cloud_text = self._device_line(
            gates, "smartphone", "iCloud"
        )
        self.hero_pc_icon, self.hero_pc_text = self._device_line(
            gates, "monitor", "Ryujinx"
        )
        self.hero_sync = _label(
            hero_info, "", size=8.5, color=MUTED, bg=CARD, wrap=360
        )
        self.hero_sync.pack(anchor="w", pady=(theme.px(8), 0))

        hero_actions = tk.Frame(hero, bg=CARD)
        hero_actions.pack(fill="x", pady=(theme.px(SPACE_LG), 0))
        self.btn_pull = Button(
            hero_actions, "Get from iPhone", self.pull_selected, "primary",
            icon="cloud-download", height=36, bg=CARD,
        )
        self.btn_pull.pack(side="left")
        self.btn_push = Button(
            hero_actions, "Send to iPhone", self.push_selected, "secondary",
            icon="cloud-upload", height=36, bg=CARD,
        )
        self.btn_push.pack(side="left", padx=(theme.px(SPACE_SM), 0))
        self.btn_open_pc = Button(
            hero_actions, "Open folders", self._open_selected_folders, "ghost",
            icon="folder-open", height=36, bg=CARD,
        )
        self.btn_open_pc.pack(side="right")

        # -- live controls
        self.controls_card = Card(
            self.home_body,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=SPACE_LG,
            bg=BG_SOFT,
        )
        self.controls_card.grid(row=0, column=1, sticky="nsew")
        controls = self.controls_card.body
        _label(
            controls, "BACKGROUND SYNC", size=7.5, bold=True, color=FAINT, bg=CARD
        ).pack(anchor="w")
        self.service_value = _label(
            controls, "Checking…", size=19, bold=True, bg=CARD, display=True
        )
        self.service_value.pack(anchor="w", pady=(theme.px(2), 0))
        self.service_sub = _label(
            controls, "", size=8.5, color=MUTED, bg=CARD, wrap=280
        )
        self.service_sub.pack(anchor="w", pady=(theme.px(1), theme.px(SPACE_MD)))

        hline(controls, bg=BORDER)

        stats = tk.Frame(controls, bg=CARD)
        stats.pack(fill="x", pady=theme.px(SPACE_MD))
        self.stat_games = self._stat(stats, "Games found")
        divider = tk.Frame(stats, bg=BORDER, width=max(1, theme.px(1)))
        divider.pack(side="left", fill="y", padx=theme.px(SPACE_LG))
        self.stat_paired = self._stat(stats, "On both devices")

        hline(controls, bg=BORDER)

        self.btn_sync = Button(
            controls, "Sync now", self.sync_now, "primary",
            icon="refresh-cw", height=38, bg=CARD,
        )
        self.btn_sync.pack(fill="x", pady=(theme.px(SPACE_MD), 0))
        self.btn_check = Button(
            controls, "Check now", self.check_now, "secondary",
            icon="scan-line", height=36, bg=CARD,
        )
        self.btn_check.pack(fill="x", pady=(theme.px(SPACE_SM), 0))

        service_row = tk.Frame(controls, bg=CARD)
        service_row.pack(fill="x", pady=(theme.px(SPACE_SM), 0))
        self.btn_start = Button(
            service_row, "Start sync", self.start_sync, "secondary",
            icon="play", height=34, bg=CARD,
        )
        self.btn_start.pack(side="left", fill="x", expand=True)
        self.btn_stop = Button(
            service_row, "Stop", self.stop_sync, "secondary",
            icon="circle-stop", height=34, bg=CARD,
        )
        self.btn_stop.pack(
            side="left", fill="x", expand=True, padx=(theme.px(SPACE_SM), 0)
        )
        rescan = Button(
            controls, "Rescan games", self.rescan_games, "ghost",
            icon="rotate-ccw", height=34, bg=CARD,
        )
        rescan.pack(fill="x", pady=(theme.px(SPACE_SM), 0))
        _label(
            controls,
            "Ryujinx must be closed before a save is copied.",
            size=8, color=FAINT, bg=CARD, wrap=280,
        ).pack(anchor="w", pady=(theme.px(SPACE_MD), 0))

        # -- latest activity
        activity_card = Card(
            body,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=SPACE_MD,
            bg=BG_SOFT,
        )
        activity_card.pack(
            fill="x", padx=theme.px(SPACE_XL),
            pady=(theme.px(SPACE_MD), theme.px(SPACE_LG)),
        )
        activity = activity_card.body
        head = tk.Frame(activity, bg=CARD)
        head.pack(fill="x")
        _label(
            head, "Latest activity", size=9.5, bold=True, color=TEXT, bg=CARD
        ).pack(side="left")
        LinkButton(
            head, "Open Activity", lambda: self.show_page("activity"),
            icon="arrow-right", bg=CARD,
        ).pack(side="right")
        self.activity_text = tk.Text(
            activity,
            height=4,
            bg=CARD,
            fg=TERMINAL_FG,
            relief="flat",
            bd=0,
            font=theme.mono(8.5),
            wrap="none",
            cursor="arrow",
            selectbackground=ACCENT_SOFT,
            padx=0,
            pady=theme.px(6),
        )
        self.activity_text.pack(fill="both", expand=True)
        self.activity_text.configure(state="disabled")

    def _reflow_home(self, width: int) -> None:
        """Stack the two Home columns when the window cannot hold them."""
        if not hasattr(self, "hero_card") or not hasattr(self, "controls_card"):
            return
        stacked = width < theme.px(820)
        mode = "stacked" if stacked else "wide"
        if mode == self._home_mode:
            return
        self._home_mode = mode
        if stacked:
            self.home_body.grid_columnconfigure(0, weight=1)
            self.home_body.grid_columnconfigure(1, weight=0)
            self.hero_card.grid_configure(
                row=0, column=0, sticky="ew", padx=0,
                pady=(0, theme.px(SPACE_MD)),
            )
            self.controls_card.grid_configure(
                row=1, column=0, sticky="ew", padx=0, pady=0,
            )
        else:
            self.home_body.grid_columnconfigure(0, weight=3)
            self.home_body.grid_columnconfigure(1, weight=2)
            self.hero_card.grid_configure(
                row=0, column=0, sticky="nsew",
                padx=(0, theme.px(SPACE_MD)), pady=0,
            )
            self.controls_card.grid_configure(
                row=0, column=1, sticky="nsew", padx=0, pady=0,
            )

    @staticmethod
    def _stat(parent: tk.Misc, caption: str) -> tk.Label:
        holder = tk.Frame(parent, bg=CARD)
        holder.pack(side="left", fill="x", expand=True)
        value = _label(
            holder, "–", size=16, bold=True, color=TEXT, bg=CARD, display=True
        )
        value.pack(anchor="w")
        _label(holder, caption, size=8, color=MUTED, bg=CARD).pack(anchor="w")
        return value

    @staticmethod
    def _device_line(
        parent: tk.Misc, icon: str, caption: str
    ) -> tuple[tk.Label, tk.Label]:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, theme.px(5)))
        icon_label = tk.Label(
            row,
            text=icons.glyph(icon) if icons.available() else "",
            bg=CARD,
            fg=FAINT,
            font=theme.icon(9.5),
        )
        icon_label.pack(side="left", anchor="n", pady=theme.px(1))
        words = tk.Frame(row, bg=CARD)
        words.pack(side="left", fill="x", expand=True, padx=(theme.px(7), 0))
        _label(words, caption, size=8.5, bold=True, color=SECONDARY, bg=CARD).pack(
            anchor="w"
        )
        text = _label(words, "—", size=8, color=FAINT, bg=CARD, wrap=330)
        text.pack(anchor="w")
        return icon_label, text

    # ---------------------------------------------------------------- library

    def _build_library(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["library"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        self.var_games_filter = tk.StringVar()

        def header_actions(holder: tk.Frame) -> None:
            SearchField(
                holder, self.var_games_filter, "Search a game", width=30, height=36
            ).pack(side="left")
            Button(
                holder, "Rescan", self.rescan_games, "secondary",
                icon="rotate-ccw", height=36, bg=BG_SOFT,
            ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

        header = self._page_header(
            page,
            "Library",
            "Every save SwitchSync found on this PC and in iCloud.",
            header_actions,
        )
        header.grid(
            row=0, column=0, sticky="ew",
            padx=theme.px(SPACE_XL), pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )
        self.var_games_filter.trace_add("write", lambda *_a: self._apply_games_filter())

        toolbar = tk.Frame(page, bg=BG_SOFT)
        toolbar.grid(
            row=1, column=0, sticky="ew",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD)),
        )
        chips = tk.Frame(toolbar, bg=BG_SOFT)
        chips.pack(side="left")
        for key, text in (
            ("all", "All"),
            ("both", "Both emulators"),
            ("one", "One side only"),
            ("synced", "Synced"),
            ("unsynced", "Not synced"),
        ):
            chip = Button(
                chips, text, lambda name=key: self._set_games_filter(name),
                "chip", height=28, size=8.5, radius=theme.RADIUS_XS, bg=BG_SOFT,
            )
            chip.pack(side="left", padx=(0, theme.px(SPACE_XS)))
            self.filter_buttons[key] = chip
        self.games_filter_hint = _label(
            toolbar, "", size=8.5, color=FAINT, bg=BG_SOFT
        )
        self.games_filter_hint.pack(side="right")

        body = tk.Frame(page, bg=BG_SOFT)
        body.grid(
            row=2, column=0, sticky="nsew",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_LG)),
        )
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        wall_card = Card(
            body,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=SPACE_SM,
            bg=BG_SOFT,
        )
        wall_card.grid(
            row=0, column=0, sticky="nsew", padx=(0, theme.px(SPACE_MD))
        )
        wall = wall_card.body
        self.games_grid = GameCardGrid(
            wall,
            self._select_game,
            self._cover_for,
            self._open_game_folder,
            icon_for=self._icon_for,
            subtitle_for=self._subtitle_for,
        )
        self.games_grid.pack(fill="both", expand=True)
        self.games_empty = EmptyState(
            wall,
            "library",
            "No games yet",
            "Open a game in Ryujinx or on the phone, then rescan.",
            action_text="Rescan games",
            action=self.rescan_games,
            bg=CARD,
        )

        drawer_card = Card(
            body,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=SPACE_LG,
            bg=BG_SOFT,
        )
        drawer_card.grid(row=0, column=1, sticky="nsew")
        drawer_card.configure(width=theme.px(304))
        drawer_card.pack_propagate(False)
        drawer = drawer_card.body

        # Actions stay pinned; the details above them scroll on short screens.
        drawer_actions = tk.Frame(drawer, bg=CARD)
        drawer_actions.pack(fill="x", side="bottom")
        self.drawer_pull = Button(
            drawer_actions, "Get from iPhone", self.pull_selected, "primary",
            icon="cloud-download", height=35, bg=CARD,
        )
        self.drawer_pull.pack(fill="x")
        self.drawer_push = Button(
            drawer_actions, "Send to iPhone", self.push_selected, "secondary",
            icon="cloud-upload", height=35, bg=CARD,
        )
        self.drawer_push.pack(fill="x", pady=(theme.px(SPACE_SM), 0))
        self.drawer_open = Button(
            drawer_actions, "Open folders", self._open_selected_folders, "ghost",
            icon="folder-open", height=34, bg=CARD,
        )
        self.drawer_open.pack(fill="x", pady=(theme.px(SPACE_SM), 0))

        detail_scroll = ScrollArea(drawer, bg=CARD)
        detail_scroll.pack(fill="both", expand=True)
        self.drawer_scroll = detail_scroll
        detail = detail_scroll.inner

        head = tk.Frame(detail, bg=CARD)
        head.pack(fill="x")
        _label(
            head, "DETAILS", size=7.5, bold=True, color=FAINT, bg=CARD
        ).pack(side="left")
        self.drawer_pill = Pill(
            head, "-", fg=MUTED, fill=CARD_ALT, dot="", size=8.5, height=22, bg=CARD
        )
        self.drawer_pill.pack(side="right")

        self.drawer_cover = tk.Label(
            detail, bg=CARD_ALT, fg=FAINT, font=theme.font(16, "bold"),
            width=10, height=6,
        )
        self.drawer_cover.pack(pady=(theme.px(SPACE_MD), theme.px(SPACE_MD)))
        self.drawer_name = _label(
            detail, "No game selected", size=13, bold=True, bg=CARD,
            wrap=268, display=True,
        )
        self.drawer_name.pack(anchor="w")
        self.drawer_meta = _label(
            detail, "", size=8.5, color=FAINT, bg=CARD, wrap=268
        )
        self.drawer_meta.pack(anchor="w", pady=(theme.px(3), 0))
        self.drawer_text = _label(
            detail, "", size=9, color=SECONDARY, bg=CARD, wrap=268
        )
        self.drawer_text.pack(anchor="w", pady=(theme.px(8), 0), fill="x")

        gates = tk.Frame(detail, bg=CARD)
        gates.pack(fill="x", pady=(theme.px(10), 0))
        self.drawer_cloud_icon, self.drawer_cloud_text = self._device_line(
            gates, "smartphone", "iCloud"
        )
        self.drawer_pc_icon, self.drawer_pc_text = self._device_line(
            gates, "monitor", "Ryujinx"
        )
        self.drawer_sync = _label(
            detail, "", size=8.5, color=MUTED, bg=CARD, wrap=268
        )
        self.drawer_sync.pack(anchor="w", pady=(theme.px(8), theme.px(SPACE_SM)))

        self._style_filter_buttons()
        self._detail_buttons(False)

    def _style_filter_buttons(self) -> None:
        for key, button in self.filter_buttons.items():
            button.set_kind("chip-on" if key == self.games_filter else "chip")

    def _set_games_filter(self, kind: str) -> None:
        self.games_filter = kind
        self._style_filter_buttons()
        self._fill_games()

    def _visible_games(self) -> list[GameStatus]:
        needle = (
            self.var_games_filter.get().strip().lower()
            if hasattr(self, "var_games_filter")
            else ""
        )
        kind = getattr(self, "games_filter", "all")
        games: list[GameStatus] = []
        for game in self.snapshot.games:
            both = bool(game.icloud_path) and bool(game.ryujinx_path)
            if kind == "both" and not both:
                continue
            if kind == "one" and both:
                continue
            if kind == "synced" and game.state not in SYNCED_STATES:
                continue
            if kind == "unsynced" and game.state in SYNCED_STATES:
                continue
            if needle and not (
                needle in game.game_name.lower()
                or needle in game.title_id.lower()
                or needle in game.state.lower()
            ):
                continue
            games.append(game)
        return games

    def _apply_games_filter(self) -> None:
        if hasattr(self, "games_grid"):
            self._fill_games()

    def _fill_games(self) -> None:
        if not hasattr(self, "games_grid"):
            return
        games = self._visible_games()
        self.tree_ids = {game.identity_key: game for game in games}
        if self.selected_key not in self.tree_ids:
            self.selected_key = games[0].identity_key if games else ""
        self.games_grid.set_games(games, self.selected_key)
        needle = self.var_games_filter.get().strip()
        total = len(self.snapshot.games)
        if total:
            if needle or getattr(self, "games_filter", "all") != "all":
                self.games_filter_hint.configure(text=f"{len(games)} of {total} games")
            else:
                self.games_filter_hint.configure(
                    text=f"{total} game{'s' if total != 1 else ''}"
                )
        else:
            self.games_filter_hint.configure(text="")
        if games:
            self.games_empty.place_forget()
        else:
            if needle:
                text = f"No game matches “{needle}”."
            elif getattr(self, "games_filter", "all") != "all":
                text = "No game matches this filter yet."
            else:
                text = (
                    "Open a game in Ryujinx or on the phone, then click "
                    "Rescan games."
                )
            self.games_empty.message.configure(text=text)
            self.games_empty.place(relx=0.5, rely=0.45, anchor="center")
        self._update_detail()

    def _select_game(self, key: str) -> None:
        self.selected_key = key
        if hasattr(self, "games_grid"):
            self.games_grid.highlight(key)
        self._update_detail()

    def _selected_game(self) -> GameStatus | None:
        return self.tree_ids.get(self.selected_key)

    def _current_game(self) -> GameStatus | None:
        status = self._selected_game()
        if status is not None:
            return status
        return self.snapshot.games[0] if self.snapshot.games else None

    def _open_game_folder(self, key: str) -> None:
        status = self.tree_ids.get(key)
        if status is None:
            return
        path = status.ryujinx_path or status.icloud_path
        if path:
            self._open_path(Path(path))

    def _detail_buttons(self, enabled: bool) -> None:
        for button in (
            self.btn_pull,
            self.btn_push,
            self.btn_open_pc,
            self.drawer_pull,
            self.drawer_push,
            self.drawer_open,
        ):
            button.set_enabled(enabled)

    def _update_detail(self) -> None:
        status = self._current_game()
        if status is None:
            self._fill_detail_empty()
            return
        fill, fg, text = _status_look(status.state)
        name = status.game_name
        meta = (
            f"{status.title_id}   ·   {status.save_type} save   ·   "
            f"index {status.save_index}"
        )
        sync_line = (
            f"Last synced {local_time(status.last_sync_utc)}   ·   "
            f"{_human_direction(status.direction)}"
            if status.last_sync_utc
            else "Not synced yet."
        )
        cloud = f"{status.icloud_id or 'missing'}\n{_short_path(status.icloud_path, 42)}"
        pc = f"{status.ryujinx_id or 'missing'}\n{_short_path(status.ryujinx_path, 42)}"

        self.hero_name.configure(text=name)
        self.hero_pill.set(text, fg=fg, fill=fill, dot=fg)
        self.hero_meta.configure(text=meta)
        self.hero_text.configure(text=status.detail)
        self.hero_cloud_text.configure(text=cloud)
        self.hero_pc_text.configure(text=pc)
        self.hero_cloud_icon.configure(fg=GREEN if status.icloud_path else FAINT)
        self.hero_pc_icon.configure(fg=GREEN if status.ryujinx_path else FAINT)
        self.hero_sync.configure(text=sync_line)
        self._set_image(self.hero_cover, self._covers_large.get(name), 160, 240, name)
        self._set_image(self.hero_icon, self._icons.get(name), 28, 28, "")

        self.drawer_name.configure(text=name)
        self.drawer_pill.set(text, fg=fg, fill=fill, dot=fg)
        self.drawer_meta.configure(text=meta)
        self.drawer_text.configure(text=status.detail)
        self.drawer_cloud_text.configure(text=cloud)
        self.drawer_pc_text.configure(text=pc)
        self.drawer_cloud_icon.configure(fg=GREEN if status.icloud_path else FAINT)
        self.drawer_pc_icon.configure(fg=GREEN if status.ryujinx_path else FAINT)
        self.drawer_sync.configure(text=sync_line)
        self._set_image(self.drawer_cover, self._covers.get(name), COVER_WIDTH, COVER_HEIGHT, name)
        self._detail_buttons(
            status.paired and not self.ryujinx_running and self.busy_label is None
        )

    def _set_image(
        self, widget: tk.Label, image: object, width: int, height: int, name: str
    ) -> None:
        if image is not None:
            widget.configure(image=image, text="", width=0, height=0)
        else:
            widget.configure(
                image="",
                text=_initials(name) if name else "",
                width=max(4, width // 12),
                height=max(3, height // 26),
                bg=CARD_ALT,
                fg=FAINT,
            )

    def _fill_detail_empty(self) -> None:
        for label in (self.hero_name, self.drawer_name):
            label.configure(text="No game selected")
        for pill in (self.hero_pill, self.drawer_pill):
            pill.set("-", fg=MUTED, fill=CARD_ALT, dot="")
        self.hero_meta.configure(text="")
        self.hero_text.configure(text="Open the Library to choose a game.")
        self.hero_cloud_text.configure(text="—")
        self.hero_pc_text.configure(text="—")
        self.hero_cloud_icon.configure(fg=FAINT)
        self.hero_pc_icon.configure(fg=FAINT)
        self.hero_sync.configure(text="")
        self.drawer_meta.configure(text="")
        self.drawer_text.configure(text="")
        self.drawer_cloud_text.configure(text="—")
        self.drawer_pc_text.configure(text="—")
        self.drawer_cloud_icon.configure(fg=FAINT)
        self.drawer_pc_icon.configure(fg=FAINT)
        self.drawer_sync.configure(text="")
        self._set_image(self.hero_cover, None, 160, 240, "")
        self._set_image(self.drawer_cover, None, COVER_WIDTH, COVER_HEIGHT, "")
        self.hero_icon.configure(image="", text="")
        self._detail_buttons(False)

    # ---------------------------------------------------------------- backups

    def _build_backups(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["backups"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        def header_actions(holder: tk.Frame) -> None:
            Button(
                holder, "Open folder", self.open_backups_folder, "secondary",
                icon="folder-open", height=36, bg=BG_SOFT,
            ).pack(side="left")
            Button(
                holder, "Refresh", self.refresh_backups, "ghost",
                icon="refresh-cw", height=36, bg=BG_SOFT,
            ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

        header = self._page_header(
            page,
            "Backups",
            "A save is copied here before it is replaced. Nothing is deleted.",
            header_actions,
        )
        header.grid(
            row=0, column=0, sticky="ew",
            padx=theme.px(SPACE_XL), pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )

        self.backups_note = _label(
            page, "", size=8.5, color=FAINT, bg=BG_SOFT
        )
        self.backups_note.grid(
            row=1, column=0, sticky="w",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_SM)),
        )

        table_card = Card(
            page,
            fill=CARD,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=0,
            bg=BG_SOFT,
        )
        table_card.grid(
            row=2, column=0, sticky="nsew",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD)),
        )
        inner = table_card.body
        holder = tk.Frame(inner, bg=CARD)
        holder.pack(fill="both", expand=True)
        columns = ("when", "kind", "label", "path")
        self.backups_tree = ttk.Treeview(
            holder,
            columns=columns,
            show="headings",
            selectmode="browse",
            style="Backups.Treeview",
        )
        headings = {
            "when": "When",
            "kind": "Kind",
            "label": "Game or folder",
            "path": "Location",
        }
        widths = {"when": 150, "kind": 120, "label": 240, "path": 380}
        for column in columns:
            self.backups_tree.heading(column, text=headings[column], anchor="w")
            self.backups_tree.column(
                column, width=theme.px(widths[column]), minwidth=theme.px(80),
                stretch=column == "path", anchor="w",
            )
        scroll = ttk.Scrollbar(
            holder,
            orient="vertical",
            command=self.backups_tree.yview,
            style="Thin.Vertical.TScrollbar",
        )
        self.backups_tree.configure(yscrollcommand=scroll.set)
        self.backups_tree.pack(
            side="left", fill="both", expand=True,
            padx=(theme.px(SPACE_SM), 0), pady=theme.px(SPACE_SM),
        )
        scroll.pack(side="right", fill="y", padx=(0, theme.px(4)), pady=theme.px(SPACE_SM))
        self.backups_tree.bind(
            "<Double-1>", lambda _event: self.open_selected_backup()
        )
        self.backups_tree.tag_configure("odd", background=CARD)
        self.backups_tree.tag_configure("even", background=theme.mix(CARD, CARD_ALT, 0.35))
        self.backups_empty = EmptyState(
            holder,
            "archive",
            "No backups yet",
            "A backup appears here before any save is replaced.",
            bg=CARD,
        )

        info_card = Card(
            page,
            fill=BG_SOFT,
            border=BORDER,
            radius=theme.RADIUS_MD,
            padding=SPACE_MD,
            bg=BG_SOFT,
        )
        info_card.grid(
            row=3, column=0, sticky="ew",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_LG)),
        )
        info_row = tk.Frame(info_card.body, bg=BG_SOFT)
        info_row.pack(fill="x")
        tk.Label(
            info_row,
            text=icons.glyph("info") if icons.available() else "",
            bg=BG_SOFT, fg=FAINT, font=theme.icon(10),
        ).pack(side="left", anchor="n", padx=(0, theme.px(8)))
        _label(
            info_row,
            "SwitchSync keeps the five newest backups of each game (configurable "
            "in Settings). Renamed headers and duplicate copies are kept here too. "
            "Double-click a row to open it.",
            size=8.5, color=MUTED, bg=BG_SOFT, wrap=960,
        ).pack(side="left", fill="x", expand=True)

    def refresh_backups(self) -> None:
        entries = list_backups(self.config)
        self.backups_tree.delete(*self.backups_tree.get_children())
        self.backup_rows = []
        for index, entry in enumerate(entries):
            row = self.backups_tree.insert(
                "",
                "end",
                values=(entry.when, entry.kind, entry.label, entry.path),
                tags=("even" if index % 2 else "odd",),
            )
            self.backup_rows.append(row)
        if entries:
            self.backups_empty.place_forget()
        else:
            self.backups_empty.place(relx=0.5, rely=0.42, anchor="center")
        self.backups_note.configure(
            text=(
                f"{len(entries)} backup folder{'s' if len(entries) != 1 else ''}"
                if entries
                else "No backups yet"
            )
        )

    def open_backups_folder(self) -> None:
        self._open_path(self.config.path(self.config.backup_dir))

    def open_selected_backup(self) -> None:
        selected = self.backups_tree.selection()
        if selected:
            values = self.backups_tree.item(selected[0], "values")
            if values:
                self._open_path(Path(values[-1]))

    # --------------------------------------------------------------- activity

    def _build_activity(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["activity"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        def header_actions(holder: tk.Frame) -> None:
            Button(
                holder, "Copy visible", self.copy_log, "secondary",
                icon="copy", height=36, bg=BG_SOFT,
            ).pack(side="left")
            Button(
                holder, "Open log file", self.open_log_file, "ghost",
                icon="external-link", height=36, bg=BG_SOFT,
            ).pack(side="left", padx=(theme.px(SPACE_SM), 0))
            Button(
                holder, "Refresh", lambda: self.refresh_log(force=True), "ghost",
                icon="refresh-cw", height=36, bg=BG_SOFT,
            ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

        header = self._page_header(
            page,
            "Activity",
            "Every check, copy, backup and error is written here.",
            header_actions,
        )
        header.grid(
            row=0, column=0, sticky="ew",
            padx=theme.px(SPACE_XL), pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )

        self.log_note = _label(page, "", size=8.5, color=FAINT, bg=BG_SOFT)
        self.log_note.grid(
            row=1, column=0, sticky="w",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_SM)),
        )

        log_card = Card(
            page,
            fill=TERMINAL_BG,
            border=BORDER,
            radius=theme.RADIUS_LG,
            padding=0,
            bg=BG_SOFT,
        )
        log_card.grid(
            row=2, column=0, sticky="nsew",
            padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_LG)),
        )
        inner = log_card.body
        strip = tk.Frame(inner, bg=TERMINAL_BG)
        strip.pack(fill="x", padx=theme.px(SPACE_MD), pady=(theme.px(SPACE_MD), 0))
        tk.Label(
            strip,
            text=icons.glyph("activity") if icons.available() else "",
            bg=TERMINAL_BG, fg=ACCENT_TEXT, font=theme.icon(10),
        ).pack(side="left", padx=(0, theme.px(7)))
        _label(
            strip, "Live log", size=9, bold=True, color=SECONDARY, bg=TERMINAL_BG
        ).pack(side="left")
        _label(
            strip, "newest last", size=8, color=FAINT, bg=TERMINAL_BG
        ).pack(side="right")

        body = tk.Frame(inner, bg=TERMINAL_BG)
        body.pack(fill="both", expand=True, padx=theme.px(SPACE_MD), pady=theme.px(SPACE_MD))
        self.log_text = tk.Text(
            body,
            bg=TERMINAL_BG,
            fg=TERMINAL_FG,
            insertbackground=TERMINAL_FG,
            relief="flat",
            bd=0,
            font=theme.mono(9),
            wrap="none",
            padx=0,
            pady=0,
            selectbackground=ACCENT_SOFT,
            selectforeground=TEXT,
        )
        scroll = ttk.Scrollbar(
            body,
            orient="vertical",
            command=self.log_text.yview,
            style="Thin.Vertical.TScrollbar",
        )
        self.log_text.configure(yscrollcommand=scroll.set, state="disabled")
        self.log_text.tag_configure("stamp", foreground=FAINT)
        self.log_text.tag_configure("error", foreground=RED)
        self.log_text.tag_configure("ok", foreground=GREEN)
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _render_log(self, content: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        for line in content.splitlines():
            lowered = line.lower()
            rest_tag = ""
            if "error" in lowered or "failed" in lowered or "problem" in lowered:
                rest_tag = "error"
            elif "in sync" in lowered or "match" in lowered:
                rest_tag = "ok"
            if line.startswith("[") and "]" in line:
                stamp, rest = line.split("]", 1)
                self.log_text.insert("end", stamp + "]", ("stamp",))
                self.log_text.insert("end", rest + "\n", (rest_tag,) if rest_tag else ())
            else:
                self.log_text.insert("end", line + "\n", (rest_tag,) if rest_tag else ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def refresh_log(self, force: bool = False) -> None:
        self.last_log_refresh = time.monotonic()
        content = read_log_tail(self.config, 800)
        lines = content.splitlines()
        activity = "\n".join(lines[-3:]) if lines else "No activity yet."
        self.activity_text.configure(state="normal")
        self.activity_text.delete("1.0", "end")
        self.activity_text.insert("1.0", activity)
        self.activity_text.configure(state="disabled")
        if not force and content == self.log_content:
            return
        self.log_content = content
        self._render_log(content)
        self.log_note.configure(
            text=f"{len(lines)} line{'s' if len(lines) != 1 else ''} · updated just now"
        )

    def open_log_file(self) -> None:
        path = self.config.path(self.config.log_file)
        if not path.is_file():
            dialogs.showinfo("SwitchSync", "The log file does not exist yet.")
            return
        self._open_path(path)

    def copy_log(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.log_content)
        self._set_status("The visible log was copied to the clipboard.")
        self._toast("Log copied to the clipboard.")

    # --------------------------------------------------------------- settings

    def _build_settings(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["settings"] = page
        scroll = ScrollArea(page, bg=BG_SOFT)
        scroll.pack(fill="both", expand=True)
        body = scroll.inner

        self.var_icloud = tk.StringVar()
        self.var_ryujinx = tk.StringVar()
        self.var_open_delay = tk.StringVar()
        self.var_close_delay = tk.StringVar()
        self.var_poll = tk.StringVar()
        self.var_idle = tk.StringVar()
        self.var_history = tk.StringVar()
        self.var_free = tk.StringVar()
        self.var_processes = tk.StringVar()
        self.var_titles = tk.StringVar()
        self.var_griddb = tk.StringVar()
        self.var_startup = tk.BooleanVar(value=False)
        self.var_show_both = tk.BooleanVar(value=True)

        def header_actions(holder: tk.Frame) -> None:
            Button(
                holder, "Save settings", self.save_settings, "primary",
                icon="check", height=36, bg=BG_SOFT,
            ).pack(side="left")
            Button(
                holder, "Reload fields", self._load_settings_into_form, "ghost",
                icon="rotate-ccw", height=36, bg=BG_SOFT,
            ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

        header = self._page_header(
            body,
            "Settings",
            "Paths are found automatically when a field is empty.",
            header_actions,
        )
        header.pack(
            fill="x", padx=theme.px(SPACE_XL),
            pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )

        # -- folders
        folders_card = Card(
            body, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        folders_card.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        folders = folders_card.body
        SectionHeader(
            folders,
            "Folders",
            "The iCloud export and the Ryujinx user-data folder.",
            icon="folder",
        ).pack(fill="x")
        self._folder_row(folders, "iCloud switchsave", self.var_icloud, self.browse_icloud)
        self._folder_row(folders, "Ryujinx data", self.var_ryujinx, self.browse_ryujinx)
        _label(
            folders,
            "When a field is empty, SwitchSync shows the folder it found by "
            "itself. Use Browse to choose a different folder.",
            size=8, color=FAINT, bg=CARD, wrap=900,
        ).pack(anchor="w", pady=(theme.px(4), theme.px(SPACE_MD)))
        folder_actions = tk.Frame(folders, bg=CARD)
        folder_actions.pack(fill="x")
        Button(
            folder_actions, "Auto-detect both", self.auto_detect_folders, "secondary",
            icon="wand-sparkles", height=34, bg=CARD,
        ).pack(side="left")
        Button(
            folder_actions, "Open iCloud", self.open_icloud_root, "ghost",
            icon="external-link", height=34, bg=CARD,
        ).pack(side="left", padx=(theme.px(SPACE_SM), 0))
        Button(
            folder_actions, "Open Ryujinx", self.open_ryujinx_root, "ghost",
            icon="external-link", height=34, bg=CARD,
        ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

        # -- artwork
        art_card = Card(
            body, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        art_card.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        art = art_card.body
        SectionHeader(
            art,
            "Artwork",
            "Covers and icons come from SteamGridDB. The app has its own key; "
            "you can paste another.",
            icon="image",
        ).pack(fill="x")
        _label(
            art, "STEAMGRIDDB API KEY", size=8, bold=True, color=MUTED, bg=CARD
        ).pack(anchor="w", pady=(0, theme.px(5)))
        TextInput(
            art, self.var_griddb, placeholder="Paste a key to override the built-in one",
            icon="key-round", width=40, height=36, bg=CARD,
        ).pack(fill="x")
        link_row = tk.Frame(art, bg=CARD)
        link_row.pack(fill="x", pady=(theme.px(6), 0))
        LinkButton(
            link_row,
            "steamgriddb.com → profile → preferences → API",
            lambda: webbrowser.open(API_KEY_URL),
            icon="external-link", bg=CARD,
        ).pack(side="left")
        Button(
            art, "Reload artwork", self.reload_artwork, "ghost",
            icon="refresh-cw", height=32, bg=CARD,
        ).pack(anchor="w", pady=(theme.px(SPACE_SM), 0))

        # -- behaviour
        behaviour_card = Card(
            body, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        behaviour_card.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        behaviour = behaviour_card.body
        SectionHeader(
            behaviour,
            "Sync behaviour",
            "Defaults are safe. Change them only when you need to.",
            icon="sliders-horizontal",
        ).pack(fill="x")
        grid = tk.Frame(behaviour, bg=CARD)
        grid.pack(fill="x")
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1, uniform="settings")
        number_fields = (
            ("Open delay", self.var_open_delay, 0, 3600, 1, False, "sec"),
            ("Close delay", self.var_close_delay, 0, 3600, 1, False, "sec"),
            ("Poll interval", self.var_poll, 0.25, 60, 0.25, False, "sec"),
            ("Idle check", self.var_idle, 1, 3600, 1, False, "sec"),
            ("Backups kept per game", self.var_history, 1, 999, 1, True, ""),
            ("Minimum free space", self.var_free, 0, 65536, 64, True, "MB"),
        )
        for index, (text, variable, minimum, maximum, step, integer, suffix) in enumerate(number_fields):
            row, column = divmod(index, 3)
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(
                row=row, column=column, sticky="ew",
                padx=(0, theme.px(SPACE_MD)), pady=(0, theme.px(SPACE_MD)),
            )
            _label(
                cell, text.upper(), size=8, bold=True, color=MUTED, bg=CARD
            ).pack(anchor="w", pady=(0, theme.px(5)))
            NumberInput(
                cell, variable, minimum=minimum, maximum=maximum, step=step,
                integer=integer, suffix=suffix, width=10, height=36, bg=CARD, fill=CARD,
            ).pack(fill="x")

        self._entry_block(
            behaviour,
            "Ryujinx process names",
            self.var_processes,
            "Comma separated. Add the program name when you use another build.",
        )
        self._entry_block(
            behaviour,
            "Only sync these title ids",
            self.var_titles,
            "Comma separated 16-character title ids. Leave empty for every game.",
        )
        self.check_show_both = CheckRow(
            behaviour,
            "Show only games with a save on both devices",
            self.var_show_both,
            self._toggle_show_both,
            note=(
                "Games that exist on one device only, or that hold only an "
                "empty stub, stay out of the Library."
            ),
            bg=CARD,
        )
        self.check_show_both.pack(fill="x", pady=(theme.px(SPACE_SM), 0))

        # -- background sync
        service_card = Card(
            body, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        service_card.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        service = service_card.body
        SectionHeader(
            service,
            "Background sync",
            "The watcher runs hidden, checks both sides, and copies only when "
            "a save really changed.",
            icon="activity",
        ).pack(fill="x")
        self.check_background = CheckRow(
            service,
            "Run background sync now",
            self.var_background,
            self.toggle_background,
            note="Start or stop the hidden watcher without closing this window.",
            bg=CARD,
        )
        self.check_background.pack(fill="x")
        self.background_status = _label(
            service, "Checking…", size=9, color=MUTED, bg=CARD, wrap=900
        )
        self.background_status.pack(anchor="w", pady=(theme.px(SPACE_SM), 0))

        # -- windows startup
        startup_card = Card(
            body, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        startup_card.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(0, theme.px(SPACE_MD))
        )
        startup = startup_card.body
        SectionHeader(
            startup,
            "Windows startup",
            "The hidden watcher keeps working when this window is closed. It "
            "runs with administrator rights.",
            icon="power",
        ).pack(fill="x")
        self.check_startup = CheckRow(
            startup,
            "Start SwitchSync when I sign in to Windows",
            self.var_startup,
            self.toggle_startup,
            note="Adds a Task Scheduler entry that launches the hidden watcher.",
            bg=CARD,
        )
        self.check_startup.pack(fill="x")
        self.startup_status = _label(
            startup, "Checking…", size=9, color=MUTED, bg=CARD, wrap=900
        )
        self.startup_status.pack(anchor="w", pady=(theme.px(SPACE_SM), 0))

        save_bar = tk.Frame(body, bg=BG_SOFT)
        save_bar.pack(
            fill="x", padx=theme.px(SPACE_XL), pady=(theme.px(SPACE_XS), theme.px(SPACE_XXL))
        )
        self.btn_save_settings = Button(
            save_bar, "Save settings", self.save_settings, "primary",
            icon="check", height=38, bg=BG_SOFT,
        )
        self.btn_save_settings.pack(side="left")
        self.btn_restart = Button(
            save_bar, "Restart background sync", self.restart_service, "secondary",
            icon="refresh-ccw", height=38, bg=BG_SOFT,
        )
        self.btn_restart.pack(side="left", padx=(theme.px(SPACE_SM), 0))
        _label(
            save_bar,
            "Changes to folders or timings apply to the hidden watcher after a restart.",
            size=8.5, color=FAINT, bg=BG_SOFT, wrap=520,
        ).pack(side="left", padx=(theme.px(SPACE_LG), 0))

    def _folder_row(
        self, parent: tk.Misc, text: str, variable: tk.StringVar, browse: Callable[[], None]
    ) -> None:
        block = tk.Frame(parent, bg=CARD)
        block.pack(fill="x", pady=(0, theme.px(SPACE_MD)))
        _label(
            block, text.upper(), size=8, bold=True, color=MUTED, bg=CARD
        ).pack(anchor="w", pady=(0, theme.px(5)))
        row = tk.Frame(block, bg=CARD)
        row.pack(fill="x")
        TextInput(
            row, variable, placeholder="Detected automatically",
            icon="folder", width=30, height=36, bg=CARD,
        ).pack(side="left", fill="x", expand=True)
        Button(
            row, "Browse", browse, "secondary", icon="folder-open",
            height=36, bg=CARD,
        ).pack(side="left", padx=(theme.px(SPACE_SM), 0))

    def _entry_block(
        self, parent: tk.Misc, text: str, variable: tk.StringVar, note: str
    ) -> None:
        block = tk.Frame(parent, bg=CARD)
        block.pack(fill="x", pady=(0, theme.px(SPACE_MD)))
        _label(
            block, text.upper(), size=8, bold=True, color=MUTED, bg=CARD
        ).pack(anchor="w", pady=(0, theme.px(5)))
        TextInput(block, variable, width=40, height=36, bg=CARD).pack(fill="x")
        _label(
            block, note, size=8, color=FAINT, bg=CARD, wrap=900
        ).pack(anchor="w", pady=(theme.px(4), 0))

    def _detected_folders(self) -> tuple[str, str]:
        icloud = self.config.icloud_switchsave
        ryujinx = self.config.ryujinx_data
        environment = self.snapshot.environment
        if not icloud and environment is not None:
            icloud = str(environment.icloud_switchsave)
        if not ryujinx and environment is not None:
            ryujinx = str(environment.ryujinx_data)
        return icloud, ryujinx

    def _load_settings_into_form(self) -> None:
        config = self.config
        icloud, ryujinx = self._detected_folders()
        self.var_icloud.set(icloud)
        self.var_ryujinx.set(ryujinx)
        self.var_open_delay.set(f"{config.open_delay_seconds:g}")
        self.var_close_delay.set(f"{config.close_delay_seconds:g}")
        self.var_poll.set(f"{config.poll_interval_seconds:g}")
        self.var_idle.set(f"{config.idle_check_seconds:g}")
        self.var_history.set(str(config.backup_history))
        self.var_free.set(str(config.minimum_free_bytes // (1024 * 1024)))
        self.var_processes.set(", ".join(config.ryujinx_process_names))
        self.var_titles.set(", ".join(config.sync_title_ids))
        self.var_griddb.set(getattr(config, "steamgriddb_api_key", ""))
        self.var_startup.set(self.task_exists_cache)
        self.var_background.set(self.service_running)
        self.var_show_both.set(config.show_only_both)

    def _refresh_startup_status(self) -> None:
        installed = self.task_exists_cache
        self.var_startup.set(installed)
        self.startup_status.configure(
            text=(
                "Installed. Checking the exact Task Scheduler state…"
                if installed
                else "Not installed. Turn this on to start syncing at every sign-in."
            )
        )
        self._run_async(
            "Checking startup", task_state,
            lambda state: self._show_startup_state(str(state)), quiet=True,
        )

    def _show_startup_state(self, state: str) -> None:
        installed = state not in {"Not installed", "Unknown", ""}
        self.var_startup.set(installed)
        self.startup_status.configure(
            text=(
                f"Installed · Task Scheduler state: {state}"
                if installed
                else "Not installed. Turn this on to start syncing at every sign-in."
            )
        )

    def browse_icloud(self) -> None:
        chosen = filedialog.askdirectory(title="Choose the iCloud switchsave folder")
        if chosen:
            self.var_icloud.set(chosen)

    def browse_ryujinx(self) -> None:
        chosen = filedialog.askdirectory(title="Choose the Ryujinx user-data folder")
        if chosen:
            self.var_ryujinx.set(chosen)

    def auto_detect_folders(self) -> None:
        def find() -> tuple[Path | None, Path | None, str]:
            icloud: Path | None = None
            ryujinx: Path | None = None
            problems: list[str] = []
            try:
                icloud = discover_icloud_switchsave()
            except DiscoveryError as exc:
                problems.append(str(exc))
            try:
                ryujinx = discover_ryujinx_data()
            except DiscoveryError as exc:
                problems.append(str(exc))
            return icloud, ryujinx, "\n".join(problems)

        def done(result: object) -> None:
            icloud, ryujinx, problems = result  # type: ignore[misc]
            if icloud is not None:
                self.var_icloud.set(str(icloud))
            if ryujinx is not None:
                self.var_ryujinx.set(str(ryujinx))
            if problems:
                dialogs.showwarning("SwitchSync", problems)
            else:
                self._set_status("Both folders were found. Click Save settings to keep them.")
                self._toast("Both folders were found.")

        self._run_async("Finding folders", find, done)

    def _number(self, variable: tk.StringVar, name: str, minimum: float) -> float:
        raw = variable.get().strip().replace(",", ".")
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be a number.") from exc
        if value < minimum:
            raise ValueError(f"{name} must be at least {minimum:g}.")
        return value

    def save_settings(self) -> None:
        try:
            open_delay = self._number(self.var_open_delay, "Open delay", 0)
            close_delay = self._number(self.var_close_delay, "Close delay", 0)
            poll = self._number(self.var_poll, "Poll interval", 0.25)
            idle = self._number(self.var_idle, "Idle check", 1)
            history = int(self._number(self.var_history, "Backups kept", 1))
            free_mb = self._number(self.var_free, "Minimum free space", 0)
            processes = [
                item.strip()
                for item in self.var_processes.get().replace(";", ",").split(",")
                if item.strip()
            ]
            if not processes:
                raise ValueError("Keep at least one Ryujinx process name.")
            titles = [
                item.strip().lower()
                for item in self.var_titles.get().replace(";", ",").split(",")
                if item.strip()
            ]
            for title in titles:
                if len(title) != 16 or any(char not in "0123456789abcdef" for char in title):
                    raise ValueError(f"{title} is not a 16-character hexadecimal title id.")
        except ValueError as exc:
            dialogs.showwarning("SwitchSync", str(exc))
            return
        self.config.icloud_switchsave = self.var_icloud.get().strip()
        self.config.ryujinx_data = self.var_ryujinx.get().strip()
        self.config.open_delay_seconds = open_delay
        self.config.close_delay_seconds = close_delay
        self.config.poll_interval_seconds = poll
        self.config.idle_check_seconds = idle
        self.config.backup_history = history
        self.config.minimum_free_bytes = int(free_mb * 1024 * 1024)
        self.config.ryujinx_process_names = processes
        self.config.sync_title_ids = titles
        self.config.steamgriddb_api_key = self.var_griddb.get().strip()
        self.config.show_only_both = bool(self.var_show_both.get())
        try:
            save_config(self.config, self.config_path)
        except OSError as exc:
            dialogs.showerror("SwitchSync", f"Could not save config.json.\n\n{exc}")
            return
        self._set_status("Settings saved.")
        self._toast("Settings saved.")
        if self.service_running:
            dialogs.showinfo(
                "SwitchSync",
                "Settings saved.\n\nUse Restart background sync so the new "
                "folders and timings are used right away.",
            )
        self.reload_artwork()
        self.refresh_games(quiet=True)

    def _toggle_show_both(self) -> None:
        """Apply the Library filter at once, then keep it for the next start."""
        self.config.show_only_both = bool(self.var_show_both.get())
        try:
            save_config(self.config, self.config_path)
        except OSError:
            pass
        self.refresh_games(quiet=True)

    def restart_service(self) -> None:
        def work() -> tuple[bool, str]:
            stop_service(self.config)
            return start_service()

        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                dialogs.showwarning("SwitchSync", message)
            else:
                self._toast(message)
            self.root.after(800, self._refresh_live)

        self._run_async("Restarting background sync", work, done, force=True)

    def toggle_background(self) -> None:
        """The background sync switch. One action at a time, never a dead click."""
        wanted = bool(self.var_background.get())
        if self.service_busy:
            self.var_background.set(self.service_running)
            return
        self.service_busy = True
        self.check_background.toggle.set_busy(True)
        self.check_background.toggle.set_enabled(False)
        self.background_status.configure(
            text="Starting the hidden watcher…" if wanted else "Stopping the hidden watcher…"
        )
        self._set_status("Starting background sync…" if wanted else "Stopping background sync…")

        def work() -> tuple[bool, str]:
            return start_service() if wanted else stop_service(self.config)

        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self.service_busy = False
            self.check_background.toggle.set_busy(False)
            self.check_background.toggle.set_enabled(True)
            running = single_instance_exists()
            self.service_running = running
            self.var_background.set(running)
            self._set_status(message)
            self._refresh_live()
            if not ok:
                dialogs.showwarning("SwitchSync", message)
            else:
                self._toast(message)
            self.refresh_log(force=True)

        self._run_async("Changing background sync", work, done, quiet=True, force=True)

    def toggle_startup(self) -> None:
        if self.setting_startup:
            self.var_startup.set(self.task_exists_cache)
            return
        wanted = bool(self.var_startup.get())
        self.setting_startup = True
        self.check_startup.toggle.set_busy(True)
        self.check_startup.toggle.set_enabled(False)
        self._set_status("Installing startup…" if wanted else "Removing startup…")

        def done(result: object) -> None:
            self.setting_startup = False
            self.check_startup.toggle.set_busy(False)
            self.check_startup.toggle.set_enabled(True)
            ok, message = result  # type: ignore[misc]
            if not ok:
                self.var_startup.set(not wanted)
                dialogs.showerror("SwitchSync", message)
            else:
                self._set_status(message)
                self._toast(message)
                self._refresh_startup_status()
                self._refresh_live()

        if wanted:
            self._run_async("Installing startup", install_task, done, force=True)
        else:
            self._run_async("Removing startup", uninstall_task, done, force=True)

    def open_icloud_root(self) -> None:
        environment = self.snapshot.environment
        if environment is not None:
            self._open_path(environment.icloud_switchsave)
        elif self.config.icloud_switchsave:
            self._open_path(Path(self.config.icloud_switchsave))
        else:
            dialogs.showinfo("SwitchSync", "The iCloud folder is not known yet.")

    def open_ryujinx_root(self) -> None:
        environment = self.snapshot.environment
        if environment is not None:
            self._open_path(environment.ryujinx_data)
        elif self.config.ryujinx_data:
            self._open_path(Path(self.config.ryujinx_data))
        else:
            dialogs.showinfo("SwitchSync", "The Ryujinx folder is not known yet.")

    # ------------------------------------------------------------------- help

    def _build_help(self) -> None:
        page = tk.Frame(self.content, bg=BG_SOFT)
        self.pages["help"] = page
        scroll = ScrollArea(page, bg=BG_SOFT)
        scroll.pack(fill="both", expand=True)
        body = scroll.inner

        header = self._page_header(
            body,
            "Help",
            "What SwitchSync does, what it needs, and how to get the phone and "
            "PC in step.",
        )
        header.pack(
            fill="x", padx=theme.px(SPACE_XL),
            pady=(theme.px(SPACE_XL), theme.px(SPACE_MD)),
        )

        what = self._help_card(body).body
        SectionHeader(
            what, "What SwitchSync does",
            "Play on the phone, then on the PC, without copying folders by hand.",
            icon="sparkles",
        ).pack(fill="x")
        _label(
            what,
            "SwitchSync pairs a save by comparing the files on both sides: the "
            "same game holds the same file names, so the two folders pair even "
            "when the header or the user id differs. Ryujinx supplies the game "
            "name. When Ryujinx opens it pulls a newer iCloud save; while Ryujinx "
            "runs it touches nothing; when Ryujinx closes it pushes a newer PC "
            "save back to iCloud. Every replaced save is backed up first, and "
            "every copy is checked with SHA-256.",
            size=9.5, color=SECONDARY, bg=CARD, wrap=940,
        ).pack(anchor="w")

        shortcuts = self._help_card(body).body
        SectionHeader(
            shortcuts, "iPhone shortcuts",
            "Install both in the Shortcuts app. They move the save around a "
            "MelonX session.",
            icon="smartphone",
        ).pack(fill="x")
        for name, description, url in SHORTCUT_LINKS:
            row = tk.Frame(shortcuts, bg=CARD)
            row.pack(fill="x", pady=(0, theme.px(SPACE_MD)))
            top = tk.Frame(row, bg=CARD)
            top.pack(fill="x")
            _label(top, name, size=10, bold=True, bg=CARD).pack(side="left")
            LinkButton(
                top, "Install", lambda target=url: webbrowser.open(target),
                icon="external-link", bg=CARD,
            ).pack(side="right")
            _label(
                row, description, size=9, color=MUTED, bg=CARD, wrap=880
            ).pack(anchor="w", pady=(theme.px(2), 0))

        setup = self._help_card(body).body
        SectionHeader(
            setup, "First-time setup", "Three things, in this order.", icon="rocket"
        ).pack(fill="x")
        steps = (
            ("1", "iPhone", "Install both shortcuts. In iCloud Drive, make a top-level "
             "folder named exactly switchsave (lowercase, no space)."),
            ("2", "Windows", "Install iCloud for Windows with the same Apple ID, turn on "
             "iCloud Drive, and choose Always keep on this device for switchsave."),
            ("3", "SwitchSync", "Open Settings, check both folder paths, save, then turn "
             "on Start SwitchSync when I sign in."),
        )
        for number, title, text in steps:
            row = tk.Frame(setup, bg=CARD)
            row.pack(fill="x", pady=(0, theme.px(SPACE_SM)))
            badge = tk.Canvas(
                row, width=theme.px(26), height=theme.px(26), bg=CARD,
                highlightthickness=0, bd=0,
            )
            badge.pack(side="left", anchor="n")
            badge.create_oval(
                0, 0, theme.px(26), theme.px(26), fill=ACCENT_SOFT, outline=""
            )
            badge.create_text(
                theme.px(13), theme.px(13), text=number, fill=ACCENT_TEXT,
                font=theme.font(9, "bold"),
            )
            words = tk.Frame(row, bg=CARD)
            words.pack(side="left", fill="x", expand=True, padx=(theme.px(SPACE_MD), 0))
            _label(words, title, size=9.5, bold=True, bg=CARD).pack(anchor="w")
            _label(
                words, text, size=9, color=MUTED, bg=CARD, wrap=840
            ).pack(anchor="w", pady=(theme.px(1), 0))

        notes = self._help_card(body).body
        SectionHeader(
            notes, "Good to know", "The rules that keep a save safe.",
            icon="shield-check",
        ).pack(fill="x")
        rules = (
            "Only one SwitchSync runs at a time, and the app asks Windows for administrator rights.",
            "A save is copied only when its contents really change.",
            "A folder that holds no game files is not counted as a copy, so a game you never ran cannot look in sync.",
            "With no baseline yet, the window says the copies differ instead of guessing which is newer.",
            "An iCloud file that is still downloading is never written over a real save.",
            "The five newest backups of each game are kept in backups.",
            "Closing this window hides it to the tray. Use Exit in the tray menu, or the power icon in the sidebar, to stop the app.",
        )
        for rule in rules:
            row = tk.Frame(notes, bg=CARD)
            row.pack(fill="x", pady=(0, theme.px(SPACE_XS)))
            tk.Label(
                row,
                text=icons.glyph("check") if icons.available() else "•",
                bg=CARD, fg=GREEN, font=theme.icon(9),
            ).pack(side="left", anchor="n", padx=(0, theme.px(8)), pady=theme.px(1))
            _label(
                row, rule, size=9, color=MUTED, bg=CARD, wrap=900
            ).pack(side="left", fill="x", expand=True)

        about = self._help_card(body, last=True).body
        SectionHeader(
            about, "About", f"SwitchSync {__version__}", icon="info"
        ).pack(fill="x")
        _label(
            about,
            "A local Windows app for Nintendo Switch save files. It keeps no "
            "account and sends no telemetry. The only shared place is the iCloud "
            "Drive folder you already use. Source and releases:",
            size=9.5, color=SECONDARY, bg=CARD, wrap=900,
        ).pack(anchor="w")
        LinkButton(
            about,
            "github.com/MiantsaFanirina/SwitchSync",
            lambda: webbrowser.open("https://github.com/MientsaFanirina/SwitchSync".replace("Mientsa", "Miantsa")),
            icon="external-link", bg=CARD,
        ).pack(anchor="w", pady=(theme.px(6), 0))

    def _help_card(self, parent: tk.Misc, *, last: bool = False) -> Card:
        card = Card(
            parent, fill=CARD, border=BORDER, radius=theme.RADIUS_LG,
            padding=SPACE_LG, bg=BG_SOFT,
        )
        card.pack(
            fill="x", padx=theme.px(SPACE_XL),
            pady=(0, theme.px(SPACE_LG if last else SPACE_MD)),
        )
        return card

    # -------------------------------------------- live state and sync actions

    def _set_chip(self, key: str, text: str, colour: str) -> None:
        pill = self.chips.get(key)
        if pill is None:
            return
        pill.set(text, fg=SECONDARY, fill=CARD, dot=colour)

    def _refresh_live(self) -> None:
        self.service_running = single_instance_exists()
        self.ryujinx_running = ryujinx_is_running(self.config.ryujinx_process_names)
        now = time.monotonic()
        if now - self.last_task_check >= 15:
            self.task_exists_cache = task_exists()
            self.last_task_check = now

        self._set_chip(
            "watcher",
            "Syncing" if self.service_running else "Idle",
            GREEN if self.service_running else FAINT,
        )
        self._set_chip(
            "ryujinx",
            "Ryujinx open" if self.ryujinx_running else "Ryujinx closed",
            AMBER if self.ryujinx_running else FAINT,
        )
        snapshot = self.snapshot
        self._set_chip(
            "icloud",
            "iCloud missing" if snapshot.error else "iCloud ready",
            RED if snapshot.error else GREEN,
        )

        self.service_value.configure(
            text="Running" if self.service_running else "Stopped",
            fg=GREEN if self.service_running else TEXT,
        )
        if self.service_running:
            sub = "Hidden watcher is active"
            if self.task_exists_cache:
                sub += " · starts at sign-in"
        else:
            sub = "Starts at sign-in" if self.task_exists_cache else "Manual start only"
        self.service_sub.configure(text=sub)
        self.side_dot.configure(fg=GREEN if self.service_running else FAINT)
        self.side_state.configure(text="Background sync on" if self.service_running else "Background sync off")
        self.side_sub.configure(
            text="Watching both folders" if self.service_running else "Manual start only"
        )

        total = len(snapshot.games)
        paired = sum(1 for game in snapshot.games if game.paired)
        self.stat_games.configure(text=str(total))
        self.stat_paired.configure(text=str(paired))

        if snapshot.error:
            self.banner_label.configure(text=snapshot.error)
            if not self.banner.winfo_ismapped():
                self.banner.pack(
                    fill="x", padx=theme.px(SPACE_XL),
                    pady=(0, theme.px(SPACE_MD)), before=self.home_body,
                )
        else:
            if self.banner.winfo_ismapped():
                self.banner.pack_forget()
            if total:
                self._set_status(
                    f"{total} game(s) found, {paired} on both devices. "
                    "Nothing is copied during a check."
                )
            elif snapshot.problems:
                self._set_status(" · ".join(snapshot.problems))
            else:
                self._set_status("No games found yet. Open a game, then click Rescan games.")

        self.btn_start.set_enabled(not self.service_running and self.busy_label is None)
        self.btn_stop.set_enabled(self.service_running)
        self.btn_sync.set_enabled(not self.ryujinx_running and self.busy_label is None)
        self.btn_check.set_enabled(self.busy_label is None)
        if not self.service_busy:
            self.var_background.set(self.service_running)
        self.background_status.configure(
            text=(
                "Running now" + (" · starts at every sign-in" if self.task_exists_cache else "")
                if self.service_running
                else (
                    "Stopped. It will start at the next sign-in."
                    if self.task_exists_cache
                    else "Stopped. Start it here, or install the sign-in task."
                )
            )
        )
        status = self._selected_game()
        if status is not None:
            self._detail_buttons(
                status.paired and not self.ryujinx_running and self.busy_label is None
            )

    def _tick(self) -> None:
        if self.closing:
            return
        self._drain_artwork()
        try:
            self._refresh_live()
        except Exception:
            pass
        now = time.monotonic()
        if self.current_page == "activity" and now - self.last_log_refresh >= 2.5:
            self.refresh_log(force=True)
        if self.current_page in {"home", "library"} and now - self.last_games_refresh >= 60 and self.busy_label is None:
            self.refresh_games(quiet=True)
        self.root.after(1000, self._tick)

    def refresh_games(self, quiet: bool = False) -> None:
        self.last_games_refresh = time.monotonic()
        self._run_async(
            "Checking saves",
            lambda: collect_snapshot(self.config),
            self._apply_snapshot,
            quiet=quiet,
        )

    def rescan_games(self) -> None:
        """Read both save folders again, file by file, and repair header names."""
        if self.busy_label is not None:
            self._set_status(f"Please wait - {self.busy_label} is still running.")
            return
        self._covers.clear()
        self._covers_large.clear()
        self._icons.clear()

        def work() -> Snapshot:
            if self.config.use_titledb:
                titledb.download(self.config.path("state"))
            return collect_snapshot(self.config, repair=True)

        def done(result: object) -> None:
            self._apply_snapshot(result)
            total = len(self.snapshot.games)
            paired = sum(1 for game in self.snapshot.games if game.paired)
            self._set_status(
                f"Rescan finished: {total} game(s), {paired} on both devices. Nothing was copied."
            )
            self._toast(f"Rescan finished: {total} game(s) found.")

        self._run_async("Rescanning games", work, done)

    def _apply_snapshot(self, result: object) -> None:
        snapshot = result
        assert isinstance(snapshot, Snapshot)
        self.snapshot = snapshot
        self._refresh_live()
        self.refresh_log(force=True)
        self._load_covers(snapshot.games)
        self._fill_games()

    # --------------------------------------------------------------- artwork

    def _cover_for(self, game_name: str) -> object:
        return self._covers.get(game_name)

    def _icon_for(self, game_name: str) -> object:
        return self._icons.get(game_name)

    def _subtitle_for(self, game: GameStatus) -> str:
        """Say which save this is when a game owns more than one."""
        saves = [item for item in self.snapshot.games if item.game_name == game.game_name]
        if len(saves) < 2:
            return ""
        return f"{game.save_type} save · index {game.save_index}"

    def _photo(self, path: Path, width: int, height: int) -> object:
        if Image is None or ImageOps is None or ImageTk is None:
            return None
        try:
            with Image.open(path) as source:
                fitted = ImageOps.fit(
                    source.convert("RGBA"), (theme.px(width), theme.px(height)),
                    method=Image.LANCZOS,
                )
            return ImageTk.PhotoImage(fitted)
        except Exception:
            return None

    def _load_covers(self, games: list[GameStatus]) -> None:
        key = api_key(getattr(self.config, "steamgriddb_api_key", ""))
        base = self.config.path("state")
        missing: list[str] = []
        for game in games:
            name = game.game_name
            if name not in self._covers:
                path = cached_cover(base, name)
                if path is None:
                    if name not in missing:
                        missing.append(name)
                else:
                    image = self._photo(path, COVER_WIDTH, COVER_HEIGHT)
                    if image is not None:
                        self._covers[name] = image
            if name not in self._covers_large:
                path = cached_cover(base, name)
                if path is not None:
                    image = self._photo(path, 160, 240)
                    if image is not None:
                        self._covers_large[name] = image
            if name not in self._icons:
                icon_path = cached_icon(base, name)
                if icon_path is not None:
                    image = self._photo(icon_path, 28, 28)
                    if image is not None:
                        self._icons[name] = image
        if self._icons:
            self._update_detail()
        if not missing or self._artwork_running:
            return
        self._artwork_running = True

        def worker() -> None:
            try:
                fetch_covers(base, missing, key)
            except Exception:
                pass
            self._art_queue.put(missing)

        threading.Thread(target=worker, daemon=True).start()

    def _drain_artwork(self) -> None:
        changed = False
        while True:
            try:
                names = self._art_queue.get_nowait()
            except queue.Empty:
                break
            self._artwork_running = False
            base = self.config.path("state")
            for name in names:
                path = cached_cover(base, name)
                if path is not None:
                    image = self._photo(path, COVER_WIDTH, COVER_HEIGHT)
                    if image is not None:
                        self._covers[name] = image
                        self._covers_large[name] = self._photo(path, 160, 240)
                        changed = True
                icon_path = cached_icon(base, name)
                if icon_path is not None:
                    image = self._photo(icon_path, 28, 28)
                    if image is not None:
                        self._icons[name] = image
        if changed and hasattr(self, "games_grid") and not self.closing:
            self._fill_games()

    def reload_artwork(self) -> None:
        self._covers.clear()
        self._covers_large.clear()
        self._icons.clear()
        self._fill_games()
        self._load_covers(self.snapshot.games)
        self._set_status("Artwork reloaded.")

    # ------------------------------------------------------------- sync action

    def start_sync(self) -> None:
        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                dialogs.showwarning("SwitchSync", message)
            else:
                self._toast(message)
            self.root.after(700, self._refresh_live)

        self._run_async("Starting background sync", start_service, done, force=True)

    def stop_sync(self) -> None:
        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                dialogs.showwarning("SwitchSync", message)
            else:
                self._toast(message)
            self._refresh_live()
            self.refresh_log(force=True)

        self._run_async("Stopping background sync", lambda: stop_service(self.config), done, force=True)

    def _capture_logger(self) -> tuple[Logger, list[str]]:
        lines: list[str] = []

        class Capture(Logger):
            def log(inner_self, message: str) -> None:  # noqa: N805
                super().log(message)
                lines.append(message)

        return Capture(self.config.path(self.config.log_file), echo=False), lines

    def _with_watcher_paused(self, task: Callable[[], object]) -> object:
        was_running = single_instance_exists()
        if was_running:
            stop_service(self.config)
        try:
            return task()
        finally:
            if was_running:
                start_service()

    def check_now(self) -> None:
        if self.busy_label is not None:
            self._set_status(f"Please wait - {self.busy_label} is running.")
            return

        def work() -> list[str]:
            logger, lines = self._capture_logger()
            logger.log("Check requested from the window. No save files will be modified.")
            run_event(self.config, logger, event=OPEN, write=False)
            run_event(self.config, logger, event=CLOSE, write=False)
            return lines

        def done(result: object) -> None:
            lines = result  # type: ignore[assignment]
            self._set_status("Check finished. No save files were changed.")
            self.refresh_log(force=True)
            self.refresh_games(quiet=True)
            self._show_result("Check results", lines)

        self._run_async("Checking saves", work, done)

    def sync_now(self) -> None:
        if self.ryujinx_running:
            dialogs.showwarning(
                "SwitchSync",
                "Ryujinx is open. Close it before syncing, so a save is never "
                "copied while the game is writing it.",
            )
            return
        if not dialogs.askyesno(
            "Sync now?",
            "Copy saves in both directions now?\n\nThe newest copy wins and the "
            "older copy is backed up first. Only run this when Ryujinx is closed.",
        ):
            return

        def copy_task() -> list[str]:
            logger, lines = self._capture_logger()
            sync_now(self.config, logger)
            return lines

        def done(result: object) -> None:
            lines = result  # type: ignore[assignment]
            self._set_status("Sync finished.")
            self._toast("Sync finished.")
            self.refresh_log(force=True)
            self.refresh_games()
            self.refresh_backups()
            self._show_result("Sync results", lines)

        self._run_async("Syncing saves", lambda: self._with_watcher_paused(copy_task), done)

    def _sync_selected(self, direction: str) -> None:
        status = self._selected_game() or self._current_game()
        if status is None:
            dialogs.showinfo("SwitchSync", "Choose a game first.")
            return
        if not status.paired:
            dialogs.showinfo(
                "SwitchSync",
                "This save is present on one side only. Use Sync now so the "
                "missing folder can be created safely.",
            )
            return
        if self.ryujinx_running:
            dialogs.showwarning("SwitchSync", "Ryujinx is open. Close it before copying a save.")
            return
        verb = (
            "copy the iCloud save onto the PC"
            if direction == "pull"
            else "copy the PC save into iCloud"
        )
        if not dialogs.askyesno(
            "Copy this save?",
            f"{status.game_name}\n\nThis will {verb}. The copy that is replaced "
            "is backed up first.",
        ):
            return

        def copy_task() -> tuple[bool, str, list[str]]:
            from .discover import resolve_environment
            from .inventory import load_game_names, pair_saves, scan_saves

            logger, lines = self._capture_logger()
            environment = resolve_environment(self.config.icloud_switchsave, self.config.ryujinx_data)
            names = load_game_names(environment.ryujinx_games)
            pairs, _problems = pair_saves(
                scan_saves(environment.icloud_saves, names),
                scan_saves(environment.ryujinx_saves, names),
            )
            pair = next((item for item in pairs if item.identity.key == status.identity_key), None)
            if pair is None:
                return False, "The save pair was not found any more.", lines
            ok, message = force_pair(self.config, pair, direction, logger)
            return ok, message, lines

        def done(result: object) -> None:
            ok, message, lines = result  # type: ignore[misc]
            self._set_status(message)
            self.refresh_log(force=True)
            self.refresh_games()
            self.refresh_backups()
            if not ok:
                dialogs.showwarning("SwitchSync", message)
            else:
                self._toast(message)
                self._show_result("Copy results", lines)

        label = "Getting the save from iCloud" if direction == "pull" else "Sending the save to iCloud"
        self._run_async(label, lambda: self._with_watcher_paused(copy_task), done)

    def pull_selected(self) -> None:
        self._sync_selected("pull")

    def push_selected(self) -> None:
        self._sync_selected("push")

    def _open_selected_folders(self) -> None:
        status = self._selected_game() or self._current_game()
        if status is None:
            return
        if status.ryujinx_path:
            self._open_path(Path(status.ryujinx_path))
        elif status.icloud_path:
            self._open_path(Path(status.icloud_path))

    def open_selected_icloud(self) -> None:
        status = self._selected_game()
        if status is None or not status.icloud_path:
            dialogs.showinfo("SwitchSync", "This game has no iCloud folder.")
            return
        self._open_path(Path(status.icloud_path))

    def open_selected_pc(self) -> None:
        status = self._selected_game()
        if status is None or not status.ryujinx_path:
            dialogs.showinfo("SwitchSync", "This game has no Ryujinx folder.")
            return
        self._open_path(Path(status.ryujinx_path))

    def _show_result(self, title: str, lines: list[str]) -> None:
        window = tk.Toplevel(self.root)
        window.title(title)
        window.configure(bg=BG_SOFT)
        window.transient(self.root)
        width = theme.px(820)
        height = theme.px(470)
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 3
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.minsize(theme.px(520), theme.px(320))
        _dark_titlebar(window)

        header = tk.Frame(window, bg=BG_SOFT)
        header.pack(fill="x", padx=theme.px(SPACE_XL), pady=(theme.px(SPACE_XL), theme.px(SPACE_SM)))
        tk.Label(
            header,
            text=icons.glyph("circle-check") if icons.available() else "",
            bg=BG_SOFT, fg=GREEN, font=theme.icon(14),
        ).pack(side="left", padx=(0, theme.px(9)))
        words = tk.Frame(header, bg=BG_SOFT)
        words.pack(side="left")
        _label(words, title, size=14, bold=True, bg=BG_SOFT, display=True).pack(anchor="w")
        _label(
            words, "The same messages are written to the activity log.",
            size=9, color=MUTED, bg=BG_SOFT,
        ).pack(anchor="w")

        card = Card(
            window, fill=TERMINAL_BG, border=BORDER, radius=theme.RADIUS_MD,
            padding=0, bg=BG_SOFT,
        )
        card.pack(fill="both", expand=True, padx=theme.px(SPACE_XL))
        body = tk.Frame(card.body, bg=TERMINAL_BG)
        body.pack(fill="both", expand=True, padx=theme.px(SPACE_MD), pady=theme.px(SPACE_MD))
        text = tk.Text(
            body,
            bg=TERMINAL_BG,
            fg=TERMINAL_FG,
            insertbackground=TERMINAL_FG,
            relief="flat",
            bd=0,
            font=theme.mono(9),
            wrap="word",
            padx=0,
            pady=0,
            selectbackground=ACCENT_SOFT,
            selectforeground=TEXT,
        )
        scroll = ttk.Scrollbar(
            body, orient="vertical", command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", "\n".join(lines) if lines else "Nothing needed to be done.")
        text.configure(state="disabled")

        footer = tk.Frame(window, bg=BG_SOFT)
        footer.pack(fill="x", padx=theme.px(SPACE_XL), pady=theme.px(SPACE_LG))
        Button(
            footer, "Close", window.destroy, "primary", icon="check",
            height=36, bg=BG_SOFT,
        ).pack(side="right")
        window.bind("<Escape>", lambda _event: window.destroy())
        window.focus_force()

    def _open_path(self, path: Path) -> None:
        try:
            if not path.exists():
                dialogs.showinfo("SwitchSync", f"This folder does not exist:\n{path}")
                return
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            dialogs.showwarning("SwitchSync", f"Could not open {path}.\n\n{exc}")

    # ---------------------------------------------------------------- toasts

    def _toast(self, message: str, duration: int = 2400) -> None:
        tone = GREEN
        icon = "circle-check"
        lowered = message.lower()
        if "fail" in lowered or "could not" in lowered or "error" in lowered:
            tone = RED
            icon = "circle-alert"
        elif "stop" in lowered or "not " in lowered:
            tone = AMBER
            icon = "circle-pause"
        elif "start" in lowered or "running" in lowered:
            icon = "circle-play"
        self.toasts.show(message, icon=icon, tone=tone, duration=duration)

    # ------------------------------------------------------------------ tray

    def _icon_image(self) -> "Image":
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / "switchsync.ico",
            Path(__file__).resolve().parent.parent / "assets" / "switchsync.ico",
        ]
        for icon in candidates:
            try:
                if icon.is_file() and Image is not None:
                    return Image.open(icon)
            except Exception:
                continue
        if Image is None:
            raise RuntimeError("Pillow is not available")
        return Image.new("RGB", (64, 64), (124, 140, 255))

    def _start_tray(self) -> None:
        if not _TRAY_AVAILABLE or pystray is None:
            return
        try:
            image = self._icon_image()
        except Exception:
            return
        menu = pystray.Menu(
            pystray.MenuItem(
                "Open / Show",
                lambda icon, item: self.root.after(0, self._restore_window),
                default=True,
            ),
            pystray.MenuItem(
                "Hide", lambda icon, item: self.root.after(0, self._hide_window)
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Exit", lambda icon, item: self.root.after(0, self._exit_app)
            ),
        )
        self.tray_icon = pystray.Icon("SwitchSync", image, "SwitchSync", menu)

        def runner() -> None:
            try:
                self.tray_icon.run()
            except Exception:
                pass

        threading.Thread(target=runner, daemon=True).start()

    def _restore_window(self) -> None:
        try:
            if self._saved_geometry:
                self.root.geometry(self._saved_geometry)
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.root.attributes("-topmost", True)
            self.root.after(200, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass

    def _hide_window(self) -> None:
        try:
            try:
                self._saved_geometry = self.root.geometry()
            except Exception:
                pass
            self.root.withdraw()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                notified = False
                if self.tray_icon is not None:
                    try:
                        self.tray_icon.notify(
                            "SwitchSync is still running in the background.", "SwitchSync"
                        )
                        notified = True
                    except Exception:
                        pass
                if not notified:
                    self._toast("SwitchSync is still running in the background.")
        except Exception:
            pass

    def _hide_or_minimize(self) -> None:
        if _TRAY_AVAILABLE and self.tray_icon is not None:
            self._hide_window()
            return
        try:
            self._saved_geometry = self.root.geometry()
        except Exception:
            pass
        self.root.iconify()
        self._set_status("SwitchSync is minimized and still running.")

    def _stop_tray(self) -> None:
        icon = self.tray_icon
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
            self.tray_icon = None

    def _exit_app(self) -> None:
        if self.closing:
            return
        self.closing = True
        try:
            self.root.after_cancel(self.results_after)
        except Exception:
            pass
        self._stop_tray()
        self.toasts.clear()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_root_configure(self, event: tk.Event) -> None:
        # Debounce resize follow-up work; avoids extra layout churn during drag.
        if event.widget is not self.root or self.closing:
            return
        if self._resize_after:
            try:
                self.root.after_cancel(self._resize_after)
            except Exception:
                pass
        self._resize_after = self.root.after(120, self._after_resize)

    def _after_resize(self) -> None:
        self._resize_after = None

    def _on_close(self) -> None:
        if self.closing:
            return
        if _TRAY_AVAILABLE and self.tray_icon is not None:
            self._hide_window()
            return
        running = single_instance_exists()
        choice = dialogs.askyesnocancel(
            "Close SwitchSync?",
            "The system tray is not available, so the window cannot hide there.\n\n"
            "Yes - minimize this window and keep SwitchSync running.\n"
            "No - "
            + ("stop background sync, then close.\n" if running else "close SwitchSync.\n")
            + "Cancel - keep the window open.",
        )
        if choice is None:
            return
        if choice:
            self._set_status("SwitchSync is minimized and still running.")
            self.root.iconify()
            return
        if running:
            self._set_status("Stopping background sync…")
            self.root.update_idletasks()
            stop_service(self.config)
        self.closing = True
        try:
            self.root.after_cancel(self.results_after)
        except Exception:
            pass
        self._stop_tray()
        self.toasts.clear()
        self.root.destroy()


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin() -> bool:
    """Ask Windows for administrator rights and start this program again."""
    try:
        import ctypes

        executable = Path(sys.executable).resolve()
        if getattr(sys, "frozen", False):
            arguments = " ".join(sys.argv[1:])
        else:
            entry = Path(__file__).resolve().parent.parent / "run_sync.py"
            arguments = f'"{entry}" ' + " ".join(sys.argv[1:])
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", str(executable), arguments or None, None, 1
        )
        return int(result) > 32
    except Exception:
        return False


def run_gui(config: Config, config_path: Path | None = None) -> int:
    """Open the window. Returns 0 after the window closes.

    SwitchSync needs administrator rights to read and write save folders, so
    the app always runs elevated. The exe carries an administrator manifest;
    if Windows ever starts it without those rights, it asks once more and
    refuses to open a window it could not use.
    """
    if not _is_admin():
        if _relaunch_as_admin():
            return 0
        if getattr(sys, "frozen", False):
            root = tk.Tk()
            root.withdraw()
            dialogs.showerror(
                "Administrator rights are required",
                "SwitchSync cannot open without administrator rights.\n\n"
                "Windows blocked the request to elevate. Right-click "
                "SwitchSync and choose \u201cRun as administrator\u201d.",
            )
            root.destroy()
            return 1

    if not acquire_single_instance("Local\\SwitchSyncGuiMutex"):
        root = tk.Tk()
        root.withdraw()
        dialogs.showinfo("SwitchSync", "The SwitchSync window is already open.")
        root.destroy()
        return 0
    try:
        import ctypes

        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    icons.load()
    root = tk.Tk()
    theme.init(root)
    if theme.has_family("lucide"):
        theme.ICON_FONT = "lucide"
    elif theme.has_family("Segoe Fluent Icons"):
        theme.ICON_FONT = "Segoe Fluent Icons"
    root.tk.call("tk", "scaling", root.winfo_fpixels("1i") / 72.0)
    SwitchSyncApp(root, config, config_path)
    root.mainloop()
    return 0








