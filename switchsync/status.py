"""Read-only snapshots for the window: folders, games, backups, and log text."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import Config
from .discover import DiscoveryError, Environment, resolve_environment
from .engine import newest_mtime
from .inventory import (
    CloudFileUnavailable,
    PairedSave,
    content_files,
    has_content,
    has_real_save,
    hash_tree,
    load_game_names,
    pair_saves,
    scan_saves,
)
from .state import SaveBaseline, SyncState, load_state

IN_SYNC = "In sync"
ICLOUD_NEWER = "iCloud newer"
PC_NEWER = "PC newer"
ONLY_ICLOUD = "Only iCloud"
ONLY_PC = "Only PC"
WAITING = "Waiting for iCloud"
BOTH_CHANGED = "Both changed"
READY = "Ready to sync"
DIFFERENT = "Copies differ"
EMPTY = "No save data"


@dataclass
class GameStatus:
    identity_key: str
    game_name: str
    title_id: str
    save_type: str
    save_index: int
    user_id: str
    icloud_id: str = ""
    ryujinx_id: str = ""
    icloud_path: str = ""
    ryujinx_path: str = ""
    state: str = IN_SYNC
    detail: str = ""
    last_sync_utc: str = ""
    direction: str = ""
    icloud_time: float = 0.0
    ryujinx_time: float = 0.0
    changed_files: int = 0
    paired: bool = False
    has_progress: bool = False

    @property
    def title(self) -> str:
        return f"{self.game_name}  ·  {self.title_id}"


@dataclass
class Snapshot:
    environment: Environment | None = None
    games: list[GameStatus] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    error: str = ""
    state: SyncState = field(default_factory=SyncState)


def _stamp(value: float) -> str:
    if value <= 0:
        return "unknown time"
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")


def local_time(utc_text: str) -> str:
    """Turn the stored UTC stamp into a short local time."""
    if not utc_text:
        return "Never"
    try:
        parsed = datetime.strptime(utc_text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return utc_text
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")


def _count_changed(
    icloud_files: dict[str, str], ryujinx_files: dict[str, str]
) -> int:
    names = set(icloud_files) | set(ryujinx_files)
    return sum(1 for name in names if icloud_files.get(name) != ryujinx_files.get(name))


def _diff_detail(
    icloud_files: dict[str, str], ryujinx_files: dict[str, str]
) -> str:
    changed = _count_changed(icloud_files, ryujinx_files)
    only_icloud = len(set(icloud_files) - set(ryujinx_files))
    only_pc = len(set(ryujinx_files) - set(icloud_files))
    parts = [f"{changed} file(s) differ"]
    if only_icloud:
        parts.append(f"{only_icloud} only on iCloud")
    if only_pc:
        parts.append(f"{only_pc} only on the PC")
    return ", ".join(parts) + "."


def _baseline_state(
    pair: PairedSave,
    baseline: SaveBaseline | None,
    icloud_files: dict[str, str],
    ryujinx_files: dict[str, str],
    icloud_time: float,
    ryujinx_time: float,
) -> tuple[str, str]:
    icloud_stamp = _stamp(icloud_time)
    pc_stamp = _stamp(ryujinx_time)
    newest = "iCloud" if icloud_time >= ryujinx_time else "PC"
    ordering = f"Last write times: iCloud {icloud_stamp}, PC {pc_stamp}."
    if icloud_files == ryujinx_files:
        if baseline is None:
            return READY, "Both copies already match. The first check will record a baseline."
        if (
            baseline.icloud_files == icloud_files
            and baseline.ryujinx_files == ryujinx_files
        ):
            return IN_SYNC, "Nothing to copy. This is the last synchronized version."
        return READY, "Both copies match now. The next check will record the new baseline."

    detail = _diff_detail(icloud_files, ryujinx_files) + " " + ordering
    if baseline is None:
        # With no baseline there is nothing to compare against. A file time is
        # not proof of which save is newer: iCloud on Windows restamps a file
        # when it downloads it. So the window says the copies differ and lets
        # the user pick a side instead of guessing for them.
        return (
            DIFFERENT,
            detail
            + " No baseline yet. Choose a side in the window, or click "
            "Sync now to keep the newest copy.",
        )

    icloud_changed = baseline.icloud_files != icloud_files
    ryujinx_changed = baseline.ryujinx_files != ryujinx_files
    if icloud_changed and ryujinx_changed:
        return (
            BOTH_CHANGED,
            detail
            + " Both sides changed since the last sync. The newest copy wins; the other is backed up.",
        )
    if icloud_changed:
        return ICLOUD_NEWER, detail + " The iCloud save changed."
    if ryujinx_changed:
        return PC_NEWER, detail + " The PC save changed."
    return (
        ICLOUD_NEWER if newest == "iCloud" else PC_NEWER,
        detail + " The baseline was recorded while the copies differed.",
    )


def status_for_pair(pair: PairedSave, baseline: SaveBaseline | None) -> GameStatus:
    status = GameStatus(
        identity_key=pair.identity.key,
        game_name=pair.game_name,
        title_id=pair.identity.title_id,
        save_type=pair.identity.save_type_name,
        save_index=pair.identity.save_index,
        user_id=pair.identity.user_id,
        paired=pair.paired,
        last_sync_utc=baseline.last_sync_utc if baseline else "",
        direction=baseline.direction if baseline else "",
    )
    if pair.icloud is not None:
        status.icloud_id = pair.icloud.save_id
        status.icloud_path = str(pair.icloud.path)
        status.icloud_time = newest_mtime(pair.icloud.path, icloud=True)
    if pair.ryujinx is not None:
        status.ryujinx_id = pair.ryujinx.save_id
        status.ryujinx_path = str(pair.ryujinx.path)
        status.ryujinx_time = newest_mtime(pair.ryujinx.path)

    has_cloud = pair.icloud is not None and has_content(pair.icloud)
    has_pc = pair.ryujinx is not None and has_content(pair.ryujinx)
    status.has_progress = (
        pair.icloud is not None
        and pair.ryujinx is not None
        and has_real_save(pair.icloud)
        and has_real_save(pair.ryujinx)
    )
    if not has_cloud and not has_pc:
        status.state = EMPTY
        status.paired = False
        status.detail = (
            "The folders exist but they hold no game files, only a header. "
            "Open the game once and save so it writes real data."
        )
        return status
    if not has_cloud:
        status.state = ONLY_PC
        status.paired = False
        status.detail = (
            "This game is on the PC only. "
            + (
                "The iCloud folder is empty, so it does not count as a copy. "
                if pair.icloud is not None
                else ""
            )
            + "SwitchSync will make a matching folder in iCloud."
        )
        return status
    if not has_pc:
        status.state = ONLY_ICLOUD
        status.paired = False
        status.detail = (
            "This game is on iCloud only. "
            + (
                "The Ryujinx folder is empty, so it does not count as a copy. "
                if pair.ryujinx is not None
                else ""
            )
            + "SwitchSync will make a matching folder in Ryujinx."
        )
        return status
    status.paired = True
    if pair.icloud.unavailable_files or pair.ryujinx.unavailable_files:
        names = pair.icloud.unavailable_files or pair.ryujinx.unavailable_files
        status.state = WAITING
        status.detail = (
            "iCloud has not downloaded every file to this PC yet. "
            "Nothing will be copied until they are local. "
            f"Waiting for: {', '.join(names[:4])}."
        )
        return status
    try:
        icloud_files = hash_tree(content_files(pair.icloud.path, icloud=True))
        ryujinx_files = hash_tree(content_files(pair.ryujinx.path))
    except CloudFileUnavailable:
        status.state = WAITING
        status.detail = (
            "An iCloud file is still a cloud placeholder. Nothing will be "
            "copied until iCloud finishes downloading it."
        )
        return status
    except OSError as exc:
        status.state = WAITING
        status.detail = f"The save could not be read: {exc}"
        return status

    status.changed_files = _count_changed(icloud_files, ryujinx_files)
    status.state, status.detail = _baseline_state(
        pair,
        baseline,
        icloud_files,
        ryujinx_files,
        status.icloud_time,
        status.ryujinx_time,
    )
    if (
        status.state in {ICLOUD_NEWER, PC_NEWER, BOTH_CHANGED, DIFFERENT}
        and icloud_files
        and ryujinx_files
        and not (set(icloud_files) & set(ryujinx_files))
    ):
        # Same title id, but not one file in common: the two folders are most
        # likely different games that share a title id. Never pick a winner.
        status.state = DIFFERENT
        status.detail = (
            "The two folders do not contain the same files, so they may not be "
            "the same game. Choose a side by hand, and check the game name."
        )
    return status


def collect_snapshot(
    config: Config, include_games: bool = True, repair: bool = False
) -> Snapshot:
    """Scan both sides without writing anything.

    With ``repair`` the headers are read again and a renamed header such as
    ``ExtraData0(1)`` is put back under its plain name, which is what the
    Rescan button in the window asks for.
    """
    snapshot = Snapshot(state=load_state(config.path(config.state_file)))
    try:
        environment = resolve_environment(
            config.icloud_switchsave, config.ryujinx_data
        )
    except DiscoveryError as exc:
        snapshot.error = str(exc)
        return snapshot
    snapshot.environment = environment
    if not include_games:
        return snapshot
    names = load_game_names(environment.ryujinx_games)
    from . import titledb as _titledb

    if config.use_titledb:
        for title_id, name in _titledb.load_names(config.path("state")).items():
            names.setdefault(title_id, name)
    quarantine = config.path(config.backup_dir) / "renamed-headers" if repair else None
    icloud = scan_saves(
        environment.icloud_saves, names, repair=repair, quarantine_root=quarantine
    )
    ryujinx = scan_saves(
        environment.ryujinx_saves, names, repair=repair, quarantine_root=quarantine
    )
    pairs, problems = pair_saves(icloud, ryujinx)
    allowed = config.allowed_title_ids
    if allowed is not None:
        pairs = [pair for pair in pairs if pair.identity.title_id in allowed]
    snapshot.problems = problems
    games = [
        status_for_pair(pair, snapshot.state.saves.get(pair.identity.key))
        for pair in pairs
    ]
    if config.show_only_both:
        # A game is listed only when both devices hold a real save. A folder
        # that holds only a header or only configuration files is an empty
        # stub, not a game the user installed and played.
        games = [game for game in games if game.has_progress]
    snapshot.games = games
    snapshot.games.sort(key=lambda item: item.game_name.lower())
    return snapshot


@dataclass
class BackupEntry:
    when: str
    label: str
    path: str
    kind: str


def list_backups(config: Config, limit: int = 300) -> list[BackupEntry]:
    root = config.path(config.backup_dir)
    entries: list[BackupEntry] = []
    if not root.is_dir():
        return entries
    for child in root.iterdir():
        if not child.is_dir():
            continue
        if child.name == "renamed-headers":
            entries.append(
                BackupEntry(
                    when="-",
                    label="Renamed save headers",
                    path=str(child),
                    kind="Headers",
                )
            )
            continue
        kind = "Duplicate copy" if "duplicates" in child.name else "Save backup"
        label = child.name
        when = ""
        if len(child.name) > 16 and child.name[8] == "T":
            raw = child.name.split("-", 1)[0]
            try:
                moment = datetime.strptime(raw, "%Y%m%dT%H%M%S%fZ").replace(
                    tzinfo=timezone.utc
                )
                when = moment.astimezone().strftime("%Y-%m-%d %H:%M")
            except ValueError:
                when = ""
            label = child.name.split("-", 1)[1] if "-" in child.name else child.name
        if not when:
            try:
                when = datetime.fromtimestamp(child.stat().st_mtime).strftime(
                    "%Y-%m-%d %H:%M"
                )
            except OSError:
                when = "-"
        entries.append(
            BackupEntry(when=when, label=label, path=str(child), kind=kind)
        )
    entries.sort(key=lambda item: (item.when, item.path), reverse=True)
    return entries[:limit]


def read_log_tail(config: Config, lines: int = 500) -> str:
    path = config.path(config.log_file)
    if not path.is_file():
        return "No log entries yet. Start the background sync or run a check."
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Could not read the log: {exc}"
    rows = text.splitlines()
    return "\n".join(rows[-lines:]) if rows else "The log is empty."
