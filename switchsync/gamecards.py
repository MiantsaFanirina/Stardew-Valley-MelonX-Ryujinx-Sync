"""The cover wall: a responsive grid of game cards.

Each card is a rounded surface built from the shared design tokens. The cover
is clipped with rounded corners by the window layer, the state sits on the
cover as a pill, and both devices are shown at the bottom so a one-sided save
is obvious without opening the details panel.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import icons, theme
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
from .widgets import Card, Pill

COVER_WIDTH = 146
COVER_HEIGHT = 206
CARD_WIDTH = COVER_WIDTH + 22
CARD_PAD = theme.SPACE_MD

_STATE_LOOK = {
    IN_SYNC: (theme.GREEN_SOFT, theme.GREEN, "In sync", "check"),
    READY: (theme.GREEN_SOFT, theme.GREEN, "Ready", "check"),
    ICLOUD_NEWER: (theme.AMBER_SOFT, theme.AMBER, "iCloud newer", "cloud-download"),
    PC_NEWER: (theme.AMBER_SOFT, theme.AMBER, "PC newer", "hard-drive"),
    BOTH_CHANGED: (theme.AMBER_SOFT, theme.AMBER, "Both changed", "triangle-alert"),
    DIFFERENT: (theme.AMBER_SOFT, theme.AMBER, "Copies differ", "circle-alert"),
    ONLY_ICLOUD: (theme.BLUE_SOFT, theme.BLUE, "Only iCloud", "cloud"),
    ONLY_PC: (theme.BLUE_SOFT, theme.BLUE, "Only PC", "monitor"),
    WAITING: (theme.CARD_ALT, theme.MUTED, "Waiting", "clock"),
    EMPTY: (theme.CARD_ALT, theme.MUTED, "No save data", "circle-dot"),
}

SYNCED_STATES = {IN_SYNC, READY}


def state_colours(state: str) -> tuple[str, str]:
    return _STATE_LOOK.get(state, (theme.CARD_ALT, theme.MUTED))[:2]


def state_label(state: str) -> str:
    return _STATE_LOOK.get(state, (theme.CARD_ALT, theme.MUTED, state))[2]


def _initials(name: str) -> str:
    words = [word for word in name.replace("-", " ").split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _two_lines(text: str, limit: int) -> str:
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
        super().__init__(parent, bg=theme.CARD)
        self.on_select = on_select
        self.image_for = image_for
        self.icon_for = icon_for
        self.subtitle_for = subtitle_for
        self.on_open = on_open
        self.selected_key = ""
        self._images: dict[str, object] = {}
        self._cards: dict[str, Card] = {}
        self._games: list[GameStatus] = []
        self._columns = 4
        self._grid_columns = 0
        self._canvas_bg = parent.cget("bg")

        self.canvas = tk.Canvas(self, bg=self._canvas_bg, highlightthickness=0, bd=0)
        from tkinter import ttk

        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            style="Thin.Vertical.TScrollbar",
        )
        self.inner = tk.Frame(self.canvas, bg=self._canvas_bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.pack(side="left", fill="both", expand=True)
        # The scrollbar overlays the right edge. Showing or hiding it must
        # never change the canvas width, or the layout can resize in a loop.

        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner(self, _event: object = None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        columns = max(1, event.width // theme.px(CARD_WIDTH))
        if columns != self._columns:
            self._columns = columns
            # Debounce relayout during live resize to avoid visible step-by-step redraw.
            if hasattr(self, "_layout_after") and self._layout_after:
                try:
                    self.after_cancel(self._layout_after)
                except Exception:
                    pass
            self._layout_after = self.after(40, self._layout)

    def _on_scroll(self, first: str, last: str) -> None:
        self.scrollbar.set(first, last)
        if float(first) <= 0.001 and float(last) >= 0.999:
            if self.scrollbar.winfo_manager():
                self.scrollbar.place_forget()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.place(
                relx=1.0, rely=0.0, relheight=1.0,
                x=-theme.px(2), anchor="ne",
            )
            self.scrollbar.lift()

    def _bind_wheel(self, _event: object = None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _event: object = None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event: tk.Event) -> None:
        try:
            self.canvas.yview_scroll(int(-event.delta / 120) * 2, "units")
        except tk.TclError:
            pass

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
        self._columns = max(1, width // theme.px(CARD_WIDTH)) if width > 1 else 4
        self._layout()
        self._on_inner()
        self.highlight(self.selected_key)
        self.canvas.yview_moveto(0)

    def _layout(self) -> None:
        self._layout_after = None
        columns = max(1, self._columns)
        # Reset columns that are not in use, or an old, wider layout keeps
        # reserving space and squeezes the cards that are still shown.
        for index in range(max(columns, self._grid_columns)):
            active = index < columns
            self.inner.grid_columnconfigure(
                index,
                weight=1 if active else 0,
                uniform="cards" if active else "",
                minsize=theme.px(CARD_WIDTH) if active else 0,
            )
        self._grid_columns = columns
        for index, game in enumerate(self._games):
            card = self._cards.get(game.identity_key)
            if card is None:
                continue
            row, column = divmod(index, columns)
            card.grid(
                row=row,
                column=column,
                padx=theme.px(4),
                pady=theme.px(4),
                sticky="n",
            )

    def _make_card(self, game: GameStatus) -> Card:
        card = Card(
            self.inner,
            fill=theme.CARD_ALT,
            border=theme.BORDER,
            radius=theme.RADIUS_LG,
            padding=8,
            bg=self._canvas_bg,
        )
        body = card.body

        image = self.image_for(game.game_name)
        if image is not None:
            self._images[game.identity_key] = image
            cover = tk.Label(body, image=image, bg=theme.CARD_ALT, bd=0, cursor="hand2")
            cover.pack()
        else:
            cover = tk.Canvas(
                body,
                width=theme.px(COVER_WIDTH),
                height=theme.px(COVER_HEIGHT),
                bg=theme.CARD_ALT,
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            cover.pack()
            from .widgets import draw_round_rect

            draw_round_rect(
                cover,
                0,
                0,
                theme.px(COVER_WIDTH),
                theme.px(COVER_HEIGHT),
                theme.px(10),
                theme.BG_SOFT,
                theme.BORDER,
                max(1, theme.px(1)),
            )
            cover.create_text(
                theme.px(COVER_WIDTH) / 2,
                theme.px(COVER_HEIGHT) / 2 - theme.px(10),
                text=_initials(game.game_name),
                fill=theme.SECONDARY,
                font=theme.font(24, "bold", display=True),
            )
            cover.create_text(
                theme.px(COVER_WIDTH) / 2,
                theme.px(COVER_HEIGHT) / 2 + theme.px(24),
                text="No artwork",
                fill=theme.FAINT,
                font=theme.font(8),
            )

        fill, fg, text, _icon_name = _STATE_LOOK.get(
            game.state, (theme.CARD_ALT, theme.MUTED, game.state, "")
        )
        pill = Pill(
            card,
            text,
            fg=fg,
            fill=fill,
            dot=fg,
            size=8,
            height=21,
            bg=theme.CARD_ALT,
        )
        pill.place(x=theme.px(14), y=theme.px(14))

        title = tk.Label(
            body,
            text=_two_lines(game.game_name, 20),
            bg=theme.CARD_ALT,
            fg=theme.TEXT,
            font=theme.font(10, "bold", display=True),
            anchor="w",
            justify="left",
            height=2,
            wraplength=theme.px(COVER_WIDTH - 4),
        )
        title.pack(fill="x", pady=(theme.px(10), 0))

        subtitle = ""
        if self.subtitle_for is not None:
            subtitle = self.subtitle_for(game)
        sub = tk.Label(
            body,
            text=subtitle or "Save profile",
            bg=theme.CARD_ALT,
            fg=theme.MUTED,
            font=theme.font(8),
            anchor="w",
            height=1,
        )
        sub.pack(fill="x", pady=(theme.px(1), 0))

        sides = tk.Frame(body, bg=theme.CARD_ALT)
        sides.pack(fill="x", pady=(theme.px(8), 0))
        self._side(sides, "smartphone", "iPhone", bool(game.icloud_path))
        tk.Frame(sides, bg=theme.CARD_ALT).pack(side="left", fill="x", expand=True)
        self._side(sides, "monitor", "PC", bool(game.ryujinx_path))

        widgets = [card, body, cover, title, sub, sides, pill]
        widgets.extend(sides.winfo_children())
        for widget in widgets:
            self._bind(widget, game.identity_key, card)
        return card

    def _side(self, parent: tk.Misc, icon: str, text: str, present: bool) -> None:
        colour = theme.GREEN if present else theme.FAINT
        glyph = icons.glyph("circle-check" if present else "x")
        row = tk.Frame(parent, bg=theme.CARD_ALT)
        row.pack(side="left")
        if glyph and icons.available():
            tk.Label(
                row, text=glyph, bg=theme.CARD_ALT, fg=colour,
                font=theme.icon(8),
            ).pack(side="left", padx=(0, theme.px(3)))
        tk.Label(
            row,
            text=text,
            bg=theme.CARD_ALT,
            fg=theme.MUTED if present else theme.FAINT,
            font=theme.font(8),
        ).pack(side="left")

    def _bind(self, widget: tk.Misc, key: str, card: Card) -> None:
        widget.bind("<Button-1>", lambda _e, k=key: self._click(k))
        if self.on_open is not None:
            widget.bind("<Double-Button-1>", lambda _e, k=key: self._open(k))
        widget.bind("<Enter>", lambda _e, c=card: self._hover(c, True), add="+")
        widget.bind("<Leave>", lambda _e, c=card: self._hover(c, False), add="+")
        for child in widget.winfo_children():
            self._bind(child, key, card)

    def _hover(self, card: Card, inside: bool) -> None:
        if self._cards.get(self.selected_key) is card:
            return
        if inside:
            card.set_border(theme.BORDER_STRONG)
        else:
            card.after(45, lambda: self._settle_hover(card))

    def _settle_hover(self, card: Card) -> None:
        if self._cards.get(self.selected_key) is card:
            return
        try:
            under = card.winfo_containing(card.winfo_pointerx(), card.winfo_pointery())
        except Exception:
            under = None
        if not _is_descendant(under, card):
            card.set_border(theme.BORDER)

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
            selected = card_key == key
            card.set_border(theme.ACCENT if selected else theme.BORDER, 2 if selected else 1)

    def select_first(self) -> str:
        if not self._games:
            return ""
        key = self._games[0].identity_key
        self.highlight(key)
        return key

    def game_keys(self) -> list[str]:
        return [game.identity_key for game in self._games]


def _is_descendant(widget: tk.Misc | None, ancestor: tk.Misc) -> bool:
    while widget is not None:
        if widget is ancestor:
            return True
        try:
            widget = widget.master
        except Exception:
            return False
    return False
