"""The game wall: a scrollable grid of cover cards.

A table answers "what is the state". A card answers "which game is this".
Each card shows the SteamGridDB cover, the real game icon, the title, a state
pill, and which side holds the save, so a missing side is visible at a glance.

The grid re-flows to the window width, so it works at 100% to 200% display
scaling and at any window size.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from .status import (
    BOTH_CHANGED,
    DIFFERENT,
    EMPTY,
    ICLOUD_NEWER,
    IN_SYNC,
    ONLY_ICLOUD,
    ONLY_PC,
    PC_NEWER,
    READY,
    WAITING,
    GameStatus,
)
from .theme import (
    ACCENT,
    AMBER,
    AMBER_BG,
    BLUE,
    BLUE_BG,
    BORDER,
    CARD,
    CARD_ALT,
    FAINT,
    FONT,
    GREEN,
    GREEN_BG,
    MUTED,
    RED_BG,
    SLATE_BG,
    SPACE_SM,
    SPACE_XS,
    TEXT,
)

COVER_WIDTH = 132
COVER_HEIGHT = 198
CARD_WIDTH = COVER_WIDTH + SPACE_SM * 2
CARD_PAD = SPACE_SM

_STATE_LOOK = {
    IN_SYNC: (GREEN_BG, GREEN, "In sync"),
    READY: (GREEN_BG, GREEN, "Ready"),
    ICLOUD_NEWER: (AMBER_BG, AMBER, "iCloud newer"),
    PC_NEWER: (AMBER_BG, AMBER, "PC newer"),
    BOTH_CHANGED: (AMBER_BG, AMBER, "Both changed"),
    DIFFERENT: (AMBER_BG, AMBER, "Copies differ"),
    ONLY_ICLOUD: (BLUE_BG, BLUE, "Only iCloud"),
    ONLY_PC: (BLUE_BG, BLUE, "Only PC"),
    WAITING: (SLATE_BG, MUTED, "Waiting"),
    EMPTY: (SLATE_BG, MUTED, "No save data"),
}

SYNCED_STATES = {IN_SYNC, READY}


def state_colours(state: str) -> tuple[str, str]:
    return _STATE_LOOK.get(state, (SLATE_BG, MUTED))[:2]


def state_label(state: str) -> str:
    return _STATE_LOOK.get(state, (SLATE_BG, MUTED, state))[2]


class GameCardGrid(tk.Frame):
    """Scrollable cover grid. Replaces the old games table."""

    def __init__(
        self,
        parent: tk.Misc,
        on_select: Callable[[str], None],
        image_for: Callable[[str], object],
        on_open: Callable[[str], None] | None = None,
        icon_for: Callable[[str], object] | None = None,
        subtitle_for: Callable[[GameStatus], str] | None = None,
    ) -> None:
        super().__init__(parent, bg=CARD)
        self.on_select = on_select
        self.image_for = image_for
        self.icon_for = icon_for
        self.subtitle_for = subtitle_for
        self.on_open = on_open
        self.selected_key = ""
        self._images: dict[str, object] = {}
        self._cards: dict[str, tk.Frame] = {}
        self._games: list[GameStatus] = []
        self._columns = 4

        self.canvas = tk.Canvas(self, bg=CARD, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            width=10,
            bg=CARD,
            troughcolor=CARD,
            activebackground=CARD_ALT,
            relief="flat",
            bd=0,
            highlightthickness=0,
        )
        self.inner = tk.Frame(self.canvas, bg=CARD)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    # ---------------------------------------------------------------- scroll

    def _on_inner(self, _event: object = None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        columns = max(1, event.width // CARD_WIDTH)
        if columns != self._columns:
            self._columns = columns
            self._layout()

    def _bind_wheel(self, _event: object = None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _event: object = None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event: tk.Event) -> None:
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass

    # ----------------------------------------------------------------- cards

    def set_games(self, games: list[GameStatus], selected: str = "") -> None:
        self._games = list(games)
        self.selected_key = selected
        for child in self.inner.winfo_children():
            child.destroy()
        self._cards.clear()
        self._images.clear()
        if not games:
            self._columns = 1
            self._on_inner()
            return
        for game in games:
            self._cards[game.identity_key] = self._make_card(game)
        width = self.canvas.winfo_width()
        self._columns = max(1, width // CARD_WIDTH) if width > 1 else 4
        self._layout()
        self._on_inner()
        self.highlight(self.selected_key)

    def _layout(self) -> None:
        columns = max(1, self._columns)
        for index in range(columns):
            self.inner.grid_columnconfigure(index, weight=1, uniform="cards")
        for index, game in enumerate(self._games):
            card = self._cards.get(game.identity_key)
            if card is None:
                continue
            row, column = divmod(index, columns)
            card.grid(row=row, column=column, padx=SPACE_XS, pady=SPACE_XS, sticky="n")

    def _make_card(self, game: GameStatus) -> tk.Frame:
        card = tk.Frame(
            self.inner,
            bg=CARD_ALT,
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            cursor="hand2",
            takefocus=True,
        )

        cover = tk.Label(card, bg=SLATE_BG, bd=0, highlightthickness=0)
        image = self.image_for(game.game_name)
        if image is not None:
            self._images[game.identity_key] = image
            cover.configure(image=image, width=COVER_WIDTH, height=COVER_HEIGHT)
        else:
            cover.configure(
                text=_initials(game.game_name),
                fg=FAINT,
                font=(FONT, 22, "bold"),
                width=COVER_WIDTH,
                height=COVER_HEIGHT,
            )
        cover.pack(padx=SPACE_SM, pady=(SPACE_SM, SPACE_SM))
        cover.configure(cursor="hand2")

        # Two lines of title, full width, so a long name is not cut in half.
        name = tk.Label(
            card,
            text=_two_lines(game.game_name, 24),
            bg=CARD_ALT,
            fg=TEXT,
            font=(FONT, 9, "bold"),
            anchor="w",
            justify="left",
            height=2,
            wraplength=CARD_WIDTH - SPACE_SM * 2,
            cursor="hand2",
        )
        name.pack(fill="x", padx=SPACE_SM)

        subtitle = ""
        if self.subtitle_for is not None:
            subtitle = self.subtitle_for(game)
        # The line is always reserved, so every card in a row has one height.
        sub = tk.Label(
            card,
            text=subtitle or " ",
            bg=CARD_ALT,
            fg=FAINT,
            font=(FONT, 8),
            anchor="w",
            height=1,
            cursor="hand2",
        )
        sub.pack(fill="x", padx=SPACE_SM)

        status_row = tk.Frame(card, bg=CARD_ALT)
        status_row.pack(fill="x", padx=SPACE_SM, pady=(SPACE_XS, 0))
        icon_image = self.icon_for(game.game_name) if self.icon_for else None
        if icon_image is not None:
            self._images[game.identity_key + ":icon"] = icon_image
            icon = tk.Label(status_row, image=icon_image, bg=CARD_ALT, bd=0)
            icon.pack(side="left", padx=(0, SPACE_XS))
            icon.bind("<Button-1>", lambda _e, key=game.identity_key: self._click(key))
        else:
            icon = None

        pill_bg, pill_fg = state_colours(game.state)
        pill = tk.Label(
            status_row,
            text=state_label(game.state),
            bg=pill_bg,
            fg=pill_fg,
            font=(FONT, 8, "bold"),
            anchor="w",
            padx=6,
            cursor="hand2",
        )
        pill.pack(side="left")

        sides = tk.Label(
            card,
            text=_side_line(game),
            bg=CARD_ALT,
            fg=MUTED if game.paired else BLUE,
            font=(FONT, 8),
            anchor="w",
            cursor="hand2",
        )
        sides.pack(fill="x", padx=SPACE_SM, pady=(SPACE_XS, SPACE_SM))

        widgets = [card, cover, name, sub, status_row, pill, sides]
        if icon is not None:
            widgets.append(icon)
        for widget in widgets:
            widget.bind("<Button-1>", lambda _e, key=game.identity_key: self._click(key))
            if self.on_open is not None:
                widget.bind(
                    "<Double-Button-1>", lambda _e, key=game.identity_key: self._open(key)
                )
        return card

    def _click(self, key: str) -> None:
        self.selected_key = key
        self.highlight(key)
        self.on_select(key)

    def _open(self, key: str) -> None:
        if self.on_open is not None:
            self.on_open(key)

    def highlight(self, key: str) -> None:
        self.selected_key = key
        for card_key, card in self._cards.items():
            card.configure(
                highlightbackground=ACCENT if card_key == key else BORDER,
            )

    def select_first(self) -> str:
        if not self._games:
            return ""
        key = self._games[0].identity_key
        self.highlight(key)
        return key

    def game_keys(self) -> list[str]:
        return [game.identity_key for game in self._games]


def _initials(name: str) -> str:
    words = [word for word in name.replace("-", " ").split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _two_lines(text: str, limit: int) -> str:
    """Break a long title on a word, and cut a third line with an ellipsis."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit + 1)
    if cut < limit // 2:
        cut = limit
    first, rest = text[:cut].rstrip(), text[cut:].strip()
    if len(rest) <= limit:
        return first + "\n" + rest
    cut2 = rest.rfind(" ", 0, limit + 1)
    if cut2 < limit // 2:
        cut2 = limit
    second = rest[:cut2].rstrip()
    if len(rest) > len(second):
        second = second[: limit - 1].rstrip() + "…"
    return first + "\n" + second


def _side_line(game: GameStatus) -> str:
    cloud = "iCloud  ✓" if game.icloud_path else "iCloud  ✕"
    pc = "PC  ✓" if game.ryujinx_path else "PC  ✕"
    return f"{cloud}      {pc}"
