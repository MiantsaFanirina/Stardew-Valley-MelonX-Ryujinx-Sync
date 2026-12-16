"""Command line entry points. Inspection and dry-run never write save files."""

from __future__ import annotations

import argparse
import sys

from .backup import SyncIOError
from .config import DEFAULT_CONFIG_PATH, Config, load_config
from .discover import DiscoveryError, resolve_environment
from .duplicates import clean_duplicates
from .engine import CLOSE, OPEN, Plan, execute_plan, inspect_pair
from .inventory import PairedSave, load_game_names, pair_saves, scan_saves
from .logging_setup import Logger
from .process import ryujinx_is_running
from .state import load_state, save_state


def _logger(config: Config, echo: bool = True) -> Logger:
    return Logger(config.path(config.log_file), echo=echo)


def load_world(config: Config, repair: bool = False):
    environment = resolve_environment(config.icloud_switchsave, config.ryujinx_data)
    names = load_game_names(environment.ryujinx_games)
    quarantine_root = config.path(config.backup_dir) / "renamed-headers"
    icloud = scan_saves(
        environment.icloud_saves, names, repair=repair, quarantine_root=quarantine_root
    )
    ryujinx = scan_saves(
        environment.ryujinx_saves, names, repair=repair, quarantine_root=quarantine_root
    )
    pairs, problems = pair_saves(icloud, ryujinx)
    allowed = config.allowed_title_ids
    if allowed is not None:
        pairs = [pair for pair in pairs if pair.identity.title_id in allowed]
    return environment, pairs, problems


def run_event(config: Config, logger: Logger, event: str, write: bool, force: str | None = None) -> int:
    try:
        environment, pairs, problems = load_world(config, repair=write)
    except DiscoveryError as exc:
        logger.log(str(exc))
        return 1

    for problem in problems:
        logger.log(problem)
    state = load_state(config.path(config.state_file))
    backup_root = config.path(config.backup_dir)
    changed = False

    for pair in pairs:
        if force:
            if not pair.paired:
                logger.log(f"{pair.game_name}: skipped, it is not present on both sides.")
                continue
            plan = inspect_pair(pair, state.saves.get(pair.identity.key), event)
            if plan.action == "unavailable":
                logger.log(f"{pair.game_name}: {plan.detail}")
                continue
            plan.action = "pull" if force == "pull" else "push"
            plan.detail = (
                f"Explicit {force} requested for iCloud {pair.icloud.save_id} "
                f"and Ryujinx {pair.ryujinx.save_id}."
            )
        else:
            plan = inspect_pair(
                pair,
                state.saves.get(pair.identity.key),
                event,
                icloud_root=environment.icloud_saves,
                ryujinx_root=environment.ryujinx_saves,
            )
        before = state.saves.get(pair.identity.key)
        execute_plan(
            pair,
            plan,
            state,
            backup_root,
            config.backup_history,
            config.minimum_free_bytes,
            logger,
            write=write,
        )
        if state.saves.get(pair.identity.key) != before:
            changed = True

    if write and changed:
        save_state(config.path(config.state_file), state)
    return 0


def force_pair(
    config: Config,
    pair: PairedSave,
    direction: str,
    logger: Logger,
) -> tuple[bool, str]:
    """Copy one paired save in an explicit direction, with a backup.

    The window uses this for the two buttons on a selected game. It keeps the
    same safety rules as the command line ``adopt`` command.
    """
    if direction not in {"pull", "push"}:
        return False, f"Unknown direction {direction}."
    if not pair.paired:
        return False, "This save is not present on both sides yet."
    state = load_state(config.path(config.state_file))
    event = OPEN if direction == "pull" else CLOSE
    plan = inspect_pair(pair, state.saves.get(pair.identity.key), event)
    if plan.action == "unavailable":
        return False, plan.detail
    plan.action = direction
    plan.detail = (
        f"Explicit {direction} requested for iCloud {pair.icloud.save_id} "
        f"and Ryujinx {pair.ryujinx.save_id}."
    )
    before = state.saves.get(pair.identity.key)
    execute_plan(
        pair,
        plan,
        state,
        config.path(config.backup_dir),
        config.backup_history,
        config.minimum_free_bytes,
        logger,
        write=True,
    )
    changed = state.saves.get(pair.identity.key) != before
    if changed:
        save_state(config.path(config.state_file), state)
        return True, plan.detail + " The save was copied."
    return True, plan.detail + " Both copies already matched; nothing was written."


def cleanup_duplicate_copies(config: Config, logger: Logger) -> int:
    """Move numbered copies that match the plain file byte for byte."""
    try:
        environment = resolve_environment(config.icloud_switchsave, config.ryujinx_data)
    except DiscoveryError:
        return 0
    backup_root = config.path(config.backup_dir)
    moved = clean_duplicates(environment.icloud_saves, backup_root, logger)
    moved += clean_duplicates(environment.ryujinx_saves, backup_root, logger)
    if moved:
        logger.log(
            f"Duplicate cleanup: {moved} identical copy(ies) moved to the backups folder."
        )
    return moved


def sync_now(config: Config, logger: Logger) -> int:
    """Pull a newer iCloud save, then push a newer PC save, immediately."""
    logger.log("Manual sync requested from the window.")
    run_event(config, logger, event=OPEN, write=True)
    run_event(config, logger, event=CLOSE, write=True)
    cleanup_duplicate_copies(config, logger)
    logger.log("Manual sync finished.")
    return 0


def _print_inventory(config: Config, logger: Logger) -> int:
    try:
        environment, pairs, problems = load_world(config)
    except DiscoveryError as exc:
        logger.log(str(exc))
        return 1
    logger.log(f"iCloud switchsave: {environment.icloud_switchsave}")
    logger.log(f"Ryujinx data: {environment.ryujinx_data}")
    logger.log(f"Ryujinx saves: {environment.ryujinx_saves}")
    logger.log("Saves are paired by the title id inside ExtraData, not by folder name.")
    for problem in problems:
        logger.log(problem)
    for pair in pairs:
        identity = pair.identity.describe()
        icloud_id = pair.icloud.save_id if pair.icloud else "missing"
        ryujinx_id = pair.ryujinx.save_id if pair.ryujinx else "missing"
        same = icloud_id == ryujinx_id
        relation = "folder ids match" if same else "folder ids differ"
        if not pair.paired:
            relation = "present on one side only"
        logger.log(
            f"{pair.game_name}: {identity}; iCloud folder {icloud_id}; "
            f"Ryujinx folder {ryujinx_id}; {relation}."
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="switchsync",
        description="Synchronize MelonX iCloud saves with Ryujinx, matching games by title id.",
    )
    parser.add_argument("--config", type=str, default=str(DEFAULT_CONFIG_PATH))
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="Open the SwitchSync window.")
    sub.add_parser("web", help="Open the SwitchSync Web UI (React + native window).")
    sub.add_parser("inspect", help="Show which save folder belongs to which game.")
    sub.add_parser("dry-run", help="Show what an open and a close would do, without copying.")
    sub.add_parser("watch", help="Run in the background and sync when Ryujinx opens and closes.")
    dedupe = sub.add_parser(
        "dedupe",
        help="Move numbered copies that match the plain save file byte for byte.",
    )
    dedupe.add_argument(
        "--apply",
        action="store_true",
        help="Move the copies. Without this flag, only list them.",
    )
    adopt = sub.add_parser(
        "adopt",
        help="Copy one side onto the other for saves that have no baseline yet.",
    )
    adopt.add_argument("--direction", choices=("pull", "push"), required=True)
    adopt.add_argument(
        "--title",
        action="append",
        default=[],
        help="Title id to adopt. Repeat for several games. Omit to adopt every paired save.",
    )
    sub.add_parser("stop", help="Ask the hidden background watcher to stop.")
    sub.add_parser("install-startup", help="Start SwitchSync with Windows.")
    sub.add_parser("uninstall-startup", help="Remove the SwitchSync sign-in task.")
    sub.add_parser("startup-status", help="Show whether the sign-in task exists.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    supplied = sys.argv[1:] if argv is None else argv
    default_cmd = "web" if getattr(sys, "frozen", False) else "gui"
    args = parser.parse_args(supplied or [default_cmd])
    config = load_config(__import__("pathlib").Path(args.config))
    logger = _logger(config)

    if args.command == "gui":
        from pathlib import Path

        from .gui import run_gui

        return run_gui(config, Path(args.config))
    if args.command == "web":
        from webui.backend.main import start as web_main

        web_main()
        return 0
    if args.command == "stop":
        from .startup import stop_service

        ok, message = stop_service(config)
        logger.log(message)
        return 0 if ok else 1
    if args.command == "install-startup":
        from .startup import install_task

        ok, message = install_task()
        logger.log(message)
        return 0 if ok else 1
    if args.command == "uninstall-startup":
        from .startup import uninstall_task

        ok, message = uninstall_task()
        logger.log(message)
        return 0 if ok else 1
    if args.command == "startup-status":
        from .startup import task_state

        logger.log(f"Sign-in task: {task_state()}.")
        return 0
    if args.command == "inspect":
        return _print_inventory(config, logger)
    if args.command == "dry-run":
        logger.log("Dry run for Ryujinx opening. No save files will be modified.")
        run_event(config, logger, event=OPEN, write=False)
        logger.log("Dry run for Ryujinx closing. No save files will be modified.")
        return run_event(config, logger, event=CLOSE, write=False)
    if args.command == "watch":
        from .watcher import watch

        try:
            watch(config, logger)
        except KeyboardInterrupt:
            logger.log("Synchronizer stopped.")
        return 0
    if args.command == "dedupe":
        try:
            environment = resolve_environment(config.icloud_switchsave, config.ryujinx_data)
        except DiscoveryError as exc:
            logger.log(str(exc))
            return 1
        backup_root = config.path(config.backup_dir)
        total = 0
        for root in (environment.icloud_saves, environment.ryujinx_saves):
            found = clean_duplicates(root, backup_root, logger, apply=args.apply)
            total += found
            if args.apply and found == 0:
                logger.log(f"Duplicate cleanup: no identical copy in {root}.")
        logger.log(
            f"Duplicate cleanup: {total} identical copy(ies) "
            + ("moved." if args.apply else "found. Use --apply to move them.")
        )
        return 0
    if args.command == "adopt":
        if ryujinx_is_running(config.ryujinx_process_names):
            logger.log("Ryujinx is running. Close it before adopting a save.")
            return 1
        titles = [item.strip().lower() for item in args.title if item.strip()]
        if titles:
            config.sync_title_ids = titles
        direction = args.direction
        event = OPEN if direction == "pull" else CLOSE
        logger.log(
            "Adopting the "
            + ("iCloud save into Ryujinx." if direction == "pull" else "Ryujinx save into iCloud.")
        )
        try:
            return run_event(config, logger, event=event, write=True, force=direction)
        except SyncIOError as exc:
            logger.log(str(exc))
            return 1
    parser.error(f"Unknown command {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
