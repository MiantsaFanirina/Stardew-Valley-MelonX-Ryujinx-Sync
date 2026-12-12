"""Process supervisor used by the Windows startup task.

The Windows Task Scheduler starts ``pythonw -m stardewsync supervise`` at boot.
The supervisor runs the real server as a child process and restarts it with a
capped exponential backoff if it crashes, so the PC is self-healing even if a
future bug kills the process.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("stardewsync.supervisor")


def pid_file(settings) -> Path:
    return settings.paths.data / "stardewsync.pid"


class Supervisor:
    def __init__(
        self,
        command: list[str],
        cwd: str,
        pid_path: Path,
        max_backoff: float = 60.0,
    ) -> None:
        self.command = command
        self.cwd = cwd
        self.pid_path = pid_path
        self.max_backoff = max_backoff
        self._stop = False
        self._child: subprocess.Popen | None = None

    def _handle_signal(self, signum, frame) -> None:
        log.info("supervisor received signal %s, stopping child", signum)
        self._stop = True
        child = self._child
        if child and child.poll() is None:
            try:
                child.terminate()
            except OSError:
                pass

    def run(self) -> int:
        for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None), getattr(signal, "SIGBREAK", None)):
            if sig is not None:
                try:
                    signal.signal(sig, self._handle_signal)
                except (ValueError, OSError):
                    pass

        self.pid_path.parent.mkdir(parents=True, exist_ok=True)
        self.pid_path.write_text(str(os.getpid()), encoding="utf-8")
        backoff = 2.0
        try:
            while not self._stop:
                started = time.time()
                log.info("starting: %s", " ".join(self.command))
                try:
                    self._child = subprocess.Popen(self.command, cwd=self.cwd)
                    code = self._child.wait()
                except OSError as exc:
                    log.error("failed to start server: %s", exc)
                    code = -1
                if self._stop:
                    break
                ran_for = time.time() - started
                if ran_for > 300:
                    backoff = 2.0
                log.warning("server exited with code %s after %.0fs; restarting in %.0fs", code, ran_for, backoff)
                deadline = time.time() + backoff
                while time.time() < deadline and not self._stop:
                    time.sleep(0.5)
                backoff = min(self.max_backoff, backoff * 2)
            return 0
        finally:
            try:
                self.pid_path.unlink(missing_ok=True)
            except OSError:
                pass
            log.info("supervisor stopped")
