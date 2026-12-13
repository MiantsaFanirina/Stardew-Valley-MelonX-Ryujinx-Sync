"""The SwitchSync desktop window.

The window is a controller and a mirror. It never copies a save itself; it
asks the same engine the command line and the hidden watcher use, so every
action keeps the usual backup and verification rules.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import pystray
    from PIL import Image
    _TRAY_AVAILABLE = True
except Exception:  # pragma: no cover - tray is optional
    pystray = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    _TRAY_AVAILABLE = False

from . import __version__
from .cli import force_pair, load_world, run_event, sync_now
from .config import Config, save_config
from .discover import (
    DiscoveryError,
    discover_icloud_switchsave,
    discover_ryujinx_data,
)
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

FONT = "Segoe UI"
BG = "#f3f4f6"
CARD = "#ffffff"
BORDER = "#e5e7eb"
TEXT = "#111827"
MUTED = "#6b7280"
FAINT = "#9ca3af"
ACCENT = "#6366f1"
ACCENT_DARK = "#4f46e5"
ACCENT_SOFT = "#eef2ff"
SIDEBAR = "#111827"
SIDEBAR_HOVER = "#1f2937"
SIDEBAR_TEXT = "#d1d5db"
SIDEBAR_ACTIVE = "#3730a3"
SIDEBAR_ACCENT = "#818cf8"
GREEN = "#059669"
GREEN_BG = "#d1fae5"
AMBER = "#d97706"
AMBER_BG = "#fef3c7"
RED = "#dc2626"
RED_BG = "#fee2e2"
BLUE = "#2563eb"
BLUE_BG = "#dbeafe"
SLATE_BG = "#e5e7eb"
RADIUS = 12
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 16
SPACE_LG = 24
SPACE_XL = 32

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


def _bind_hover(button: tk.Button, normal: str, hover: str) -> None:
    def enter(_event: object) -> None:
        if str(button["state"]) != "disabled":
            button.configure(bg=hover)

    def leave(_event: object) -> None:
        if str(button["state"]) != "disabled":
            button.configure(bg=normal)

    button.bind("<Enter>", enter)
    button.bind("<Leave>", leave)


def make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    kind: str = "secondary",
) -> tk.Button:
    palette = {
        "primary": (ACCENT, "#ffffff", ACCENT_DARK, "#ffffff"),
        "secondary": (CARD, TEXT, "#f1f5f9", TEXT),
        "ghost": (CARD, MUTED, "#f1f5f9", TEXT),
        "danger": (CARD, RED, RED_BG, RED),
    }
    normal_bg, fg, hover_bg, hover_fg = palette.get(kind, palette["secondary"])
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
        padx=16,
        pady=8,
        cursor="hand2",
        font=(FONT, 9, "bold"),
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
        takefocus=True,
    )
    _bind_hover(button, normal_bg, hover_bg)
    return button


def make_entry(parent: tk.Misc, variable: tk.StringVar) -> tk.Entry:
    return tk.Entry(
        parent,
        textvariable=variable,
        bg=CARD,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
        font=(FONT, 10),
        bd=0,
    )


def card(parent: tk.Misc, padding: int = 16) -> tuple[tk.Frame, tk.Frame]:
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


class ScrollFrame(tk.Frame):
    """A vertically scrollable page."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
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
        self.backup_rows: list[str] = []
        self.tray_icon = None
        self._saved_geometry: str | None = None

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
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if _TRAY_AVAILABLE:
            self._start_tray()

    # ------------------------------------------------------------------ shell

    def _configure_window(self) -> None:
        self.root.title(f"SwitchSync {__version__}")
        self.root.geometry("1180x800")
        self.root.minsize(1000, 680)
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
            rowheight=31,
            borderwidth=0,
            font=(FONT, 9),
        )
        style.configure(
            "Treeview.Heading",
            background="#f8fafc",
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
        style.map("Treeview.Heading", background=[("active", "#f1f5f9")])
        style.configure("TScrollbar", background="#e2e8f0", troughcolor=BG, borderwidth=0)
        style.configure("TCheckbutton", background=CARD, foreground=TEXT, font=(FONT, 10))
        style.map("TCheckbutton", background=[("active", CARD)])

    def _build_shell(self) -> None:
        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(shell, bg=SIDEBAR, width=218)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        right = tk.Frame(shell, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        self.status_bar = tk.Label(
            right,
            text="Ready.",
            bg=BG,
            fg=MUTED,
            anchor="w",
            padx=26,
            pady=9,
            font=(FONT, 9),
        )
        self.status_bar.pack(side="bottom", fill="x")

        self.content = tk.Frame(right, bg=BG)
        self.content.pack(side="top", fill="both", expand=True)

    def _build_sidebar(self) -> None:
        logo = tk.Frame(self.sidebar, bg=SIDEBAR)
        logo.pack(fill="x", padx=20, pady=(24, 26))
        badge = tk.Canvas(
            logo,
            width=38,
            height=38,
            bg=SIDEBAR,
            highlightthickness=0,
            bd=0,
        )
        badge.pack(side="left")
        badge.create_rectangle(0, 0, 38, 38, fill=ACCENT, outline=ACCENT)
        badge.create_text(19, 19, text="⇅", fill="white", font=(FONT, 18, "bold"))
        words = tk.Frame(logo, bg=SIDEBAR)
        words.pack(side="left", padx=(11, 0))
        tk.Label(
            words,
            text="SwitchSync",
            bg=SIDEBAR,
            fg="white",
            font=(FONT, 14, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            words,
            text="MelonX ⇄ Ryujinx",
            bg=SIDEBAR,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
        ).pack(anchor="w")

        items = (
            ("dashboard", "Dashboard", "▦"),
            ("backups", "Backups", "▣"),
            ("log", "Activity log", "≡"),
            ("settings", "Settings", "⚙"),
            ("help", "Setup & help", "?"),
        )
        self.nav_indicators: dict[str, tk.Label] = {}
        for key, label, icon in items:
            row = tk.Frame(self.sidebar, bg=SIDEBAR)
            row.pack(fill="x", padx=8, pady=1)
            indicator = tk.Label(
                row,
                text="",
                bg=SIDEBAR,
                width=3,
                anchor="w",
            )
            indicator.pack(side="left", fill="y")
            self.nav_indicators[key] = indicator
            button = tk.Button(
                row,
                text=f"  {icon}   {label}",
                anchor="w",
                bg=SIDEBAR,
                fg=SIDEBAR_TEXT,
                activebackground=SIDEBAR_HOVER,
                activeforeground="white",
                relief="flat",
                bd=0,
                padx=16,
                pady=9,
                cursor="hand2",
                font=(FONT, 10),
                command=lambda name=key: self.show_page(name),
            )
            button.pack(side="left", fill="both", expand=True)
            button.bind(
                "<Enter>",
                lambda _event, item=button: item.configure(
                    bg=SIDEBAR_HOVER if item["bg"] != SIDEBAR_ACTIVE else SIDEBAR_ACTIVE
                ),
            )
            button.bind(
                "<Leave>",
                lambda _event, item=button: item.configure(
                    bg=SIDEBAR_ACTIVE if item["bg"] == SIDEBAR_ACTIVE else SIDEBAR
                ),
            )
            self.nav_buttons[key] = button

        footer = tk.Frame(self.sidebar, bg=SIDEBAR)
        footer.pack(side="bottom", fill="x", padx=20, pady=18)
        self.sidebar_dot = tk.Label(
            footer,
            text="●",
            bg=SIDEBAR,
            fg=FAINT,
            font=(FONT, 9),
        )
        self.sidebar_dot.pack(side="left")
        self.sidebar_state = tk.Label(
            footer,
            text="Checking…",
            bg=SIDEBAR,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
        )
        self.sidebar_state.pack(side="left", padx=(5, 0))
        tk.Label(
            footer,
            text=f"v{__version__}",
            bg=SIDEBAR,
            fg="#475569",
            font=(FONT, 8),
            anchor="w",
        ).pack(anchor="w", pady=(10, 0))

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
            )
            self.nav_indicators[key].configure(
                bg=SIDEBAR_ACCENT if active else SIDEBAR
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

    def _set_status(self, message: str) -> None:
        self.status_bar.configure(text=message)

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

    def _drain_results(self) -> None:
        try:
            while True:
                label, result, error, on_done = self.results.get_nowait()
                self.busy_label = None
                try:
                    self.root.configure(cursor="")
                except Exception:
                    pass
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
        page.grid_rowconfigure(5, weight=1)

        header = tk.Frame(page, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 14))
        tk.Label(
            header,
            text="Dashboard",
            bg=BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="One save, two devices. SwitchSync keeps them together.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        self.banner = tk.Frame(page, bg=RED_BG, highlightthickness=0)
        self.banner.grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 12))
        self.banner_label = tk.Label(
            self.banner,
            text="",
            bg=RED_BG,
            fg=RED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=900,
            padx=14,
            pady=10,
        )
        self.banner_label.pack(fill="x")
        self.banner.grid_remove()

        cards = tk.Frame(page, bg=BG)
        cards.grid(row=2, column=0, sticky="ew", padx=26)
        for column in range(4):
            cards.grid_columnconfigure(column, weight=1, uniform="cards")
        self.card_service, service_value, self.card_service_sub = self._status_card(
            cards, "Background sync"
        )
        self.card_service.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.card_service_value = service_value
        self.card_ryujinx, ryujinx_value, self.card_ryujinx_sub = self._status_card(
            cards, "Ryujinx"
        )
        self.card_ryujinx.grid(row=0, column=1, sticky="nsew", padx=6)
        self.card_ryujinx_value = ryujinx_value
        self.card_icloud, icloud_value, self.card_icloud_sub = self._status_card(
            cards, "iCloud Drive"
        )
        self.card_icloud.grid(row=0, column=2, sticky="nsew", padx=6)
        self.card_icloud_value = icloud_value
        self.card_games, games_value, self.card_games_sub = self._status_card(
            cards, "Games found"
        )
        self.card_games.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        self.card_games_value = games_value

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=3, column=0, sticky="ew", padx=26, pady=(16, 12))
        self.btn_start = make_button(actions, "▶  Start sync", self.start_sync, "secondary")
        self.btn_start.pack(side="left")
        self.btn_stop = make_button(actions, "■  Stop", self.stop_sync, "secondary")
        self.btn_stop.pack(side="left", padx=(8, 0))
        self.btn_check = make_button(actions, "Check now", self.check_now, "secondary")
        self.btn_check.pack(side="left", padx=(8, 0))
        self.btn_sync = make_button(actions, "Sync now", self.sync_now, "primary")
        self.btn_sync.pack(side="left", padx=(8, 0))
        refresh = make_button(actions, "↻  Refresh", lambda: self.refresh_games(), "ghost")
        refresh.pack(side="right")

        main = tk.Frame(page, bg=BG)
        main.grid(row=4, column=0, sticky="nsew", padx=26)
        main.grid_columnconfigure(0, weight=3)
        main.grid_columnconfigure(1, weight=2, minsize=340)
        main.grid_rowconfigure(0, weight=1)

        table_card, table_inner = card(main, padding=0)
        table_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        table_head = tk.Frame(table_inner, bg=CARD)
        table_head.pack(fill="x", padx=16, pady=(14, 8))
        tk.Label(
            table_head,
            text="Your games",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 12, "bold"),
            anchor="w",
        ).pack(side="left")
        self.games_count = tk.Label(
            table_head,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="e",
        )
        self.games_count.pack(side="right")

        columns = ("game", "icloud", "pc", "state", "last")
        self.tree = ttk.Treeview(
            table_inner,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        headings = {
            "game": "Game",
            "icloud": "iCloud",
            "pc": "Ryujinx",
            "state": "Status",
            "last": "Last sync",
        }
        widths = {"game": 230, "icloud": 96, "pc": 96, "state": 132, "last": 122}
        for column in columns:
            self.tree.heading(column, text=headings[column], anchor="w")
            self.tree.column(
                column,
                width=widths[column],
                minwidth=72,
                stretch=column == "game",
                anchor="w",
            )
        self.tree.tag_configure("odd", background=CARD)
        self.tree.tag_configure("even", background="#fbfcfe")
        tree_scroll = ttk.Scrollbar(table_inner, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(0, 12))
        tree_scroll.pack(side="right", fill="y", padx=(0, 8), pady=(0, 12))
        self.tree.bind("<<TreeviewSelect>>", self._on_game_select)
        self.games_empty = tk.Label(
            table_inner,
            text="No games found yet. Open a game in Ryujinx or sync from the phone, then click Refresh.",
            bg=CARD,
            fg=FAINT,
            font=(FONT, 9),
            justify="center",
            wraplength=360,
        )

        detail_card, detail_inner = card(main, padding=18)
        detail_card.grid(row=0, column=1, sticky="nsew")
        tk.Label(
            detail_inner,
            text="Selected game",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        self.detail_game = tk.Label(
            detail_inner,
            text="No game selected",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 14, "bold"),
            anchor="w",
            justify="left",
            wraplength=310,
        )
        self.detail_game.pack(anchor="w", pady=(4, 0))
        self.detail_meta = tk.Label(
            detail_inner,
            text="Choose a row in the table to see the save pair.",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=310,
        )
        self.detail_meta.pack(anchor="w", pady=(4, 8))
        self.detail_pill = tk.Label(
            detail_inner,
            text="-",
            bg=SLATE_BG,
            fg=MUTED,
            font=(FONT, 9, "bold"),
            padx=10,
            pady=4,
        )
        self.detail_pill.pack(anchor="w", pady=(0, 10))
        self.detail_text = tk.Label(
            detail_inner,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=310,
        )
        self.detail_text.pack(anchor="w", fill="x")

        paths = tk.Frame(detail_inner, bg=CARD)
        paths.pack(fill="x", pady=(12, 0))
        self.detail_icloud = self._path_line(paths, "iCloud")
        self.detail_pc = self._path_line(paths, "Ryujinx")
        self.detail_sync = tk.Label(
            detail_inner,
            text="",
            bg=CARD,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=310,
        )
        self.detail_sync.pack(anchor="w", pady=(8, 0))

        buttons = tk.Frame(detail_inner, bg=CARD)
        buttons.pack(fill="x", side="bottom", pady=(12, 0))
        self.btn_pull = make_button(
            buttons, "Get from iPhone", self.pull_selected, "primary"
        )
        self.btn_pull.pack(fill="x")
        self.btn_push = make_button(
            buttons, "Send to iPhone", self.push_selected, "secondary"
        )
        self.btn_push.pack(fill="x", pady=(6, 0))
        open_row = tk.Frame(buttons, bg=CARD)
        open_row.pack(fill="x", pady=(8, 0))
        self.btn_open_icloud = make_button(
            open_row, "Open iCloud folder", self.open_selected_icloud, "ghost"
        )
        self.btn_open_icloud.pack(side="left", expand=True, fill="x")
        self.btn_open_pc = make_button(
            open_row, "Open PC folder", self.open_selected_pc, "ghost"
        )
        self.btn_open_pc.pack(side="left", expand=True, fill="x", padx=(6, 0))

        activity_card, activity_inner = card(page, padding=12)
        activity_card.grid(row=5, column=0, sticky="nsew", padx=26, pady=(12, 18))
        activity_head = tk.Frame(activity_inner, bg=CARD)
        activity_head.pack(fill="x")
        tk.Label(
            activity_head,
            text="Latest activity",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 9, "bold"),
            anchor="w",
        ).pack(side="left")
        link = tk.Label(
            activity_head,
            text="Open the full log →",
            bg=CARD,
            fg=ACCENT,
            font=(FONT, 8, "underline"),
            cursor="hand2",
        )
        link.pack(side="right")
        link.bind("<Button-1>", lambda _event: self.show_page("log"))
        self.activity_text = tk.Text(
            activity_inner,
            height=3,
            bg=CARD,
            fg=MUTED,
            relief="flat",
            bd=0,
            font=("Consolas", 8),
            wrap="none",
            cursor="arrow",
        )
        self.activity_text.pack(fill="both", expand=True, pady=(5, 0))
        self.activity_text.configure(state="disabled")

        self._detail_buttons(False)

    def _status_card(
        self, parent: tk.Misc, title: str
    ) -> tuple[tk.Frame, tk.Label, tk.Label]:
        outer, inner = card(parent, padding=14)
        tk.Label(
            inner,
            text=title,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        value = tk.Label(
            inner,
            text="-",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 15, "bold"),
            anchor="w",
        )
        value.pack(anchor="w", pady=(3, 1))
        sub = tk.Label(
            inner,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=210,
        )
        sub.pack(anchor="w")
        return outer, value, sub

    def _path_line(self, parent: tk.Misc, title: str) -> tk.Label:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=2)
        tk.Label(
            row,
            text=title,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8, "bold"),
            width=7,
            anchor="w",
        ).pack(side="left")
        label = tk.Label(
            row,
            text="-",
            bg=CARD,
            fg=TEXT,
            font=("Consolas", 8),
            anchor="w",
            justify="left",
            wraplength=250,
        )
        label.pack(side="left", fill="x", expand=True)
        return label

    def _detail_buttons(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for button in (
            self.btn_pull,
            self.btn_push,
            self.btn_open_icloud,
            self.btn_open_pc,
        ):
            button.configure(state=state)

    def _on_game_select(self, _event: object | None = None) -> None:
        selected = self.tree.selection()
        if not selected:
            self.selected_key = ""
            self._update_detail_from_selection()
            return
        self.selected_key = selected[0]
        self._update_detail_from_selection()

    def _update_detail_from_selection(self) -> None:
        status = self.tree_ids.get(self.selected_key)
        if status is None:
            self.detail_game.configure(text="No game selected")
            self.detail_meta.configure(
                text="Choose a row in the table to see the save pair."
            )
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
            text=(
                f"{status.title_id}  ·  {status.save_type} save  ·  "
                f"index {status.save_index}"
            )
        )
        self.detail_pill.configure(text=f"{symbol}  {status.state}", bg=bg, fg=fg)
        self.detail_text.configure(text=status.detail)
        self.detail_icloud.configure(
            text=f"{status.icloud_id or 'missing'}\n{_short_path(status.icloud_path)}"
        )
        self.detail_pc.configure(
            text=f"{status.ryujinx_id or 'missing'}\n{_short_path(status.ryujinx_path)}"
        )
        sync = (
            f"Last synced: {local_time(status.last_sync_utc)}"
            f"  ·  {_human_direction(status.direction)}"
            if status.last_sync_utc
            else "Not synced yet. The first check will record a baseline."
        )
        self.detail_sync.configure(text=sync)
        self._detail_buttons(
            status.paired and not self.ryujinx_running and self.busy_label is None
        )

    # ---------------------------------------------------------------- backups

    def _build_backups(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["backups"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        header = tk.Frame(page, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 14))
        tk.Label(
            header,
            text="Backups",
            bg=BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="A save is copied here before it is replaced. Nothing is deleted.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 12))
        make_button(
            actions, "Open backups folder", self.open_backups_folder, "secondary"
        ).pack(side="left")
        make_button(actions, "↻  Refresh", self.refresh_backups, "ghost").pack(
            side="left", padx=(8, 0)
        )
        self.backups_note = tk.Label(
            actions,
            text="",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
        )
        self.backups_note.pack(side="right")

        table_card, table_inner = card(page, padding=0)
        table_card.grid(row=3, column=0, sticky="nsew", padx=26, pady=(0, 20))
        columns = ("when", "kind", "label", "path")
        self.backups_tree = ttk.Treeview(
            table_inner, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "when": "When",
            "kind": "Kind",
            "label": "Game or folder",
            "path": "Location",
        }
        widths = {"when": 130, "kind": 110, "label": 230, "path": 380}
        for column in columns:
            self.backups_tree.heading(column, text=headings[column], anchor="w")
            self.backups_tree.column(
                column,
                width=widths[column],
                minwidth=80,
                stretch=column == "path",
                anchor="w",
            )
        self.backups_tree.tag_configure("odd", background=CARD)
        self.backups_tree.tag_configure("even", background="#fbfcfe")
        scroll = ttk.Scrollbar(
            table_inner, orient="vertical", command=self.backups_tree.yview
        )
        self.backups_tree.configure(yscrollcommand=scroll.set)
        self.backups_tree.pack(
            side="left", fill="both", expand=True, padx=(10, 0), pady=12
        )
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=12)
        self.backups_tree.bind("<Double-1>", lambda _event: self.open_selected_backup())

        info_card, info_inner = card(page, padding=14)
        info_card.grid(row=4, column=0, sticky="ew", padx=26, pady=(0, 20))
        tk.Label(
            info_inner,
            text=(
                "SwitchSync keeps the five newest backups of each game "
                "(configurable in Settings). Renamed headers and duplicate "
                "copies are kept here too. Double-click a row to open it."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=960,
        ).pack(anchor="w")

    def refresh_backups(self) -> None:
        entries = list_backups(self.config)
        self.backups_tree.delete(*self.backups_tree.get_children())
        self.backup_rows = []
        for index, entry in enumerate(entries):
            tag = "even" if index % 2 else "odd"
            row = self.backups_tree.insert(
                "",
                "end",
                values=(entry.when, entry.kind, entry.label, entry.path),
                tags=(tag,),
            )
            self.backup_rows.append(row)
        self.backups_note.configure(
            text=f"{len(entries)} backup folder(s)" if entries else "No backups yet"
        )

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

        header = tk.Frame(page, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 14))
        tk.Label(
            header,
            text="Activity log",
            bg=BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Every check, copy, backup, and error is written here.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        actions = tk.Frame(page, bg=BG)
        actions.grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 12))
        make_button(actions, "↻  Refresh", lambda: self.refresh_log(force=True), "secondary").pack(
            side="left"
        )
        make_button(actions, "Open log file", self.open_log_file, "ghost").pack(
            side="left", padx=(8, 0)
        )
        make_button(actions, "Copy visible", self.copy_log, "ghost").pack(
            side="left", padx=(8, 0)
        )
        self.log_note = tk.Label(
            actions, text="", bg=BG, fg=MUTED, font=(FONT, 9)
        )
        self.log_note.pack(side="right")

        log_card, log_inner = card(page, padding=0)
        log_card.grid(row=2, column=0, sticky="nsew", padx=26, pady=(0, 18))
        self.log_text = tk.Text(
            log_inner,
            bg="#0f172a",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            relief="flat",
            bd=0,
            font=("Consolas", 9),
            wrap="none",
            padx=14,
            pady=12,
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

        header = tk.Frame(body, bg=BG)
        header.pack(fill="x", padx=26, pady=(24, 14))
        tk.Label(
            header,
            text="Settings",
            bg=BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Paths are found automatically when the field is empty.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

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
        self.var_startup = tk.BooleanVar(value=False)
        self.var_background = tk.BooleanVar(value=False)

        folders_card, folders_inner = card(body)
        folders_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            folders_inner,
            "Folders",
            "The iCloud export and the Ryujinx user-data folder.",
        )
        self._folder_row(
            folders_inner,
            "iCloud switchsave",
            self.var_icloud,
            self.browse_icloud,
        )
        self._folder_row(
            folders_inner,
            "Ryujinx data",
            self.var_ryujinx,
            self.browse_ryujinx,
        )
        tk.Label(
            folders_inner,
            text=(
                "When a field is empty, SwitchSync shows the folder it found "
                "by itself. Use Browse to choose a different folder."
            ),
            bg=CARD,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(anchor="w", pady=(0, 8))
        folder_actions = tk.Frame(folders_inner, bg=CARD)
        folder_actions.pack(fill="x", pady=(10, 0))
        make_button(
            folder_actions, "Auto-detect both", self.auto_detect_folders, "secondary"
        ).pack(side="left")
        make_button(
            folder_actions, "Open iCloud folder", self.open_icloud_root, "ghost"
        ).pack(side="left", padx=(8, 0))
        make_button(
            folder_actions, "Open Ryujinx folder", self.open_ryujinx_root, "ghost"
        ).pack(side="left", padx=(8, 0))

        behaviour_card, behaviour_inner = card(body)
        behaviour_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            behaviour_inner,
            "Sync behaviour",
            "Defaults are safe. Change them only when you need to.",
        )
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
            cell.grid(row=row, column=column, sticky="ew", padx=(0, 12), pady=(0, 10))
            tk.Label(
                cell,
                text=label,
                bg=CARD,
                fg=MUTED,
                font=(FONT, 8, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(0, 4))
            entry = make_entry(cell, variable)
            entry.pack(fill="x", ipady=5)

        self._entry_block(
            behaviour_inner,
            "Ryujinx process names",
            self.var_processes,
            "Comma separated. Add the program name when you use another build.",
        )
        self._entry_block(
            behaviour_inner,
            "Only sync these title ids",
            self.var_titles,
            "Comma separated 16-character title ids. Leave empty for every game.",
        )

        service_card, service_inner = card(body)
        service_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            service_inner,
            "Background sync",
            "The watcher runs hidden, checks both sides, and copies only when a save really changed.",
        )
        background_check = ttk.Checkbutton(
            service_inner,
            text="Run background sync now",
            variable=self.var_background,
            command=self.toggle_background,
        )
        background_check.pack(anchor="w", pady=(2, 4))
        self.background_status = tk.Label(
            service_inner,
            text="Checking…",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=900,
        )
        self.background_status.pack(anchor="w")

        startup_card, startup_inner = card(body)
        startup_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            startup_inner,
            "Windows startup",
            "The hidden watcher keeps working when this window is closed.",
        )
        check = ttk.Checkbutton(
            startup_inner,
            text="Start SwitchSync when I sign in to Windows",
            variable=self.var_startup,
            command=self.toggle_startup,
        )
        check.pack(anchor="w", pady=(2, 4))
        self.startup_status = tk.Label(
            startup_inner,
            text="Checking…",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=900,
        )
        self.startup_status.pack(anchor="w")

        save_bar = tk.Frame(body, bg=BG)
        save_bar.pack(fill="x", padx=26, pady=(4, 28))
        make_button(save_bar, "Save settings", self.save_settings, "primary").pack(
            side="left"
        )
        make_button(save_bar, "Reload fields", self._load_settings_into_form, "secondary").pack(
            side="left", padx=(8, 0)
        )
        make_button(save_bar, "Restart background sync", self.restart_service, "ghost").pack(
            side="left", padx=(8, 0)
        )

    def _section_head(self, parent: tk.Misc, title: str, subtitle: str) -> None:
        tk.Label(
            parent,
            text=title,
            bg=CARD,
            fg=TEXT,
            font=(FONT, 12, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            parent,
            text=subtitle,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=920,
        ).pack(anchor="w", pady=(2, 12))

    def _folder_row(
        self,
        parent: tk.Misc,
        label: str,
        variable: tk.StringVar,
        browse: Callable[[], None],
    ) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 8))
        tk.Label(
            row,
            text=label,
            bg=CARD,
            fg=TEXT,
            font=(FONT, 9, "bold"),
            width=17,
            anchor="w",
        ).pack(side="left")
        entry = make_entry(row, variable)
        entry.pack(side="left", fill="x", expand=True, ipady=5)
        browse_button = make_button(row, "Browse", browse, "secondary")
        browse_button.pack(side="left", padx=(8, 0))

    def _entry_block(
        self, parent: tk.Misc, label: str, variable: tk.StringVar, note: str
    ) -> None:
        block = tk.Frame(parent, bg=CARD)
        block.pack(fill="x", pady=(4, 0))
        tk.Label(
            block,
            text=label,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 4))
        entry = make_entry(block, variable)
        entry.pack(fill="x", ipady=5)
        tk.Label(
            block,
            text=note,
            bg=CARD,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(anchor="w", pady=(3, 8))

    def _detected_folders(self) -> tuple[str, str]:
        """The configured paths, or the folders the last scan found."""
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
        self.var_startup.set(self.task_exists_cache)
        self.var_background.set(self.service_running)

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
            "Checking startup",
            task_state,
            lambda state: self._show_startup_state(str(state)),
            quiet=True,
        )

    def _show_startup_state(self, state: str) -> None:
        installed = state not in {"Not installed", "Unknown", ""}
        self.var_startup.set(installed)
        if installed:
            self.startup_status.configure(
                text=f"Installed · Task Scheduler state: {state}"
            )
        else:
            self.startup_status.configure(
                text="Not installed. Turn this on to start syncing at every sign-in."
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
                    raise ValueError(
                        f"{title} is not a 16-character hexadecimal title id."
                    )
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
        try:
            save_config(self.config, self.config_path)
        except OSError as exc:
            messagebox.showerror("SwitchSync", f"Could not save config.json.\n\n{exc}")
            return
        self._set_status("Settings saved.")
        if self.service_running:
            messagebox.showinfo(
                "SwitchSync",
                "Settings saved.\n\nUse Restart background sync so the new "
                "folders and timings are used right away.",
            )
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

        header = tk.Frame(body, bg=BG)
        header.pack(fill="x", padx=26, pady=(24, 14))
        tk.Label(
            header,
            text="Setup & help",
            bg=BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="What SwitchSync does, what it needs, and how to get the phone and PC in step.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        what_card, what_inner = card(body)
        what_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            what_inner,
            "What SwitchSync does",
            "Play on the phone, then on the PC, without copying folders by hand.",
        )
        tk.Label(
            what_inner,
            text=(
                "SwitchSync pairs each save by the game title stored inside it, "
                "not by the numbered folder name. When Ryujinx opens it pulls a "
                "newer iCloud save; while Ryujinx runs it touches nothing; when "
                "Ryujinx closes it pushes a newer PC save back to iCloud. While "
                "both are closed it checks every 15 seconds, so a save from the "
                "phone arrives without opening a game. Every replaced save is "
                "backed up first, and every copy is checked with SHA-256."
            ),
            bg=CARD,
            fg=TEXT,
            font=(FONT, 10),
            anchor="w",
            justify="left",
            wraplength=940,
        ).pack(anchor="w")

        shortcuts_card, shortcuts_inner = card(body)
        shortcuts_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            shortcuts_inner,
            "iPhone shortcuts",
            "Install both in the Shortcuts app. They move the save around a MelonX session.",
        )
        for name, description, url in SHORTCUT_LINKS:
            row = tk.Frame(shortcuts_inner, bg=CARD)
            row.pack(fill="x", pady=(0, 10))
            tk.Label(
                row,
                text=name,
                bg=CARD,
                fg=TEXT,
                font=(FONT, 10, "bold"),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                row,
                text=description,
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                anchor="w",
                justify="left",
                wraplength=880,
            ).pack(anchor="w", pady=(2, 2))
            link = tk.Label(
                row,
                text=url,
                bg=CARD,
                fg=ACCENT,
                font=(FONT, 8, "underline"),
                cursor="hand2",
                anchor="w",
            )
            link.pack(anchor="w")
            link.bind("<Button-1>", lambda _event, target=url: webbrowser.open(target))

        setup_card, setup_inner = card(body)
        setup_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            setup_inner,
            "First-time setup",
            "Three things, in this order.",
        )
        steps = (
            ("1", "iPhone", "Install both shortcuts. In iCloud Drive, make a top-level folder named exactly switchsave (lowercase, no space)."),
            ("2", "Windows", "Install iCloud for Windows with the same Apple ID, turn on iCloud Drive, and choose Always keep on this device for switchsave."),
            ("3", "SwitchSync", "Open Settings, check both folder paths, save, then turn on Start SwitchSync when I sign in."),
        )
        for number, title, text in steps:
            row = tk.Frame(setup_inner, bg=CARD)
            row.pack(fill="x", pady=(0, 8))
            tk.Label(
                row,
                text=number,
                bg=ACCENT_SOFT,
                fg=ACCENT_DARK,
                font=(FONT, 10, "bold"),
                width=3,
                pady=2,
            ).pack(side="left", anchor="n")
            words = tk.Frame(row, bg=CARD)
            words.pack(side="left", fill="x", expand=True, padx=(10, 0))
            tk.Label(
                words,
                text=title,
                bg=CARD,
                fg=TEXT,
                font=(FONT, 9, "bold"),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                words,
                text=text,
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                anchor="w",
                justify="left",
                wraplength=840,
            ).pack(anchor="w")

        notes_card, notes_inner = card(body)
        notes_card.pack(fill="x", padx=26, pady=(0, 12))
        self._section_head(
            notes_inner,
            "Good to know",
            "The rules that keep a save safe.",
        )
        notes = (
            "Only one SwitchSync runs at a time.",
            "A save is copied only when its contents really change; file times only choose which copy wins.",
            "An iCloud file that is still downloading is never written over a real save.",
            "The five newest backups of each game are kept in backups.",
            "Ryujinx must be closed before Get from iPhone, Send to iPhone, or Sync now.",
            "Closing this window does not stop background sync. Use Stop, or turn off startup, to stop it.",
        )
        for note in notes:
            tk.Label(
                notes_inner,
                text=f"•  {note}",
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                anchor="w",
                justify="left",
                wraplength=920,
            ).pack(anchor="w", pady=(0, 4))

        about_card, about_inner = card(body)
        about_card.pack(fill="x", padx=26, pady=(0, 26))
        self._section_head(
            about_inner,
            "About",
            f"SwitchSync {__version__}",
        )
        tk.Label(
            about_inner,
            text=(
                "A local Windows app for Nintendo Switch save files. It keeps "
                "no account and sends no telemetry. The only shared place is "
                "the iCloud Drive folder you already use. Source and releases:"
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(anchor="w")
        repo = tk.Label(
            about_inner,
            text="github.com/MiantsaFanirina/SwitchSync",
            bg=CARD,
            fg=ACCENT,
            font=(FONT, 9, "underline"),
            cursor="hand2",
            anchor="w",
        )
        repo.pack(anchor="w", pady=(4, 0))
        repo.bind(
            "<Button-1>",
            lambda _event: webbrowser.open(
                "https://github.com/MiantsaFanirina/SwitchSync"
            ),
        )

    # ---------------------------------------------------------------- actions

    def _refresh_live(self) -> None:
        self.service_running = single_instance_exists()
        self.ryujinx_running = ryujinx_is_running(self.config.ryujinx_process_names)
        now = time.monotonic()
        if now - self.last_task_check >= 15:
            self.task_exists_cache = task_exists()
            self.last_task_check = now
        self.card_service_value.configure(
            text="Running" if self.service_running else "Stopped",
            fg=GREEN if self.service_running else TEXT,
        )
        if self.service_running:
            sub = "Hidden watcher is active"
            if self.task_exists_cache:
                sub += " · starts at sign-in"
        else:
            sub = (
                "Starts at sign-in"
                if self.task_exists_cache
                else "Manual start only"
            )
        self.card_service_sub.configure(text=sub)
        self.card_ryujinx_value.configure(
            text="Open" if self.ryujinx_running else "Closed",
            fg=AMBER if self.ryujinx_running else TEXT,
        )
        self.card_ryujinx_sub.configure(
            text="Saves are untouched while it runs"
            if self.ryujinx_running
            else "Ready for a game session"
        )
        snapshot = self.snapshot
        if snapshot.error:
            self.card_icloud_value.configure(text="Not found", fg=RED)
            self.card_icloud_sub.configure(text=snapshot.error)
        else:
            self.card_icloud_value.configure(text="Connected", fg=GREEN)
            path = (
                str(snapshot.environment.icloud_switchsave)
                if snapshot.environment
                else "Auto-detected"
            )
            self.card_icloud_sub.configure(text=_short_path(path, 30))
        self.card_games_value.configure(
            text=str(len(snapshot.games)) if not snapshot.error else "-",
            fg=TEXT,
        )
        if snapshot.error:
            self.card_games_sub.configure(text="Folders need attention")
        else:
            newest = max(
                (game.last_sync_utc for game in snapshot.games if game.last_sync_utc),
                default="",
            )
            self.card_games_sub.configure(
                text=(
                    f"Last sync {local_time(newest)}"
                    if newest
                    else "No baseline recorded yet"
                )
            )
        self.btn_start.configure(state="disabled" if self.service_running else "normal")
        self.btn_stop.configure(state="normal" if self.service_running else "disabled")
        self.btn_sync.configure(
            state="disabled" if self.ryujinx_running or self.busy_label else "normal"
        )
        self.btn_check.configure(
            state="disabled" if self.busy_label else "normal"
        )
        self.sidebar_dot.configure(fg=GREEN if self.service_running else FAINT)
        self.sidebar_state.configure(
            text="Syncing in the background" if self.service_running else "Not running"
        )
        if self.busy_label is None:
            self.var_background.set(self.service_running)
        self.background_status.configure(
            text=(
                "Running now"
                + (" · starts at every sign-in" if self.task_exists_cache else "")
                if self.service_running
                else (
                    "Stopped. It will start at the next sign-in."
                    if self.task_exists_cache
                    else "Stopped. Start it here, or install the sign-in task."
                )
            )
        )
        if self.selected_key:
            status = self.tree_ids.get(self.selected_key)
            if status is not None:
                self._detail_buttons(
                    status.paired
                    and not self.ryujinx_running
                    and self.busy_label is None
                )

    def _tick(self) -> None:
        if self.closing:
            return
        try:
            self._refresh_live()
        except Exception:
            pass
        now = time.monotonic()
        if self.current_page == "log" and now - self.last_log_refresh >= 2.5:
            self.refresh_log(force=True)
        if (
            self.current_page == "dashboard"
            and now - self.last_games_refresh >= 60
            and self.busy_label is None
        ):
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
                self._set_status(
                    f"{len(snapshot.games)} game(s) found. Nothing is copied during a check."
                )
        self._fill_tree()
        self._refresh_live()
        self.refresh_log(force=True)

    def _fill_tree(self) -> None:
        previous = self.selected_key
        self.tree.delete(*self.tree.get_children())
        self.tree_ids = {}
        for index, status in enumerate(self.snapshot.games):
            tag = "even" if index % 2 else "odd"
            _, _, symbol = _status_look(status.state)
            self.tree.insert(
                "",
                "end",
                iid=status.identity_key,
                values=(
                    status.game_name,
                    status.icloud_id or "-",
                    status.ryujinx_id or "-",
                    f"{symbol}  {status.state}",
                    local_time(status.last_sync_utc) if status.last_sync_utc else "Never",
                ),
                tags=(tag,),
            )
            self.tree_ids[status.identity_key] = status
        self.games_count.configure(
            text=f"{len(self.snapshot.games)} game(s)"
            if self.snapshot.games
            else "No saves found yet"
        )
        if self.snapshot.games:
            self.games_empty.pack_forget()
        else:
            self.games_empty.pack(side="bottom", pady=18)
        if previous in self.tree_ids:
            self.tree.selection_set(previous)
            self.tree.see(previous)
        elif self.snapshot.games:
            first = self.snapshot.games[0].identity_key
            self.tree.selection_set(first)
            self.selected_key = first
        else:
            self.selected_key = ""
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
        """Run a writing task without a second process editing state.

        The window and the hidden watcher both keep the state file. A manual
        copy pauses the watcher first, then puts it back the way it was.
        """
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
            messagebox.showwarning(
                "SwitchSync",
                "Ryujinx is open. Close it before syncing, so a save is never "
                "copied while the game is writing it.",
            )
            return
        if not messagebox.askyesno(
            "Sync now?",
            "Copy saves in both directions now?\n\n"
            "The newest copy wins and the older copy is backed up first. "
            "Only run this when Ryujinx is closed.",
        ):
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
            messagebox.showinfo(
                "SwitchSync",
                "This save is present on one side only. Use Sync now so the "
                "missing folder can be created safely.",
            )
            return
        if self.ryujinx_running:
            messagebox.showwarning(
                "SwitchSync",
                "Ryujinx is open. Close it before copying a save.",
            )
            return
        verb = (
            "copy the iCloud save onto the PC"
            if direction == "pull"
            else "copy the PC save into iCloud"
        )
        if not messagebox.askyesno(
            "Copy this save?",
            f"{status.game_name}\n\nThis will {verb}. The copy that is replaced "
            "is backed up first.",
        ):
            return

        def copy_task() -> tuple[bool, str, list[str]]:
            from .inventory import load_game_names, pair_saves, scan_saves
            from .discover import resolve_environment

            logger, lines = self._capture_logger()
            environment = resolve_environment(
                self.config.icloud_switchsave, self.config.ryujinx_data
            )
            names = load_game_names(environment.ryujinx_games)
            pairs, _problems = pair_saves(
                scan_saves(environment.icloud_saves, names),
                scan_saves(environment.ryujinx_saves, names),
            )
            pair = next(
                (item for item in pairs if item.identity.key == status.identity_key),
                None,
            )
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
        header.pack(fill="x", padx=18, pady=(16, 8))
        tk.Label(
            header,
            text=title,
            bg=BG,
            fg=TEXT,
            font=(FONT, 14, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="The same messages are written to the activity log.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(anchor="w")
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        text = tk.Text(
            body,
            bg="#0f172a",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            relief="flat",
            bd=0,
            font=("Consolas", 9),
            wrap="word",
            padx=12,
            pady=10,
        )
        scroll = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", "\n".join(lines) if lines else "Nothing needed to be done.")
        text.configure(state="disabled")
        make_button(window, "Close", window.destroy, "primary").pack(
            anchor="e", padx=18, pady=(0, 16)
        )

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
            frame = tk.Frame(toast, bg=TEXT, bd=0, highlightthickness=0)
            frame.pack(fill="both", expand=True)
            tk.Label(
                frame,
                text=message,
                bg=TEXT,
                fg="white",
                font=(FONT, 9),
                padx=16,
                pady=10,
            ).pack()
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
        image = Image.new("RGB", (64, 64), (79, 70, 229))
        return image

    def _start_tray(self) -> None:
        if not _TRAY_AVAILABLE or pystray is None:
            return
        try:
            image = self._icon_image()
        except Exception:
            return
        menu = pystray.Menu(
            pystray.MenuItem(
                "Open / Show", lambda icon, item: self.root.after(0, self._restore_window), default=True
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
            notified = False
            if self.tray_icon is not None:
                try:
                    self.tray_icon.notify(
                        "SwitchSync is still running in the background.",
                        "SwitchSync",
                    )
                    notified = True
                except Exception:
                    pass
            if not notified:
                self._toast("SwitchSync is still running in the background.")
            self.root.withdraw()
        except Exception:
            pass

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
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_close(self) -> None:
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

        # Per-monitor DPI awareness v2 gives crisp rendering at every scale.
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            )
        except Exception:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    root = tk.Tk()
    SwitchSyncApp(root, config, config_path)
    root.mainloop()
    return 0
