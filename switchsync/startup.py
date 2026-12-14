"""Start, stop, and register the background watcher.

The window is only a controller. The actual synchronization is the same
``watch`` command that the sign-in task runs, so closing the window never
stops save syncing.

Everything here uses ``schtasks.exe`` rather than the PowerShell ScheduledTasks
module. It is faster, works on every Windows edition, and does not depend on
PowerShell execution policy or module load time.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from .config import APP_ROOT, Config
from .process import single_instance_exists

TASK_NAME = "SwitchSync"
OLD_TASK_NAMES = ("StardewSync",)
CREATE_NO_WINDOW = 0x08000000


def _run(arguments: list[str], timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def _launch_command() -> tuple[str, list[str]]:
    """Return the executable and the arguments the sign-in task should run."""
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).resolve()
        return str(executable), ["watch"]
    python = Path(sys.executable).resolve()
    pythonw = python.with_name("pythonw.exe")
    executable = pythonw if pythonw.is_file() else python
    entry = APP_ROOT / "run_sync.py"
    return str(executable), [str(entry), "watch"]


def _output(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stdout or result.stderr or "").strip()


def task_exists() -> bool:
    """Fast check used by the window's status timer."""
    try:
        result = _run(["schtasks.exe", "/Query", "/TN", TASK_NAME], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def task_state() -> str:
    """The Task Scheduler state, or ``Not installed``."""
    try:
        result = _run(
            ["schtasks.exe", "/Query", "/TN", TASK_NAME, "/FO", "LIST"], timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return "Unknown"
    if result.returncode != 0:
        return "Not installed"
    for line in (result.stdout or "").splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() in {"status", "scheduled task state"}:
            state = value.strip()
            if state:
                return state
    return "Installed"


def task_installed() -> bool:
    return task_exists()


def install_task() -> tuple[bool, str]:
    """Create the per-user sign-in task that runs the hidden watcher."""
    executable, arguments = _launch_command()
    for old in OLD_TASK_NAMES:
        try:
            _run(["schtasks.exe", "/Delete", "/TN", old, "/F"], timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass
    action = subprocess.list2cmdline([executable, *arguments])
    try:
        result = _run(
            [
                "schtasks.exe",
                "/Create",
                "/TN",
                TASK_NAME,
                "/SC",
                "ONLOGON",
                "/RL",
                "HIGHEST",
                "/F",
                "/TR",
                action,
            ],
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, _output(result) or "Could not register the sign-in task."
    return True, (
        "SwitchSync will start with Windows.\n"
        f"Program: {executable} {subprocess.list2cmdline(arguments)}"
    )


def uninstall_task() -> tuple[bool, str]:
    removed = False
    for name in (TASK_NAME, *OLD_TASK_NAMES):
        try:
            result = _run(["schtasks.exe", "/Delete", "/TN", name, "/F"], timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)
        if result.returncode == 0:
            removed = True
    if not removed:
        return True, "The SwitchSync sign-in task was not installed."
    return True, "SwitchSync will no longer start with Windows."


def start_task() -> tuple[bool, str]:
    if not task_installed():
        return False, "The sign-in task is not installed."
    try:
        result = _run(["schtasks.exe", "/Run", "/TN", TASK_NAME], timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, _output(result) or "Could not start the task."
    return True, "Background sync is starting."


def stop_task() -> tuple[bool, str]:
    if not task_installed():
        return False, "The sign-in task is not installed."
    try:
        result = _run(["schtasks.exe", "/End", "/TN", TASK_NAME], timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, _output(result) or "Could not stop the task."
    return True, "Background sync stopped."


def launch_watcher() -> tuple[bool, str]:
    """Start a hidden watcher without the sign-in task (portable use)."""
    executable, arguments = _launch_command()
    command = [executable, *arguments]
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            close_fds=True,
        )
    except OSError as exc:
        return False, str(exc)
    return True, "Background sync is starting."


def task_program() -> str:
    """The program the sign-in task runs, or an empty string."""
    try:
        result = _run(
            ["schtasks.exe", "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"],
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in (result.stdout or "").splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "task to run":
            return value.strip().strip('"').split("\"")[0]
    return ""


def _wait_for_watcher(timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if single_instance_exists():
            return True
        time.sleep(0.25)
    return single_instance_exists()


def start_service() -> tuple[bool, str]:
    """Start the hidden watcher and wait until it really runs.

    ``schtasks /Run`` answers success even when the program it points at is
    gone, which made the background switch look dead: the box stayed off and
    nothing synced. So every start path is checked against the watcher mutex,
    and a broken task is repaired or bypassed.
    """
    if single_instance_exists():
        return True, "Background sync is already running."

    if task_installed():
        program = task_program()
        path = Path(program) if program else None
        if path is not None and path.name and not path.is_file():
            install_task()
        else:
            ok, _message = start_task()
            if ok and _wait_for_watcher():
                return True, "Background sync is running."

    ok, message = launch_watcher()
    if ok and _wait_for_watcher():
        return True, "Background sync is running."
    return False, (
        "The hidden watcher did not start. "
        + (message if not ok else "Windows did not keep the process alive.")
        + " Try Exit, then open SwitchSync again."
    )


def request_stop(config: Config) -> Path:
    """Ask the watcher to exit at its next poll, without killing any process."""
    stop_file = config.path(config.stop_file)
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    stop_file.write_text("stop\n", encoding="utf-8")
    return stop_file


def wait_for_stop(timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not single_instance_exists():
            return True
        time.sleep(0.2)
    return not single_instance_exists()


def stop_service(config: Config) -> tuple[bool, str]:
    if not single_instance_exists():
        return True, "Background sync is already stopped."
    request_stop(config)
    if wait_for_stop():
        return True, "Background sync stopped."
    if task_installed():
        stop_task()
        if wait_for_stop(3.0):
            return True, "Background sync stopped."
    return False, (
        "The background process did not stop. Close it from Task Manager, "
        "or sign out and back in."
    )
