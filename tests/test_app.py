"""Tests for the window's read-only status layer and the small new helpers."""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

from switchsync.cli import force_pair, run_event
from switchsync.config import Config, load_config, save_config
from switchsync.engine import CLOSE, OPEN
from switchsync.inventory import pair_saves, scan_saves
from switchsync.logging_setup import Logger
from switchsync.state import SyncState, load_state
from switchsync.status import (
    DIFFERENT,
    IN_SYNC,
    ONLY_ICLOUD,
    ONLY_PC,
    READY,
    collect_snapshot,
    list_backups,
    read_log_tail,
)

STARDEW = 0x0100E65002BB8000
PERSONA = 0x01005CA01580E000
TOTK = 0x0100F2C0115B6000
USER = bytes.fromhex("01000000000000000000000000000000")


def extra(title: int, save_type: int = 1) -> bytes:
    data = bytearray(0x200)
    struct.pack_into("<Q", data, 0, title)
    data[8:24] = USER
    data[0x20] = save_type
    return bytes(data)


def make_save(root: Path, folder: str, title: int, files: dict[str, bytes]) -> Path:
    save_dir = root / folder
    save_dir.mkdir(parents=True)
    (save_dir / "ExtraData0").write_bytes(extra(title))
    (save_dir / "ExtraData1").write_bytes(extra(title))
    (save_dir / ".lock").write_bytes(b"")
    for relative, content in files.items():
        path = save_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return save_dir


def make_world(root: Path) -> tuple[Config, Path, Path]:
    icloud = root / "icloud" / "switchsave"
    ryujinx = root / "ryujinx"
    (icloud / "save").mkdir(parents=True)
    (ryujinx / "bis" / "user" / "save").mkdir(parents=True)
    config = Config(
        icloud_switchsave=str(icloud),
        ryujinx_data=str(ryujinx),
        state_file=str(root / "state" / "state.json"),
        log_file=str(root / "logs" / "sync.log"),
        backup_dir=str(root / "backups"),
        stop_file=str(root / "state" / "stop.request"),
        show_only_both=False,
    )
    return config, icloud, ryujinx


class ConfigTests(unittest.TestCase):
    def test_config_round_trip_keeps_new_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            config = Config(backup_history=9, stop_file="state/other.request")
            save_config(config, path)
            loaded = load_config(path)
            self.assertEqual(loaded.backup_history, 9)
            self.assertEqual(loaded.stop_file, "state/other.request")
            self.assertIn("stop_file", path.read_text(encoding="utf-8"))


class StatusTests(unittest.TestCase):
    def test_status_covers_both_sides_and_newest_wins(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, icloud, ryujinx = make_world(root)
            phone = make_save(
                icloud / "save",
                "000000000000000c",
                STARDEW,
                {"0/farm.dat": b"phone"},
            )
            pc = make_save(
                ryujinx / "bis" / "user" / "save",
                "000000000000000b",
                STARDEW,
                {"0/farm.dat": b"pc"},
            )
            os.utime(phone / "0" / "farm.dat", (1_800_000_000, 1_800_000_000))
            os.utime(pc / "0" / "farm.dat", (1_700_000_000, 1_700_000_000))

            # With no baseline yet, a file time is not proof of which copy is
            # newer: iCloud restamps a file when it downloads it. The window
            # says the copies differ and lets the user pick a side.
            snapshot = collect_snapshot(config)
            self.assertEqual(snapshot.error, "")
            self.assertEqual(len(snapshot.games), 1)
            self.assertEqual(snapshot.games[0].state, DIFFERENT)
            self.assertIn("No baseline yet", snapshot.games[0].detail)
            self.assertEqual(snapshot.games[0].icloud_id, "000000000000000c")
            self.assertEqual(snapshot.games[0].ryujinx_id, "000000000000000b")

            os.utime(phone / "0" / "farm.dat", (1_600_000_000, 1_600_000_000))
            self.assertEqual(collect_snapshot(config).games[0].state, DIFFERENT)

            (pc / "0" / "farm.dat").write_bytes(b"phone")
            self.assertEqual(collect_snapshot(config).games[0].state, READY)
            logger = Logger(config.path(config.log_file), echo=False)
            run_event(config, logger, event=OPEN, write=True)
            self.assertEqual(collect_snapshot(config).games[0].state, IN_SYNC)

    def test_status_marks_one_sided_saves(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, icloud, ryujinx = make_world(root)
            make_save(icloud / "save", "0000000000000001", STARDEW, {"0/a": b"a"})
            self.assertEqual(collect_snapshot(config).games[0].state, ONLY_ICLOUD)

            (icloud / "save" / "0000000000000001").rename(
                root / "moved-out"
            )
            make_save(
                ryujinx / "bis" / "user" / "save",
                "0000000000000002",
                STARDEW,
                {"0/a": b"a"},
            )
            self.assertEqual(collect_snapshot(config).games[0].state, ONLY_PC)

    def test_only_games_with_real_saves_on_both_devices_are_listed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, icloud, ryujinx = make_world(root)
            config.show_only_both = True
            # A real save on both sides is listed.
            make_save(
                icloud / "save",
                "000000000000000a",
                STARDEW,
                {"0/farm.dat": b"phone" * 64},
            )
            make_save(
                ryujinx / "bis" / "user" / "save",
                "000000000000000c",
                STARDEW,
                {"0/farm.dat": b"pc" * 64},
            )
            # A stub with only configuration files is not a save.
            make_save(
                icloud / "save",
                "0000000000000004",
                PERSONA,
                {"0/GameUserSettings.ini": b"x"},
            )
            make_save(
                ryujinx / "bis" / "user" / "save",
                "0000000000000005",
                PERSONA,
                {"0/GameUserSettings.ini": b"x"},
            )
            # A game that exists on the PC only is not listed.
            make_save(
                ryujinx / "bis" / "user" / "save",
                "0000000000000006",
                TOTK,
                {"0/slot_01/progress.sav": b"pc" * 64},
            )

            snapshot = collect_snapshot(config)
            self.assertEqual([game.title_id for game in snapshot.games], [f"{STARDEW:016x}"])

    def test_missing_folders_produce_a_friendly_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = Config(
                icloud_switchsave=str(Path(temporary) / "missing-icloud"),
                ryujinx_data=str(Path(temporary) / "missing-ryujinx"),
                state_file=str(Path(temporary) / "state.json"),
                log_file=str(Path(temporary) / "sync.log"),
                backup_dir=str(Path(temporary) / "backups"),
            )
            snapshot = collect_snapshot(config)
            self.assertIn("does not exist", snapshot.error)
            self.assertEqual(snapshot.games, [])


class ActionTests(unittest.TestCase):
    def test_force_pair_copies_and_records_a_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, icloud, ryujinx = make_world(root)
            phone = make_save(
                icloud / "save",
                "000000000000000c",
                STARDEW,
                {"0/farm.dat": b"phone"},
            )
            pc = make_save(
                ryujinx / "bis" / "user" / "save",
                "000000000000000b",
                STARDEW,
                {"0/farm.dat": b"pc"},
            )
            os.utime(phone / "0" / "farm.dat", (1_800_000_000, 1_800_000_000))
            os.utime(pc / "0" / "farm.dat", (1_700_000_000, 1_700_000_000))
            pair = pair_saves(
                scan_saves(icloud / "save", {}),
                scan_saves(ryujinx / "bis" / "user" / "save", {}),
            )[0][0]
            logger = Logger(config.path(config.log_file), echo=False)
            ok, _message = force_pair(config, pair, "pull", logger)
            self.assertTrue(ok)
            self.assertEqual((pc / "0" / "farm.dat").read_bytes(), b"phone")
            self.assertTrue(config.path(config.state_file).is_file())
            state = load_state(config.path(config.state_file))
            self.assertEqual(
                state.saves[pair.identity.key].direction, "icloud_to_ryujinx"
            )

            (pc / "0" / "farm.dat").write_bytes(b"pc-again")
            pair = pair_saves(
                scan_saves(icloud / "save", {}),
                scan_saves(ryujinx / "bis" / "user" / "save", {}),
            )[0][0]
            ok, _message = force_pair(config, pair, "push", logger)
            self.assertTrue(ok)
            self.assertEqual((phone / "0" / "farm.dat").read_bytes(), b"pc-again")

    def test_log_and_backup_readers(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = Config(
                state_file=str(root / "state" / "state.json"),
                log_file=str(root / "logs" / "sync.log"),
                backup_dir=str(root / "backups"),
            )
            self.assertIn("No log entries", read_log_tail(config))
            config.path(config.log_file).parent.mkdir(parents=True)
            config.path(config.log_file).write_text(
                "one\ntwo\nthree\n", encoding="utf-8"
            )
            self.assertTrue(read_log_tail(config, 2).endswith("two\nthree"))

            backup = config.path(config.backup_dir) / "20260101T120000000000Z-stardew-02bb8000"
            backup.mkdir(parents=True)
            entries = list_backups(config)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].kind, "Save backup")
            self.assertIn("stardew", entries[0].label)


if __name__ == "__main__":
    unittest.main()
