"""The supervisor restarts a crashing server and cleans up its pid file."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

from stardewsync.supervisor import Supervisor


def test_supervisor_restarts_crashing_child(tmp_path: Path):
    marker = tmp_path / "runs.txt"
    script = (
        "import sys;"
        f"open(r'{marker}', 'a', encoding='utf-8').write('run\\n');"
        "sys.exit(3)"
    )
    pid_path = tmp_path / "stardewsync.pid"
    supervisor = Supervisor(
        [sys.executable, "-c", script],
        cwd=str(tmp_path),
        pid_path=pid_path,
        max_backoff=0.2,
    )
    thread = threading.Thread(target=supervisor.run, daemon=True)
    thread.start()

    deadline = time.time() + 12
    while time.time() < deadline:
        if marker.exists() and marker.read_text(encoding="utf-8").count("run") >= 2:
            break
        time.sleep(0.1)
    supervisor._stop = True
    thread.join(timeout=10)

    assert marker.exists()
    assert marker.read_text(encoding="utf-8").count("run") >= 2
    assert not thread.is_alive()
    assert not pid_path.exists()
