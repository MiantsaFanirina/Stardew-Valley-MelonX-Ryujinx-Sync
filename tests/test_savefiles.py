"""Unit tests for save parsing, hashing, validation and ranking."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from helpers import make_save

from stardewsync.fsutil import UnsafePathError
from stardewsync.savefiles import (
    InvalidSaveError,
    Manifest,
    build_manifest,
    compute_version_id,
    iter_save_files,
    parse_savegameinfo,
    rank_key,
    validate_save_dir,
)


def test_build_manifest_is_content_addressed(tmp_path: Path):
    a = make_save(tmp_path / "a" / "Farm_1")
    b = make_save(tmp_path / "b" / "Farm_1")
    ma = build_manifest(a)
    mb = build_manifest(b)
    assert ma.version_id == mb.version_id
    assert ma.version_id == compute_version_id(ma.files)
    assert ma.version_id != ""


def test_version_changes_when_content_changes(tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    before = build_manifest(save).version_id
    make_save(save, filler="y" * 256)
    after = build_manifest(save).version_id
    assert before != after


def test_parse_savegameinfo_extracts_metadata(tmp_path: Path):
    save = make_save(
        tmp_path / "Sunrise_42", year=3, season="fall", day=12, played=99_000_000
    )
    meta = parse_savegameinfo((save / "SaveGameInfo").read_bytes(), save.name)
    assert meta.farm_name == "Sunrise"
    assert meta.player_name == "Ada"
    assert meta.year == 3
    assert meta.season == 2
    assert meta.day == 12
    assert meta.in_game_day == 3 * 112 + 2 * 28 + 12
    assert meta.milliseconds_played == 99_000_000
    assert meta.unique_id == "42"
    assert "Y3" in meta.label


def test_wrapped_savegameinfo_root_is_accepted(tmp_path: Path):
    wrapped = (
        b"<?xml version='1.0'?><SaveGameInfo><Farmer><name>Bo</name>"
        b"<farmName>Wrapped</farmName><year>2</year><season>winter</season>"
        b"<day>4</day></Farmer></SaveGameInfo>"
    )
    meta = parse_savegameinfo(wrapped, "Wrapped_9")
    assert meta.farm_name == "Wrapped"
    assert meta.season == 3


def test_validate_rejects_missing_savegameinfo(tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    (save / "SaveGameInfo").unlink()
    result = validate_save_dir(save)
    assert not result.ok
    assert any("SaveGameInfo" in e for e in result.errors)


def test_validate_rejects_malformed_xml(tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    (save / "SaveGameInfo").write_text("<not-closed>", encoding="utf-8")
    result = validate_save_dir(save)
    assert not result.ok
    assert any("XML" in e for e in result.errors)


def test_validate_rejects_missing_main_file(tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    (save / "Farm_1").unlink()
    result = validate_save_dir(save)
    assert not result.ok
    assert any("main" in e.lower() for e in result.errors)


def test_validate_rejects_empty_folder(tmp_path: Path):
    empty = tmp_path / "Farm_1"
    empty.mkdir()
    result = validate_save_dir(empty)
    assert not result.ok


def test_iter_save_files_excludes_junk(tmp_path: Path):
    save = make_save(tmp_path / "Farm_1")
    (save / ".lock").write_text("lock")
    (save / "scratch.tmp").write_text("junk")
    (save / "nested").mkdir()
    (save / "nested" / "extra.dat").write_bytes(b"payload")
    names = {rel for rel, _ in iter_save_files(save)}
    assert names == {"SaveGameInfo", "Farm_1", "nested/extra.dat"}


def test_validate_accepts_gzip_compressed_main_file(tmp_path: Path):
    """Switch saves store the main farm file gzip-compressed; bytes are copied verbatim."""
    import gzip

    save = make_save(tmp_path / "Farm_1")
    main = save / "Farm_1"
    main.write_bytes(gzip.compress(main.read_bytes()))
    result = validate_save_dir(save)
    assert result.ok, result.errors
    assert result.meta is not None


def test_manifest_rejects_path_traversal():
    with pytest.raises(UnsafePathError):
        Manifest.from_dict(
            {
                "save_id": "Farm_1",
                "version": "x",
                "files": [{"path": "../escape", "sha256": "0" * 64, "size": 1}],
                "meta": {},
            }
        )


def test_rank_key_orders_in_game_progress():
    early = rank_key({"year": 1, "season": 0, "day": 10, "milliseconds_played": 9_000_000})
    later = rank_key({"year": 1, "season": 0, "day": 11, "milliseconds_played": 1})
    assert later > early

    next_season = rank_key({"year": 1, "season": 1, "day": 1})
    assert next_season > early


def test_rank_key_playtime_breaks_a_tie():
    a = rank_key({"year": 1, "season": 0, "day": 5, "milliseconds_played": 100})
    b = rank_key({"year": 1, "season": 0, "day": 5, "milliseconds_played": 200})
    assert b > a


def test_rank_key_equal_for_identical_metadata():
    a = rank_key({"year": 2, "season": 2, "day": 2, "milliseconds_played": 5, "game_version": "1.6.15"})
    b = rank_key({"year": 2, "season": 2, "day": 2, "milliseconds_played": 5, "game_version": "1.6.15"})
    assert a == b


def test_parse_rejects_wrong_root():
    with pytest.raises(InvalidSaveError):
        parse_savegameinfo(b"<Wrong/>")


def test_xml_with_entities_is_rejected_or_ignored(tmp_path: Path):
    """A save must never be interpreted as a recipe for XXE."""
    save = make_save(tmp_path / "Farm_1")
    (save / "SaveGameInfo").write_text(
        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
        "<Farmer><name>&e;</name></Farmer>",
        encoding="utf-8",
    )
    # Standard-library parsing either refuses the entity or yields literal text;
    # either way the server must not expose local files.
    try:
        meta = parse_savegameinfo((save / "SaveGameInfo").read_bytes())
        assert "root:" not in (meta.player_name or "")
    except (ET.ParseError, InvalidSaveError):
        pass
