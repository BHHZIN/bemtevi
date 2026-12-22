"""Integration status: native plugins count as installed; Hermes profile is auto-detected."""

from __future__ import annotations

import json


def test_integration_state_native_plugin_counts_as_installed():
    from bemtevi.onboard import integration_state

    native = {
        "hermes_skill": True, "hermes_config": False, "hermes_native": True, "hermes_ready": True,
        "opencode_skill": True, "opencode_config": False, "opencode_native": True, "opencode_ready": True,
        "claude_skill": True, "claude_config": True, "claude_ready": True,
    }
    assert integration_state(native, "hermes") == "installed"
    assert integration_state(native, "opencode") == "installed"
    assert integration_state(native, "claude-code") == "installed"
    # legacy/mixed states without the ready flag still classify sensibly
    partial = {"hermes_skill": True, "hermes_config": False, "hermes_native": False}
    assert integration_state(partial, "hermes") == "partial"
    assert integration_state({}, "opencode") == "missing"
    legacy = {"opencode_skill": False, "opencode_config": True}
    assert integration_state(legacy, "opencode") == "partial"  # MCP config exists without the skill


def test_integration_status_marks_native_hermes_and_opencode_ready(tmp_path, monkeypatch):
    from bemtevi.integrations import integration_status

    home = tmp_path / "hermes_profile"
    (home / "skills" / "desktop" / "bemtevi").mkdir(parents=True)
    (home / "skills" / "desktop" / "bemtevi" / "SKILL.md").write_text("skill", encoding="utf-8")
    (home / "plugins" / "bemtevi").mkdir(parents=True)
    (home / "plugins" / "bemtevi" / "__init__.py").write_text("# plugin\n", encoding="utf-8")
    (home / "config.yaml").write_text("plugins:\n  enabled:\n    - bemtevi\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))

    oc = tmp_path / "opencode"
    (oc / "skills" / "bemtevi").mkdir(parents=True)
    (oc / "skills" / "bemtevi" / "SKILL.md").write_text("skill", encoding="utf-8")
    (oc / "plugins" / "bemtevi").mkdir(parents=True)
    (oc / "plugins" / "bemtevi" / "index.js").write_text("// plugin\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    st = integration_status()
    assert st["hermes_skill"] and st["hermes_native"] and st["hermes_enabled"]
    assert st["hermes_config"] is False  # legacy MCP entry intentionally absent in native mode
    assert st["hermes_ready"] is True
    assert st["opencode_skill"] and st["opencode_native"] and st["opencode_ready"] is True
    # Disabling the native Hermes plugin in config.yaml makes it not-ready (partial) again.
    (home / "config.yaml").write_text("plugins:\n  enabled:\n    - other\n", encoding="utf-8")
    st2 = integration_status()
    assert st2["hermes_native"] is True and st2["hermes_enabled"] is False and st2["hermes_ready"] is False


def test_hermes_home_auto_detects_active_desktop_profile(tmp_path, monkeypatch):
    from bemtevi import integrations as integ

    local = tmp_path / "local"
    roaming = tmp_path / "roaming"
    root = local / "hermes"
    prof = root / "profiles" / "operator"
    prof.mkdir(parents=True)
    (prof / "config.yaml").write_text("model: {}\n", encoding="utf-8")
    (roaming / "Hermes").mkdir(parents=True)
    (roaming / "Hermes" / "active-profile.json").write_text(json.dumps({"profile": "operator"}), encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    assert integ.hermes_home() == prof

    # HERMES_HOME pointing at the profiles root (no config.yaml) also follows the active Desktop profile.
    monkeypatch.setenv("HERMES_HOME", str(root))
    assert integ.hermes_home() == prof

    # A concrete profile keeps priority; an arbitrary explicit dir stays as given (backward compatible).
    monkeypatch.setenv("HERMES_HOME", str(prof))
    assert integ.hermes_home() == prof
    other = tmp_path / "hermes_home"
    other.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(other))
    assert integ.hermes_home() == other
