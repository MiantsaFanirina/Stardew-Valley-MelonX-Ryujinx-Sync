"""Pair saves by title id, and copy them only in the direction a session allows."""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

from switchsync.engine import CLOSE, OPEN, classify, execute_plan, inspect_pair, transfer
from switchsync.identity import SaveIdentityError, read_save_identity
from switchsync.inventory import (
    SaveLocation,
    content_files,
    has_content,
    hash_tree,
    pair_saves,
    scan_saves,
)
from switchsync.logging_setup import Logger
from switchsync.state import SaveBaseline, SyncState

STARDEW = 0x0100E65002BB8000
PERSONA = 0x01005CA01580E000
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


class IdentityTests(unittest.TestCase):
    def test_folder_names_do_not_decide_the_game(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            icloud = root / "icloud"
            ryujinx = root / "ryujinx"
            make_save(icloud, "000000000000000b", PERSONA, {"0/SYSTEM/SYSTEM.DAT": b"persona-phone"})
            make_save(icloud, "000000000000000c", STARDEW, {"0/FaniriFarm/farm": b"phone-farm"})
            make_save(ryujinx, "000000000000000a", PERSONA, {"0/SYSTEM/SYSTEM.DAT": b"persona-pc"})
            make_save(ryujinx, "000000000000000b", STARDEW, {"0/startup_preferences": b"pc-only"})

            names = {
                f"{STARDEW:016x}": "Stardew Valley",
                f"{PERSONA:016x}": "Persona 5 Royal",
            }
            pairs, problems = pair_saves(scan_saves(icloud, names), scan_saves(ryujinx, names))
            self.assertEqual(problems, [])
            by_title = {pair.identity.title_id: pair for pair in pairs}
            stardew = by_title[f"{STARDEW:016x}"]
            persona = by_title[f"{PERSONA:016x}"]
            self.assertEqual(stardew.game_name, "Stardew Valley")
            self.assertEqual(stardew.icloud.save_id, "000000000000000c")
            self.assertEqual(stardew.ryujinx.save_id, "000000000000000b")
            self.assertEqual(persona.icloud.save_id, "000000000000000b")
            self.assertEqual(persona.ryujinx.save_id, "000000000000000a")

    def test_mismatched_headers_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            save_dir = make_save(Path(temporary), "0000000000000001", STARDEW, {})
            (save_dir / "ExtraData1").write_bytes(extra(PERSONA))
            with self.assertRaises(SaveIdentityError):
                read_save_identity(save_dir)

    def test_renamed_header_is_still_found(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            save_dir = make_save(Path(temporary), "0000000000000001", STARDEW, {})
            (save_dir / "ExtraData0").rename(save_dir / "ExtraData0(1)")
            identity = read_save_identity(save_dir)
            self.assertEqual(identity.title_id, f"{STARDEW:016x}")
            self.assertTrue((save_dir / "ExtraData0(1)").is_file())

    def test_renamed_header_is_put_back_under_its_plain_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_dir = make_save(root, "0000000000000001", STARDEW, {})
            (save_dir / "ExtraData0").rename(save_dir / "ExtraData0(1)")
            identity = read_save_identity(save_dir, repair=True, quarantine_root=root / "quarantine")
            self.assertEqual(identity.title_id, f"{STARDEW:016x}")
            self.assertTrue((save_dir / "ExtraData0").is_file())
            self.assertFalse((save_dir / "ExtraData0(1)").exists())
            self.assertEqual(read_save_identity(save_dir).title_id, f"{STARDEW:016x}")

    def test_empty_header_is_replaced_by_the_renamed_copy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_dir = make_save(root, "0000000000000001", STARDEW, {})
            (save_dir / "ExtraData1").rename(save_dir / "ExtraData1(1)")
            (save_dir / "ExtraData1").write_bytes(bytes(0x200))
            read_save_identity(save_dir, repair=True, quarantine_root=root / "quarantine")
            self.assertEqual((save_dir / "ExtraData1").read_bytes(), extra(STARDEW))
            quarantined = list((root / "quarantine").rglob("ExtraData1"))
            self.assertEqual(len(quarantined), 1)


class DuplicateFolderTests(unittest.TestCase):
    def test_newest_folder_with_the_same_title_is_paired(self) -> None:
        """A stale copy must not hide the live save the game writes."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            icloud = root / "icloud"
            ryujinx = root / "ryujinx"
            phone = make_save(
                icloud, "000000000000000a", STARDEW, {"0/user1.dat": b"phone" * 20}
            )
            stale = make_save(
                ryujinx, "0000000000000003", STARDEW, {"0/user1.dat": b"phone" * 20}
            )
            live = make_save(
                ryujinx, "000000000000000c", STARDEW, {"0/user1.dat": b"pc" * 20}
            )
            os.utime(stale / "0" / "user1.dat", (1_700_000_000, 1_700_000_000))
            os.utime(live / "0" / "user1.dat", (1_800_000_000, 1_800_000_000))

            names = {f"{STARDEW:016x}": "Stardew Valley"}
            pairs, problems = pair_saves(
                scan_saves(icloud, names), scan_saves(ryujinx, names)
            )
            self.assertEqual(len(pairs), 1)
            self.assertEqual(pairs[0].icloud.save_id, "000000000000000a")
            self.assertEqual(pairs[0].ryujinx.save_id, "000000000000000c")
            self.assertTrue(problems)


class DuplicateTests(unittest.TestCase):
    def test_only_identical_numbered_copies_are_moved(self) -> None:
        from switchsync.duplicates import clean_duplicates, find_duplicates

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save = make_save(
                root / "saves",
                "0000000000000001",
                STARDEW,
                {
                    "0/option.sav": b"same",
                    "0/option 4.sav": b"same",
                    "0/option 2.sav": b"other",
                    "0/caption 2.jpg": b"alone",
                },
            )
            found = find_duplicates(save)
            self.assertEqual([item.copy.name for item in found], ["option 4.sav"])
            logger = Logger(root / "log.txt", echo=False)
            moved = clean_duplicates(save, root / "backups", logger)
            self.assertEqual(moved, 1)
            self.assertFalse((save / "0/option 4.sav").exists())
            self.assertTrue((save / "0/option.sav").is_file())
            self.assertTrue((save / "0/option 2.sav").is_file())
            self.assertTrue((save / "0/caption 2.jpg").is_file())


class DecisionTests(unittest.TestCase):
    def test_open_never_pushes_and_close_never_pulls(self) -> None:
        baseline = SaveBaseline(
            identity_key="k",
            title_id="t",
            game_name="Game",
            icloud_save_id="1",
            ryujinx_save_id="2",
            icloud_files={"0/a": "same"},
            ryujinx_files={"0/a": "same"},
        )
        icloud_new = {"0/a": "phone"}
        ryujinx_new = {"0/a": "pc"}
        original = {"0/a": "same"}
        self.assertEqual(classify(icloud_new, original, baseline, OPEN), "pull")
        self.assertEqual(classify(original, ryujinx_new, baseline, OPEN), "keep_local")
        self.assertEqual(classify(original, ryujinx_new, baseline, CLOSE), "push")
        self.assertEqual(classify(icloud_new, original, baseline, CLOSE), "icloud_ahead")
        # Both sides moved: the newest one wins, in the allowed direction only.
        self.assertEqual(classify(icloud_new, ryujinx_new, baseline, OPEN, "icloud"), "pull")
        self.assertEqual(classify(icloud_new, ryujinx_new, baseline, OPEN, "ryujinx"), "keep_local")
        self.assertEqual(classify(icloud_new, ryujinx_new, baseline, CLOSE, "ryujinx"), "push")
        self.assertEqual(classify(icloud_new, ryujinx_new, baseline, CLOSE, "icloud"), "icloud_ahead")
        self.assertEqual(classify(original, original, None, OPEN), "establish_baseline")
        self.assertEqual(classify(icloud_new, original, None, OPEN, "icloud"), "pull")
        self.assertEqual(classify(icloud_new, original, None, CLOSE, "ryujinx"), "push")

    def test_newest_save_wins_when_the_copies_differ(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            icloud = root / "icloud"
            ryujinx = root / "ryujinx"
            phone = make_save(
                icloud,
                "000000000000000c",
                STARDEW,
                {"0/FaniriFarm/farm": b"phone-farm"},
            )
            pc = make_save(
                ryujinx,
                "000000000000000b",
                STARDEW,
                {"0/startup_preferences": b"pc-prefs"},
            )
            names = {f"{STARDEW:016x}": "Stardew Valley"}
            pair = pair_saves(scan_saves(icloud, names), scan_saves(ryujinx, names))[0][0]

            os.utime(pc / "0" / "startup_preferences", (1_700_000_000, 1_700_000_000))
            os.utime(phone / "0" / "FaniriFarm" / "farm", (1_800_000_000, 1_800_000_000))
            plan = inspect_pair(pair, None, OPEN)
            self.assertEqual(plan.action, "pull")
            self.assertIn("iCloud save is newer", plan.detail)

            # A tie in file times counts as iCloud being newer.
            os.utime(phone / "0" / "FaniriFarm" / "farm", (1_700_000_000, 1_700_000_000))
            self.assertEqual(inspect_pair(pair, None, OPEN).action, "pull")
            os.utime(phone / "0" / "FaniriFarm" / "farm", (1_600_000_000, 1_600_000_000))
            self.assertEqual(inspect_pair(pair, None, OPEN).action, "keep_local")
            plan = inspect_pair(pair, None, CLOSE)
            self.assertEqual(plan.action, "push")
            self.assertIn("Ryujinx save is newer", plan.detail)


class CopyTests(unittest.TestCase):
    def test_both_directions_keep_the_local_folder_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            icloud = root / "icloud"
            ryujinx = root / "ryujinx"
            phone = make_save(
                icloud,
                "000000000000000c",
                STARDEW,
                {
                    "0/FaniriFarm/farm": b"phone-farm",
                    "1/FaniriFarm/farm": b"phone-farm",
                    "0/startup_preferences": b"phone-prefs",
                },
            )
            pc = make_save(
                ryujinx,
                "000000000000000b",
                STARDEW,
                {"0/startup_preferences": b"pc-prefs", "1/startup_preferences": b"pc-prefs"},
            )
            names = {f"{STARDEW:016x}": "Stardew Valley"}
            pair = pair_saves(scan_saves(icloud, names), scan_saves(ryujinx, names))[0][0]
            logger = Logger(root / "test.log", echo=False)
            state = SyncState()
            os.utime(phone / "0" / "startup_preferences", (1_700_000_000, 1_700_000_000))
            os.utime(pc / "0" / "startup_preferences", (1_800_000_000, 1_800_000_000))
            plan = inspect_pair(pair, None, OPEN)
            self.assertEqual(plan.action, "keep_local")
            execute_plan(pair, plan, state, root / "backups", 5, 0, logger, write=False)
            self.assertEqual((pc / "0" / "startup_preferences").read_bytes(), b"pc-prefs")
            self.assertFalse((pc / "0" / "FaniriFarm").exists())

            plan.action = "pull"
            execute_plan(pair, plan, state, root / "backups", 5, 0, logger, write=True)
            self.assertEqual((pc / "0" / "FaniriFarm" / "farm").read_bytes(), b"phone-farm")
            self.assertEqual((pc / "0" / "startup_preferences").read_bytes(), b"phone-prefs")
            self.assertTrue((pc / ".lock").is_file())
            self.assertEqual(pc.name, "000000000000000b")
            self.assertEqual(hash_tree_payload(phone), hash_tree_payload(pc))
            backed_up = next((root / "backups").iterdir())
            self.assertEqual((backed_up / "0" / "startup_preferences").read_bytes(), b"pc-prefs")

            (pc / "0" / "startup_preferences").write_bytes(b"played-on-pc")
            (pc / "1" / "startup_preferences").write_bytes(b"played-on-pc")
            push = inspect_pair(pair, state.saves[pair.identity.key], CLOSE)
            self.assertEqual(push.action, "push")
            execute_plan(pair, push, state, root / "backups", 5, 0, logger, write=True)
            self.assertEqual((phone / "0" / "startup_preferences").read_bytes(), b"played-on-pc")
            self.assertEqual(phone.name, "000000000000000c")
            self.assertEqual(hash_tree_payload(phone), hash_tree_payload(pc))

    def test_failed_copy_restores_the_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            (source / "ExtraData0").write_bytes(extra(STARDEW))
            (destination / "keep").write_bytes(b"original")
            (source / "block").write_bytes(b"new")

            real_copy = __import__("switchsync.backup", fromlist=["copy_verified"]).copy_verified

            def fail_second(src, dest):
                if dest.name == "block":
                    raise OSError("disk full")
                return real_copy(src, dest)

            import switchsync.engine as engine

            original = engine.copy_verified
            engine.copy_verified = fail_second
            try:
                with self.assertRaises(OSError):
                    transfer(source, destination, root / "backups", "game", 5, 0)
            finally:
                engine.copy_verified = original
            self.assertEqual((destination / "keep").read_bytes(), b"original")
            self.assertFalse((destination / "block").exists())


def hash_tree_payload(save_dir: Path) -> dict[str, str]:
    from switchsync.inventory import content_files

    return hash_tree(content_files(save_dir))


class DetectionTests(unittest.TestCase):
    """Games are identified by the title id inside the save header, never by
    the numbered folder name. MelonX and Ryujinx allocate folder ids
    independently, so the same folder name can be a different game on each
    side."""

    HK = 0x0100633007D48000  # Hollow Knight

    def test_game_identity_read_from_header_not_folder_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            # Folder name looks like a random save id, but the header says
            # Hollow Knight. The header must win.
            save_dir = make_save(
                root, "00000000000099999999", self.HK, {"0/shared.dat": b"hk"}
            )
            identity = read_save_identity(save_dir)
            self.assertEqual(identity.title_id, f"{self.HK:016x}")

    def test_folder_without_valid_header_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            not_a_save = root / "0000000000000001"
            not_a_save.mkdir()
            (not_a_save / "readme.txt").write_text("not a save")
            names = {}
            locations = scan_saves(root, names)
            self.assertEqual(locations, [])

    def test_header_only_save_has_no_game_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_dir = make_save(root, "0000000000000001", self.HK, {})
            identity = read_save_identity(save_dir)
            location = SaveLocation(
                save_id="0000000000000001",
                path=save_dir,
                identity=identity,
                game_name="Hollow Knight",
            )
            self.assertFalse(has_content(location))

    def test_icloud_only_hollow_knight_is_imported_to_pc(self) -> None:
        """Mirror of the user's report: Hollow Knight save id
        000000000000000a exists on iCloud/the phone and must be copied into a
        new folder on the PC when Ryujinx opens."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            icloud = root / "icloud" / "save"
            ryujinx = root / "ryujinx" / "bis" / "user" / "save"
            icloud.mkdir(parents=True)
            ryujinx.mkdir(parents=True)
            phone = make_save(
                icloud,
                "000000000000000a",
                self.HK,
                {
                    "0/shared.dat": b"phone-shared",
                    "0/user1.dat": b"phone-user",
                    "1/shared.dat": b"phone-shared",
                    "1/user1.dat": b"phone-user",
                },
            )
            names = {f"{self.HK:016x}": "Hollow Knight"}
            pairs, problems = pair_saves(
                scan_saves(icloud, names), scan_saves(ryujinx, names)
            )
            self.assertEqual(problems, [])
            self.assertEqual(len(pairs), 1)
            pair = pairs[0]
            self.assertFalse(pair.paired)
            self.assertEqual(pair.icloud.save_id, "000000000000000a")
            self.assertIsNone(pair.ryujinx)

            # Ryujinx opening pulls the iCloud-only save into a new PC folder.
            plan = inspect_pair(
                pair, None, OPEN, icloud_root=icloud, ryujinx_root=ryujinx
            )
            self.assertEqual(plan.action, "create")
            self.assertEqual(plan.new_save_path, str(ryujinx / "0000000000000001"))

            logger = Logger(root / "test.log", echo=False)
            state = SyncState()
            execute_plan(
                pair, plan, state, root / "backups", 5, 0, logger, write=True
            )
            new_dir = ryujinx / "0000000000000001"
            self.assertTrue((new_dir / "ExtraData0").is_file())
            self.assertEqual(
                (new_dir / "0" / "shared.dat").read_bytes(), b"phone-shared"
            )
            self.assertEqual(
                (new_dir / "0" / "user1.dat").read_bytes(), b"phone-user"
            )
            # The local folder id stays 0000000000000001; the game is Hollow
            # Knight because the header says so.
            self.assertEqual(new_dir.name, "0000000000000001")


if __name__ == "__main__":
    unittest.main()
