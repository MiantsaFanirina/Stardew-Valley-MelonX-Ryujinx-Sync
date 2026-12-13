"""The SwitchSync desktop window, redesigned from scratch.

Design notes (sources in UI prompt.txt, applied not copied):
- Linear: a dim sidebar that recedes, content first, small quiet labels.
- Microsoft Fluent 2: Segoe UI, an 8 px spacing scale, 4 px control radii,
  clear hover/focus/disabled states, sentence-case text.
- Raycast/Notion: compact rows, one primary action per view, honest states.

Tk frames have square corners, so cards use a 1 px border instead of a
shadow. The window never copies a save itself: it asks the same engine the
command line and the hidden watcher use, so every action keeps the usual
backup and verification rules.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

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
from .artwork import API_KEY_URL, cached_cover, fetch_covers
from .cli import force_pair, run_event, sync_now
from .config import Config, save_config
from .gamecards import COVER_HEIGHT, COVER_WIDTH, GameCardGrid, SYNCED_STATES, state_label
from .discover import DiscoveryError, discover_icloud_switchsave, discover_ryujinx_data
from .engine import CLOSE, OPEN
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
    BOTH_CHANGED,
    DIFFERENT,
    ICLOUD_NEWER,
    IN_SYNC,
    ONLY_ICLOUD,
    ONLY_PC,
    PC_NEWER,
    READY,
    WAITING,
    GameStatus,
    Snapshot,
    collect_snapshot,
    list_backups,
    local_time,
    read_log_tail,
)

# --------------------------------------------------------------------- tokens
# One palette for every screen. Content area bright, sidebar dim on purpose:
# navigation supports the work, it does not compete with it (Linear).

# One dark palette for the whole app. The tokens and the spacing scale live
# in theme.py, so this window and the cover grid can never drift apart.
from .theme import *  # noqa: F401,F403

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

STATUS_LOOK = {
    IN_SYNC: (GREEN_BG, GREEN, "✓"),
    READY: (GREEN_BG, GREEN, "✓"),
    ICLOUD_NEWER: (AMBER_BG, AMBER, "▲"),
    PC_NEWER: (AMBER_BG, AMBER, "▼"),
    BOTH_CHANGED: (AMBER_BG, AMBER, "⇅"),
    DIFFERENT: (AMBER_BG, AMBER, "≠"),
    ONLY_ICLOUD: (BLUE_BG, BLUE, "●"),
    ONLY_PC: (BLUE_BG, BLUE, "●"),
    WAITING: (SLATE_BG, MUTED, "…"),
}


def _status_look(state: str) -> tuple[str, str, str]:
    return STATUS_LOOK.get(state, (SLATE_BG, MUTED, "•"))


def _short_path(path: str, limit: int = 46) -> str:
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


# ------------------------------------------------------------------ components


def _bind_hover(button: tk.Button, normal: str, hover: str) -> None:
    """Hover colour that never fights the disabled or active state."""

    button._ss_normal = normal  # type: ignore[attr-defined]
    button._ss_hover = hover  # type: ignore[attr-defined]

    def enter(_event: object) -> None:
        if str(button["state"]) != "disabled":
            button.configure(bg=hover)

    def leave(_event: object) -> None:
        if str(button["state"]) != "disabled":
            button.configure(bg=getattr(button, "_ss_normal", normal))

    button.bind("<Enter>", enter)
    button.bind("<Leave>", leave)


def make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    kind: str = "secondary",
) -> tk.Button:
    """One button style everywhere: primary, secondary, ghost, danger, rail."""
    palette = {
        "primary": (ACCENT, "#ffffff", ACCENT_DARK, "#0b0d10", ACCENT),
        "secondary": (CARD_ALT, TEXT, "#242a34", TEXT, BORDER),
        "ghost": (BG, MUTED, CARD_ALT, TEXT, BG),
        "danger": (CARD, RED, RED_BG, RED, BORDER),
        "rail": (SIDEBAR_HOVER, SIDEBAR_TEXT, "#232833", "#ffffff", SIDEBAR_HOVER),
        "rail-exit": (SIDEBAR_HOVER, "#f0b4ae", "#3a2624", "#ffffff", SIDEBAR_HOVER),
        "chip": (CARD, MUTED, CARD_ALT, TEXT, CARD),
        "chip-on": (ACCENT_SOFT, ACCENT_DARK, "#2b3358", ACCENT_DARK, ACCENT_SOFT),
    }
    normal_bg, fg, hover_bg, hover_fg, ring = palette.get(kind, palette["secondary"])
    button = tk.Button(
        parent,
        text=text,
        command=command,
        bg=normal_bg,
        fg=fg,
        activebackground=hover_bg,
        activeforeground=hover_fg,
        disabledforeground=FAINT,
        relief="flat",
        bd=0,
        padx=SPACE_LG,
        pady=7,
        cursor="hand2",
        font=(FONT, 9, "bold"),
        highlightthickness=1,
        highlightbackground=ring,
        highlightcolor=ACCENT,
        takefocus=True,
    )
    _bind_hover(button, normal_bg, hover_bg)
    return button


def make_entry(parent: tk.Misc, variable: tk.StringVar) -> tk.Entry:
    """Text input with a visible focus ring (Fluent state set)."""
    return tk.Entry(
        parent,
        textvariable=variable,
        bg=CARD_ALT,
        fg=TEXT,
        insertbackground=TEXT,
        selectbackground=ACCENT_SOFT,
        selectforeground=TEXT,
        disabledbackground=CARD,
        disabledforeground=FAINT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
        font=(FONT, 10),
        bd=0,
    )


def card(parent: tk.Misc, padding: int = SPACE_LG) -> tuple[tk.Frame, tk.Frame]:
    """Bordered surface. Tk has no soft shadow, so the border does the work."""
    outer = tk.Frame(
        parent,
        bg=CARD,
        bd=0,
        highlightthickness=1,
        highlightbackground=BORDER,
    )
    inner = tk.Frame(outer, bg=CARD)
    inner.pack(fill="both", expand=True, padx=padding, pady=padding)
    return outer, inner


def _label(
    parent: tk.Misc,
    text: str,
    *,
    size: int = 10,
    bold: bool = False,
    color: str = TEXT,
    bg: str = BG,
    anchor: str = "w",
    justify: str = "left",
    wraplength: int | None = None,
) -> tk.Label:
    label = tk.Label(
        parent,
        text=text,
        bg=bg,
        fg=color,
        font=(FONT, size, "bold" if bold else "normal"),
        anchor=anchor,
        justify=justify,
        wraplength=wraplength or 0,
    )
    return label


def _eyebrow(parent: tk.Misc, text: str) -> tk.Label:
    """Small quiet caption above a value or a section (Linear pattern)."""
    return _label(
        parent, text.upper(), size=8, bold=True, color=FAINT, bg=CARD, anchor="w"
    )


class ScrollFrame(tk.Frame):
    """A vertically scrollable page with a mouse-wheel zone."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner(self, _event: object) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self.window, width=event.width)

    def _bind_wheel(self, _event: object) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _event: object) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


# ------------------------------------------------------------------------ app


class SwitchSyncApp:
    def __init__(self, root: tk.Tk, config: Config, config_path: Path | None = None) -> None:
        self.root = root
        self.config = config
        self.config_path = config_path
        self.snapshot = Snapshot(error="Loading the save folders…")
        self.selected_key = ""
        self.current_page = "dashboard"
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
        self.log_content = ""
        self.pages: dict[str, tk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.nav_indicators: dict[str, tk.Label] = {}
        self.backup_rows: list[str] = []
        self.games_filter = "all"
        self._covers: dict[str, object] = {}
        self._art_queue: queue.Queue = queue.Queue()
        self._artwork_running = False
        self.tray_icon = None
        self._saved_geometry: str | None = None
        self._tray_notice_shown = False

        self._configure_window()
        self._build_styles()
        self._build_shell()
        self._build_dashboard()
        self._build_backups()
        self._build_log()
        self._build_settings()
        self._build_help()
        self.show_page("dashboard")
        self._refresh_live()
        self.refresh_games(quiet=True)
        self.refresh_log(force=True)
        self._tick()
        self.results_after = self.root.after(100, self._drain_results)
        # The X button hides to the tray. Only tray Exit, or the sidebar
        # Exit button, closes the app. See _on_close and _exit_app.
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if _TRAY_AVAILABLE:
            self._start_tray()

    # ------------------------------------------------------------------ shell

    def _configure_window(self) -> None:
        self.root.title(f"SwitchSync {__version__}")
        self.root.geometry("1180x800")
        self.root.minsize(1024, 680)
        self.root.configure(bg=BG)
        self.root.update_idletasks()
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        x = (self.root.winfo_screenwidth() // 2) - (width // 2)
        y = (self.root.winfo_screenheight() // 2) - (height // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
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
            "Treeview",
            background=CARD,
            fieldbackground=CARD,
            foreground=TEXT,
            rowheight=32,
            borderwidth=0,
            font=(FONT, 9),
        )
        style.configure(
            "Treeview.Heading",
            background=CARD_ALT,
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            font=(FONT, 8, "bold"),
            padding=(8, 8),
        )
        style.map(
            "Treeview",
            background=[("selected", ACCENT_SOFT)],
            foreground=[("selected", ACCENT_DARK)],
        )
        style.map("Treeview.Heading", background=[("active", "#242a34")])
        style.configure(
            "TScrollbar",
            background=BORDER,
            troughcolor=CARD,
            bordercolor=CARD,
            arrowcolor=MUTED,
            borderwidth=0,
        )
        style.map("TScrollbar", background=[("active", FAINT)])
        style.configure("TCheckbutton", background=CARD, foreground=TEXT, font=(FONT, 10))
        style.map(
            "TCheckbutton",
            background=[("active", CARD)],
            foreground=[("disabled", FAINT)],
        )
        style.configure(
            "Busy.Horizontal.TProgressbar",
            troughcolor=BG,
            bordercolor=BG,
            background=ACCENT,
            thickness=3,
        )

    def _build_shell(self) -> None:
        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(shell, bg=SIDEBAR, width=224)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        right = tk.Frame(shell, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        # Slim busy bar at the top of the content area. It appears only
        # while a background task runs, so the window never looks frozen.
        self.progress = ttk.Progressbar(
            right,
            style="Busy.Horizontal.TProgressbar",
            mode="indeterminate",
            length=120,
        )
        self.progress.pack(side="top", fill="x")

        self.content = tk.Frame(right, bg=BG)
        self.content.pack(side="top", fill="both", expand=True)

        status_row = tk.Frame(right, bg=BG)
        status_row.pack(side="bottom", fill="x")
        self.status_bar = _label(status_row, "Ready.", size=9, color=MUTED, bg=BG)
        self.status_bar.pack(side="left", fill="x", expand=True, padx=SPACE_XL, pady=8)
        hint = (
            "Close (X) hides to the tray."
            if _TRAY_AVAILABLE
            else "Run pystray for tray hide."
        )
        _label(status_row, hint, size=8, color=FAINT, bg=BG).pack(
            side="right", padx=SPACE_XL, pady=8
        )

    def _build_sidebar(self) -> None:
        logo = tk.Frame(self.sidebar, bg=SIDEBAR)
        logo.pack(fill="x", padx=SPACE_XL, pady=(SPACE_XL, SPACE_XL))
        badge = tk.Canvas(logo, width=40, height=40, bg=SIDEBAR, highlightthickness=0, bd=0)
        badge.pack(side="left")
        r = 9  # corner radius of the logo tile
        points = [
            r, 0, 40 - r, 0, 40, r, 40, 40 - r, 40 - r, 40, r, 40, 0, 40 - r, 0, r,
        ]
        badge.create_polygon(points, fill=ACCENT, outline=ACCENT)
        badge.create_text(20, 20, text="⇅", fill="white", font=(FONT, 18, "bold"))
        words = tk.Frame(logo, bg=SIDEBAR)
        words.pack(side="left", padx=(SPACE_MD, 0))
        _label(words, "SwitchSync", size=14, bold=True, color="white", bg=SIDEBAR).pack(
            anchor="w"
        )
        _label(
            words, "MelonX ⇄ Ryujinx", size=8, color=SIDEBAR_FAINT, bg=SIDEBAR
        ).pack(anchor="w")

        items = (
            ("dashboard", "Dashboard", "▦"),
            ("backups", "Backups", "▣"),
            ("log", "Activity log", "≡"),
            ("settings", "Settings", "⚙"),
            ("help", "Setup & help", "?"),
        )
        for key, label, icon in items:
            row = tk.Frame(self.sidebar, bg=SIDEBAR)
            row.pack(fill="x", padx=SPACE_SM, pady=1)
            indicator = _label(row, "", size=9, bg=SIDEBAR)
            indicator.pack(side="left", fill="y")
            button = tk.Button(
                row,
                text=f"  {icon}    {label}",
                anchor="w",
                bg=SIDEBAR,
                fg=SIDEBAR_TEXT,
                activebackground=SIDEBAR_HOVER,
                activeforeground="white",
                relief="flat",
                bd=0,
                padx=SPACE_LG,
                pady=9,
                cursor="hand2",
                font=(FONT, 10),
                takefocus=True,
                command=lambda name=key: self.show_page(name),
            )
            button.pack(side="left", fill="both", expand=True)
            button._ss_normal = SIDEBAR  # type: ignore[attr-defined]
            button.bind(
                "<Enter>",
                lambda _e, item=button: item.configure(
                    bg=SIDEBAR_HOVER
                    if item["bg"] != SIDEBAR_ACTIVE
                    else SIDEBAR_ACTIVE
                ),
            )
            button.bind(
                "<Leave>",
                lambda _e, item=button: item.configure(
                    bg=SIDEBAR_ACTIVE if item["bg"] == SIDEBAR_ACTIVE else SIDEBAR
                ),
            )
            self.nav_buttons[key] = button
            self.nav_indicators[key] = indicator

        footer = tk.Frame(self.sidebar, bg=SIDEBAR)
        footer.pack(side="bottom", fill="x", padx=SPACE_LG, pady=SPACE_LG)
        state_row = tk.Frame(footer, bg=SIDEBAR)
        state_row.pack(fill="x", pady=(0, SPACE_MD))
        self.sidebar_dot = _label(state_row, "●", size=9, color=FAINT, bg=SIDEBAR)
        self.sidebar_dot.pack(side="left")
        self.sidebar_state = _label(
            state_row, "Checking…", size=9, color=SIDEBAR_TEXT, bg=SIDEBAR
        )
        self.sidebar_state.pack(side="left", padx=(SPACE_XS, 0))
        _label(
            footer, f"v{__version__}", size=8, color=SIDEBAR_FAINT, bg=SIDEBAR
        ).pack(anchor="w", pady=(0, SPACE_MD))
        rail = tk.Frame(footer, bg=SIDEBAR)
        rail.pack(fill="x")
        hide_btn = make_button(rail, "Hide to tray", self._hide_or_minimize, "rail")
        hide_btn.pack(side="left", fill="x", expand=True)
        exit_btn = make_button(rail, "Exit", self._exit_app, "rail-exit")
        exit_btn.pack(side="left", fill="x", expand=True, padx=(SPACE_SM, 0))

    def show_page(self, name: str) -> None:
        if name not in self.pages:
            return
        self.current_page = name
        for key, page in self.pages.items():
            if key == name:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for key, button in self.nav_buttons.items():
            active = key == name
            button.configure(
                bg=SIDEBAR_ACTIVE if active else SIDEBAR,
                fg="white" if active else SIDEBAR_TEXT,
                font=(FONT, 10, "bold" if active else "normal"),
            )
            self.nav_indicators[key].configure(
                bg=SIDEBAR_ACCENT if active else SIDEBAR, text="▎" if active else ""
            )
        if name == "backups":
            self.refresh_backups()
        elif name == "log":
            self.refresh_log(force=True)
        elif name == "settings":
            self._load_settings_into_form()
            self._refresh_startup_status()
        elif name == "dashboard":
            self._update_detail_from_selection()

    def _page_header(
        self, parent: tk.Misc, title: str, subtitle: str
    ) -> tk.Frame:
        """Title block used by every page: one title size, one subtitle size."""
        header = tk.Frame(parent, bg=BG)
        _label(header, title, size=20, bold=True, color=TEXT, bg=BG).pack(anchor="w")
        _label(
            header, subtitle, size=10, color=MUTED, bg=BG, wraplength=900
        ).pack(anchor="w", pady=(2, 0))
        return header

    def _set_status(self, message: str) -> None:
        self.status_bar.configure(text=message)

    # ------------------------------------------------------------- async work

    def _run_async(
        self,
        label: str,
        task: Callable[[], object],
        on_done: Callable[[object], None] | None,
        quiet: bool = False,
    ) -> None:
        if self.busy_label is not None:
            if not quiet:
                self._set_status(f"Please wait - {self.busy_label} is still running.")
            return
        self.busy_label = label
        try:
            self.root.configure(cursor="watch")
        except Exception:
            pass
        try:
            self.progress.start(12)
        except Exception:
            pass
        if not quiet:
            self._set_status(label + "…")

        def worker() -> None:
            try:
                result = task()
            except Exception as exc:  # shown on the UI thread
                self.results.put((label, None, exc, on_done))
            else:
                self.results.put((label, result, None, on_done))

        threading.Thread(target=worker, daemon=True).start()

    def _busy_done(self) -> None:
        self.busy_label = None
        try:
            self.root.configure(cursor="")
        except Exception:
            pass
        try:
            self.progress.stop()
        except Exception:
            pass

    def _drain_results(self) -> None:
        try:
            while True:
                label, result, error, on_done = self.results.get_nowait()
                self._busy_done()
                if error is not None:
                    self._set_status(f"{label} failed: {error}")
                    messagebox.showerror("SwitchSync", f"{label} failed.\n\n{error}")
                elif on_done is not None:
                    try:
                        on_done(result)
                    except Exception as exc:
                        self._set_status(f"{label} failed: {exc}")
                        messagebox.showerror("SwitchSync", f"{label} failed.\n\n{exc}")
                else:
                    self._set_status(f"{label} finished.")
                    self._toast(f"{label} finished.")
        except queue.Empty:
            pass
        self.results_after = self.root.after(100, self._drain_results)

    # -------------------------------------------------------------- dashboard

    def _build_dashboard(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["dashboard"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(4, weight=1)

        header = self._page_header(
            page,
            "Dashboard",
            "One save, two devices. SwitchSync keeps them together.",
        )
        header.grid(row=0, column=0, sticky="ew", padx=SPACE_XL, pady=(SPACE_XL, SPACE_MD))

        self.banner = tk.Frame(page, bg=RED_BG)
        self.banner.grid(row=1, column=0, sticky="ew", padx=SPACE_XL, pady=(0, SPACE_MD))
        self.banner_label = _label(
            self.banner, "", size=9, color=RED, bg=RED_BG, wraplength=900
        )
        self.banner_label.pack(fill="x", padx=SPACE_LG, pady=10)
        self.banner.grid_remove()

        cards = tk.Frame(page, bg=BG)
        cards.grid(row=2, column=0, sticky="ew", padx=SPACE_XL)
        for column in range(4):
            cards.grid_columnconfigure(column, weight=1, uniform="cards")
        specs = (
            ("Background sync", (0, SPACE_XS)),
            ("Ryujinx", (SPACE_XS, SPACE_XS)),
            ("iCloud Drive", (SPACE_XS, SPACE_XS)),
            ("Games found", (SPACE_XS, 0)),
        )
        card_widgets = {}
        for index, (title, padx) in enumerate(specs):
            outer, value, sub = self._status_card(cards, title)
            outer.grid(row=0, column=index, sticky="nsew", padx=padx)
            card_widgets[title] = (value, sub)
        self.card_service_value, self.card_service_sub = card_widgets["Background sync"]
        self.card_ryujinx_value, self.card_ryujinx_sub = card_widgets["Ryujinx"]
        self.card_icloud_value, self.card_icloud_sub = card_widgets["iCloud Drive"]
        self.card_games_value, self.card_games_sub = card_widgets["Games found"]

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=3, column=0, sticky="ew", padx=SPACE_XL, pady=(SPACE_LG, SPACE_MD))
        self.btn_start = make_button(actions, "Start sync", self.start_sync, "secondary")
        self.btn_start.pack(side="left")
        self.btn_stop = make_button(actions, "Stop", self.stop_sync, "secondary")
        self.btn_stop.pack(side="left", padx=(SPACE_SM, 0))
        self.btn_check = make_button(actions, "Check now", self.check_now, "secondary")
        self.btn_check.pack(side="left", padx=(SPACE_SM, 0))
        self.btn_sync = make_button(actions, "Sync now", self.sync_now, "primary")
        self.btn_sync.pack(side="left", padx=(SPACE_SM, 0))
        make_button(actions, "Rescan games", self.rescan_games, "secondary").pack(
            side="right"
        )
        make_button(actions, "Refresh", lambda: self.refresh_games(), "ghost").pack(
            side="right", padx=(0, SPACE_SM)
        )

        main = tk.Frame(page, bg=BG)
        main.grid(row=4, column=0, sticky="nsew", padx=SPACE_XL)
        main.grid_columnconfigure(0, weight=3)
        main.grid_columnconfigure(1, weight=2, minsize=330)
        main.grid_rowconfigure(0, weight=1)

        table_card, table_inner = card(main, padding=0)
        table_card.grid(row=0, column=0, sticky="nsew", padx=(0, SPACE_MD))
        table_head = tk.Frame(table_inner, bg=CARD)
        table_head.pack(fill="x", padx=SPACE_LG, pady=(SPACE_MD, SPACE_SM))
        _label(table_head, "Your games", size=12, bold=True, bg=CARD).pack(side="left")
        self.games_count = _label(table_head, "", size=9, color=MUTED, bg=CARD)
        self.games_count.pack(side="right")

        filter_row = tk.Frame(table_inner, bg=CARD)
        filter_row.pack(fill="x", padx=SPACE_LG, pady=(0, SPACE_SM))
        chips = tk.Frame(filter_row, bg=CARD)
        chips.pack(side="left")
        self.filter_buttons: dict[str, tk.Button] = {}
        for key, label in (
            ("all", "All"),
            ("both", "Both emulators"),
            ("one", "One side only"),
            ("synced", "Synced"),
            ("unsynced", "Not synced"),
        ):
            chip = make_button(
                chips,
                label,
                lambda name=key: self._set_games_filter(name),
                "chip",
            )
            chip.configure(padx=SPACE_MD, pady=4, font=(FONT, 8, "bold"))
            chip.pack(side="left", padx=(0, SPACE_XS))
            self.filter_buttons[key] = chip

        _label(filter_row, "Search", size=8, color=FAINT, bg=CARD).pack(
            side="right", padx=(SPACE_SM, SPACE_SM)
        )
        self.var_games_filter = tk.StringVar()
        self.var_games_filter.trace_add("write", lambda *_a: self._apply_games_filter())
        search = make_entry(filter_row, self.var_games_filter)
        search.configure(width=16)
        search.pack(side="right", ipady=4)
        self.games_filter_hint = _label(filter_row, "", size=8, color=FAINT, bg=CARD)
        self.games_filter_hint.pack(side="right", padx=(SPACE_SM, 0))

        self.games_grid = GameCardGrid(
            table_inner,
            self._select_game,
            self._cover_for,
            self._open_game_folder,
        )
        self.games_grid.pack(fill="both", expand=True, padx=SPACE_XS, pady=(0, SPACE_SM))
        self.games_empty = _label(
            table_inner,
            "No games found yet. Open a game in Ryujinx or on the phone, then click Rescan games.",
            size=9,
            color=FAINT,
            bg=CARD,
            justify="center",
            wraplength=360,
        )
        self._style_filter_buttons()

        detail_card, detail_inner = card(main, padding=SPACE_LG + 2)
        detail_card.grid(row=0, column=1, sticky="nsew")
        _eyebrow(detail_inner, "Selected game").pack(anchor="w")
        self.detail_game = _label(
            detail_inner, "No game selected", size=14, bold=True, bg=CARD, wraplength=310
        )
        self.detail_game.pack(anchor="w", pady=(SPACE_XS, 0))
        self.detail_meta = _label(
            detail_inner,
            "Choose a row in the table to see the save pair.",
            size=9,
            color=MUTED,
            bg=CARD,
            wraplength=310,
        )
        self.detail_meta.pack(anchor="w", pady=(SPACE_XS, SPACE_SM))
        self.detail_pill = _label(
            detail_inner, "-", size=9, bold=True, color=MUTED, bg=SLATE_BG
        )
        self.detail_pill.pack(anchor="w", pady=(0, SPACE_MD))
        self.detail_text = _label(
            detail_inner, "", size=9, color=MUTED, bg=CARD, wraplength=310
        )
        self.detail_text.pack(anchor="w", fill="x")

        paths = tk.Frame(detail_inner, bg=CARD)
        paths.pack(fill="x", pady=(SPACE_MD, 0))
        self.detail_icloud = self._path_line(paths, "iCloud")
        self.detail_pc = self._path_line(paths, "Ryujinx")
        self.detail_sync = _label(
            detail_inner, "", size=8, color=FAINT, bg=CARD, wraplength=310
        )
        self.detail_sync.pack(anchor="w", pady=(SPACE_SM, 0))

        buttons = tk.Frame(detail_inner, bg=CARD)
        buttons.pack(fill="x", side="bottom", pady=(SPACE_MD, 0))
        self.btn_pull = make_button(buttons, "Get from iPhone", self.pull_selected, "primary")
        self.btn_pull.pack(fill="x")
        self.btn_push = make_button(buttons, "Send to iPhone", self.push_selected, "secondary")
        self.btn_push.pack(fill="x", pady=(SPACE_SM, 0))
        open_row = tk.Frame(buttons, bg=CARD)
        open_row.pack(fill="x", pady=(SPACE_SM, 0))
        self.btn_open_icloud = make_button(
            open_row, "Open iCloud folder", self.open_selected_icloud, "ghost"
        )
        self.btn_open_icloud.pack(side="left", expand=True, fill="x")
        self.btn_open_pc = make_button(
            open_row, "Open PC folder", self.open_selected_pc, "ghost"
        )
        self.btn_open_pc.pack(side="left", expand=True, fill="x", padx=(SPACE_SM, 0))

        activity_card, activity_inner = card(page, padding=SPACE_MD)
        activity_card.grid(row=5, column=0, sticky="nsew", padx=SPACE_XL, pady=(SPACE_MD, SPACE_MD))
        activity_head = tk.Frame(activity_inner, bg=CARD)
        activity_head.pack(fill="x")
        _label(activity_head, "Latest activity", size=9, bold=True, bg=CARD).pack(side="left")
        link = _label(
            activity_head, "Open the full log →", size=8, color=ACCENT, bg=CARD
        )
        link.configure(cursor="hand2", font=(FONT, 8, "underline"))
        link.pack(side="right")
        link.bind("<Button-1>", lambda _event: self.show_page("log"))
        self.activity_text = tk.Text(
            activity_inner,
            height=3,
            bg=CARD,
            fg=MUTED,
            relief="flat",
            bd=0,
            font=(MONO, 8),
            wrap="none",
            cursor="arrow",
        )
        self.activity_text.pack(fill="both", expand=True, pady=(SPACE_XS, 0))
        self.activity_text.configure(state="disabled")
        self._detail_buttons(False)

    def _status_card(self, parent: tk.Misc, title: str) -> tuple[tk.Frame, tk.Label, tk.Label]:
        outer, inner = card(parent, padding=SPACE_MD + 2)
        _eyebrow(inner, title).pack(anchor="w")
        value = _label(inner, "-", size=15, bold=True, bg=CARD)
        value.pack(anchor="w", pady=(2, 1))
        sub = _label(inner, "", size=8, color=MUTED, bg=CARD, wraplength=210)
        sub.pack(anchor="w")
        return outer, value, sub

    def _path_line(self, parent: tk.Misc, title: str) -> tk.Label:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=2)
        _label(row, title, size=8, bold=True, color=MUTED, bg=CARD).pack(side="left")
        label = tk.Label(
            row,
            text="-",
            bg=CARD,
            fg=TEXT,
            font=(MONO, 8),
            anchor="w",
            justify="left",
            wraplength=250,
        )
        label.pack(side="left", fill="x", expand=True, padx=(SPACE_SM, 0))
        return label

    def _detail_buttons(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for button in (self.btn_pull, self.btn_push, self.btn_open_icloud, self.btn_open_pc):
            button.configure(state=state)

    def _select_game(self, key: str) -> None:
        self.selected_key = key
        if hasattr(self, "games_grid"):
            self.games_grid.highlight(key)
        self._update_detail_from_selection()

    def _open_game_folder(self, key: str) -> None:
        status = self.tree_ids.get(key)
        if status is None:
            return
        path = status.ryujinx_path or status.icloud_path
        if path:
            self._open_path(Path(path))

    def _set_games_filter(self, kind: str) -> None:
        self.games_filter = kind
        self._style_filter_buttons()
        self._fill_games()

    def _style_filter_buttons(self) -> None:
        for key, button in getattr(self, "filter_buttons", {}).items():
            active = key == self.games_filter
            normal = ACCENT_SOFT if active else CARD
            hover = "#2b3358" if active else CARD_ALT
            button.configure(
                bg=normal,
                fg=ACCENT_DARK if active else MUTED,
                highlightbackground=ACCENT_SOFT if active else CARD,
                activebackground=hover,
            )
            button._ss_normal = normal  # type: ignore[attr-defined]
            button._ss_hover = hover  # type: ignore[attr-defined]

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
        if not hasattr(self, "games_grid"):
            return
        self._fill_games()

    def _update_detail_from_selection(self) -> None:
        status = self.tree_ids.get(self.selected_key)
        if status is None:
            self.detail_game.configure(text="No game selected")
            self.detail_meta.configure(text="Choose a row in the table to see the save pair.")
            self.detail_pill.configure(text="-", bg=SLATE_BG, fg=MUTED)
            self.detail_text.configure(text="")
            self.detail_icloud.configure(text="-")
            self.detail_pc.configure(text="-")
            self.detail_sync.configure(text="")
            self._detail_buttons(False)
            return
        bg, fg, symbol = _status_look(status.state)
        self.detail_game.configure(text=status.game_name)
        self.detail_meta.configure(
            text=f"{status.title_id}  ·  {status.save_type} save  ·  index {status.save_index}"
        )
        self.detail_pill.configure(text=f"{symbol}  {status.state}", bg=bg, fg=fg)
        self.detail_text.configure(text=status.detail)
        self.detail_icloud.configure(text=f"{status.icloud_id or 'missing'}\n{_short_path(status.icloud_path)}")
        self.detail_pc.configure(text=f"{status.ryujinx_id or 'missing'}\n{_short_path(status.ryujinx_path)}")
        self.detail_sync.configure(
            text=(
                f"Last synced: {local_time(status.last_sync_utc)}  ·  {_human_direction(status.direction)}"
                if status.last_sync_utc
                else "Not synced yet. The first check will record a baseline."
            )
        )
        self._detail_buttons(status.paired and not self.ryujinx_running and self.busy_label is None)

    # ---------------------------------------------------------------- backups

    def _build_backups(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["backups"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        header = self._page_header(
            page,
            "Backups",
            "A save is copied here before it is replaced. Nothing is deleted.",
        )
        header.grid(row=0, column=0, sticky="ew", padx=SPACE_XL, pady=(SPACE_XL, SPACE_MD))

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=1, column=0, sticky="ew", padx=SPACE_XL, pady=(0, SPACE_MD))
        make_button(actions, "Open backups folder", self.open_backups_folder, "secondary").pack(side="left")
        make_button(actions, "Refresh", self.refresh_backups, "ghost").pack(side="left", padx=(SPACE_SM, 0))
        self.backups_note = _label(actions, "", size=9, color=MUTED, bg=BG)
        self.backups_note.pack(side="right")

        table_card, table_inner = card(page, padding=0)
        table_card.grid(row=2, column=0, sticky="nsew", padx=SPACE_XL, pady=(0, SPACE_LG))
        columns = ("when", "kind", "label", "path")
        self.backups_tree = ttk.Treeview(table_inner, columns=columns, show="headings", selectmode="browse")
        headings = {"when": "When", "kind": "Kind", "label": "Game or folder", "path": "Location"}
        widths = {"when": 130, "kind": 110, "label": 230, "path": 380}
        for column in columns:
            self.backups_tree.heading(column, text=headings[column], anchor="w")
            self.backups_tree.column(column, width=widths[column], minwidth=80, stretch=column == "path", anchor="w")
        self.backups_tree.tag_configure("odd", background=CARD)
        self.backups_tree.tag_configure("even", background="#fbfcfe")
        scroll = ttk.Scrollbar(table_inner, orient="vertical", command=self.backups_tree.yview)
        self.backups_tree.configure(yscrollcommand=scroll.set)
        self.backups_tree.pack(side="left", fill="both", expand=True, padx=(SPACE_MD, 0), pady=SPACE_MD)
        scroll.pack(side="right", fill="y", padx=(0, SPACE_SM), pady=SPACE_MD)
        self.backups_tree.bind("<Double-1>", lambda _event: self.open_selected_backup())
        self.backups_empty = _label(
            table_inner,
            "No backups yet. A backup is made here before any save is replaced.",
            size=9,
            color=FAINT,
            bg=CARD,
            justify="center",
            wraplength=420,
        )

        info_card, info_inner = card(page, padding=SPACE_MD)
        info_card.grid(row=3, column=0, sticky="ew", padx=SPACE_XL, pady=(0, SPACE_LG))
        _label(
            info_inner,
            "SwitchSync keeps the five newest backups of each game (configurable in Settings). "
            "Renamed headers and duplicate copies are kept here too. Double-click a row to open it.",
            size=9,
            color=MUTED,
            bg=CARD,
            wraplength=960,
        ).pack(anchor="w")

    def refresh_backups(self) -> None:
        entries = list_backups(self.config)
        self.backups_tree.delete(*self.backups_tree.get_children())
        self.backup_rows = []
        for index, entry in enumerate(entries):
            tag = "even" if index % 2 else "odd"
            row = self.backups_tree.insert("", "end", values=(entry.when, entry.kind, entry.label, entry.path), tags=(tag,))
            self.backup_rows.append(row)
        if entries:
            self.backups_empty.place_forget()
        else:
            self.backups_empty.place(relx=0.45, rely=0.45, anchor="center")
        self.backups_note.configure(text=f"{len(entries)} backup folder(s)" if entries else "No backups yet")

    def open_backups_folder(self) -> None:
        self._open_path(self.config.path(self.config.backup_dir))

    def open_selected_backup(self) -> None:
        selected = self.backups_tree.selection()
        if selected:
            values = self.backups_tree.item(selected[0], "values")
            if values:
                self._open_path(Path(values[-1]))

    # -------------------------------------------------------------------- log

    def _build_log(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["log"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        header = self._page_header(
            page,
            "Activity log",
            "Every check, copy, backup, and error is written here.",
        )
        header.grid(row=0, column=0, sticky="ew", padx=SPACE_XL, pady=(SPACE_XL, SPACE_MD))

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=1, column=0, sticky="ew", padx=SPACE_XL, pady=(0, SPACE_MD))
        make_button(actions, "Refresh", lambda: self.refresh_log(force=True), "secondary").pack(side="left")
        make_button(actions, "Open log file", self.open_log_file, "ghost").pack(side="left", padx=(SPACE_SM, 0))
        make_button(actions, "Copy visible", self.copy_log, "ghost").pack(side="left", padx=(SPACE_SM, 0))
        self.log_note = _label(actions, "", size=9, color=MUTED, bg=BG)
        self.log_note.pack(side="right")

        log_card, log_inner = card(page, padding=0)
        log_card.grid(row=2, column=0, sticky="nsew", padx=SPACE_XL, pady=(0, SPACE_LG))
        self.log_text = tk.Text(
            log_inner,
            bg=TERMINAL_BG,
            fg=TERMINAL_FG,
            insertbackground=TERMINAL_FG,
            relief="flat",
            bd=0,
            font=(MONO, 9),
            wrap="none",
            padx=SPACE_MD,
            pady=SPACE_MD,
        )
        scroll = ttk.Scrollbar(log_inner, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set, state="disabled")
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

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
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", content)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.log_note.configure(text=f"{len(lines)} lines · updated just now")

    def open_log_file(self) -> None:
        path = self.config.path(self.config.log_file)
        if not path.is_file():
            messagebox.showinfo("SwitchSync", "The log file does not exist yet.")
            return
        self._open_path(path)

    def copy_log(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.log_content)
        self._set_status("The visible log was copied to the clipboard.")

    # --------------------------------------------------------------- settings

    def _build_settings(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["settings"] = page
        scroll = ScrollFrame(page)
        scroll.pack(fill="both", expand=True)
        body = scroll.inner

        header = self._page_header(
            body, "Settings", "Paths are found automatically when the field is empty."
        )
        header.pack(fill="x", padx=SPACE_XL, pady=(SPACE_XL, SPACE_MD))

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
        self.var_background = tk.BooleanVar(value=False)

        folders_card, folders_inner = card(body)
        folders_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(folders_inner, "Folders", "The iCloud export and the Ryujinx user-data folder.")
        self._folder_row(folders_inner, "iCloud switchsave", self.var_icloud, self.browse_icloud)
        self._folder_row(folders_inner, "Ryujinx data", self.var_ryujinx, self.browse_ryujinx)
        _label(
            folders_inner,
            "When a field is empty, SwitchSync shows the folder it found by itself. Use Browse to choose a different folder.",
            size=8,
            color=FAINT,
            bg=CARD,
            wraplength=900,
        ).pack(anchor="w", pady=(0, SPACE_SM))
        folder_actions = tk.Frame(folders_inner, bg=CARD)
        folder_actions.pack(fill="x", pady=(SPACE_MD, 0))
        make_button(folder_actions, "Auto-detect both", self.auto_detect_folders, "secondary").pack(side="left")
        make_button(folder_actions, "Open iCloud folder", self.open_icloud_root, "ghost").pack(side="left", padx=(SPACE_SM, 0))
        make_button(folder_actions, "Open Ryujinx folder", self.open_ryujinx_root, "ghost").pack(side="left", padx=(SPACE_SM, 0))

        art_card, art_inner = card(body)
        art_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(
            art_inner,
            "Game artwork",
            "Covers and posters come from SteamGridDB. A free API key is needed; "
            "without it the games show a plain tile.",
        )
        art_row = tk.Frame(art_inner, bg=CARD)
        art_row.pack(fill="x")
        _label(art_row, "API KEY", size=8, bold=True, color=MUTED, bg=CARD).pack(
            side="left"
        )
        art_entry = make_entry(art_row, self.var_griddb)
        art_entry.configure(show="•")
        art_entry.pack(side="left", fill="x", expand=True, padx=(SPACE_LG, 0), ipady=5)
        art_link = _label(
            art_inner,
            "Get a free key at steamgriddb.com → profile → preferences → API",
            size=8,
            color=ACCENT,
            bg=CARD,
        )
        art_link.configure(cursor="hand2", font=(FONT, 8, "underline"))
        art_link.pack(anchor="w", pady=(SPACE_XS, 0))
        art_link.bind(
            "<Button-1>", lambda _event: webbrowser.open(API_KEY_URL)
        )

        behaviour_card, behaviour_inner = card(body)
        behaviour_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(behaviour_inner, "Sync behaviour", "Defaults are safe. Change them only when you need to.")
        grid = tk.Frame(behaviour_inner, bg=CARD)
        grid.pack(fill="x")
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1, uniform="settings")
        fields = (
            ("Open delay (seconds)", self.var_open_delay),
            ("Close delay (seconds)", self.var_close_delay),
            ("Poll interval (seconds)", self.var_poll),
            ("Idle check (seconds)", self.var_idle),
            ("Backups kept per game", self.var_history),
            ("Minimum free space (MB)", self.var_free),
        )
        for index, (label, variable) in enumerate(fields):
            row, column = divmod(index, 3)
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(row=row, column=column, sticky="ew", padx=(0, SPACE_MD), pady=(0, SPACE_MD))
            _label(cell, label.upper(), size=8, bold=True, color=MUTED, bg=CARD).pack(anchor="w", pady=(0, SPACE_XS))
            entry = make_entry(cell, variable)
            entry.pack(fill="x", ipady=5)

        self._entry_block(behaviour_inner, "Ryujinx process names", self.var_processes, "Comma separated. Add the program name when you use another build.")
        self._entry_block(behaviour_inner, "Only sync these title ids", self.var_titles, "Comma separated 16-character title ids. Leave empty for every game.")

        service_card, service_inner = card(body)
        service_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(service_inner, "Background sync", "The watcher runs hidden, checks both sides, and copies only when a save really changed.")
        ttk.Checkbutton(service_inner, text="Run background sync now", variable=self.var_background, command=self.toggle_background).pack(anchor="w", pady=(2, SPACE_XS))
        self.background_status = _label(service_inner, "Checking…", size=9, color=MUTED, bg=CARD, wraplength=900)
        self.background_status.pack(anchor="w")

        startup_card, startup_inner = card(body)
        startup_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(startup_inner, "Windows startup", "The hidden watcher keeps working when this window is closed.")
        ttk.Checkbutton(startup_inner, text="Start SwitchSync when I sign in to Windows", variable=self.var_startup, command=self.toggle_startup).pack(anchor="w", pady=(2, SPACE_XS))
        self.startup_status = _label(startup_inner, "Checking…", size=9, color=MUTED, bg=CARD, wraplength=900)
        self.startup_status.pack(anchor="w")

        save_bar = tk.Frame(body, bg=BG)
        save_bar.pack(fill="x", padx=SPACE_XL, pady=(SPACE_XS, SPACE_XXL))
        make_button(save_bar, "Save settings", self.save_settings, "primary").pack(side="left")
        make_button(save_bar, "Reload fields", self._load_settings_into_form, "secondary").pack(side="left", padx=(SPACE_SM, 0))
        make_button(save_bar, "Restart background sync", self.restart_service, "ghost").pack(side="left", padx=(SPACE_SM, 0))

    def _section_head(self, parent: tk.Misc, title: str, subtitle: str) -> None:
        _label(parent, title, size=12, bold=True, bg=CARD).pack(anchor="w")
        _label(parent, subtitle, size=9, color=MUTED, bg=CARD, wraplength=920).pack(anchor="w", pady=(2, SPACE_MD))

    def _folder_row(self, parent: tk.Misc, label: str, variable: tk.StringVar, browse: Callable[[], None]) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, SPACE_SM))
        _label(row, label, size=9, bold=True, bg=CARD).pack(side="left")
        entry = make_entry(row, variable)
        entry.pack(side="left", fill="x", expand=True, padx=(SPACE_LG, 0), ipady=5)
        make_button(row, "Browse", browse, "secondary").pack(side="left", padx=(SPACE_SM, 0))

    def _entry_block(self, parent: tk.Misc, label: str, variable: tk.StringVar, note: str) -> None:
        block = tk.Frame(parent, bg=CARD)
        block.pack(fill="x", pady=(SPACE_XS, 0))
        _label(block, label.upper(), size=8, bold=True, color=MUTED, bg=CARD).pack(anchor="w", pady=(0, SPACE_XS))
        make_entry(block, variable).pack(fill="x", ipady=5)
        _label(block, note, size=8, color=FAINT, bg=CARD, wraplength=900).pack(anchor="w", pady=(3, SPACE_SM))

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

    def _refresh_startup_status(self) -> None:
        installed = self.task_exists_cache
        self.var_startup.set(installed)
        self.startup_status.configure(text=("Installed. Checking the exact Task Scheduler state…" if installed else "Not installed. Turn this on to start syncing at every sign-in."))
        self._run_async("Checking startup", task_state, lambda state: self._show_startup_state(str(state)), quiet=True)

    def _show_startup_state(self, state: str) -> None:
        installed = state not in {"Not installed", "Unknown", ""}
        self.var_startup.set(installed)
        self.startup_status.configure(text=(f"Installed · Task Scheduler state: {state}" if installed else "Not installed. Turn this on to start syncing at every sign-in."))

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
                messagebox.showwarning("SwitchSync", problems)
            else:
                self._set_status("Both folders were found. Click Save settings to keep them.")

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
            processes = [item.strip() for item in self.var_processes.get().replace(";", ",").split(",") if item.strip()]
            if not processes:
                raise ValueError("Keep at least one Ryujinx process name.")
            titles = [item.strip().lower() for item in self.var_titles.get().replace(";", ",").split(",") if item.strip()]
            for title in titles:
                if len(title) != 16 or any(char not in "0123456789abcdef" for char in title):
                    raise ValueError(f"{title} is not a 16-character hexadecimal title id.")
        except ValueError as exc:
            messagebox.showwarning("SwitchSync", str(exc))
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
        try:
            save_config(self.config, self.config_path)
        except OSError as exc:
            messagebox.showerror("SwitchSync", f"Could not save config.json.\n\n{exc}")
            return
        self._set_status("Settings saved.")
        if self.service_running:
            messagebox.showinfo("SwitchSync", "Settings saved.\n\nUse Restart background sync so the new folders and timings are used right away.")
        self.refresh_games(quiet=True)

    def restart_service(self) -> None:
        def work() -> tuple[bool, str]:
            stop_service(self.config)
            return start_service()

        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                messagebox.showwarning("SwitchSync", message)
            self.root.after(800, self._refresh_live)

        self._run_async("Restarting background sync", work, done)

    def toggle_background(self) -> None:
        if bool(self.var_background.get()):
            self.start_sync()
        else:
            self.stop_sync()

    def toggle_startup(self) -> None:
        if self.setting_startup:
            return
        wanted = bool(self.var_startup.get())

        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            if not ok:
                self.setting_startup = True
                self.var_startup.set(not wanted)
                self.setting_startup = False
                messagebox.showerror("SwitchSync", message)
            else:
                self._set_status(message)
                self._refresh_startup_status()
                self._refresh_live()

        if wanted:
            self._run_async("Installing startup", install_task, done)
        else:
            self._run_async("Removing startup", uninstall_task, done)

    def open_icloud_root(self) -> None:
        environment = self.snapshot.environment
        if environment is not None:
            self._open_path(environment.icloud_switchsave)
        elif self.config.icloud_switchsave:
            self._open_path(Path(self.config.icloud_switchsave))
        else:
            messagebox.showinfo("SwitchSync", "The iCloud folder is not known yet.")

    def open_ryujinx_root(self) -> None:
        environment = self.snapshot.environment
        if environment is not None:
            self._open_path(environment.ryujinx_data)
        elif self.config.ryujinx_data:
            self._open_path(Path(self.config.ryujinx_data))
        else:
            messagebox.showinfo("SwitchSync", "The Ryujinx folder is not known yet.")

    # ------------------------------------------------------------------- help

    def _build_help(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["help"] = page
        scroll = ScrollFrame(page)
        scroll.pack(fill="both", expand=True)
        body = scroll.inner

        header = self._page_header(body, "Setup & help", "What SwitchSync does, what it needs, and how to get the phone and PC in step.")
        header.pack(fill="x", padx=SPACE_XL, pady=(SPACE_XL, SPACE_MD))

        what_card, what_inner = card(body)
        what_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(what_inner, "What SwitchSync does", "Play on the phone, then on the PC, without copying folders by hand.")
        _label(what_inner, "SwitchSync pairs each save by the game title stored inside it, not by the numbered folder name. When Ryujinx opens it pulls a newer iCloud save; while Ryujinx runs it touches nothing; when Ryujinx closes it pushes a newer PC save back to iCloud. While both are closed it checks every 15 seconds, so a save from the phone arrives without opening a game. Every replaced save is backed up first, and every copy is checked with SHA-256.", size=10, color=MUTED, bg=CARD, wraplength=940).pack(anchor="w")

        shortcuts_card, shortcuts_inner = card(body)
        shortcuts_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(shortcuts_inner, "iPhone shortcuts", "Install both in the Shortcuts app. They move the save around a MelonX session.")
        for name, description, url in SHORTCUT_LINKS:
            row = tk.Frame(shortcuts_inner, bg=CARD)
            row.pack(fill="x", pady=(0, SPACE_MD))
            _label(row, name, size=10, bold=True, bg=CARD).pack(anchor="w")
            _label(row, description, size=9, color=MUTED, bg=CARD, wraplength=880).pack(anchor="w", pady=(2, 2))
            link = _label(row, url, size=9, color=ACCENT, bg=CARD)
            link.configure(cursor="hand2", font=(FONT, 9, "underline"))
            link.pack(anchor="w")
            link.bind("<Button-1>", lambda _event, target=url: webbrowser.open(target))

        setup_card, setup_inner = card(body)
        setup_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(setup_inner, "First-time setup", "Three things, in this order.")
        steps = (
            ("1", "iPhone", "Install both shortcuts. In iCloud Drive, make a top-level folder named exactly switchsave (lowercase, no space)."),
            ("2", "Windows", "Install iCloud for Windows with the same Apple ID, turn on iCloud Drive, and choose Always keep on this device for switchsave."),
            ("3", "SwitchSync", "Open Settings, check both folder paths, save, then turn on Start SwitchSync when I sign in."),
        )
        for number, title, text in steps:
            row = tk.Frame(setup_inner, bg=CARD)
            row.pack(fill="x", pady=(0, SPACE_SM))
            _label(row, number, size=10, bold=True, color=ACCENT_DARK, bg=ACCENT_SOFT).pack(side="left", anchor="n")
            words = tk.Frame(row, bg=CARD)
            words.pack(side="left", fill="x", expand=True, padx=(SPACE_MD, 0))
            _label(words, title, size=9, bold=True, bg=CARD).pack(anchor="w")
            _label(words, text, size=9, color=MUTED, bg=CARD, wraplength=840).pack(anchor="w")

        notes_card, notes_inner = card(body)
        notes_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_MD))
        self._section_head(notes_inner, "Good to know", "The rules that keep a save safe.")
        notes = (
            "Only one SwitchSync runs at a time.",
            "A save is copied only when its contents really change; file times only choose which copy wins.",
            "An iCloud file that is still downloading is never written over a real save.",
            "The five newest backups of each game are kept in backups.",
            "Ryujinx must be closed before Get from iPhone, Send to iPhone, or Sync now.",
            "Closing this window hides it to the tray. Use Exit in the tray menu, or the Exit button in the sidebar, to stop the app.",
        )
        for note in notes:
            _label(notes_inner, f"•  {note}", size=9, color=MUTED, bg=CARD, wraplength=920).pack(anchor="w", pady=(0, SPACE_XS))

        about_card, about_inner = card(body)
        about_card.pack(fill="x", padx=SPACE_XL, pady=(0, SPACE_XL))
        self._section_head(about_inner, "About", f"SwitchSync {__version__}")
        _label(about_inner, "A local Windows app for Nintendo Switch save files. It keeps no account and sends no telemetry. The only shared place is the iCloud Drive folder you already use. Source and releases:", size=9, color=MUTED, bg=CARD, wraplength=900).pack(anchor="w")
        repo = _label(about_inner, "github.com/MiantsaFanirina/SwitchSync", size=9, color=ACCENT, bg=CARD)
        repo.configure(cursor="hand2", font=(FONT, 9, "underline"))
        repo.pack(anchor="w", pady=(SPACE_XS, 0))
        repo.bind("<Button-1>", lambda _event: webbrowser.open("https://github.com/MiantsaFanirina/SwitchSync"))

    # ------------------------------- live state, refresh, and sync actions

    def _refresh_live(self) -> None:
        self.service_running = single_instance_exists()
        self.ryujinx_running = ryujinx_is_running(self.config.ryujinx_process_names)
        now = time.monotonic()
        if now - self.last_task_check >= 15:
            self.task_exists_cache = task_exists()
            self.last_task_check = now
        self.card_service_value.configure(text="Running" if self.service_running else "Stopped", fg=GREEN if self.service_running else TEXT)
        if self.service_running:
            sub = "Hidden watcher is active"
            if self.task_exists_cache:
                sub += " · starts at sign-in"
        else:
            sub = "Starts at sign-in" if self.task_exists_cache else "Manual start only"
        self.card_service_sub.configure(text=sub)
        self.card_ryujinx_value.configure(text="Open" if self.ryujinx_running else "Closed", fg=AMBER if self.ryujinx_running else TEXT)
        self.card_ryujinx_sub.configure(text="Saves are untouched while it runs" if self.ryujinx_running else "Ready for a game session")
        snapshot = self.snapshot
        if snapshot.error:
            self.card_icloud_value.configure(text="Not found", fg=RED)
            self.card_icloud_sub.configure(text=snapshot.error)
        else:
            self.card_icloud_value.configure(text="Connected", fg=GREEN)
            path = str(snapshot.environment.icloud_switchsave) if snapshot.environment else "Auto-detected"
            self.card_icloud_sub.configure(text=_short_path(path, 30))
        self.card_games_value.configure(text=str(len(snapshot.games)) if not snapshot.error else "-", fg=TEXT)
        if snapshot.error:
            self.card_games_sub.configure(text="Folders need attention")
        else:
            newest = max((game.last_sync_utc for game in snapshot.games if game.last_sync_utc), default="")
            self.card_games_sub.configure(text=(f"Last sync {local_time(newest)}" if newest else "No baseline recorded yet"))
        visible = self._visible_games() if hasattr(self, "var_games_filter") else snapshot.games
        total = len(snapshot.games)
        if total and len(visible) != total:
            self.games_count.configure(text=f"{len(visible)} of {total} game(s)")
        elif total:
            self.games_count.configure(text=f"{total} game(s)")
        else:
            self.games_count.configure(text="No saves found yet")
        self.btn_start.configure(state="disabled" if self.service_running else "normal")
        self.btn_stop.configure(state="normal" if self.service_running else "disabled")
        self.btn_sync.configure(state="disabled" if self.ryujinx_running or self.busy_label else "normal")
        self.btn_check.configure(state="disabled" if self.busy_label else "normal")
        self.sidebar_dot.configure(fg=GREEN if self.service_running else FAINT)
        self.sidebar_state.configure(text="Syncing in the background" if self.service_running else "Not running")
        if self.busy_label is None:
            self.var_background.set(self.service_running)
        self.background_status.configure(text=("Running now" + (" · starts at every sign-in" if self.task_exists_cache else "") if self.service_running else ("Stopped. It will start at the next sign-in." if self.task_exists_cache else "Stopped. Start it here, or install the sign-in task.")))
        if self.selected_key:
            status = self.tree_ids.get(self.selected_key)
            if status is not None:
                self._detail_buttons(status.paired and not self.ryujinx_running and self.busy_label is None)

    def _tick(self) -> None:
        if self.closing:
            return
        self._drain_artwork()
        try:
            self._refresh_live()
        except Exception:
            pass
        now = time.monotonic()
        if self.current_page == "log" and now - self.last_log_refresh >= 2.5:
            self.refresh_log(force=True)
        if self.current_page == "dashboard" and now - self.last_games_refresh >= 60 and self.busy_label is None:
            self.refresh_games(quiet=True)
        self.root.after(1000, self._tick)

    def refresh_games(self, quiet: bool = False) -> None:
        self.last_games_refresh = time.monotonic()
        self._run_async("Checking saves", lambda: collect_snapshot(self.config), self._apply_snapshot, quiet=quiet)

    def rescan_games(self) -> None:
        """Read both save folders again, file by file, and repair header names.

        This is the button to press when a game that exists on both devices is
        missing. A renamed header such as ``ExtraData0(1)`` is put back under
        its plain name, so the save can be paired and listed.
        """
        if self.busy_label is not None:
            self._set_status(f"Please wait - {self.busy_label} is still running.")
            return
        self._covers.clear()

        def done(result: object) -> None:
            self._apply_snapshot(result)
            total = len(self.snapshot.games)
            paired = sum(1 for game in self.snapshot.games if game.paired)
            self._set_status(
                f"Rescan finished: {total} game(s), {paired} on both devices. "
                "Nothing was copied."
            )
            self._toast(f"Rescan finished: {total} game(s) found.")

        self._run_async(
            "Rescanning games",
            lambda: collect_snapshot(self.config, repair=True),
            done,
        )

    # --------------------------------------------------------------- artwork

    def _cover_for(self, game_name: str) -> object:
        return self._covers.get(game_name)

    def _photo(self, path: Path) -> object:
        """Scale a cached cover to the card size. None when Pillow is absent."""
        if Image is None or ImageOps is None or ImageTk is None:
            return None
        try:
            with Image.open(path) as source:
                fitted = ImageOps.fit(
                    source.convert("RGB"),
                    (COVER_WIDTH, COVER_HEIGHT),
                    method=Image.LANCZOS,
                )
            return ImageTk.PhotoImage(fitted)
        except Exception:
            return None

    def _load_covers(self, games: list[GameStatus]) -> None:
        """Use cached covers, then ask SteamGridDB for the missing ones."""
        key = (getattr(self.config, "steamgriddb_api_key", "") or "").strip()
        base = self.config.path("state")
        missing: list[str] = []
        for game in games:
            if game.game_name in self._covers:
                continue
            path = cached_cover(base, game.game_name)
            if path is None:
                if key and game.game_name not in missing:
                    missing.append(game.game_name)
                continue
            image = self._photo(path)
            if image is not None:
                self._covers[game.game_name] = image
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
                if path is None:
                    continue
                image = self._photo(path)
                if image is not None:
                    self._covers[name] = image
                    changed = True
        if changed and hasattr(self, "games_grid") and not self.closing:
            self._fill_games()

    def _apply_snapshot(self, result: object) -> None:
        snapshot = result
        assert isinstance(snapshot, Snapshot)
        self.snapshot = snapshot
        if snapshot.error:
            self.banner_label.configure(text=f"  {snapshot.error}")
            self.banner.grid()
            self._set_status(snapshot.error)
        else:
            self.banner.grid_remove()
            if snapshot.problems:
                self._set_status(" · ".join(snapshot.problems))
            else:
                self._set_status(f"{len(snapshot.games)} game(s) found. Nothing is copied during a check.")
        self._fill_games()
        self._refresh_live()
        self.refresh_log(force=True)
        self._load_covers(snapshot.games)

    def _fill_games(self) -> None:
        """Draw the cover wall for the filter and search text that are set."""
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
                self.games_filter_hint.configure(text=f"{len(games)} of {total}")
            else:
                self.games_filter_hint.configure(text=f"{total} game(s)")
        else:
            self.games_filter_hint.configure(text="")
        if games:
            self.games_empty.pack_forget()
        else:
            if needle:
                text = f"No game matches \u201c{needle}\u201d."
            elif getattr(self, "games_filter", "all") != "all":
                text = "No game matches this filter yet."
            else:
                text = (
                    "No games found yet. Open a game in Ryujinx or on the "
                    "phone, then click Rescan games."
                )
            self.games_empty.configure(text=text)
            self.games_empty.pack(fill="x", pady=SPACE_LG, before=self.games_grid)
        self._update_detail_from_selection()

    def start_sync(self) -> None:
        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                messagebox.showwarning("SwitchSync", message)
            self.root.after(700, self._refresh_live)
        self._run_async("Starting background sync", start_service, done)

    def stop_sync(self) -> None:
        def done(result: object) -> None:
            ok, message = result  # type: ignore[misc]
            self._set_status(message)
            if not ok:
                messagebox.showwarning("SwitchSync", message)
            self._refresh_live()
            self.refresh_log(force=True)
        self._run_async("Stopping background sync", lambda: stop_service(self.config), done)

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
            messagebox.showwarning("SwitchSync", "Ryujinx is open. Close it before syncing, so a save is never copied while the game is writing it.")
            return
        if not messagebox.askyesno("Sync now?", "Copy saves in both directions now?\n\nThe newest copy wins and the older copy is backed up first. Only run this when Ryujinx is closed."):
            return
        def copy_task() -> list[str]:
            logger, lines = self._capture_logger()
            sync_now(self.config, logger)
            return lines
        def work() -> object:
            return self._with_watcher_paused(copy_task)
        def done(result: object) -> None:
            lines = result  # type: ignore[assignment]
            self._set_status("Sync finished.")
            self.refresh_log(force=True)
            self.refresh_games()
            self.refresh_backups()
            self._show_result("Sync results", lines)
        self._run_async("Syncing saves", work, done)

    def _selected_game(self) -> GameStatus | None:
        return self.tree_ids.get(self.selected_key)

    def _sync_selected(self, direction: str) -> None:
        status = self._selected_game()
        if status is None:
            messagebox.showinfo("SwitchSync", "Choose a game first.")
            return
        if not status.paired:
            messagebox.showinfo("SwitchSync", "This save is present on one side only. Use Sync now so the missing folder can be created safely.")
            return
        if self.ryujinx_running:
            messagebox.showwarning("SwitchSync", "Ryujinx is open. Close it before copying a save.")
            return
        verb = "copy the iCloud save onto the PC" if direction == "pull" else "copy the PC save into iCloud"
        if not messagebox.askyesno("Copy this save?", f"{status.game_name}\n\nThis will {verb}. The copy that is replaced is backed up first."):
            return
        def copy_task() -> tuple[bool, str, list[str]]:
            from .inventory import load_game_names, pair_saves, scan_saves
            from .discover import resolve_environment
            logger, lines = self._capture_logger()
            environment = resolve_environment(self.config.icloud_switchsave, self.config.ryujinx_data)
            names = load_game_names(environment.ryujinx_games)
            pairs, _problems = pair_saves(scan_saves(environment.icloud_saves, names), scan_saves(environment.ryujinx_saves, names))
            pair = next((item for item in pairs if item.identity.key == status.identity_key), None)
            if pair is None:
                return False, "The save pair was not found any more.", lines
            ok, message = force_pair(self.config, pair, direction, logger)
            return ok, message, lines
        def work() -> object:
            return self._with_watcher_paused(copy_task)
        def done(result: object) -> None:
            ok, message, lines = result  # type: ignore[misc]
            self._set_status(message)
            self.refresh_log(force=True)
            self.refresh_games()
            self.refresh_backups()
            if not ok:
                messagebox.showwarning("SwitchSync", message)
            else:
                self._show_result("Copy results", lines)
        label = "Getting the save from iCloud" if direction == "pull" else "Sending the save to iCloud"
        self._run_async(label, work, done)

    def pull_selected(self) -> None:
        self._sync_selected("pull")

    def push_selected(self) -> None:
        self._sync_selected("push")

    def open_selected_icloud(self) -> None:
        status = self._selected_game()
        if status is None or not status.icloud_path:
            messagebox.showinfo("SwitchSync", "This game has no iCloud folder.")
            return
        self._open_path(Path(status.icloud_path))

    def open_selected_pc(self) -> None:
        status = self._selected_game()
        if status is None or not status.ryujinx_path:
            messagebox.showinfo("SwitchSync", "This game has no Ryujinx folder.")
            return
        self._open_path(Path(status.ryujinx_path))

    def _show_result(self, title: str, lines: list[str]) -> None:
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("820x460")
        window.configure(bg=BG)
        header = tk.Frame(window, bg=BG)
        header.pack(fill="x", padx=SPACE_LG, pady=(SPACE_LG, SPACE_SM))
        _label(header, title, size=14, bold=True, bg=BG).pack(anchor="w")
        _label(header, "The same messages are written to the activity log.", size=9, color=MUTED, bg=BG).pack(anchor="w")
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=SPACE_LG, pady=(0, SPACE_MD))
        text = tk.Text(body, bg=TERMINAL_BG, fg=TERMINAL_FG, insertbackground=TERMINAL_FG, relief="flat", bd=0, font=(MONO, 9), wrap="word", padx=SPACE_MD, pady=SPACE_MD)
        scroll = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", "\n".join(lines) if lines else "Nothing needed to be done.")
        text.configure(state="disabled")
        make_button(window, "Close", window.destroy, "primary").pack(anchor="e", padx=SPACE_LG, pady=(0, SPACE_LG))

    def _open_path(self, path: Path) -> None:
        try:
            if not path.exists():
                messagebox.showinfo("SwitchSync", f"This folder does not exist:\n{path}")
                return
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showwarning("SwitchSync", f"Could not open {path}.\n\n{exc}")

    # ------------------------------------------------------------- toasts

    def _toast(self, message: str, duration: int = 2200) -> None:
        try:
            toast = tk.Toplevel(self.root)
            toast.overrideredirect(True)
            toast.attributes("-topmost", True)
            frame = tk.Frame(
                toast,
                bg=CARD_ALT,
                bd=0,
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            frame.pack(fill="both", expand=True)
            _label(frame, message, size=9, color=TEXT, bg=CARD_ALT).pack()
            frame.winfo_children()[0].configure(padx=SPACE_LG, pady=SPACE_MD)
            toast.update_idletasks()
            x = self.root.winfo_x() + self.root.winfo_width() - toast.winfo_width() - 24
            y = self.root.winfo_y() + self.root.winfo_height() - toast.winfo_height() - 24
            toast.geometry(f"+{x}+{y}")
            toast.after(duration, toast.destroy)
        except Exception:
            pass

    # --------------------------------------------------------------- tray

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
        return Image.new("RGB", (64, 64), (79, 70, 229))

    def _start_tray(self) -> None:
        if not _TRAY_AVAILABLE or pystray is None:
            return
        try:
            image = self._icon_image()
        except Exception:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Open / Show", lambda icon, item: self.root.after(0, self._restore_window), default=True),
            pystray.MenuItem("Hide", lambda icon, item: self.root.after(0, self._hide_window)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", lambda icon, item: self.root.after(0, self._exit_app)),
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
                        self.tray_icon.notify("SwitchSync is still running in the background.", "SwitchSync")
                        notified = True
                    except Exception:
                        pass
                if not notified:
                    self._toast("SwitchSync is still running in the background.")
        except Exception:
            pass

    def _hide_or_minimize(self) -> None:
        """Sidebar Hide button. With a tray it hides there, else it minimizes."""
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
        """The only path that ends the app. Used by tray Exit and sidebar Exit."""
        if self.closing:
            return
        self.closing = True
        try:
            self.root.after_cancel(self.results_after)
        except Exception:
            pass
        self._stop_tray()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_close(self) -> None:
        """The X button. It never ends the app.

        With a tray icon it hides to the tray. Without one it asks first and
        can minimize, stop background sync and close, or cancel.
        """
        if self.closing:
            return
        if _TRAY_AVAILABLE and self.tray_icon is not None:
            self._hide_window()
            return
        running = single_instance_exists()
        choice = messagebox.askyesnocancel(
            "Close SwitchSync?",
            "The system tray is not available, so the window cannot hide there.\n\n"
            "Yes - minimize this window and keep SwitchSync running.\n"
            "No - " + ("stop background sync, then close.\n" if running else "close SwitchSync.\n") + "Cancel - keep the window open.",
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
        self.root.destroy()


def run_gui(config: Config, config_path: Path | None = None) -> int:
    """Open the window. Returns 0 after the window closes."""
    if not acquire_single_instance("Local\\SwitchSyncGuiMutex"):
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("SwitchSync", "The SwitchSync window is already open.")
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
    root = tk.Tk()
    SwitchSyncApp(root, config, config_path)
    root.mainloop()
    return 0
