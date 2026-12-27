import json
import queue
from concurrent.futures import Future, ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from bemtevi import popup
from bemtevi.core.types import Mode
from bemtevi.mcp_server import popup_tool_action


@pytest.fixture()
def bar():
    app = popup.PopupChat.__new__(popup.PopupChat)
    app.entry, app.mini_entry = Mock(), Mock()
    app.entry.get.return_value = app.mini_entry.get.return_value = ""
    app.busy = app._listening = app._transcribing = app._closed = False
    app._confirm_fut = None
    app.engine, app.mode, app.speed_profile = "dive", Mode.REVIEW, "normal"
    app.expanded = app.mini = False
    app.cwd = app.hermes_home = app.hermes_profile = ""
    app._token = "temporary-control-test"
    app.q = queue.Queue()
    app._show = Mock()
    app._sync_composer = Mock()
    app._set_status = Mock()
    app._new_chat = Mock()
    app._send = Mock()
    app._yield_focus_to_app = Mock()
    app._ctl_server = None
    try:
        yield app
    finally:
        app._closed = True
        if app._ctl_server:
            app._ctl_server.close()


def test_local_draft_roundtrip_waits_for_explicit_send(bar):
    bar._start_control_server()
    draft = 'Reveja a tela.\nObjetivo: conferir "São Paulo".'
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(popup.stage_popup_draft, draft)
        kind, payload = bar.q.get(timeout=3)
        assert kind == "ctl_draft"
        bar._handle(kind, payload)
        assert request.result(timeout=3)[0]
    bar.entry.insert.assert_called_once_with("1.0", draft)
    bar._send.assert_not_called()
    bar._new_chat.assert_not_called()
    bar.entry.get.return_value = "objetivo editado"
    bar.busy = True
    bar._send_from_entry()
    bar._send.assert_not_called()
    bar.entry.delete.assert_not_called()
    bar.busy = False
    bar._send_from_entry()
    bar._new_chat.assert_called_once()
    bar._send.assert_called_once_with("objetivo editado")


@pytest.mark.parametrize("state", ["entry", "mini_entry", "busy", "_listening", "_transcribing", "_confirm_fut"])
def test_never_overwrites_or_interrupts(bar, state):
    if state in ("entry", "mini_entry"):
        getattr(bar, state).get.return_value = "rascunho atual"
    else:
        setattr(bar, state, Future() if state == "_confirm_fut" else True)
    assert bar._accept_draft("revisar").startswith("err ")
    bar._show.assert_not_called()
    bar.entry.insert.assert_not_called()
    bar._send.assert_not_called()


def test_expired_draft_is_not_applied_after_tk_unblocks(bar):
    response = Future()
    response.cancel()
    bar._handle("ctl_draft", ("expired", response))
    bar.entry.insert.assert_not_called()


def test_draft_is_not_in_spawn_arguments_and_never_falls_back_to_ask(monkeypatch):
    launch = Mock(return_value=(True, "ok"))
    ctl = Mock(return_value=(False, "err unknown"))
    monkeypatch.setattr(popup, "ensure_popup", launch)
    monkeypatch.setattr(popup, "popup_control", ctl)
    assert not popup.stage_popup_draft("sensitive text")[0]
    launch.assert_called_once_with(extra_args=["--expanded", "--no-listen"])
    assert ctl.call_count == 1 and ctl.call_args.args[0].startswith("draft ")
    assert not popup.stage_popup_draft("x" * 6001)[0]
    assert launch.call_count == 1


@pytest.mark.parametrize(("action", "busy", "expected"), [
    ("new", False, True), ("new", True, False), ("stop", True, True), ("stop", False, False),
])
def test_mcp_session_controls_wait_for_the_actual_bar(bar, action, busy, expected):
    bar.busy = busy
    bar._stop_current = Mock()
    bar._start_control_server()
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(popup_tool_action, action)
        kind, payload = bar.q.get(timeout=3)
        assert kind == "ctl_session"
        bar._handle(kind, payload)
        assert json.loads(request.result(timeout=3))["ok"] is expected
    assert bar._new_chat.called == (action == "new" and expected)
    assert bar._stop_current.called == (action == "stop" and expected)


def test_app_status_exposes_only_public_state(bar):
    bar.cwd = "private folder busy=True"
    bar.hermes_home = "user-data"
    bar.hermes_profile = "example-profile"
    bar._start_control_server()
    result = json.loads(popup_tool_action("status"))
    assert result["ok"] and not result["busy"] and result["engine"] == "dive" and result["mode"] == "review"
    assert set(result) == {"ok", "detail", "engine", "mode", "busy", "mini", "expanded", "phase", "target"}
    assert result["phase"] == "idle" and result["target"] == "desktop"
    assert all(secret not in result["detail"] for secret in ("pid=", "private", "user-data", "example-profile"))
