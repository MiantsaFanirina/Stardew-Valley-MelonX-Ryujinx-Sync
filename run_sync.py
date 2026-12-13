"""Entry point used by PyInstaller to build SwitchSync.exe.

With no command the exe opens the window. The sign-in task passes ``watch``
so Windows can run the hidden synchronizer in the background. Pass a command
such as ``inspect`` to use the exe by hand.
"""

import os
import sys

# A windowed PyInstaller build has no stdout or stderr. The commands still
# write to logs\sync.log, so give ``print`` somewhere harmless to go.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from switchsync.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["gui"]))
