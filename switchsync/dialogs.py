"""Dark, rounded dialogs that replace the white Windows message boxes.

The rest of the app calls these with the same shape as ``tkinter.messagebox``
(``askyesno`, ``showinfo`` ...), so no feature changes, only the surface.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import icons, theme
from .widgets import Button, draw_round_rect

_DEFAULT_HEADING = {
    "info": "Notice",
    "success": "All set",
    "warning": "Heads up",
    "error": "Something went wrong",
    "question": "One moment",
}

_LOOK = {
    "info": ("info", "info", theme.ACCENT, theme.ACCENT_SOFT),
    "success": ("check", "circle-check", theme.GREEN, theme.GREEN_SOFT),
    "warning": ("warning", "triangle-alert", theme.AMBER, theme.AMBER_SOFT),
    "error": ("error", "circle-alert", theme.RED, theme.RED_SOFT),
    "question": ("question", "circle-question-mark", theme.ACCENT, theme.ACCENT_SOFT),
}


class Dialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Misc | None,
        title: str,
        message: str,
        *,
        kind: str = "info",
        buttons: list[tuple[str, object, str]] | None = None,
        default: object = None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind if kind in _LOOK else "info"
        self.result: object = default
        self._default = default
        self._buttons: list[tuple[str, object, str]] = buttons or [("OK", True, "primary")]
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=theme.BG)
        try:
            self.wm_attributes("-transparentcolor", theme.BG)
        except Exception:
            pass
        try:
            self.transient(parent)
        except Exception:
            pass

        self._canvas = tk.Canvas(
            self, bg=theme.BG, highlightthickness=0, bd=0, takefocus=False
        )
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=theme.CARD, bd=0, highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=theme.px(6), pady=theme.px(6))
        self.bind("<Configure>", self._redraw)

        inner = tk.Frame(self.body, bg=theme.CARD)
        inner.pack(fill="both", expand=True, padx=theme.px(22), pady=theme.px(20))

        head = tk.Frame(inner, bg=theme.CARD)
        head.pack(fill="x")
        accent = _LOOK[self.kind]
        circle = tk.Canvas(
            head,
            width=theme.px(42),
            height=theme.px(42),
            bg=theme.CARD,
            highlightthickness=0,
            bd=0,
        )
        circle.pack(side="left", anchor="n")
        circle.create_oval(
            theme.px(1),
            theme.px(1),
            theme.px(41),
            theme.px(41),
            fill=accent[3],
            outline="",
        )
        if icons.available():
            circle.create_text(
                theme.px(21),
                theme.px(21),
                text=icons.glyph(accent[1]),
                fill=accent[2],
                font=theme.icon(15),
            )
        words = tk.Frame(head, bg=theme.CARD)
        words.pack(side="left", fill="x", expand=True, padx=(theme.px(12), 0))
        tk.Label(
            words,
            text="SwitchSync",
            bg=theme.CARD,
            fg=theme.FAINT,
            font=theme.font(8.5),
            anchor="w",
        ).pack(anchor="w")
        heading = (
            title
            if title and title.strip().lower() != "switchsync"
            else _DEFAULT_HEADING[self.kind]
        )
        self._heading = tk.Label(
            words,
            text=heading,
            bg=theme.CARD,
            fg=theme.TEXT,
            font=theme.font(13.5, "bold"),
            anchor="w",
            justify="left",
            wraplength=theme.px(330),
        )
        self._heading.pack(anchor="w", pady=(theme.px(1), 0))

        self._message = tk.Label(
            inner,
            text=message,
            bg=theme.CARD,
            fg=theme.SECONDARY,
            font=theme.font(10),
            anchor="w",
            justify="left",
            wraplength=theme.px(372),
        )
        self._message.pack(fill="x", pady=(theme.px(14), theme.px(18)))

        row = tk.Frame(inner, bg=theme.CARD)
        row.pack(fill="x")
        for text, value, style in reversed(self._buttons):
            button = Button(
                row,
                text,
                lambda chosen=value: self._choose(chosen),
                style if style in {"primary", "secondary", "danger", "ghost"} else "secondary",
                height=34,
                bg=theme.CARD,
            )
            button.pack(side="right", padx=(theme.px(8), 0))
            if value == default:
                button.focus_set()
        self.bind("<Escape>", lambda _e: self._choose(None))
        self.bind("<Return>", lambda _e: self._choose(self._default))

        self.update_idletasks()
        width = self.winfo_reqwidth()
        height = self.winfo_reqheight()
        parent_widget = parent if parent is not None else tk._default_root
        if parent_widget is not None:
            try:
                x = parent_widget.winfo_rootx() + (parent_widget.winfo_width() - width) // 2
                y = parent_widget.winfo_rooty() + (parent_widget.winfo_height() - height) // 3
            except Exception:
                x, y = 240, 180
        else:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 3
        self.geometry(f"{width}x{height}+{x}+{y}")
        self._redraw()

    def _redraw(self, _event: object = None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        self._canvas.delete("all")
        # A soft dark halo around the card gives separation on bright windows.
        draw_round_rect(
            self._canvas,
            1,
            1,
            width - 1,
            height - 1,
            theme.px(theme.RADIUS_LG),
            theme.CARD,
            theme.BORDER_STRONG,
            max(1, theme.px(1)),
        )

    def _choose(self, value: object) -> None:
        self.result = value
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()

    def show(self) -> object:
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
        except Exception:
            pass
        self.focus_force()
        self.wait_window(self)
        return self.result


def _parent() -> tk.Misc | None:
    return tk._default_root


def _show(title: str, message: str, kind: str) -> None:
    parent = _parent()
    if parent is None:
        _fallback(kind, title, message)
        return
    Dialog(
        parent,
        title,
        message,
        kind=kind,
        buttons=[("OK", True, "primary")],
        default=True,
    ).show()


def showinfo(title: str, message: str = "", **_kwargs) -> None:
    _show(title, message, "info")


def showwarning(title: str, message: str = "", **_kwargs) -> None:
    _show(title, message, "warning")


def showerror(title: str, message: str = "", **_kwargs) -> None:
    _show(title, message, "error")


def askyesno(title: str, message: str = "", **_kwargs) -> bool:
    parent = _parent()
    if parent is None:
        return _fallback_ask(title, message)
    result = Dialog(
        parent,
        title,
        message,
        kind="question",
        buttons=[("Cancel", False, "ghost"), ("Continue", True, "primary")],
        default=False,
    ).show()
    return bool(result)


def askyesnocancel(title: str, message: str = "", **_kwargs) -> bool | None:
    parent = _parent()
    if parent is None:
        return _fallback_ask_cancel(title, message)
    return Dialog(
        parent,
        title,
        message,
        kind="question",
        buttons=[
            ("Cancel", None, "ghost"),
            ("No", False, "secondary"),
            ("Yes", True, "primary"),
        ],
        default=None,
    ).show()


def choose(
    title: str,
    message: str,
    options: list[tuple[str, object, str]],
    *,
    default: object = None,
    kind: str = "question",
) -> object:
    parent = _parent()
    if parent is None:
        return default
    return Dialog(
        parent,
        title,
        message,
        kind=kind,
        buttons=options,
        default=default,
    ).show()


def _fallback(kind: str, title: str, message: str) -> None:
    from tkinter import messagebox

    getattr(messagebox, {"info": "showinfo", "warning": "showwarning", "error": "showerror"}[kind])(
        title, message
    )


def _fallback_ask(title: str, message: str) -> bool:
    from tkinter import messagebox

    return bool(messagebox.askyesno(title, message))


def _fallback_ask_cancel(title: str, message: str) -> bool | None:
    from tkinter import messagebox

    return messagebox.askyesnocancel(title, message)
