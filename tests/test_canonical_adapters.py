import gzip
import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from helpers import make_save
from stardewsync.adapters.melonx import MeloNXAdapter
from stardewsync.adapters.ryujinx import RyujinxAdapter
from stardewsync.canonical import (
    FORMAT_NAME,
    build_canonical_archive,
    validate_canonical_archive,
)

SAVE_ID = "Sunrise_777"
SAVE_DATA_ID = "0123456789abcdef"
CREATED_AT = "2026-12-12T00:00:00Z"


def _switch_save(root: Path) -> Path:
    save = make_save(root / SAVE_ID, SAVE_ID, day=12)
    farm_file = save / SAVE_ID
    farm_file.write_bytes(gzip.compress(farm_file.read_bytes(), mtime=0))
    return save


def _file_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _melonx_save(tmp_path: Path) -> Path:
    slot = tmp_path / "MeloNX" / "bis" / "user" / "save" / SAVE_DATA_ID / "0"
    seed = _switch_save(tmp_path / "seed")
    slot.mkdir(parents=True, exist_ok=True)
    for path in seed.iterdir():
        if path.is_file():
            shutil.copy2(path, slot / path.name)
    return slot


def test_melonx_native_save_exports_a_canonical_archive(tmp_path):
    native = _melonx_save(tmp_path)
    adapter = MeloNXAdapter()

    archive = adapter.export(native.parent, created_at=CREATED_AT)
    package = adapter.decode(archive)

    assert package.save_id == SAVE_ID
    assert package.manifest["source"]["emulator"] == "melonx"
    assert package.manifest["format"] == FORMAT_NAME
    assert set(package.files) == {"SaveGameInfo", SAVE_ID}
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        assert "manifest.json" in bundle.namelist()
        assert "save-data/SaveGameInfo" in bundle.namelist()
        assert f"save-data/{SAVE_ID}" in bundle.namelist()
        assert f"save-data/{SAVE_DATA_ID}/0/{SAVE_ID}" not in bundle.namelist()


def test_canonical_archive_reconstructs_melonx_slot_and_backs_up_prior_save(tmp_path):
    source = _melonx_save(tmp_path / "source")
    archive = MeloNXAdapter().export(source.parent, created_at=CREATED_AT)
    destination = tmp_path / "destination" / SAVE_DATA_ID
    old_save = _melonx_save(tmp_path / "old")
    destination.mkdir(parents=True)
    shutil.copytree(old_save, destination / "0")
    (destination / "0" / SAVE_ID).write_bytes(b"old valid farm copy")

    result = MeloNXAdapter().import_archive(archive, destination)

    installed = destination / "0"
    assert _file_hashes(installed) == _file_hashes(source)
    assert result["backup"] is not None
    assert Path(result["backup"]).is_dir()
    assert (Path(result["backup"]) / SAVE_ID).read_bytes() == b"old valid farm copy"


def test_ryujinx_native_save_exports_and_reconstructs_without_wrapper_paths(tmp_path):
    source = _switch_save(tmp_path / "Ryujinx" / "user" / "title" / "slot" / SAVE_ID)
    adapter = RyujinxAdapter()
    archive = adapter.export(source, created_at=CREATED_AT)
    package = adapter.decode(archive)
    destination = tmp_path / "restored" / SAVE_ID

    result = adapter.import_archive(archive, destination)

    assert package.manifest["source"]["emulator"] == "ryujinx"
    assert _file_hashes(destination) == _file_hashes(source)
    assert result["version"] == package.version_id
    assert not any(name.startswith("Ryujinx/") for name in package.files)


def test_melonx_to_ryujinx_round_trip_preserves_switch_save_bytes(tmp_path):
    melonx = _melonx_save(tmp_path / "melonx")
    archive = MeloNXAdapter().export(melonx.parent, created_at=CREATED_AT)
    ryujinx = tmp_path / "Ryujinx" / SAVE_ID

    RyujinxAdapter().import_archive(archive, ryujinx)

    assert _file_hashes(ryujinx) == _file_hashes(melonx)


def test_ryujinx_to_melonx_round_trip_preserves_switch_save_bytes(tmp_path):
    ryujinx = _switch_save(tmp_path / "Ryujinx" / SAVE_ID)
    archive = RyujinxAdapter().export(ryujinx, created_at=CREATED_AT)
    melonx = tmp_path / "MeloNX" / "bis" / "user" / "save" / SAVE_DATA_ID

    MeloNXAdapter().import_archive(archive, melonx)

    assert _file_hashes(melonx / "0") == _file_hashes(ryujinx)


def test_canonical_archive_is_reproducible_for_identical_input(tmp_path):
    save = _switch_save(tmp_path / SAVE_ID)

    first = build_canonical_archive(
        save,
        source_emulator="ryujinx",
        source_device="test-device",
        created_at=CREATED_AT,
    )
    second = build_canonical_archive(
        save,
        source_emulator="ryujinx",
        source_device="test-device",
        created_at=CREATED_AT,
    )

    assert first == second


def test_canonical_archive_rejects_modified_save_content(tmp_path):
    save = _switch_save(tmp_path / SAVE_ID)
    archive = bytearray(
        build_canonical_archive(
            save,
            source_emulator="ryujinx",
            source_device="test-device",
            created_at=CREATED_AT,
        )
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        entries = {name: bundle.read(name) for name in bundle.namelist()}
    entries[f"save-data/{SAVE_ID}"] += b"tampered"

    forged = io.BytesIO()
    with zipfile.ZipFile(forged, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, content in entries.items():
            bundle.writestr(name, content)

    with pytest.raises(ValueError, match="integrity"):
        validate_canonical_archive(forged.getvalue())


def test_melonx_adapter_rejects_working_slot_and_unknown_save_data_id(tmp_path):
    slot = tmp_path / "MeloNX" / "save" / SAVE_DATA_ID / "1"
    seed = _switch_save(tmp_path / "seed")
    slot.mkdir(parents=True)
    for path in seed.iterdir():
        if path.is_file():
            shutil.copy2(path, slot / path.name)
    adapter = MeloNXAdapter()

    with pytest.raises(ValueError, match="working slot"):
        adapter.export(slot)
    with pytest.raises(ValueError, match="16-digit"):
        adapter.export(_switch_save(tmp_path / "MeloNX" / "save" / "not-an-id" / "0"))
