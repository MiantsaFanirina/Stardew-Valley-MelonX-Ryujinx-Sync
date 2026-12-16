"""Launch the SwitchSync Web UI in a native Windows window (pywebview/Edge WebView2)."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from pathlib import Path

from .api import SwitchSyncApi

try:
    import pystray
    from PIL import Image

    _TRAY_AVAILABLE = True
except Exception:  # pragma: no cover - tray is optional
    pystray = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    _TRAY_AVAILABLE = False


def _dist_index() -> Path:
    # PyInstaller onefile/onedir extracts data under _MEIPASS.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / "webui" / "frontend" / "dist" / "index.html"
        if p.exists():
            return p
    return Path(__file__).resolve().parents[1] / "frontend" / "dist" / "index.html"


def _tray_image():
    candidates = [
        Path(getattr(sys, "_MEIPASS", "")) / "switchsync.ico",
        Path(__file__).resolve().parents[2] / "assets" / "switchsync.ico",
    ]
    for icon in candidates:
        try:
            if icon.is_file() and Image is not None:
                # Copy the pixels so the file in the PyInstaller folder is not locked.
                with Image.open(icon) as raw:
                    return raw.copy()
        except Exception:
            continue
    if Image is None:
        return None
    return Image.new("RGB", (64, 64), (124, 140, 255))


def start() -> None:
    try:
        import webview  # type: ignore
    except Exception as exc:
        raise SystemExit(
            "pywebview is required for the Web UI. Install dependencies with: pip install pywebview"
        ) from exc

    api = SwitchSyncApi()
    index = _dist_index()
    if not index.exists():
        raise SystemExit(
            f"Web UI build not found at {index}. Run: cd webui/frontend && npm install && npm run build"
        )

    window = webview.create_window(
        title="SwitchSync",
        url=index.resolve().as_uri(),
        js_api=api,
        width=1360,
        height=860,
        min_size=(1100, 720),
        background_color="#0B0D10",
        text_select=False,
    )
    api.set_window(window)

    state = {"exiting": False, "notice_shown": False, "tray": None}
    user32 = ctypes.windll.user32

    def _hwnd():
        try:
            native = window.native
            if native is not None:
                return int(native.Handle.ToInt64())
        except Exception:
            pass
        try:
            return int(user32.FindWindowW(None, "SwitchSync"))
        except Exception:
            return 0

    def _show_window() -> None:
        hwnd = _hwnd()
        try:
            if hwnd:
                # Restore, maximize and bring the native window to the front.
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
            window.show()
            window.maximize()
        except Exception:
            pass

    def _hide_window() -> None:
        try:
            window.hide()
            hwnd = _hwnd()
            if hwnd:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
        except Exception:
            return
        if state["notice_shown"]:
            return
        state["notice_shown"] = True
        icon = state["tray"]
        if icon is not None:
            try:
                icon.notify(
                    "SwitchSync is still running in the background.", "SwitchSync"
                )
            except Exception:
                pass

    def _exit_app() -> None:
        if state["exiting"]:
            return
        state["exiting"] = True
        icon = state["tray"]
        state["tray"] = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        try:
            window.destroy()
        except Exception:
            pass

    def _on_closing() -> bool:
        # Return True to cancel the close and keep the app in the tray.
        if state["exiting"]:
            return False
        if _TRAY_AVAILABLE and state["tray"] is not None:
            threading.Thread(target=_hide_window, daemon=True).start()
            return True
        return False

    window.events.closing += _on_closing

    def _start_tray() -> None:
        if not _TRAY_AVAILABLE or pystray is None:
            return
        try:
            image = _tray_image()
            if image is None:
                return
            menu = pystray.Menu(
                pystray.MenuItem(
                    "Open / Show",
                    lambda icon, item: threading.Thread(
                        target=_show_window, daemon=True
                    ).start(),
                    default=True,
                ),
                pystray.MenuItem(
                    "Hide",
                    lambda icon, item: threading.Thread(
                        target=_hide_window, daemon=True
                    ).start(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Exit", lambda icon, item: _exit_app()),
            )
            icon = pystray.Icon("SwitchSync", image, "SwitchSync", menu)
            state["tray"] = icon
            icon.run_detached()
        except Exception:
            state["tray"] = None

    def _on_started() -> None:
        try:
            window.maximize()
        except Exception:
            pass
        try:
            window.events.shown.wait(5)
        except Exception:
            pass
        _start_tray()

    webview.start(_on_started, debug=False, gui="edgechromium")

    # Let WebView2 child processes exit and release files inside the
    # PyInstaller temporary folder before the bootloader removes it.
    try:
        time.sleep(2.0)
    except Exception:
        pass
