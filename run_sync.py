"""Entry point used by PyInstaller to build SwitchSync.exe.

With no command the exe opens the window. The sign-in task passes ``watch``
so Windows can run the hidden synchronizer in the background. Pass a command
such as ``inspect`` to use the exe by hand.
"""

import ctypes
import os
import sys

# A windowed PyInstaller build has no stdout or stderr. The commands still
# write to logs\sync.log, so give ``print`` somewhere harmless to go.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _ensure_admin() -> None:
    """Re-launch this process elevated when it is not already running as admin.

    SwitchSync reads and writes save folders and registers its background
    watcher, so it must always run with administrator rights. When the exe is
    launched from a non-elevated context (double-click, a command prompt, the
    Start menu) it re-launches itself with the ``runas`` verb so Windows shows
    the elevation prompt and the elevated instance takes over. When it is
    already elevated - installer, scheduled task with /RL HIGHEST - nothing
    happens and the process continues normally.
    """
    if not getattr(sys, "frozen", False):
        return
    try:
        if ctypes.windll.shell32.IsUserAnAdmin() != 0:
            return
    except Exception:
        return
    executable = sys.executable
    quoted = " ".join(
        '"' + argument.replace('"', '""') + '"' for argument in sys.argv[1:]
    )
    result = int(
        ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, quoted, None, 1)
    )
    if result > 32:
        # The elevated instance is now starting; this one steps aside.
        sys.exit(0)


_ensure_admin()

from switchsync.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["web"]))
