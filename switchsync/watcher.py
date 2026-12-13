"""Watch Ryujinx and keep both saves in step.

Ryujinx opening pulls a newer iCloud save; Ryujinx closing pushes a newer PC
save. While Ryujinx is closed the watcher also checks both sides at a fixed
interval, so a save that appears on either side is copied without a session.
Save files are never written while Ryujinx is running.
"""

from __future__ import annotations

import time

from .cli import run_event
from .config import Config
from .discover import DiscoveryError, resolve_environment
from .duplicates import clean_duplicates
from .engine import CLOSE, OPEN
from .logging_setup import Logger
from .process import acquire_single_instance, ryujinx_is_running


def _kept_running(names: list[str], delay: float) -> bool:
    """Wait for ``delay`` seconds and report whether Ryujinx is still running."""
    time.sleep(delay)
    return ryujinx_is_running(names)


def _copy_both_ways(config: Config, logger: Logger) -> None:
    """Pull a newer iCloud save, then push a newer PC save."""
    logger.log("Checking iCloud and the Ryujinx save.")
    run_event(config, logger, event=OPEN, write=True)
    run_event(config, logger, event=CLOSE, write=True)


def _clean_duplicates(config: Config, logger: Logger) -> None:
    """Move numbered copies that match the plain file byte for byte."""
    try:
        environment = resolve_environment(config.icloud_switchsave, config.ryujinx_data)
    except DiscoveryError:
        return
    backup_root = config.path(config.backup_dir)
    moved = clean_duplicates(environment.icloud_saves, backup_root, logger)
    moved += clean_duplicates(environment.ryujinx_saves, backup_root, logger)
    if moved:
        logger.log(f"Duplicate cleanup: {moved} identical copy(ies) moved to the backups folder.")


def _stop_requested(config: Config) -> bool:
    return config.path(config.stop_file).is_file()


def watch(config: Config, logger: Logger) -> None:
    if not acquire_single_instance():
        logger.log("Another synchronizer is already running. This instance is stopping.")
        return

    stop_file = config.path(config.stop_file)
    stop_file.unlink(missing_ok=True)
    logger.log("Synchronizer started.")
    logger.log("Close SwitchSync from its window or create the stop file to stop it.")
    names = config.ryujinx_process_names
    was_running = ryujinx_is_running(names)
    if was_running:
        logger.log("Ryujinx is already running. Waiting for it to close before the next session.")
    else:
        logger.log(
            f"Waiting for Ryujinx. Saves are checked every "
            f"{config.idle_check_seconds:.0f} seconds while it is closed."
        )

    interval = config.idle_check_seconds
    next_idle = time.monotonic() + interval

    while True:
        if _stop_requested(config):
            stop_file.unlink(missing_ok=True)
            logger.log("Stop requested. The synchronizer is stopping.")
            logger.log("Synchronizer stopped.")
            return
        running = ryujinx_is_running(names)
        if running and not was_running:
            logger.log("Ryujinx detected.")
            logger.log(
                f"Waiting {config.open_delay_seconds:.0f} seconds for Ryujinx to finish starting."
            )
            if _kept_running(names, config.open_delay_seconds):
                logger.log("Checking iCloud save.")
                run_event(config, logger, event=OPEN, write=True)
                next_idle = time.monotonic() + interval
            else:
                logger.log("Ryujinx closed during startup. No files were changed.")
        elif was_running and not running:
            logger.log("Ryujinx closed.")
            logger.log(
                f"Waiting {config.close_delay_seconds:.0f} seconds for save writes to finish."
            )
            if _kept_running(names, config.close_delay_seconds):
                logger.log("Ryujinx started again. The save was left untouched.")
            else:
                logger.log("Checking local save.")
                run_event(config, logger, event=CLOSE, write=True)
                _clean_duplicates(config, logger)
                next_idle = time.monotonic() + interval
        elif not running and running == was_running and time.monotonic() >= next_idle:
            _copy_both_ways(config, logger)
            _clean_duplicates(config, logger)
            next_idle = time.monotonic() + interval
        was_running = running
        time.sleep(config.poll_interval_seconds)
