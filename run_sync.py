"""Entry point used by PyInstaller to build SwitchSync.exe.

With no command the exe starts the watcher, so Windows can run it at sign-in
without arguments. Pass a command such as ``inspect`` to use the exe by hand.
"""

import sys

from switchsync.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["watch"]))
