"""Reusable UI parts for the SwitchSync window.

Tk's stock widgets look like Tk. These small widgets draw their own surface on
a Canvas, so the app gets rounded corners, real hover and focus states, and one
consistent type scale without adding a UI dependency.

Everything is measured through :mod:`switchsync.theme`, so the same widget is
correct at 100%, 125%, 150% and 200% Windows scaling.
"""

from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable

from . import icons, theme
from .theme import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_PRESSED,
    ACCENT_SOFT,
    ACCENT_TEXT,
    BG,
    BG_SOFT,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_ALT,
    CARD_HOVER,
    FAINT,
    GREEN,
    GREEN_SOFT,
    MUTED,
    RED,
    RED_SOFT,
    SECONDARY,
    TEXT,
)

_FONT_CACHE: dict[tuple, object] = {}


def measure(text: str, font: tuple) -> int:
    key = font
    holder = _FONT_CACHE.get(key)
    if holder is None:
        holder = tkfont.Font(font=font)
        _FONT_CACHE[key] = holder
    return holder.measure(text)


def text_width(text: str, size: float = 10, weight: str = "normal") -> int:
    return measure(text, theme.font(size, weight))


def icon_width(name: str, size: float) -> int:
    char = icons.glyph(name)
    if not char:
        return 0
    return measure(char, theme.icon(size))


def draw_round_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    fill: str,
    outline: str = "",
    width: int = 0,
    tags: str | tuple = "card",
) -> int:
    points = theme.rounded_points(x1, y1, x2, y2, radius)
    return canvas.create_polygon(
        points,
        fill=fill,
        outline=outline or fill,
        width=width,
        joinstyle="round",
        tags=tags,
    )


def bind_recursive(widget: tk.Misc, sequence: str, callback) -> None:
    widget.bind(sequence, callback)
    for child in widget.winfo_children():
        bind_recursive(child, sequence, callback)


# ------------------------------------------------------------------- surfaces


class Card(tk.Frame):
    """A rounded panel with a hairline border and a body frame.

    ``body`` is the frame to fill. The border is painted on a Canvas behind the
    body, so a card can grow with its content and still keep its corners.
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        fill: str = CARD,
        border: str = BORDER,
        radius: float = theme.RADIUS_LG,
        padding: int = theme.SPACE_LG,
        bg: str | None = None,
        border_width: int = 1,
    ) -> None:
        parent_bg = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=parent_bg, bd=0, highlightthickness=0)
        self.fill = fill
        self.border = border
        self.radius = radius
        self.padding = padding
        self.border_width = border_width
        self._canvas = tk.Canvas(
            self, bg=parent_bg, highlightthickness=0, bd=0, takefocus=False
        )
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.body.pack(
            fill="both",
            expand=True,
            padx=theme.px(padding),
            pady=theme.px(padding),
        )
        self.bind("<Configure>", self._redraw)
        self._redraw()

    def _redraw(self, _event: object = None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        self._canvas.delete("card")
        self._canvas.configure(bg=_bg_of(self))
        radius = theme.px(self.radius)
        bw = max(1, theme.px(self.border_width))
        # Fill the whole card surface.
        draw_round_rect(
            self._canvas,
            0,
            0,
            width,
            height,
            radius,
            self.fill,
            "",
            0,
        )
        # Border outline pinned to the outermost pixel rows/columns so no side
        # (especially the bottom) gets half-clipped by the canvas edge.
        draw_round_rect(
            self._canvas,
            0,
            0,
            width - 1,
            height - 1,
            radius,
            "",
            self.border,
            bw,
        )

    def set_fill(self, fill: str, border: str | None = None) -> None:
        self.fill = fill
        self.border = border or self.border
        self.body.configure(bg=fill)
        self._redraw()

    def set_border(self, border: str, width: int = 1) -> None:
        self.border = border
        self.border_width = width
        self._redraw()


class SectionHeader(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        subtitle: str = "",
        *,
        bg: str | None = None,
        icon: str = "",
        trailing: Callable[[tk.Frame], None] | None = None,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base)
        left = tk.Frame(self, bg=base)
        left.pack(side="left", fill="x", expand=True)
        title_row = tk.Frame(left, bg=base)
        title_row.pack(anchor="w", fill="x")
        if icon and icons.available():
            tk.Label(
                title_row,
                text=icons.glyph(icon),
                bg=base,
                fg=ACCENT_TEXT,
                font=theme.icon(11),
            ).pack(side="left", padx=(0, theme.px(7)))
        tk.Label(
            title_row,
            text=title,
            bg=base,
            fg=TEXT,
            font=theme.font(12, "bold"),
            anchor="w",
        ).pack(side="left")
        if subtitle:
            tk.Label(
                left,
                text=subtitle,
                bg=base,
                fg=MUTED,
                font=theme.font(9.5),
                anchor="w",
                justify="left",
                wraplength=theme.px(760),
            ).pack(anchor="w", pady=(theme.px(3), 0))
        if trailing is not None:
            holder = tk.Frame(self, bg=base)
            holder.pack(side="right", padx=(theme.px(12), 0))
            trailing(holder)


def hline(parent: tk.Misc, bg: str = BORDER, pad_y: int = 0) -> tk.Frame:
    line = tk.Frame(parent, bg=bg, height=max(1, theme.px(1)))
    line.pack(fill="x", pady=theme.px(pad_y))
    return line


def _fit_wrap(widget: tk.Label, cap: int) -> None:
    """Keep a paragraph inside its column when the window gets narrow.

    This listens to the window and the widget's <Map>, never to the parent's
    <Configure>. Changing wraplength changes the label's requested size, which
    changes the parent width; listening to the parent would feed that change
    back into wraplength and loop forever.
    """

    def apply(_event: object = None) -> None:
        if not widget.winfo_exists() or not widget.winfo_ismapped():
            return
        try:
            master_width = int(widget.master.winfo_width())
            if master_width <= 1:
                return
            available = max(theme.px(120), master_width - theme.px(6))
            target = min(cap, available)
            current = int(widget.cget("wraplength") or 0)
            if abs(current - target) > 2:
                widget.configure(wraplength=target)
        except Exception:
            pass

    def on_map(_event: object = None) -> None:
        try:
            widget.after_idle(apply)
        except Exception:
            pass

    top = widget.winfo_toplevel()

    def on_window_resize(event: tk.Event) -> None:
        # A toplevel is in every child's bind tags, so its binding sees all
        # child <Configure> events too. Act only on the window's own resize.
        if str(event.widget) != str(top):
            return
        apply()

    try:
        widget.bind("<Map>", on_map, add="+")
        top.bind("<Configure>", on_window_resize, add="+")
    except Exception:
        pass


def label(
    parent: tk.Misc,
    text: str,
    *,
    size: float = 10,
    weight: str = "normal",
    color: str = TEXT,
    bg: str | None = None,
    anchor: str = "w",
    justify: str = "left",
    wrap: int = 0,
    display: bool = False,
) -> tk.Label:
    widget = tk.Label(
        parent,
        text=text,
        bg=bg if bg is not None else _bg_of(parent),
        fg=color,
        font=theme.font(size, weight, display=display),
        anchor=anchor,
        justify=justify,
        wraplength=theme.px(wrap) if wrap else 0,
    )
    if wrap:
        _fit_wrap(widget, theme.px(wrap))
    return widget


def muted(
    parent: tk.Misc,
    text: str,
    *,
    size: float = 9.5,
    bg: str | None = None,
    wrap: int = 0,
    justify: str = "left",
) -> tk.Label:
    return label(
        parent,
        text,
        size=size,
        color=MUTED,
        bg=bg,
        wrap=wrap,
        justify=justify,
    )


def _bg_of(widget: tk.Misc) -> str:
    try:
        return str(widget.cget("bg"))
    except Exception:
        return BG


# -------------------------------------------------------------------- buttons

_KINDS = {
    "primary": (ACCENT, ACCENT, "#0B0C12", ACCENT_HOVER, ACCENT_HOVER, ACCENT_PRESSED),
    "secondary": (CARD_ALT, BORDER, TEXT, CARD_HOVER, BORDER_STRONG, CARD_HOVER),
    "ghost": (None, None, SECONDARY, CARD_ALT, None, CARD_HOVER),
    "outline": (None, BORDER, SECONDARY, CARD_ALT, BORDER_STRONG, CARD_HOVER),
    "danger": (RED_SOFT, "#46212A", RED, "#3A1A21", "#5A2732", "#3A1A21"),
    "success": (GREEN_SOFT, "#1C4030", GREEN, "#17392B", "#265340", "#17392B"),
    "chip": (CARD, BORDER, MUTED, CARD_ALT, BORDER_STRONG, CARD_ALT),
    "chip-on": (ACCENT_SOFT, "#33407A", ACCENT_TEXT, "#212A52", "#45539A", "#212A52"),
    "nav": (None, None, SECONDARY, CARD_ALT, None, CARD_HOVER),
    "icon": (None, None, MUTED, CARD_ALT, None, CARD_HOVER),
}


class Button(tk.Canvas):
    """A rounded button with a real pressed state and keyboard support."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        command: Callable[[], None] | None = None,
        kind: str = "secondary",
        *,
        icon: str = "",
        icon_size: float = 10.5,
        height: int = 36,
        width: int | None = None,
        radius: float = theme.RADIUS_SM,
        size: float = 10,
        weight: str = "bold",
        icon_only: bool = False,
        padx: int = theme.SPACE_LG,
        bg: str | None = None,
        tooltip: str = "",
        accent_icon: bool = False,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        self._kind = kind if kind in _KINDS else "secondary"
        self._parent_bg = base
        self._text = text
        self._icon = icon
        self._icon_size = icon_size
        self._radius = radius
        self._size = size
        self._weight = weight
        self._icon_only = icon_only
        self._padx = padx
        self._command = command
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._focus = False
        self._accent_icon = accent_icon
        self._fixed_width = width
        self._height_logical = height

        natural = self._natural_width()
        super().__init__(
            parent,
            width=natural,
            height=theme.px(height),
            bg=base,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=True,
        )
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<space>", self._on_key)
        self.bind("<Return>", self._on_key)
        if tooltip:
            Tooltip(self, tooltip)
        self._draw()

    # ------------------------------------------------------------------ size

    def _natural_width(self) -> int:
        if self._icon_only:
            return theme.px(self._height_logical)
        if self._fixed_width is not None:
            return theme.px(self._fixed_width)
        width = theme.px(self._padx) * 2
        if self._icon and icons.available():
            width += icon_width(self._icon, self._icon_size) + theme.px(7)
        width += text_width(self._text, self._size, self._weight)
        return max(theme.px(64), width)

    def _current_width(self) -> int:
        actual = self.winfo_width()
        if actual > 1:
            return actual
        return max(1, int(self.cget("width")))

    # ------------------------------------------------------------------ draw

    def _palette(self) -> tuple[str, str, str, str, str, str]:
        return _KINDS.get(self._kind, _KINDS["secondary"])

    def _draw(self) -> None:
        self.delete("all")
        width = self._current_width()
        height = max(1, self.winfo_height() or theme.px(self._height_logical))
        fill, border, fg, hover_fill, hover_border, press_fill = self._palette()
        fill = fill or self._parent_bg
        border = border or fill
        radius = theme.px(self._radius)
        bw = max(1, theme.px(1))
        if not self._enabled:
            fill = CARD if self._kind not in {"ghost", "outline", "icon"} else self._parent_bg
            border = BORDER if self._kind not in {"ghost", "outline", "icon"} else fill
            fg = FAINT
        elif self._pressed:
            fill, border = press_fill, press_fill
        elif self._hover:
            fill = hover_fill or fill
            border = hover_border or border
        fill = fill or self._parent_bg
        border = border or fill
        # Full surface fill; border outline pinned to the outermost pixel
        # rows/columns so no side (especially the bottom) is half-clipped.
        draw_round_rect(self, 0, 0, width, height, radius, fill, "", 0)
        draw_round_rect(self, 0, 0, width - 1, height - 1, radius, "", border, bw)
        if self._focus:
            draw_round_rect(
                self,
                1.5,
                1.5,
                width - 1.5,
                height - 1.5,
                max(0, radius - 1),
                "",
                ACCENT,
                max(1, theme.px(1)),
            )
        if not self._enabled:
            fg = FAINT
        icon_char = icons.glyph(self._icon) if self._icon else ""
        icon_px = icon_width(self._icon, self._icon_size) if icon_char else 0
        if self._icon_only:
            if icon_char:
                self.create_text(
                    width / 2,
                    height / 2,
                    text=icon_char,
                    fill=fg,
                    font=theme.icon(self._icon_size),
                )
            return
        text_px = text_width(self._text, self._size, self._weight) if self._text else 0
        gap = theme.px(7) if icon_char and self._text else 0
        total = icon_px + gap + text_px
        x = (width - total) / 2
        if icon_char:
            colour = fg
            if self._accent_icon and self._enabled:
                colour = ACCENT_TEXT if self._kind in {"primary", "chip-on"} else ACCENT
            self.create_text(
                x,
                height / 2,
                text=icon_char,
                fill=colour,
                font=theme.icon(self._icon_size),
                anchor="w",
            )
            x += icon_px + gap
        if self._text:
            self.create_text(
                x,
                height / 2,
                text=self._text,
                fill=fg,
                font=theme.font(self._size, self._weight),
                anchor="w",
            )

    # ----------------------------------------------------------------- events

    def _on_enter(self, _event: object = None) -> None:
        if not self._enabled:
            return
        self._hover = True
        self.configure(cursor="hand2")
        self._draw()

    def _on_leave(self, _event: object = None) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event: object = None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self.focus_set()
        self._draw()

    def _on_release(self, event: tk.Event | None = None) -> None:
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if not was_pressed:
            return
        if event is not None:
            if not (0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()):
                return
        self.invoke()

    def _on_key(self, _event: object = None) -> str:
        if self._enabled:
            self.invoke()
        return "break"

    def _on_focus_in(self, _event: object = None) -> None:
        self._focus = True
        self._draw()

    def _on_focus_out(self, _event: object = None) -> None:
        self._focus = False
        self._draw()

    # ------------------------------------------------------------------- api

    def invoke(self) -> None:
        if self._enabled and self._command is not None:
            self._command()

    def set_enabled(self, enabled: bool) -> None:
        if self._enabled == enabled:
            return
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._hover = False
        self._pressed = False
        self._draw()

    def set_text(self, text: str) -> None:
        self._text = text
        if self._fixed_width is None and not self._icon_only:
            self.configure(width=self._natural_width())
        self._draw()

    def set_icon(self, icon: str) -> None:
        self._icon = icon
        if self._fixed_width is None and not self._icon_only:
            self.configure(width=self._natural_width())
        self._draw()

    def set_kind(self, kind: str) -> None:
        self._kind = kind if kind in _KINDS else "secondary"
        self._draw()


class IconButton(Button):
    def __init__(
        self,
        parent: tk.Misc,
        icon: str,
        command: Callable[[], None] | None = None,
        *,
        kind: str = "icon",
        size: int = 32,
        icon_size: float = 10.5,
        tooltip: str = "",
        bg: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            "",
            command,
            kind,
            icon=icon,
            icon_size=icon_size,
            height=size,
            width=size,
            icon_only=True,
            padx=0,
            bg=bg,
            tooltip=tooltip,
        )


class LinkButton(tk.Label):
    """A quiet text link with hover colour and an external-link icon."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        *,
        icon: str = "",
        bg: str | None = None,
        color: str = ACCENT_TEXT,
        size: float = 9.5,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        shown = text
        if icon and icons.available():
            shown = text + "  " + icons.glyph(icon)
        super().__init__(
            parent,
            text=shown,
            bg=base,
            fg=color,
            font=theme.font(size, "normal"),
            cursor="hand2",
            anchor="w",
        )
        self._base = color
        self.bind("<Button-1>", lambda _e: command())
        self.bind("<Enter>", lambda _e: self.configure(fg=ACCENT_HOVER))
        self.bind("<Leave>", lambda _e: self.configure(fg=self._base))


# ----------------------------------------------------------------------- pills


class Pill(tk.Canvas):
    """A compact rounded status label with a coloured dot or icon."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        *,
        fg: str = MUTED,
        fill: str = CARD_ALT,
        border: str = "",
        dot: str = "",
        icon: str = "",
        size: float = 8.5,
        height: int = 22,
        padx: int = 9,
        bg: str | None = None,
        bold: bool = True,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        self._text = text
        self._fg = fg
        self._fill = fill
        self._border = border
        self._dot = dot
        self._icon = icon
        self._size = size
        self._height = height
        self._padx = padx
        self._bold = bold
        super().__init__(
            parent,
            width=self._natural_width(),
            height=theme.px(height),
            bg=base,
            highlightthickness=0,
            bd=0,
            takefocus=False,
        )
        self.bind("<Configure>", lambda _e: self._draw())
        self._draw()

    def _natural_width(self) -> int:
        width = theme.px(self._padx) * 2 + text_width(
            self._text, self._size, "bold" if self._bold else "normal"
        )
        if self._dot:
            width += theme.px(11)
        if self._icon and icons.available():
            width += icon_width(self._icon, self._size + 0.5) + theme.px(6)
        return max(theme.px(28), width)

    def _draw(self) -> None:
        self.delete("all")
        width = self.winfo_width() or self._natural_width()
        height = self.winfo_height() or theme.px(self._height)
        radius = height / 2
        bw = max(1, theme.px(1))
        fill = self._fill
        border = self._border or self._fill
        draw_round_rect(self, 0, 0, width, height, radius, fill, "", 0)
        draw_round_rect(self, 0, 0, width - 1, height - 1, radius, "", border, bw)
        x = theme.px(self._padx)
        if self._dot:
            r = theme.px(2.5)
            cy = height / 2
            self.create_oval(
                x,
                cy - r,
                x + r * 2,
                cy + r,
                fill=self._dot,
                outline=self._dot,
            )
            x += theme.px(11)
        if self._icon and icons.available():
            self.create_text(
                x,
                height / 2,
                text=icons.glyph(self._icon),
                fill=self._fg,
                font=theme.icon(self._size + 0.5),
                anchor="w",
            )
            x += icon_width(self._icon, self._size + 0.5) + theme.px(6)
        self.create_text(
            x,
            height / 2,
            text=self._text,
            fill=self._fg,
            font=theme.font(
                self._size, "bold" if self._bold else "normal"
            ),
            anchor="w",
        )

    def set(self, text: str, *, fg: str | None = None, fill: str | None = None,
            dot: str | None = None, icon: str | None = None) -> None:
        self._text = text
        if fg is not None:
            self._fg = fg
        if fill is not None:
            self._fill = fill
        if dot is not None:
            self._dot = dot
        if icon is not None:
            self._icon = icon
        self.configure(width=self._natural_width())
        self._draw()


# ---------------------------------------------------------------------- inputs


class TextInput(tk.Frame):
    """A rounded field with a placeholder, optional icon, and focus ring."""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.StringVar,
        *,
        placeholder: str = "",
        icon: str = "",
        width: int = 20,
        height: int = 36,
        size: float = 10,
        show: str | None = None,
        bg: str | None = None,
        fill: str = CARD,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base, bd=0, highlightthickness=0)
        self.configure(
            width=theme.px(max(80, int(width * 7.4))),
            height=theme.px(height),
        )
        self.pack_propagate(False)
        self._base = base
        self._fill = fill
        self._focused = False
        self._hover = False
        self._icon = icon
        self._canvas = tk.Canvas(
            self, bg=base, highlightthickness=0, bd=0, takefocus=False
        )
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.entry = tk.Entry(
            self,
            textvariable=variable,
            bg=fill,
            fg=TEXT,
            insertbackground=ACCENT,
            selectbackground=ACCENT_SOFT,
            selectforeground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=theme.font(size),
            show=show,
        )
        self._left = theme.px(12)
        if icon and icons.available():
            self._left += icon_width(icon, 10.5) + theme.px(7)
        self.entry.pack(
            fill="both",
            expand=True,
            padx=(self._left, theme.px(12)),
            pady=theme.px(2),
        )
        self.hint = tk.Label(
            self,
            text=placeholder,
            bg=fill,
            fg=FAINT,
            font=theme.font(size),
            anchor="w",
            cursor="xterm",
        )
        self.hint.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<Enter>", lambda _e: self._set_hover(True))
        self.entry.bind("<Leave>", lambda _e: self._set_hover(False))
        variable.trace_add("write", lambda *_: self._refresh_hint())
        self.bind("<Configure>", self._draw)
        self._draw()
        self._refresh_hint()

    def _set_hover(self, value: bool) -> None:
        if self._hover != value:
            self._hover = value
            self._draw()

    def _draw(self, _event: object = None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        self._canvas.delete("all")
        if self._focused:
            border = ACCENT
            outline_w = max(1, theme.px(1))
        elif self._hover:
            border = BORDER_STRONG
            outline_w = max(1, theme.px(1))
        else:
            border = BORDER
            outline_w = max(1, theme.px(1))
        radius = theme.px(theme.RADIUS_SM)
        bw = max(1, theme.px(1))
        self._canvas.delete("all")
        # Full surface fill; border outline pinned to the outermost pixel
        # rows/columns so no side (especially the bottom) is half-clipped.
        draw_round_rect(self._canvas, 0, 0, width, height, radius, self._fill, "", 0)
        draw_round_rect(self._canvas, 0, 0, width - 1, height - 1, radius, "", border, bw)
        if self._icon and icons.available():
            self._canvas.create_text(
                theme.px(12),
                height / 2,
                text=icons.glyph(self._icon),
                fill=ACCENT if self._focused else MUTED,
                font=theme.icon(10.5),
                anchor="w",
            )

    def _on_focus_in(self, _event: object = None) -> None:
        self._focused = True
        self._draw()
        self._refresh_hint()

    def _on_focus_out(self, _event: object = None) -> None:
        self._focused = False
        self._draw()
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        if not self.hint.winfo_exists():
            return
        if self.entry.get():
            self.hint.place_forget()
        elif not self._focused:
            self.hint.place(
                x=self._left,
                rely=0.5,
                anchor="w",
            )
        else:
            self.hint.place_forget()


class NumberInput(tk.Frame):
    """A numeric field with stepper controls. Stores value as text in `variable`."""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.StringVar,
        *,
        minimum: float = 0,
        maximum: float = 999999,
        step: float = 1,
        integer: bool = False,
        suffix: str = "",
        width: int = 10,
        height: int = 34,
        bg: str | None = None,
        fill: str = CARD,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base, bd=0, highlightthickness=0)
        self.variable = variable
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.integer = integer
        self.suffix = suffix
        self._base = base
        self._fill = fill
        self._focused = False
        self._hover = False
        self.configure(width=theme.px(max(92, int(width * 7.4))), height=theme.px(height))
        self.pack_propagate(False)

        self._canvas = tk.Canvas(self, bg=base, highlightthickness=0, bd=0, takefocus=False)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)

        inner = tk.Frame(self, bg=fill)
        inner.pack(fill="both", expand=True, padx=theme.px(1), pady=theme.px(1))

        self.entry = tk.Entry(
            inner,
            textvariable=variable,
            bg=fill,
            fg=TEXT,
            insertbackground=ACCENT,
            selectbackground=ACCENT_SOFT,
            selectforeground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=theme.font(10),
            justify="left",
        )
        self.entry.pack(side="left", fill="both", expand=True, padx=(theme.px(10), 0))

        if suffix:
            tk.Label(inner, text=suffix, bg=fill, fg=FAINT, font=theme.font(8.5)).pack(
                side="left", padx=(0, theme.px(4))
            )

        controls = tk.Frame(inner, bg=fill)
        controls.pack(side="right", padx=(theme.px(4), theme.px(4)), pady=theme.px(4))
        self.btn_up = self._step_button(controls, "chevron-up", lambda: self._bump(self.step))
        self.btn_up.pack(side="top")
        self.btn_down = self._step_button(controls, "chevron-down", lambda: self._bump(-self.step))
        self.btn_down.pack(side="top", pady=(theme.px(2), 0))

        for widget in (self.entry, inner, controls):
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", self._maybe_leave)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<MouseWheel>", self._on_wheel)
        self.entry.bind("<Up>", lambda _e: (self._bump(self.step), "break")[1])
        self.entry.bind("<Down>", lambda _e: (self._bump(-self.step), "break")[1])
        self.bind("<Configure>", self._draw)
        self._draw()

    def _step_button(self, parent: tk.Misc, icon_name: str, command: Callable[[], None]) -> tk.Canvas:
        size = theme.px(14)
        c = tk.Canvas(parent, width=size, height=size, bg=self._fill, highlightthickness=0, bd=0, cursor="hand2")
        glyph = icons.glyph(icon_name) if icons.available() else ("+" if "up" in icon_name else "-")
        item = c.create_text(size / 2, size / 2, text=glyph, fill=MUTED, font=theme.icon(8))

        def on_enter(_e=None):
            c.itemconfigure(item, fill=TEXT)
        def on_leave(_e=None):
            c.itemconfigure(item, fill=MUTED)
        def on_click(_e=None):
            self.entry.focus_set()
            command()
        c.bind("<Enter>", on_enter)
        c.bind("<Leave>", on_leave)
        c.bind("<Button-1>", on_click)
        return c

    def _maybe_leave(self, _event=None) -> None:
        # keep hover if pointer is still inside widget bounds
        x = self.winfo_pointerx() - self.winfo_rootx()
        y = self.winfo_pointery() - self.winfo_rooty()
        inside = 0 <= x <= self.winfo_width() and 0 <= y <= self.winfo_height()
        self._set_hover(inside)

    def _set_hover(self, value: bool) -> None:
        if self._hover != value:
            self._hover = value
            self._draw()

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._normalize()
        self._draw()

    def _on_wheel(self, event) -> str:
        if not self._focused:
            return ""
        delta = event.delta if hasattr(event, "delta") else 0
        if delta > 0:
            self._bump(self.step)
        elif delta < 0:
            self._bump(-self.step)
        return "break"

    def _parse(self) -> float | None:
        raw = self.variable.get().strip().replace(",", ".")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _format(self, value: float) -> str:
        value = max(self.minimum, min(self.maximum, value))
        if self.integer:
            return str(int(round(value)))
        # keep compact formatting
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return text or "0"

    def _normalize(self) -> None:
        value = self._parse()
        if value is None:
            return
        self.variable.set(self._format(value))

    def _bump(self, delta: float) -> None:
        value = self._parse()
        if value is None:
            value = self.minimum
        self.variable.set(self._format(value + delta))

    def _draw(self, _event=None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        radius = theme.px(theme.RADIUS_SM)
        bw = max(1, theme.px(1))
        self._canvas.delete("all")
        border = ACCENT if self._focused else (BORDER_STRONG if self._hover else BORDER)
        draw_round_rect(self._canvas, 0, 0, width, height, radius, self._fill, "", 0)
        draw_round_rect(self._canvas, 0, 0, width - 1, height - 1, radius, "", border, bw)


class SearchField(TextInput):
    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.StringVar,
        placeholder: str = "Search games",
        *,
        width: int = 21,
        height: int = 34,
    ) -> None:
        super().__init__(
            parent,
            variable,
            placeholder=placeholder,
            icon="search",
            width=width,
            height=height,
        )


class Toggle(tk.Canvas):
    """A Fluent-style switch. Space toggles it when focused."""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        *,
        bg: str | None = None,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        self.variable = variable
        self.command = command
        self._hover = False
        self._focus = False
        self._enabled = True
        self._busy = False
        self._busy_phase = 0
        self._busy_after: str | None = None
        self._syncing = False
        self._position = 1.0 if variable.get() else 0.0
        variable.trace_add("write", self._on_variable)
        super().__init__(
            parent,
            width=theme.px(44),
            height=theme.px(22),
            bg=base,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=True,
        )
        self.bind("<Button-1>", self._click)
        self.bind("<space>", self._key)
        self.bind("<Return>", self._key)
        self.bind("<Enter>", lambda _e: self._hovering(True))
        self.bind("<Leave>", lambda _e: self._hovering(False))
        self.bind("<FocusIn>", lambda _e: self._focusing(True))
        self.bind("<FocusOut>", lambda _e: self._focusing(False))
        self.bind("<Configure>", lambda _e: self._draw())
        self._draw()

    def _hovering(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def _focusing(self, value: bool) -> None:
        self._focus = value
        self._draw()

    def _click(self, _event: object = None) -> None:
        if not self._enabled or self._busy:
            return
        self.focus_set()
        self._set(not self.variable.get())

    def _key(self, _event: object = None) -> str:
        if self._enabled and not self._busy:
            self._set(not self.variable.get())
        return "break"

    def _on_variable(self, *_args) -> None:
        if self._syncing:
            return
        target = 1.0 if self.variable.get() else 0.0
        if abs(self._position - target) > 0.001:
            self._position = target
            self._draw()

    def _set(self, value: bool) -> None:
        self._syncing = True
        try:
            self.variable.set(value)
        finally:
            self._syncing = False
        target = 1.0 if value else 0.0
        self._animate(target)
        if self.command is not None:
            self.command()

    def _animate(self, target: float) -> None:
        step = 0.2 if target > self._position else -0.2
        self._position = max(0.0, min(1.0, self._position + step))
        self._draw()
        if abs(self._position - target) > 0.001:
            self.after(10, lambda: self._animate(target))

    def set(self, value: bool) -> None:
        if bool(self.variable.get()) != bool(value):
            self._syncing = True
            try:
                self.variable.set(bool(value))
            finally:
                self._syncing = False
            self._position = 1.0 if value else 0.0
            self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled and not self._busy else "arrow")
        self._draw()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy_after is not None:
            try:
                self.after_cancel(self._busy_after)
            except Exception:
                pass
            self._busy_after = None
        self.configure(cursor="arrow" if self._busy or not self._enabled else "hand2")
        if self._busy:
            self._tick_busy()
        else:
            self._draw()

    def _tick_busy(self) -> None:
        if not self._busy:
            return
        self._busy_phase = (self._busy_phase + 1) % 24
        self._draw()
        self._busy_after = self.after(45, self._tick_busy)

    def _draw(self) -> None:
        self.delete("all")
        width = self.winfo_width() or theme.px(44)
        height = self.winfo_height() or theme.px(22)
        on = self._position > 0.5
        if not self._enabled:
            border = BORDER
            fill = CARD_ALT if on else "transparent"
            knob = FAINT
        elif on:
            fill = ACCENT_HOVER if self._hover else ACCENT
            border = fill
            knob = "#FFFFFF"
        else:
            fill = "transparent"
            border = SECONDARY if self._hover else MUTED
            knob = TEXT if self._hover else SECONDARY

        radius = height / 2
        bw = max(1, theme.px(1))
        track_fill = "" if fill == "transparent" else fill
        # Full surface fill; border outline pinned to the outermost pixel
        # rows/columns so no side (especially the bottom) is half-clipped.
        draw_round_rect(self, 0, 0, width, height, radius, track_fill, "", 0)
        draw_round_rect(self, 0, 0, width - 1, height - 1, radius, "", border, bw)
        knob_d = height - theme.px(8)
        travel = width - knob_d - theme.px(8)
        x = theme.px(4) + travel * self._position
        y = (height - knob_d) / 2
        self.create_oval(x, y, x + knob_d, y + knob_d, fill=knob, outline="")
        if self._busy:
            # small spinner at the trailing side of the knob
            cx = x + knob_d / 2
            cy = y + knob_d / 2
            r = max(2, knob_d / 2 - theme.px(3))
            a0 = self._busy_phase * 15
            self.create_arc(
                cx - r, cy - r, cx + r, cy + r,
                start=a0, extent=220,
                style="arc", outline=ACCENT if not on else "#FFFFFF",
                width=max(1, theme.px(1)),
            )
        if self._focus:
            draw_round_rect(
                self,
                2.5,
                2.5,
                width - 2.5,
                height - 2.5,
                max(0, height / 2 - 2),
                "",
                ACCENT,
                max(1, theme.px(1)),
            )


class CheckRow(tk.Frame):
    """A labelled switch row: title, optional note, and the switch at the end."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        *,
        note: str = "",
        bg: str | None = None,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base)
        self._hover = False
        words = tk.Frame(self, bg=base)
        words.pack(side="left", fill="x", expand=True)
        self._title = tk.Label(
            words,
            text=title,
            bg=base,
            fg=TEXT,
            font=theme.font(10, "bold"),
            anchor="w",
        )
        self._title.pack(anchor="w")
        self._note = None
        if note:
            self._note = tk.Label(
                words,
                text=note,
                bg=base,
                fg=MUTED,
                font=theme.font(9.5),
                anchor="w",
                justify="left",
                wraplength=theme.px(520),
            )
            self._note.pack(anchor="w", pady=(theme.px(2), 0))
        self.toggle = Toggle(self, variable, command, bg=base)
        self.toggle.pack(side="right", padx=(theme.px(16), 0))
        self._bind_row(self, "<Button-1>", self._toggle_click)
        self._bind_row(self, "<Enter>", self._on_enter)
        self._bind_row(self, "<Leave>", self._on_leave)

    def _bind_row(self, widget: tk.Misc, sequence: str, callback) -> None:
        # The toggle keeps its own click handler, so skip it and its canvas.
        if widget is self.toggle:
            return
        widget.bind(sequence, callback)
        for child in widget.winfo_children():
            self._bind_row(child, sequence, callback)

    def _on_enter(self, _event=None) -> None:
        if not self._hover:
            self._hover = True
            self._title.configure(fg=ACCENT_TEXT)

    def _on_leave(self, _event=None) -> None:
        x = self.winfo_pointerx() - self.winfo_rootx()
        y = self.winfo_pointery() - self.winfo_rooty()
        inside = 0 <= x <= self.winfo_width() and 0 <= y <= self.winfo_height()
        if not inside and self._hover:
            self._hover = False
            self._title.configure(fg=TEXT)

    def _toggle_click(self, event: tk.Event) -> None:
        # let the toggle handle its own click; only toggle when the row/labels are clicked
        if event.widget is self.toggle:
            return
        if str(event.widget).startswith(str(self.toggle)):
            return
        if getattr(self.toggle, '_busy', False) or not getattr(self.toggle, '_enabled', True):
            return
        self.toggle.focus_set()
        self.toggle._set(not self.toggle.variable.get())


# ----------------------------------------------------------------------- scroll


class ScrollArea(tk.Frame):
    """A page scroller whose wheel only listens while the pointer is inside."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        bg: str | None = None,
        padding: int = 0,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base)
        self._base = base
        self.canvas = tk.Canvas(self, bg=base, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview, style="Thin.Vertical.TScrollbar"
        )
        self.inner = tk.Frame(self.canvas, bg=base)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.pack(side="left", fill="both", expand=True)
        # The scrollbar overlays the right edge. Showing or hiding it must
        # never change the canvas width, or the layout can resize in a loop.
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.bind("<Enter>", self._bind_wheel)
        self.bind("<Leave>", self._unbind_wheel)
        self._padding = padding

    def _on_inner(self, _event: object = None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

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

    def to_top(self) -> None:
        self.canvas.yview_moveto(0)


# ------------------------------------------------------------------ empty state


class EmptyState(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        icon: str,
        title: str,
        message: str,
        *,
        action_text: str = "",
        action: Callable[[], None] | None = None,
        bg: str | None = None,
        icon_color: str = ACCENT_TEXT,
        icon_fill: str = ACCENT_SOFT,
    ) -> None:
        base = bg if bg is not None else _bg_of(parent)
        super().__init__(parent, bg=base)
        holder = tk.Frame(self, bg=base)
        holder.pack(expand=True, pady=theme.px(28))
        circle = tk.Canvas(
            holder, width=theme.px(56), height=theme.px(56), bg=base,
            highlightthickness=0, bd=0,
        )
        circle.pack()
        circle.create_oval(
            theme.px(4),
            theme.px(4),
            theme.px(52),
            theme.px(52),
            fill=icon_fill,
            outline="",
        )
        if icons.available():
            circle.create_text(
                theme.px(28),
                theme.px(28),
                text=icons.glyph(icon),
                fill=icon_color,
                font=theme.icon(18),
            )
        tk.Label(
            holder,
            text=title,
            bg=base,
            fg=TEXT,
            font=theme.font(12, "bold"),
        ).pack(pady=(theme.px(14), theme.px(4)))
        self.message = tk.Label(
            holder,
            text=message,
            bg=base,
            fg=MUTED,
            font=theme.font(9.5),
            wraplength=theme.px(430),
            justify="center",
        )
        self.message.pack()
        if action_text and action is not None:
            Button(
                holder,
                action_text,
                action,
                "secondary",
                icon="refresh-cw",
                bg=base,
            ).pack(pady=(theme.px(16), 0))


# -------------------------------------------------------------------- tooltip


class Tooltip:
    def __init__(self, widget: tk.Misc, text: str, delay: int = 480) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after: str | None = None
        self._window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: object = None) -> None:
        self._cancel()
        self._after = self.widget.after(self.delay, self._show)

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except Exception:
                pass
            self._after = None

    def _show(self) -> None:
        if self._window is not None:
            return
        try:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + theme.px(8)
        except Exception:
            return
        window = tk.Toplevel(self.widget)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.configure(bg=BG)
        try:
            window.wm_attributes("-transparentcolor", BG)
        except Exception:
            pass
        frame = tk.Frame(
            window,
            bg=CARD_ALT,
            highlightthickness=1,
            highlightbackground=BORDER_STRONG,
        )
        frame.pack()
        tk.Label(
            frame,
            text=self.text,
            bg=CARD_ALT,
            fg=TEXT,
            font=theme.font(9),
            padx=theme.px(9),
            pady=theme.px(5),
        ).pack()
        width = window.winfo_reqwidth()
        window.geometry(f"+{x - width // 2}+{y}")
        self._window = window

    def _hide(self, _event: object = None) -> None:
        self._cancel()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
            self._window = None


# ---------------------------------------------------------------------- toasts


class ToastManager:
    """Compact confirmations pinned to the top-right corner of the window."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.items: list[tk.Toplevel] = []
        self._sizes: dict[tk.Toplevel, tuple[int, int]] = {}
        try:
            self.root.bind("<Configure>", self._on_root_event, add="+")
            self.root.bind("<Map>", self._on_root_event, add="+")
            self.root.bind("<Unmap>", self._on_root_event, add="+")
        except Exception:
            pass

    def _on_root_event(self, event: tk.Event) -> None:
        # A toplevel is in every child's bind tags. Move only on its own events.
        if str(event.widget) != str(self.root):
            return
        self._reposition()

    def show(
        self,
        message: str,
        *,
        icon: str = "circle-check",
        tone: str = GREEN,
        duration: int = 2600,
    ) -> None:
        if not self.root.winfo_viewable():
            return
        try:
            text_font = theme.font(9.5, "bold")
            text_px = text_width(message, 9.5, "bold")
            width = min(theme.px(390), max(theme.px(236), text_px + theme.px(84)))
            height = theme.px(52)
            window = tk.Toplevel(self.root)
            window.overrideredirect(True)
            window.attributes("-topmost", True)
            window.configure(bg=BG)
            try:
                window.wm_attributes("-transparentcolor", BG)
            except Exception:
                pass
            canvas = tk.Canvas(
                window, width=width, height=height, bg=BG,
                highlightthickness=0, bd=0,
            )
            canvas.pack()

            bw = max(1, theme.px(1))
            radius = theme.px(9)
            # Raised surface with a hairline edge and a faint top highlight.
            draw_round_rect(canvas, 0, 0, width, height, radius, CARD_ALT, "", 0)
            draw_round_rect(
                canvas, 0, 0, width - 1, height - 1, radius, "", BORDER_STRONG, bw
            )
            canvas.create_line(
                radius, bw, width - radius, bw,
                fill=theme.mix(CARD_ALT, "#FFFFFF", 0.10),
            )

            # Tone tile with the state glyph, centered on the left.
            tile = theme.px(26)
            tile_x = theme.px(13)
            tile_y = (height - tile) / 2 - theme.px(2)
            tile_fill = theme.mix(CARD_ALT, tone, 0.16)
            tile_edge = theme.mix(tile_fill, tone, 0.34)
            draw_round_rect(
                canvas, tile_x, tile_y, tile_x + tile, tile_y + tile,
                theme.px(7), tile_fill, tile_edge, bw,
            )
            if icons.available():
                canvas.create_text(
                    tile_x + tile / 2, tile_y + tile / 2 + theme.px(1),
                    text=icons.glyph(icon), fill=tone, font=theme.icon(11),
                )
            else:
                dot = theme.px(4)
                cx = tile_x + tile / 2
                cy = tile_y + tile / 2
                canvas.create_oval(
                    cx - dot / 2, cy - dot / 2, cx + dot / 2, cy + dot / 2,
                    fill=tone, outline="",
                )

            canvas.create_text(
                theme.px(50),
                height / 2 - theme.px(3),
                text=message,
                fill=TEXT,
                font=text_font,
                anchor="w",
                width=width - theme.px(64),
            )

            # Lifetime bar at the bottom edge.
            bar_y = height - theme.px(8)
            bar_w = max(1, theme.px(2))
            bar_left = theme.px(14)
            bar_right = width - theme.px(14)
            canvas.create_line(
                bar_left, bar_y, bar_right, bar_y,
                fill=theme.mix(CARD_ALT, BORDER_STRONG, 0.55),
                width=bar_w, capstyle="round",
            )
            canvas.create_line(
                bar_left, bar_y, bar_right, bar_y,
                fill=tone, width=bar_w, capstyle="round", tags="toast_progress",
            )

            self.items.append(window)
            self._sizes[window] = (width, height)
            self._reposition()
            window.attributes("-alpha", 0.0)
            self._fade(window, 0.0, 1.0)
            self._countdown(
                window, canvas, bar_left, bar_right, bar_y,
                max(1, int(duration)), time.monotonic(),
            )
            window.after(duration, lambda: self._dismiss(window))
        except Exception:
            pass

    def _countdown(
        self,
        window: tk.Toplevel,
        canvas: tk.Canvas,
        left: float,
        right: float,
        y: float,
        duration: int,
        started: float,
    ) -> None:
        try:
            if not window.winfo_exists():
                return
            elapsed = (time.monotonic() - started) * 1000.0
            fraction = max(0.0, 1.0 - elapsed / duration)
            canvas.coords(
                "toast_progress", left, y, left + (right - left) * fraction, y
            )
            if fraction > 0.0:
                window.after(
                    40,
                    lambda: self._countdown(
                        window, canvas, left, right, y, duration, started
                    ),
                )
        except Exception:
            pass

    def _fade(self, window: tk.Toplevel, start: float, end: float, step: int = 0) -> None:
        steps = 8
        try:
            alpha = start + (end - start) * (step / steps)
            window.attributes("-alpha", max(0.0, min(1.0, alpha)))
            if step < steps:
                window.after(14, lambda: self._fade(window, start, end, step + 1))
            elif end <= 0.0:
                window.destroy()
                if window in self.items:
                    self.items.remove(window)
                self._sizes.pop(window, None)
                self._reposition()
        except Exception:
            pass

    def _dismiss(self, window: tk.Toplevel) -> None:
        self._fade(window, 1.0, 0.0)

    def _reposition(self) -> None:
        try:
            if not self.items:
                return
            if self.root.state() == "iconic" or not self.root.winfo_viewable():
                for window in self.items:
                    try:
                        window.withdraw()
                    except Exception:
                        pass
                return
            root_x = self.root.winfo_rootx()
            root_y = self.root.winfo_rooty()
            root_w = self.root.winfo_width()
            margin = theme.px(16)
            # Below the 58 px top bar and its hairline, inside the page area.
            top = root_y + theme.px(58 + 1 + 12)
            offset = 0
            for window in reversed(self.items):
                try:
                    window.deiconify()
                except Exception:
                    pass
                width, height = self._sizes.get(window, (theme.px(300), theme.px(52)))
                x = root_x + root_w - width - margin
                y = top + offset
                window.geometry(f"+{x}+{y}")
                offset += height + theme.px(8)
        except Exception:
            pass

    def clear(self) -> None:
        for window in list(self.items):
            try:
                window.destroy()
            except Exception:
                pass
        self.items.clear()
        self._sizes.clear()


# ------------------------------------------------------------------ busy line


class BusyBar(tk.Canvas):
    """The thin moving accent line shown only while work is running."""

    def __init__(self, parent: tk.Misc, bg: str = BG_SOFT) -> None:
        super().__init__(
            parent, height=max(2, theme.px(2)), bg=bg,
            highlightthickness=0, bd=0,
        )
        self._running = False
        self._position = -0.35
        self._after: str | None = None
        self.bind("<Configure>", lambda _e: self._draw())

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._position = -0.35
        self._tick()

    def stop(self) -> None:
        self._running = False
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except Exception:
                pass
            self._after = None
        self.delete("all")

    def _tick(self) -> None:
        if not self._running:
            return
        self._position += 0.035
        if self._position > 1.0:
            self._position = -0.35
        self._draw()
        self._after = self.after(18, self._tick)

    def _draw(self) -> None:
        self.delete("all")
        if not self._running:
            return
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            return
        bar = max(theme.px(90), int(width * 0.24))
        x = int(self._position * width)
        draw_round_rect(
            self,
            max(0, x),
            0,
            min(width, x + bar),
            height,
            height / 2,
            ACCENT,
            ACCENT,
        )
