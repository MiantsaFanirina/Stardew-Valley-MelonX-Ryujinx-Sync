import json
import io
import zipfile

import pytest

from helpers import make_save
from stardewsync.canonical import build_canonical_archive, read_native_save_archive
from stardewsync.cloud_agent import load_config


def test_agent_config_requires_https_cloud_and_loopback_local(tmp_path):
    config_path = tmp_path / "agent.json"
    config_path.write_text(
        json.dumps(
            {
                "cloud_url": "https://example.vercel.app",
                "local_url": "http://127.0.0.1:8000",
            }
        ),
        encoding="utf-8",
    )

    config = load_config(config_path)

    assert config.cloud_url == "https://example.vercel.app"
    assert config.local_url == "http://127.0.0.1:8000"
    assert config.poll_seconds == 30


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cloud_url", "http://example.vercel.app"),
        ("local_url", "http://192.168.1.10:8000"),
        ("local_url", "https://127.0.0.1:8000"),
        ("local_url", "http://localhost:8000/path"),
    ],
)
def test_agent_config_rejects_insecure_or_nonlocal_urls(tmp_path, field, value):
    config = {
        "cloud_url": "https://example.vercel.app",
        "local_url": "http://127.0.0.1:8000",
    }
    config[field] = value
    config_path = tmp_path / "agent.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(ValueError):
        load_config(config_path)


def test_agent_accepts_native_save_zip_and_wraps_only_valid_canonical_data(tmp_path):
    save = make_save(tmp_path / "Seed_17", "Seed_17")
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for path in save.iterdir():
            archive.write(path, path.name)

    save_id, files, metadata = read_native_save_archive(raw.getvalue())
    canonical = build_canonical_archive(
        save,
        source_emulator="ryujinx",
        source_device="test-device",
        created_at="2026-12-12T00:00:00Z",
    )

    assert save_id == "Seed_17"
    assert set(files) == {"SaveGameInfo", "Seed_17"}
    assert metadata["save_id"] == save_id
    assert canonical
    with pytest.raises(ValueError, match="ZIP"):
        read_native_save_archive(b"not a zip")
