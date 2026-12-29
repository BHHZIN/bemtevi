"""An external MCP client leaves the desktop UI quiet unless explicitly requested."""

import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi import mcp_server
from bemtevi.config import Config
from bemtevi.core.desktop import WindowsDesktop
from bemtevi.core.overlay import TkHUD
from bemtevi.core.remote_hud import RemoteHud
from bemtevi.core.touch import DOWN, UP, _Indicator, send_gesture
from bemtevi.runtime import Runtime


def test_external_mcp_does_not_autostart_popup(monkeypatch):
    monkeypatch.delenv("BEMTEVI_MCP_UI", raising=False)
    monkeypatch.delenv("BEMTEVI_NO_POPUP", raising=False)
    monkeypatch.delenv("BEMTEVI_NO_AUTOSTART", raising=False)
    monkeypatch.delenv("BEMTEVI_REMOTE_HUD", raising=False)
    check = Mock(return_value=(False, "not running"))
    monkeypatch.setattr("bemtevi.popup.popup_control", check)
    spawn = Mock()
    monkeypatch.setattr("bemtevi.popup.ensure_popup", spawn)
    assert mcp_server._maybe_autostart_popup(Config()) is False
    check.assert_not_called()
    spawn.assert_not_called()


def test_detected_direct_agent_cli_remains_quiet(monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "test-agent")
    monkeypatch.delenv("BEMTEVI_MCP_UI", raising=False)
    desktop = object.__new__(WindowsDesktop)
    runtime = Runtime(Config(), desktop=desktop, headless=False, no_hooks=True)
    try:
        assert isinstance(runtime.hud, RemoteHud) and runtime.hud.quiet
        runtime.hud.status("working")
        assert runtime.hud._fallback is None
        assert desktop.mcp_pointer is not None
    finally:
        runtime.stop()


def test_quiet_remote_hud_only_opens_ui_for_confirmation_or_annotation(monkeypatch):
    hud = RemoteHud(Config(), auto_spawn=True, quiet=True)
    remote = Mock(return_value=False)
    fallback = Mock()
    fallback.ask_confirm.return_value = True
    monkeypatch.setattr(hud, "_ensure_remote", remote)
    monkeypatch.setattr(hud, "_fb", Mock(return_value=fallback))
    try:
        assert not hud.auto_spawn
        hud.status("working", "working")
        hud.log("click #3")
        hud.say("done")
        hud.annotate([], ttl_s=0)
        remote.assert_not_called()
        hud._fb.assert_not_called()

        assert hud.ask_confirm("Confirm?", timeout_s=1.0, anchor=(20, 30))
        fallback.ask_confirm.assert_called_once_with("Confirm?", timeout_s=1.0, anchor=(20, 30))
        hud.annotate([{"kind": "point", "x": 20, "y": 30}])
        fallback.annotate.assert_called_once()
    finally:
        hud.close()


def test_confirmation_finish_with_quiet_tk_hud_does_not_leave_a_status_pill():
    from concurrent.futures import Future

    hud = TkHUD(status_visible=False)
    hud._root = Mock()
    hud._btn_row = Mock()
    hud._confirm_fut = Future()
    future = hud._confirm_fut
    hud.status("working", "working")
    assert hud._q.empty()
    hud._finish_confirm(True)
    assert future.result() is True
    hud._root.withdraw.assert_called_once()
    hud._root.deiconify.assert_not_called()


def test_quiet_anchor_is_hidden_before_releasing_contact_lease(monkeypatch):
    pad = object.__new__(_Indicator)
    pad.visible = False
    pad.hwnd = 7
    pad.in_use = threading.Event()
    pad._witness_ready = threading.Event()
    pad._witness_ready.set()
    calls = []
    gui = SimpleNamespace(
        IsWindow=lambda hwnd: True,
        IsWindowVisible=lambda hwnd: False,
        ShowWindow=lambda hwnd, flag: calls.append((hwnd, flag, pad.in_use.is_set())),
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(SW_SHOWNOACTIVATE=4, SW_HIDE=0))
    pad.activate()
    pad.deactivate()
    assert calls == [(7, 4, True), (7, 0, True)]
    assert not pad.in_use.is_set()


def test_gesture_preflight_cannot_replace_live_sample_checks():
    points = [(1, 2), (3, 4)]
    acquired = threading.Event()
    preflight = []
    checks = []
    frames = []

    def emit(*contacts):
        frames.append(contacts)
        if contacts[0].flags == DOWN:
            acquired.set()
        elif contacts[0].flags == UP:
            acquired.clear()

    send_gesture(points, (8, 9), emit=emit, acquired=acquired, check=checks.append,
                 preflight=preflight.append, pause=lambda _: None)
    assert preflight == points
    assert checks == [points[0], points[1], points[1], points[1]]
    assert frames[0][0].flags == DOWN and len(frames[0]) == 1
    assert frames[-1][0].flags == UP and len(frames[-1]) == 1


@pytest.mark.parametrize("ui,headless,fake,quiet,voice", [
    (False, False, False, True, False),
    (True, False, False, False, False),
    (True, True, False, None, False),
    (False, False, True, None, False),
])
def test_mcp_server_runtime_uses_quiet_mode_by_default(monkeypatch, ui, headless, fake, quiet, voice):
    calls = []
    monkeypatch.setenv("BEMTEVI_MCP_UI", "1" if ui else "0")
    monkeypatch.delenv("BEMTEVI_REMOTE_HUD", raising=False)
    config = Config()
    monkeypatch.setattr(Config, "load", staticmethod(lambda: config))
    monkeypatch.setattr(mcp_server, "_maybe_autostart_popup", Mock())
    monkeypatch.setattr(mcp_server, "_attach_pointer", Mock())
    monkeypatch.setattr("bemtevi.agent_hub.AgentHub", Mock())
    from contextlib import nullcontext

    link = Mock()
    link.hub.prepare_server.return_value = nullcontext()
    monkeypatch.setattr("bemtevi.agent_link.AgentLink", Mock(return_value=link))
    monkeypatch.setattr("bemtevi.voice.overlay_voice.OverlayVoice", Mock())

    def runtime(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(start=lambda: None, stop=lambda: None)

    monkeypatch.setattr(mcp_server, "Runtime", runtime)
    monkeypatch.setattr(mcp_server, "build_server", lambda *a, **kw: SimpleNamespace(run=lambda *a: None))
    assert mcp_server.run_mcp(config=config, headless=headless, fake=fake) == 0
    hud = calls[0]["hud"]
    assert (hud.quiet if hud is not None else None) == quiet
    assert calls[0]["mcp_ui"] is (ui and not headless and not fake)
    assert bool(mcp_server._maybe_autostart_popup.called) is bool(ui and not headless and not fake)
    from bemtevi.voice.overlay_voice import OverlayVoice

    assert OverlayVoice.called is voice
