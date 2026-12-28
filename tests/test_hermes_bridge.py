"""The plugin runs under Hermes' interpreter without importing bemtevi or its dependencies."""

import importlib.util
import io
import json
import threading
from unittest.mock import Mock

import pytest
import yaml

from bemtevi import integrations
from bemtevi.integrations import native_plugin_source


@pytest.fixture()
def plugin():
    path = native_plugin_source("hermes") / "bridge.py"
    spec = importlib.util.spec_from_file_location("hermes_bridge_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_manifest_declares_native_tools():
    manifest = yaml.safe_load((native_plugin_source("hermes") / "plugin.yaml").read_text(encoding="utf-8"))
    names = manifest["provides_tools"]
    assert len(names) == len(set(names)) == 9
    assert set(names) == {"bemtevi_" + name for name in (
        "observe", "act", "run_task", "task_status", "stop", "set_mode", "models", "confirm", "popup",
    )}
    assert manifest["requires_hermes"] == ">=1.1.0"


def test_old_process_cannot_consume_replies_or_fail_reconnected_session(plugin):
    bridge = plugin._Bridge()
    bridge._proc = Mock()
    bridge._ready = True
    event = threading.Event()
    bridge._pending[7] = (event, {})
    old_proc = Mock(stdout=io.StringIO('{"id": 7, "result": {"old": true}}\n'))
    bridge._reader(old_proc)
    assert bridge._ready and 7 in bridge._pending and not event.is_set()


def test_reader_reports_bad_reply_and_unblocks_every_call_on_eof(plugin):
    bridge = plugin._Bridge()
    first, second = threading.Event(), threading.Event()
    bridge._pending = {1: (first, {}), 2: (second, {})}
    pending = bridge._pending.copy()
    proc = Mock(stdout=io.StringIO('{"id": 1}\n'))
    proc.poll.return_value = 2
    bridge._proc = proc
    bridge._ready = True
    bridge._reader(proc)
    assert first.is_set() and second.is_set() and not bridge._pending
    assert "inválida" in pending[1][1]["error"]
    assert "encerrou" in pending[2][1]["error"]
    assert not bridge._ready and bridge._proc is None


def test_cold_start_uses_one_handshake_and_preserves_tool_deadlines(plugin, monkeypatch):
    proc = Mock()
    proc.poll.return_value = None
    bridge = plugin._Bridge()
    start = Mock(side_effect=lambda: setattr(bridge, "_proc", proc))
    request = Mock(return_value={})
    monkeypatch.setattr(bridge, "_spawn", start)
    monkeypatch.setattr(bridge, "_request", request)
    bridge.call_tool("bemtevi_observe", {}, timeout_s=0.25)
    bridge.call_tool("bemtevi_act", {"commands": "click #2"}, timeout_s=0.5)
    start.assert_called_once()
    init, observe, act = request.call_args_list
    assert init.args[0] == "initialize"
    assert init.args[2] == (90 if plugin.sys.platform == "win32" else 30)
    assert observe.args[2] == 0.25 and act.args[2] == 0.5
    assert proc.stdin.write.call_count == 1
    assert "notifications/initialized" in proc.stdin.write.call_args.args[0]


def test_failed_initialize_shuts_down_without_dispatching_input(plugin, monkeypatch):
    bridge = plugin._Bridge()
    proc = Mock()
    proc.poll.return_value = None
    bridge._proc = proc
    request = Mock(side_effect=TimeoutError("initialize"))
    shutdown = Mock()
    monkeypatch.setattr(bridge, "_request", request)
    monkeypatch.setattr(bridge, "_shutdown", shutdown)
    with pytest.raises(TimeoutError):
        bridge.call_tool("bemtevi_act", {"commands": "click #2"})
    assert request.call_count == 1 and request.call_args.args[0] == "initialize"
    shutdown.assert_called_once_with(proc)
    assert bridge._proc is None and not bridge._ready


def test_timeout_never_replays_an_action(plugin):
    bridge = plugin._Bridge()
    proc = Mock()
    proc.poll.return_value = None
    bridge._proc, bridge._ready = proc, True
    with pytest.raises(TimeoutError):
        bridge.call_tool("bemtevi_act", {"commands": "click #2"}, timeout_s=0)
    assert not bridge._pending
    requests = [json.loads(c.args[0]) for c in proc.stdin.write.call_args_list]
    assert [r["params"]["name"] for r in requests] == ["bemtevi_act", "bemtevi_stop"]
    bridge.close()
    proc.stdin.close.assert_called_once()
    proc.terminate.assert_not_called()


@pytest.mark.parametrize("tool", ["bemtevi_act", "bemtevi_run_task"])
def test_sdk_interrupt_cancels_input_on_the_same_child(plugin, tool):
    bridge = plugin._Bridge()
    proc = Mock()
    proc.poll.return_value = None
    bridge._proc, bridge._ready = proc, True
    interrupted = Mock(side_effect=[False, True])
    with pytest.raises(InterruptedError):
        bridge.call_tool(tool, {}, interrupted=interrupted)
    assert not bridge._pending
    requests = [json.loads(c.args[0]) for c in proc.stdin.write.call_args_list]
    assert [r["params"]["name"] for r in requests] == [tool, "bemtevi_stop"]
    assert bridge._proc is proc
    bridge.close()


def test_sdk_child_inherits_the_serving_profile(plugin, monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "other"))
    monkeypatch.setattr(plugin, "_find_bemtevi", lambda: "bemtevi")
    start = Mock()
    monkeypatch.setattr(plugin.subprocess, "Popen", start)
    home = tmp_path / "owner"
    bridge = plugin._Bridge(profile_home=home)
    monkeypatch.setattr(bridge, "_reader", lambda proc: None)
    bridge._spawn()
    assert start.call_args.kwargs["env"]["HERMES_HOME"] == str(home)


def test_handshake_failure_closes_child(plugin, monkeypatch):
    bridge = plugin._Bridge()
    proc = Mock()
    proc.poll.return_value = None
    bridge._proc = proc
    monkeypatch.setattr(bridge, "_request", Mock(side_effect=RuntimeError("no handshake")))
    with pytest.raises(RuntimeError, match="handshake"):
        bridge.ensure()
    assert bridge._proc is None and not bridge._ready
    proc.stdin.close.assert_called_once()


def test_error_is_not_forwarded_as_visual_success(plugin):
    result = {"isError": True, "content": [{"type": "image", "data": "abc"}]}
    assert plugin._convert(result).startswith("erro")


@pytest.mark.parametrize("items", ["[other, bemtevi]", "\n  - bemtevi", "\n    - bemtevi\n    - other"])
def test_switch_to_direct_mcp_disables_native_tools_only_once(monkeypatch, tmp_path, items):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    integrations.setup_hermes()
    path = tmp_path / "config.yaml"
    original = f"# stays\nplugins:\n  enabled: {items}\nmodel: test\n"
    path.write_text(original, encoding="utf-8")
    result = integrations.setup_hermes(write=True, mcp=True)
    assert result["config_ok"] and result["wrote_config"]
    assert path.with_suffix(".yaml.bak").read_text(encoding="utf-8") == original
    updated = path.read_text(encoding="utf-8")
    assert "# stays" in updated
    data = yaml.safe_load(updated)
    assert data["plugins"]["enabled"] == (["other"] if "other" in items else [])
    assert "bemtevi" in data["mcp_servers"] and data["model"] == "test"
    status = integrations.integration_status()
    assert status["hermes_ready"] and not status["hermes_enabled"]
    assert not integrations.setup_hermes(write=True, mcp=True)["wrote_config"]


def test_migration_leaves_ambiguous_configuration_intact(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    enable = Mock()
    monkeypatch.setattr(integrations, "_enable_hermes_plugin", enable)
    path = tmp_path / "config.yaml"
    original = "mcp_servers: {bemtevi: {command: existing}}\nplugins: {enabled: [bemtevi]}\n"
    path.write_text(original, encoding="utf-8")
    result = integrations.setup_hermes(write=True)
    assert not result["config_ok"] and not result["wrote_config"]
    assert path.read_text(encoding="utf-8") == original
    assert not integrations.integration_status()["hermes_ready"]
    enable.assert_not_called()


def test_native_setup_does_not_delete_nested_server_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    path = tmp_path / "config.yaml"
    original = "mcp_servers:\n  other:\n    env:\n      bemtevi:\n        custom: true\n"
    path.write_text(original, encoding="utf-8")
    result = integrations.setup_hermes(write=True)
    assert result["config_ok"] and not result["wrote_config"]
    assert path.read_text(encoding="utf-8") == original
