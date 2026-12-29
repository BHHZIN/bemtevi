"""Local window selection remains independent of provider credentials."""

import pytest

from bemtevi.config import Config
from bemtevi.workspace_setup_ui import apply_workspace_setup


@pytest.fixture
def profile(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    monkeypatch.setattr("bemtevi.workspace_setup_ui.available_windows", lambda: [
        ("App A", "hwnd:101:pid:10", True), ("App B", "hwnd:202:pid:20", False),
    ])
    return Config.load()


@pytest.mark.parametrize("selector", ["hwnd:101:pid:10", "hwnd:202:pid:20"])
def test_workspace_setup_persists_independent_automatic_input(profile, selector):
    profile.set("desktop.allow_legacy_global_touch", True)
    profile.save()
    config = apply_workspace_setup(selector, authorized=True)
    loaded = Config.load()
    assert config.get("desktop.workspace") == loaded.get("desktop.workspace") == selector
    assert loaded.get("desktop.workspace_input") == "auto"
    assert loaded.get("desktop.allow_legacy_global_touch") is False
    assert loaded.get("stream.mcp_continuous") is True
    assert loaded.role("planner") == profile.role("planner")


def test_blender_launcher_remembers_only_locally_selected_executable(profile, tmp_path):
    path = tmp_path / "blender.exe"
    config = apply_workspace_setup("hwnd:202:pid:20", authorized=True, blender_executable=path)
    assert config.get("desktop.blender_executable") == str(path)
    assert config.get("desktop.workspace_input") == "auto"
    apply_workspace_setup("hwnd:101:pid:10", authorized=True)
    assert Config.load().get("desktop.blender_executable") == str(path)


@pytest.mark.parametrize("selector,authorized", [("hwnd:101:pid:10", False), ("hwnd:101:pid:99", True)])
def test_workspace_setup_rejects_missing_authorization_or_replaced_window(profile, selector, authorized):
    with pytest.raises(ValueError):
        apply_workspace_setup(selector, authorized=authorized)
    assert not Config.load().get("desktop.workspace")


def test_retired_engine_config_keeps_workspace_and_other_provider_settings():
    config = Config({"realtime": {"mcp_enabled": True}, "popup": {"engine": "live"},
                     "desktop": {"workspace": "hwnd:101:pid:10", "workspace_input": "touch"},
                     "providers": {"openai": {"base_url": "https://example.invalid/v1"}}})
    assert config.get("realtime") is None and config.get("popup.engine") == "dive"
    assert config.get("desktop.workspace") == "hwnd:101:pid:10"
    assert config.get("providers.openai.base_url") == "https://example.invalid/v1"
