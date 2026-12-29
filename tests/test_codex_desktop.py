"""Safety of the desktop MCP launched from Codex, without real desktop input."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi import codex_warm, mcp_clients
from bemtevi.config import Config
from bemtevi.core import consent, workspace
from bemtevi.core.desktop import WindowsDesktop
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import Mode
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime, _legacy_touch_allowed


@pytest.mark.parametrize("name", ["codex-mcp-client", "hermes-bemtevi-plugin", "opencode-bemtevi", "claude-code"])
def test_mcp_pointer_label_from_handshake_only(name):
    from bemtevi.core.workspace_pointer import WorkspacePointer, pointer_sprite
    from bemtevi.mcp_server import _identify_pointer

    pointer = WorkspacePointer()
    rt = SimpleNamespace(desktop=SimpleNamespace(mcp_pointer=pointer), isolated=False)
    info = SimpleNamespace(name=name)
    ctx = SimpleNamespace(session=SimpleNamespace(client_params=SimpleNamespace(client_info=info)))
    _identify_pointer(rt, ctx)
    assert pointer.client == name
    assert pointer_sprite(client=name).tobytes() != pointer_sprite().tobytes()
    assert pointer_sprite(1, client=name).tobytes() == pointer_sprite(1).tobytes()


def test_unknown_mcp_client_never_draws_its_raw_name():
    from bemtevi.core.workspace_pointer import WorkspacePointer, pointer_sprite

    pointer = WorkspacePointer()
    pointer.identify("Codex\nUNTRUSTED")
    assert not pointer.client
    assert pointer_sprite(client="UNTRUSTED").tobytes() == pointer_sprite().tobytes()


def test_codex_process_cannot_borrow_pointer_or_switch_focus(monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "unit-test")
    desk = object.__new__(WindowsDesktop)
    cfg = Config({"desktop": {"own_cursor": False, "own_cursor_fallback": "always",
                              "background_fallback": True, "background": False}})
    rt = Runtime(cfg, desktop=desk, headless=True, no_hooks=True, background=False)
    try:
        assert desk.shared_input_locked and desk.window_capture_only and desk.mcp_pointer is not None
        assert rt.executor._lane(False) == "own"
        assert not rt.executor._borrow_allowed() and not rt.executor._bg_fallback()
        assert not desk.set_cursor_pos(5, 9) and not desk.focus_hwnd(123)
        assert not desk.open("notepad")[0]
        called = Mock()
        with pytest.raises(PermissionError):
            desk._with_passthrough(called)
        called.assert_not_called()
    finally:
        rt.stop()


def test_marker_independent_of_popup_and_synthetic_touch(monkeypatch):
    monkeypatch.setenv("BEMTEVI_AGENT_CURSOR", "1")
    desk = object.__new__(WindowsDesktop)
    rt = Runtime(Config({"hud": {"enabled": False}}), desktop=desk, headless=True, no_hooks=True)
    try:
        assert desk.mcp_pointer and desk.mcp_pointer.ttl >= 30
        desk.mcp_pointer.show = Mock()
        rt.executor._emit_cursor(650, 220)
        desk.mcp_pointer.show.assert_called_once_with((650, 220))
        assert not workspace.WorkspaceDesktop._uses_touch(SimpleNamespace(transport="auto"))
        assert not workspace.WorkspaceDesktop._uses_touch(SimpleNamespace(transport="messages"))
    finally:
        rt.stop()


def test_mcp_observation_shows_native_marker_without_client_environment(monkeypatch):
    monkeypatch.delenv("BEMTEVI_AGENT_CURSOR", raising=False)
    desk = FakeDesktop()
    desk.mcp_pointer = Mock()
    runtime = Runtime(Config(), desktop=desk, headless=True, no_hooks=True)
    try:
        server = build_server(runtime, client_mode=Mode.REVIEW)
        asyncio.run(server.call_tool("bemtevi_observe", {"include_image": False}))
        desk.mcp_pointer.show.assert_called_once()
        point = desk.mcp_pointer.show.call_args.args[0]
        assert workspace.contains(desk.foreground().rect, point)
        runtime.config.set("overlay.cursor", "off")
        desk.mcp_pointer.show.reset_mock()
        asyncio.run(server.call_tool("bemtevi_observe", {"include_image": False}))
        desk.mcp_pointer.show.assert_not_called()
    finally:
        runtime.stop()


@pytest.mark.parametrize("requested,stored,expected", [
    ("hwnd:123:pid:456", "hwnd:123:pid:456", True),
    ("hwnd:123", "hwnd:123", False),
    ("mspaint.exe", "mspaint.exe", False),
    ("hwnd:123:pid:457", "hwnd:123:pid:456", False),
])
def test_legacy_touch_requires_exact_local_opt_in_even_if_requested(monkeypatch, requested, stored, expected):
    profile = Config({"desktop": {"workspace": stored, "workspace_input": "touch", "allow_legacy_global_touch": True}})
    request = Config({"desktop": {"workspace": requested, "workspace_input": "touch", "allow_legacy_global_touch": True}})
    monkeypatch.setattr(Config, "load", staticmethod(lambda: profile))
    assert _legacy_touch_allowed(request, requested, protected=False) is expected
    assert not _legacy_touch_allowed(request, requested, protected=True)
    profile.set("desktop.allow_legacy_global_touch", False)
    assert not _legacy_touch_allowed(request, requested, protected=False)
    profile.set("desktop.allow_legacy_global_touch", True)
    profile.set("desktop.workspace_input", "messages")
    assert not _legacy_touch_allowed(request, requested, protected=False)


@pytest.mark.parametrize("mcp,agent,local_opt,expected", [(True, False, True, "auto"),
                        (False, True, True, "auto"), (False, False, False, "auto"),
                        (False, False, True, "touch")])
def test_runtime_blocks_global_touch_in_protected_sessions(monkeypatch, mcp, agent, local_opt, expected):
    for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "BEMTEVI_AGENT_CURSOR"):
        monkeypatch.delenv(name, raising=False)
    if agent:
        monkeypatch.setenv("BEMTEVI_AGENT_CURSOR", "1")
    profile = Config({"desktop": {"workspace": "hwnd:123:pid:456", "workspace_input": "touch",
                                   "allow_legacy_global_touch": local_opt}})
    monkeypatch.setattr(Config, "load", staticmethod(lambda: profile))
    created = []

    def desktop(selector, **kwargs):
        instance = FakeDesktop()
        instance.isolated = True
        instance.transport = kwargs["transport"]
        instance.bind = SimpleNamespace(selector=selector)
        instance.touch = SimpleNamespace(allow_global_touch=kwargs["allow_global_touch"])
        instance.input_in_scope = lambda *args: False
        instance.close = lambda: None
        created.append(kwargs)
        return instance

    monkeypatch.setattr(workspace, "WorkspaceDesktop", desktop)
    from bemtevi.core.hooks import NullMonitor
    rt = Runtime(profile, mcp_session=mcp, headless=True, monitor=NullMonitor())
    try:
        assert created[0]["transport"] == expected
        assert created[0]["allow_global_touch"] is (expected == "touch")
        assert rt.desktop.touch_unavailable is (expected != "touch")
    finally:
        rt.stop()


def test_codex_initial_frame_requires_consent_and_workspace(monkeypatch):
    server = object.__new__(codex_warm._Server)
    server.call = Mock(return_value={"content": [{"type": "image", "mimeType": "image/png", "data": "iVBORw0KGgo="}]})
    run = SimpleNamespace(initial_observe=True, _cancelled=threading.Event())
    command = mcp_clients.desktop_command(Mode.REVIEW)
    run.cmd = mcp_clients.codex_command("codex", "test", command)
    assert server.initial_frame(run, "thread") is None
    command.extend(["--workspace", "hwnd:72:pid:57"])
    run.cmd = mcp_clients.codex_command("codex", "test", command)
    assert server.initial_frame(run, "thread") is None
    server.call.assert_not_called()
    monkeypatch.setattr(consent, "client_consent", lambda client: client == "codex")
    assert server.initial_frame(run, "thread")["url"].startswith("data:image/png")
    assert server.call.call_args.args[2]["arguments"] == {"private": True, "include_image": True}
    run.cmd = mcp_clients.codex_command("codex", "test", command + ["--private"])
    assert server.initial_frame(run, "thread") is None and server.call.call_count == 1
    run._cancelled.set()
    assert server.initial_frame(run, "thread") is None and server.call.call_count == 1


@pytest.mark.parametrize("mode", [Mode.REVIEW, Mode.DRY_RUN, Mode.GUIDE])
def test_grid_cannot_click_when_not_in_bound_calc(mode):
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    server = build_server(rt, client_mode=mode)
    result = asyncio.run(server.call_tool("bemtevi_act", {
        "commands": 'grid A1 80 200 [["Hello","42"]]', "include_image": False,
    }))
    assert "DENIED" in result.content[0].text
    assert not rt.desktop.calls


def test_mode_guard_cannot_be_bypassed_by_an_invalid_suffix(monkeypatch):
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    guard = Mock()
    monkeypatch.setattr(rt.executor, "execute", guard)
    result = asyncio.run(build_server(rt).call_tool("bemtevi_act", {
        "commands": 'click 88 91\ntype_html "<script>alert(1)</script>"',
    }))
    assert "INVALIDO" in result.content[0].text
    guard.assert_not_called()
