from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from stardewsync.config import DEFAULT_TITLE_ID, Settings
from stardewsync import discovery
from stardewsync.discovery import candidate_roots, pc_save_target


def _settings_without_root(settings: Settings) -> Settings:
    return replace(
        settings,
        saves=replace(settings.saves, ryujinx_save_root=""),
    )


def _create_title_layout(root: Path) -> Path:
    (root / "0000000000000001" / DEFAULT_TITLE_ID / "0").mkdir(parents=True)
    return root


def test_discovers_standard_appdata_ryujinx_root(settings, tmp_path, monkeypatch):
    home = tmp_path / "home"
    appdata = tmp_path / "roaming"
    save_root = _create_title_layout(appdata / "Ryujinx" / "bis" / "user" / "save")
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(discovery, "_search_roots", lambda _: [home])
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    roots = candidate_roots(_settings_without_root(settings))

    assert roots == [("ryujinx", save_root)]


def test_discovers_portable_ryujinx_root(settings, tmp_path, monkeypatch):
    home = tmp_path / "home"
    save_root = _create_title_layout(
        home / "Games" / "Ryujinx-custom" / "portable" / "bis" / "user" / "save"
    )
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(discovery, "_search_roots", lambda _: [home])
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    roots = candidate_roots(_settings_without_root(settings))

    assert roots == [("ryujinx", save_root)]


def test_ambiguous_populated_roots_are_not_selected(settings, tmp_path, monkeypatch):
    home = tmp_path / "home"
    appdata = tmp_path / "roaming"
    _create_title_layout(appdata / "Ryujinx" / "bis" / "user" / "save")
    _create_title_layout(home / "Ryujinx" / "portable" / "bis" / "user" / "save")
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(discovery, "_search_roots", lambda _: [home])
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    automatic_settings = _settings_without_root(settings)

    assert candidate_roots(automatic_settings) == []
    with pytest.raises(ValueError, match="multiple Ryujinx save roots"):
        pc_save_target(automatic_settings, "Farm_1")
