"""Game-running protection and process/lock detection."""

from __future__ import annotations

import subprocess
import time
from dataclasses import replace
from pathlib import Path

from helpers import make_save

from stardewsync import gameguard
from stardewsync.gameguard import GameGuard, running_processes


def test_running_processes_parses_tasklist(monkeypatch):
    output = (
        '"System Idle Process","0","Services","0","0 K"\n'
        '"Ryujinx.exe","1234","Console","1","1,234 K"\n'
        '"chrome.exe","55","Console","1","100 K"\n'
    )
    monkeypatch.setattr(
        gameguard.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, output, ""),
    )
    assert running_processes(platform="win32") == ["Ryujinx.exe"]


def test_game_guard_detects_recent_write(tmp_path: Path, settings):
    save = make_save(tmp_path / "Farm_1")
    strict = replace(
        settings,
        saves=replace(settings.saves, quiet_seconds=60.0),
        sync=replace(settings.sync, settle_seconds=0.0),
    )
    now = time.time()
    guard = GameGuard(strict, process_probe=lambda: [], clock=lambda: now)
    status = guard.status(save)
    assert status.recently_written
    assert not status.safe
    assert "settle" in status.reason

    later = now + 61
    guard = GameGuard(strict, process_probe=lambda: [], clock=lambda: later)
    assert guard.is_safe(save) == (True, "")


def test_game_guard_blocks_on_running_emulator(tmp_path: Path, settings):
    save = make_save(tmp_path / "Farm_1")
    guard = GameGuard(
        replace(settings, sync=replace(settings.sync, settle_seconds=0.0)),
        process_probe=lambda: ["Ryujinx.exe"],
        clock=time.time,
    )
    ok, reason = guard.is_safe(save)
    assert not ok
    assert "Ryujinx" in reason


def test_game_guard_fails_closed_when_process_scan_fails(settings):
    def failed_probe():
        raise OSError("tasklist is unavailable")

    guard = GameGuard(settings, process_probe=failed_probe, clock=time.time)
    ok, reason = guard.is_safe()
    assert not ok
    assert reason == "cannot confirm whether the emulator is running; synchronization is blocked"


def test_game_guard_wait_until_safe_times_out(settings):
    guard = GameGuard(
        settings, process_probe=lambda: ["Ryujinx.exe"], clock=time.time
    )
    ok, reason = guard.wait_until_safe(None, timeout=0.0)
    assert not ok
    assert "Ryujinx" in reason
