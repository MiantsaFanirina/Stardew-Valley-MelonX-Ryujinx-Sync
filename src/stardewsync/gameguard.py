"""Protection against touching a save that the emulator is using.

Three independent signals are combined:

1. Is a Ryujinx process running?
2. Was any file in the save folder written very recently?
3. Is a file held open with an exclusive lock (Windows ``CreateFileW`` with
   ``dwShareMode=0``)?  This is a non-destructive probe.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .config import Settings
from .savefiles import iter_save_files

log = logging.getLogger(__name__)

DEFAULT_PROCESS_NAMES = (
    "ryujinx",
    "ryujinx.ava",
    "ryujinx.sdl2",
    "ryujinx.headless",
    "melonx",
)

SHARING_VIOLATION = 32
ACCESS_DENIED = 5
PROCESS_SCAN_FAILED = "process status unavailable"


@dataclass
class GuardStatus:
    running_processes: list[str]
    recently_written: list[str]
    locked_files: list[str]
    safe: bool
    reason: str

    def to_dict(self) -> dict:
        return {
            "running_processes": self.running_processes,
            "recently_written": self.recently_written,
            "locked_files": self.locked_files,
            "safe": self.safe,
            "reason": self.reason,
        }


def _normalise(name: str) -> str:
    return name.lower().removesuffix(".exe")


def running_processes(
    names: Iterable[str] = DEFAULT_PROCESS_NAMES,
    *,
    platform: str | None = None,
) -> list[str]:
    platform = platform or sys.platform
    wanted = {_normalise(n) for n in names}
    found: list[str] = []
    if platform.startswith("win"):
        try:
            result = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("could not enumerate Windows processes") from exc
        if result.returncode != 0:
            raise RuntimeError("Windows process enumeration failed")
        output = result.stdout
        for line in output.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if not parts:
                continue
            exe = parts[0].strip('"')
            if _normalise(exe) in wanted:
                found.append(exe)
    else:
        try:
            for entry in os.listdir("/proc"):
                if not entry.isdigit():
                    continue
                try:
                    comm = Path(f"/proc/{entry}/comm").read_text().strip()
                except OSError:
                    continue
                if _normalise(comm) in wanted:
                    found.append(comm)
        except OSError:
            pass
    return sorted(set(found))


def _windows_file_locked(path: Path) -> bool:
    GENERIC_READ = 0x80000000
    OPEN_EXISTING = 3
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateFileW(
        str(path),
        GENERIC_READ,
        0,  # no sharing -> fails if the game has the file open
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if handle == -1 or handle == 0xFFFFFFFFFFFFFFFF:
        err = ctypes.get_last_error()
        return err in (SHARING_VIOLATION, ACCESS_DENIED)
    kernel32.CloseHandle(handle)
    return False


def file_locked(path: Path) -> bool:
    if sys.platform.startswith("win"):
        try:
            return _windows_file_locked(path)
        except OSError:
            return False
    return False


class GameGuard:
    """Decides whether it is safe to read or replace a save folder."""

    def __init__(
        self,
        settings: Settings,
        process_probe: Callable[[], list[str]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self._process_probe = process_probe or (lambda: running_processes())
        self._clock = clock
        self._cache: tuple[float, list[str]] | None = None

    def _processes(self) -> list[str]:
        now = self._clock()
        if self._cache and now - self._cache[0] < 2.0:
            return self._cache[1]
        try:
            found = self._process_probe()
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("process probe failed: %s", exc)
            found = [PROCESS_SCAN_FAILED]
        self._cache = (now, found)
        return found

    def status(self, save_dir: str | Path | None = None) -> GuardStatus:
        processes = self._processes()
        quiet = max(self.settings.saves.quiet_seconds, self.settings.sync.settle_seconds)
        recently: list[str] = []
        locked: list[str] = []
        if save_dir is not None:
            root = Path(save_dir)
            if root.is_dir():
                now_ns = self._clock() * 1_000_000_000
                for rel, absolute in iter_save_files(root):
                    try:
                        stat = absolute.stat()
                    except OSError:
                        continue
                    if now_ns - stat.st_mtime_ns < quiet * 1_000_000_000:
                        recently.append(rel)
                    if file_locked(absolute):
                        locked.append(rel)
        reason = ""
        if PROCESS_SCAN_FAILED in processes:
            reason = "cannot confirm whether the emulator is running; synchronization is blocked"
        elif processes:
            reason = f"emulator process running: {', '.join(processes)}"
        elif locked:
            reason = f"save files are open: {', '.join(locked[:3])}"
        elif recently:
            reason = "save was written moments ago; waiting for it to settle"
        return GuardStatus(processes, recently, locked, not reason, reason)

    def is_safe(self, save_dir: str | Path | None = None) -> tuple[bool, str]:
        status = self.status(save_dir)
        return status.safe, status.reason

    def wait_until_safe(
        self, save_dir: str | Path | None = None, timeout: float = 0.0, interval: float = 3.0
    ) -> tuple[bool, str]:
        deadline = self._clock() + timeout
        while True:
            ok, reason = self.is_safe(save_dir)
            if ok or self._clock() >= deadline:
                return ok, reason
            time.sleep(interval)
