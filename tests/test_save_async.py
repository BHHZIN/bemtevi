"""Saving settings must never freeze the app (slow integration setup runs off the Tk thread)."""

from __future__ import annotations


def test_hermes_enable_skips_slow_cli_when_plugin_already_enabled(tmp_path):
    from bemtevi import integrations as integ

    home = tmp_path / "hermes"
    (home / "plugins" / "bemtevi").mkdir(parents=True)
    (home / "config.yaml").write_text("plugins:\n  enabled:\n    - other\n    - bemtevi\n", encoding="utf-8")
    assert integ._hermes_plugin_enabled_in_config((home / "config.yaml").read_text(encoding="utf-8"), "bemtevi") is True
    assert integ._hermes_plugin_enabled_in_config((home / "config.yaml").read_text(encoding="utf-8"), "missing") is False
    note = integ._enable_hermes_plugin(home, "bemtevi")
    assert "já instalado e habilitado" in note  # no subprocess call

    # Not listed in plugins.enabled → falls back to the guidance/CLI path (no crash, no hang).
    (home / "config.yaml").write_text("plugins:\n  enabled:\n    - other\n", encoding="utf-8")
    note2 = integ._enable_hermes_plugin(home, "bemtevi")
    assert "bemtevi" in note2
