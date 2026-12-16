"""Launch the SwitchSync Web UI in a native Windows window (pywebview/Edge WebView2)."""
from __future__ import annotations

import sys
from pathlib import Path

from .api import SwitchSyncApi


def _dist_index() -> Path:
    # PyInstaller onefile/onedir extracts data under _MEIPASS.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / "webui" / "frontend" / "dist" / "index.html"
        if p.exists():
            return p
    return Path(__file__).resolve().parents[1] / "frontend" / "dist" / "index.html"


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

    def _maximize_start() -> None:
        try:
            window.maximize()
        except Exception:
            pass

    webview.start(_maximize_start, debug=False, gui="edgechromium")
