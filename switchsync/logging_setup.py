"""Timestamped log lines, written to the log file and the console."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


class Logger:
    def __init__(self, log_path: Path, echo: bool = True) -> None:
        self.log_path = log_path
        self.echo = echo
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, message: str) -> None:
        line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
        if self.echo:
            print(line, flush=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
