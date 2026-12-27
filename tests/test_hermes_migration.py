from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from bemtevi import integrations as integ


@pytest.mark.parametrize("app", ["hermes", "opencode"])
def test_update_preserves_local_files_and_rolls_back_failed_swap(tmp_path, monkeypatch, app):
    dest = integ.install_native_plugin(app, tmp_path / "plugins" / "bemtevi")
    custom = dest / "extras" / "user.txt"
    custom.parent.mkdir()
    custom.write_bytes(b"local")
    integ.install_native_plugin(app, dest)
    assert custom.read_bytes() == b"local"
    old = dest / "README.md"
    old.write_bytes(b"original")
    rename = Path.rename

    def fail_swap(path, target):
        if target == dest and path.name == "new":
            raise PermissionError("busy")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_swap)
    with pytest.raises(PermissionError):
        integ.install_native_plugin(app, dest)
    assert old.read_bytes() == b"original" and custom.read_bytes() == b"local"
    assert list(dest.parent.iterdir()) == [dest]


def test_staging_failure_keeps_previous_plugin(tmp_path, monkeypatch):
    dest = integ.install_native_plugin("hermes", tmp_path / "bemtevi")
    old = (dest / "plugin.yaml").read_bytes()
    monkeypatch.setattr(integ, "_populate_plugin", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        integ.install_native_plugin("hermes", dest)
    assert (dest / "plugin.yaml").read_bytes() == old
    assert list(tmp_path.iterdir()) == [dest]


def test_setup_preserves_foreign_plugin(tmp_path):
    dest = tmp_path / "bemtevi"
    dest.mkdir()
    manifest = dest / "plugin.yaml"
    manifest.write_bytes(b"name: other")
    with pytest.raises(ValueError, match="ocupado"):
        integ.install_native_plugin("hermes", dest)
    assert list(dest.iterdir()) == [manifest] and manifest.read_bytes() == b"name: other"


def test_concurrent_addition_aborts_swap(tmp_path, monkeypatch):
    dest = integ.install_native_plugin("hermes", tmp_path / "bemtevi")
    new_file = dest / "added.txt"
    stage = integ._populate_plugin

    def concurrent(*args):
        stage(*args)
        new_file.write_bytes(b"preserve")

    monkeypatch.setattr(integ, "_populate_plugin", concurrent)
    with pytest.raises(RuntimeError, match="mudou"):
        integ.install_native_plugin("hermes", dest)
    assert new_file.read_bytes() == b"preserve"


@pytest.mark.parametrize("mcp", [False, True])
@pytest.mark.parametrize("outcome", ["missing", "failed", "unchanged", "unrelated", "success"])
def test_activation_is_verified_before_switch(tmp_path, monkeypatch, mcp, outcome):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("BEMTEVI_NO_CLI_ENABLE")
    monkeypatch.setattr(integ.shutil, "which", lambda name: None if outcome == "missing" else name)
    config = tmp_path / "config.yaml"
    original = "model: demo\nmcp_servers:\n  other:\n    command: other\n"
    if not mcp:
        original += "  bemtevi:\n    command: old\n"
    source, target = ("bemtevi", "bemtevi-popup") if mcp else ("bemtevi-popup", "bemtevi")
    original += f"plugins:\n  enabled: [other, {source}]\n"
    config.write_text(original, encoding="utf-8")
    legacy = tmp_path / "plugins" / "bemtevi-popup" / "__init__.py"
    if not mcp:
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(b"legacy")

    def enable(args, **kwargs):
        assert args[1:] == ["plugins", "enable", target]
        assert kwargs["check"]
        assert kwargs["env"]["HERMES_DISABLE_LAZY_INSTALLS"] == "1"
        path = Path(kwargs["env"]["HERMES_HOME"]) / "config.yaml"
        assert path != config and config.read_text(encoding="utf-8") == original
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if outcome != "unchanged":
            data["plugins"]["enabled"].append(target)
        if outcome == "unrelated":
            data.pop("model")
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        if outcome == "failed":
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(integ.subprocess, "run", enable)
    result = integ.setup_hermes(write=True, mcp=mcp)
    assert not list(tmp_path.glob(".bemtevi-*"))
    if outcome != "success":
        assert not result["config_ok"] and not result["wrote_config"]
        assert config.read_text(encoding="utf-8") == original
        if not mcp:
            assert legacy.read_bytes() == b"legacy"
        return
    assert result["config_ok"] and result["wrote_config"]
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert data["model"] == "demo"
    assert data["mcp_servers"]["other"] == {"command": "other"}
    assert ("bemtevi" in data["mcp_servers"]) == mcp
    assert data["plugins"]["enabled"] == ["other", target]
    assert config.with_suffix(".yaml.bak").read_text(encoding="utf-8") == original


def test_legacy_launcher_does_not_depend_on_hermes_path(tmp_path, monkeypatch):
    exe = tmp_path / "Instalação local" / "bemtevi.exe"
    monkeypatch.setattr(integ, "mcp_command", lambda: (str(exe), ["mcp"]))
    namespace = {}
    exec(integ.hermes_plugin_files()["__init__.py"], namespace)
    run = Mock(return_value=Mock(stdout="ok"))
    monkeypatch.setattr(integ.subprocess, "run", run)
    assert namespace["_open_popup"]("hide") == "ok"
    assert run.call_args.args[0] == [str(exe), "popup", "--hide", "--quiet"]
