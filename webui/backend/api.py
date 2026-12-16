"""Bridge between the SwitchSync Python backend and the Web UI.

The frontend never touches files or processes directly. It calls these methods.
All methods return JSON-serializable dict/list values.
"""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import asdict
from pathlib import Path

from switchsync import __version__
from switchsync.cli import cleanup_duplicate_copies, run_event, _logger, force_pair
from switchsync.engine import OPEN, CLOSE
from switchsync.config import APP_ROOT, Config, DEFAULT_CONFIG_PATH, load_config, save_config
from switchsync.discover import resolve_environment
from switchsync.duplicates import clean_duplicates
from switchsync.inventory import load_game_names
from switchsync.process import ryujinx_is_running
from switchsync.startup import (
    install_task,
    start_service,
    stop_service,
    task_installed,
    task_state,
    uninstall_task,
)

def is_service_running() -> bool:
    # The watcher holds a named mutex while it runs. This is the real state,
    # even when the watcher was started directly instead of through the task.
    try:
        from switchsync.process import single_instance_exists
        if single_instance_exists():
            return True
    except Exception:
        pass
    try:
        state = (task_state() or '').lower()
        if 'running' in state:
            return True
    except Exception:
        pass
    return False
from switchsync.status import (
    BOTH_CHANGED,
    GameStatus,
    collect_snapshot,
    read_log_tail,
    list_backups as list_backups_entries,
)


def _serialize_game(g: GameStatus) -> dict:
    return asdict(g)


def _serialize_snapshot(snap) -> dict:
    env = getattr(snap, "environment", None)
    games = [_serialize_game(g) for g in getattr(snap, "games", [])]
    icloud_count = sum(1 for g in games if g.get("icloud_path"))
    ryujinx_count = sum(1 for g in games if g.get("ryujinx_path"))
    paired_count = sum(1 for g in games if g.get("icloud_path") and g.get("ryujinx_path"))
    return {
        "icloud_dir": str(env.icloud_saves) if env else "",
        "ryujinx_dir": str(env.ryujinx_saves) if env else "",
        "ryujinx_data": str(env.ryujinx_data) if env else "",
        "games": games,
        "icloud_count": icloud_count,
        "ryujinx_count": ryujinx_count,
        "paired_count": paired_count,
        "awaiting_first_sync": sum(1 for g in games if g.get("state") in ("Ready to sync", "Waiting for iCloud")),
        "icloud_only_count": sum(1 for g in games if g.get("icloud_path") and not g.get("ryujinx_path")),
        "ryujinx_only_count": sum(1 for g in games if g.get("ryujinx_path") and not g.get("icloud_path")),
        "icloud_newer_count": sum(1 for g in games if g.get("state") == "iCloud newer"),
        "pc_newer_count": sum(1 for g in games if g.get("state") == "PC newer"),
        "conflict_count": sum(1 for g in games if g.get("state") in ("Both changed", "Copies differ")),
        "error": getattr(snap, "error", "") or "",
        "problems": list(getattr(snap, "problems", []) or []),
    }


class SwitchSyncApi:
    def __init__(self) -> None:
        self.config: Config = load_config()
        self.config_path = DEFAULT_CONFIG_PATH
        self._art_cache: dict[str, str] = {}
        self._lock = threading.Lock()
        self._window = None

    def set_window(self, window) -> None:
        self._window = window

    # ---- app/meta ----
    def get_app_info(self) -> dict:
        return {
            "version": __version__,
            "platform": sys.platform,
            "app_root": str(APP_ROOT),
            "config_path": str(self.config_path),
        }

    def get_config(self) -> dict:
        return asdict(self.config)

    def save_settings(self, payload: dict) -> dict:
        cfg = self.config
        cfg.icloud_switchsave = (payload.get("icloud_switchsave") or "").strip()
        cfg.ryujinx_data = (payload.get("ryujinx_data") or "").strip()
        cfg.backup_history = max(1, min(30, int(payload.get("backup_history", cfg.backup_history))))
        cfg.show_only_both = bool(payload.get("show_only_both", cfg.show_only_both))
        cfg.use_titledb = bool(payload.get("use_titledb", cfg.use_titledb))
        cfg.steamgriddb_api_key = (payload.get("steamgriddb_api_key") or "").strip()
        cfg.idle_check_seconds = max(5, min(3600, int(payload.get("idle_check_seconds", cfg.idle_check_seconds))))
        cfg.poll_interval_seconds = max(1, min(60, int(payload.get("poll_interval_seconds", cfg.poll_interval_seconds))))
        cfg.open_delay_seconds = max(0, min(120, int(payload.get("open_delay_seconds", cfg.open_delay_seconds))))
        cfg.close_delay_seconds = max(0, min(120, int(payload.get("close_delay_seconds", cfg.close_delay_seconds))))
        save_config(cfg, self.config_path)
        self.config = cfg
        return {"ok": True, "config": asdict(cfg)}

    # ---- status / games ----
    def get_status(self) -> dict:
        cfg = self.config
        env_err = ""
        try:
            resolve_environment(cfg.icloud_switchsave, cfg.ryujinx_data)
        except Exception as exc:
            env_err = str(exc)
        snap = collect_snapshot(cfg)
        d = _serialize_snapshot(snap)
        # normalize fields expected by frontend
        d.setdefault('icloud_dir', str(snap.environment.icloud_saves) if snap.environment else '')
        d.setdefault('ryujinx_dir', str(snap.environment.ryujinx_saves) if snap.environment else '')
        d.setdefault('ryujinx_data', str(snap.environment.ryujinx_data) if snap.environment else '')
        d.setdefault('icloud_count', sum(1 for g in snap.games if g.icloud_path))
        d.setdefault('ryujinx_count', sum(1 for g in snap.games if g.ryujinx_path))
        d.setdefault('paired_count', sum(1 for g in snap.games if g.icloud_path and g.ryujinx_path))
        d.setdefault('icloud_only_count', sum(1 for g in snap.games if g.icloud_path and not g.ryujinx_path))
        d.setdefault('ryujinx_only_count', sum(1 for g in snap.games if g.ryujinx_path and not g.icloud_path))
        d.setdefault('icloud_newer_count', sum(1 for g in snap.games if g.state == 'iCloud newer'))
        d.setdefault('pc_newer_count', sum(1 for g in snap.games if g.state == 'PC newer'))
        d.setdefault('conflict_count', sum(1 for g in snap.games if g.state in ('Both changed','Copies differ')))
        d.setdefault('awaiting_first_sync', sum(1 for g in snap.games if g.state in ('Ready to sync','Waiting for iCloud')))
        return {
            "snapshot": d,
            "env_error": env_err,
            "ryujinx_running": ryujinx_is_running(cfg.ryujinx_process_names),
            "service_running": is_service_running(),
            "startup_installed": task_installed(),
            "config": asdict(cfg),
        }

    def refresh_games(self) -> dict:
        return self.get_status()

    # ---- artwork ----
    def get_artwork_map(self) -> dict:
        """Return cached artwork paths as file URLs/data for known games."""
        # Frontend will request by game names via get_artwork_for_names.
        return {"ok": True}

    def get_artwork_for_names(self, names: list[str]) -> dict:
        from switchsync.artwork import api_key, cache_root as art_cache_root, cached_cover, cached_icon, fetch_covers, fetch_icon
        base = art_cache_root(self.config.path(self.config.state_file).parent)
        key = api_key(self.config.steamgriddb_api_key)
        if key:
            try:
                fetch_covers(base, names, key)
            except Exception:
                pass
        result = {}
        for name in names:
            c = cached_cover(base, name)
            i = cached_icon(base, name)
            entry = {}
            if c and c.exists():
                entry["cover"] = c.resolve().as_uri()
            if i and i.exists():
                entry["icon"] = i.resolve().as_uri()
            if entry:
                result[name] = entry
        return {"ok": True, "artwork": result}

    def rebuild_artwork_cache(self, names: list[str]) -> dict:
        return self.get_artwork_for_names(names)

    def clear_artwork_cache(self) -> dict:
        from switchsync.artwork import cache_root as art_cache_root
        base = art_cache_root(self.config.path(self.config.state_file).parent)
        if base.exists():
            import shutil
            shutil.rmtree(base, ignore_errors=True)
        return {"ok": True}

    # ---- sync / actions ----
    def sync_now(self) -> dict:
        logs = []
        class _L:
            def log(self, m): logs.append(("info", str(m)))
            def info(self, m): logs.append(("info", str(m)))
            def warning(self, m): logs.append(("warning", str(m)))
            def error(self, m): logs.append(("error", str(m)))
        try:
            logger = _L()
            run_event(self.config, logger, event=OPEN, write=True)
            run_event(self.config, logger, event=CLOSE, write=True)
            cleanup_duplicate_copies(self.config, logger)
            return {"ok": True, "message": "Sync completed.", "logs": logs}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "logs": logs}

    def check_now(self) -> dict:
        logs = []
        class _L:
            def log(self, m): logs.append(("info", str(m)))
            def info(self, m): logs.append(("info", str(m)))
            def warning(self, m): logs.append(("warning", str(m)))
            def error(self, m): logs.append(("error", str(m)))
        try:
            logger = _L()
            run_event(self.config, logger, event=OPEN, write=False)
            run_event(self.config, logger, event=CLOSE, write=False)
            return {"ok": True, "message": "Check completed.", "logs": logs}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "logs": logs}

    def sync_selected(self, identity_key: str, direction: str) -> dict:
        # direction: "icloud_to_ryujinx" or "ryujinx_to_icloud"
        logs = []
        class _L:
            def log(self, m): logs.append(("info", str(m)))
            def info(self, m): logs.append(("info", str(m)))
            def warning(self, m): logs.append(("warning", str(m)))
            def error(self, m): logs.append(("error", str(m)))
        try:
            from switchsync.cli import load_world
            _, pairs, problems = load_world(self.config, repair=True)
            target = None
            for pair in pairs:
                if pair.identity.key == identity_key:
                    target = pair
                    break
            if target is None:
                return {"ok": False, "message": "Game not found."}
            dir_flag = "pull" if direction == "icloud_to_ryujinx" else "push"
            ok, message = force_pair(self.config, target, dir_flag, _L())
            if ok:
                cleanup_duplicate_copies(self.config, _L())
            return {"ok": ok, "message": message, "logs": logs}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "logs": logs}

    # ---- backups / logs ----
    def get_backups(self) -> dict:
        try:
            entries = list_backups_entries(self.config, limit=300)
            items = []
            for e in entries:
                items.append({
                    "name": e.label,
                    "game_name": e.label,
                    "path": e.path,
                    "time": e.when,
                    "kind": e.kind,
                })
            return {"ok": True, "backups": items}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "backups": []}

    def open_backups_folder(self) -> dict:
        path = self.config.backup_root()
        path.mkdir(parents=True, exist_ok=True)
        self._open_path(path)
        return {"ok": True}

    def get_log(self, tail: int = 400) -> dict:
        path = self.config.path(self.config.log_file)
        text = read_log_tail(self.config, lines=tail)
        return {"ok": True, "path": str(path), "text": text}

    def open_log_file(self) -> dict:
        path = self.config.path(self.config.log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("", encoding="utf-8")
        self._open_path(path)
        return {"ok": True}

    def clear_log(self) -> dict:
        path = self.config.path(self.config.log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return {"ok": True}

    # ---- service / startup ----
    def get_service_status(self) -> dict:
        return {
            "running": is_service_running(),
            "startup_installed": task_installed(),
            "ryujinx_running": ryujinx_is_running(self.config.ryujinx_process_names),
        }

    def start_background_sync(self) -> dict:
        try:
            ok, msg = start_service()
            status = self.get_service_status()
            status["message"] = msg
            return {"ok": ok, "message": msg, "status": status}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "status": self.get_service_status()}

    def stop_background_sync(self) -> dict:
        try:
            ok, msg = stop_service(self.config)
            status = self.get_service_status()
            status["message"] = msg
            return {"ok": ok, "message": msg, "status": status}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "status": self.get_service_status()}

    def toggle_startup(self, enabled: bool) -> dict:
        try:
            ok, msg = install_task() if enabled else uninstall_task()
            status = self.get_service_status()
            return {"ok": ok, "message": msg, "status": status}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "status": self.get_service_status()}

    # ---- folders / dialogs ----
    def pick_folder(self, title: str = "Select folder") -> dict:
        if self._window is None:
            return {"ok": False, "path": ""}
        try:
            result = self._window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
            if result:
                return {"ok": True, "path": result[0] if isinstance(result, (list, tuple)) else str(result)}
        except Exception:
            pass
        return {"ok": False, "path": ""}

    def open_path(self, path: str) -> dict:
        self._open_path(Path(path))
        return {"ok": True}

    def _open_path(self, path: Path) -> None:
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception:
            try:
                subprocess.Popen(["explorer", str(path)])
            except Exception:
                webbrowser.open(path.resolve().as_uri())

    # ---- maintenance ----
    def rebuild_name_cache_action(self) -> dict:
        try:
            from switchsync.titledb import download
            base = self.config.path(self.config.state_file).parent
            count = download(base)
            return {"ok": bool(count), "message": f"Name cache rebuilt ({count} entries)." if count else "Could not download title names."}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def dedupe_now(self) -> dict:
        logs = []
        class _L:
            def info(self, m): logs.append(("info", str(m)))
            def warning(self, m): logs.append(("warning", str(m)))
            def error(self, m): logs.append(("error", str(m)))
        try:
            cleanup_duplicate_copies(self.config, _L())
            return {"ok": True, "logs": logs}
        except Exception as exc:
            return {"ok": False, "message": str(exc), "logs": logs}


import os
try:
    import webview  # type: ignore
except Exception:  # pragma: no cover
    webview = None  # type: ignore
