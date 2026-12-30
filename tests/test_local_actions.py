import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi import local_actions
from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core import automatic_workspace
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.core.types import Mode, WindowInfo
from bemtevi.local_actions import LocalActionRun, LocalIntent, LocalResult, classify_local, local_intent
from bemtevi.popup import PopupChat
from bemtevi.runtime import Runtime
from bemtevi.task_agenda import Goal, TaskAgenda


@pytest.mark.parametrize(("text", "expected"), [
    ("Abra Calculadora", LocalIntent("open", "Calculadora")),
    ("Abra Calculadora.", LocalIntent("open", "Calculadora")),
    ("Open https://example.com/a", LocalIntent("open", "https://example.com/a")),
    ("Role para baixo", LocalIntent("scroll", "down", 3)),
    ("Scroll up a bit", LocalIntent("scroll", "up", 2)),
    ("Próxima aba", LocalIntent("press", "ctrl+tab")),
    ("Press Page Down", LocalIntent("press", "pagedown")),
    ('Clique no botão "Mais opções"', LocalIntent("click", "Mais opções")),
    ("Não abra Calculadora", None),
    ("Abra Calculadora\ne depois escreva", None),
    ("Clique em #1", None),
    ("Press Ctrl+Alt+Delete", None),
    ("Press Enter", None),
    ("Role para baixo e depois clique", None),
])
def test_only_whole_utterance_recognized(text, expected):
    assert classify_local(text) == expected


class _BoundFake(FakeDesktop):
    def show_cursor(self, *args, **kwargs):
        pass

    def observe(self, **kwargs):
        obs = super().observe(**kwargs)
        obs.pinned = True
        obs.elements_complete = True
        return obs

    def click_background(self, *args, **kwargs):
        accepted, detail = super().click_background(*args, **kwargs)
        if accepted:
            self._elements[2].selected = True
        return accepted, detail


@pytest.fixture()
def bound(tmp_path, monkeypatch):
    desk = _BoundFake()
    runtime = Runtime(Config(), desktop=desk, fake=True, headless=True, no_hooks=True, hud=NullHUD())
    desk.bind = SimpleNamespace(hwnd=101, pid=42)
    desk.isolated = runtime.isolated = True
    desk.transport = "cdp"
    desk._elements[2].name = "Alternar modo"
    desk._elements[2].selected = False
    monkeypatch.setattr(local_actions, "can_watch", lambda _: False)
    hub = AgentHub(tmp_path / "hub.sqlite3")
    def factory():
        return AgentLink(hub, pid_lookup=lambda _: 42)
    return runtime, desk, hub, factory


def test_bound_exact_control_uses_window_lease_and_background_only(bound):
    rt, desk, hub, factory = bound
    intent = local_intent(rt, Mode.REVIEW, "Clique em Alternar modo")
    assert intent == LocalIntent("click", "Alternar modo")
    other = hub.register("Codex")
    try:
        gen = other.observe(101, 42)
        run = LocalActionRun(rt, Mode.REVIEW, intent, Mock(), link_factory=factory)
        assert run.run() == LocalResult("done", "input_delivered")
        assert desk._elements[2].selected is True
        assert any(call[0] == "bg_click" for call in desk.calls)
        assert not any(call[0] in ("click", "set_cursor", "focus", "press") for call in desk.calls)
        assert gen != other.generation(101, 42)
        assert rt.executor.batch_stop is None and rt.takeover_watch is None
    finally:
        other.close()


def test_ambiguous_incomplete_or_protected_button_cannot_dispatch(bound):
    rt, desk, _, factory = bound
    desk._elements.append(desk._elements[2])
    result = LocalActionRun(rt, Mode.REVIEW, LocalIntent("click", "Alternar modo"), Mock(), link_factory=factory).run()
    assert result.outcome == "fallback"
    desk._elements.pop()
    result = LocalActionRun(rt, Mode.AUTO, LocalIntent("click", "Enviar"), Mock(), link_factory=factory).run()
    assert result.outcome == "blocked"
    assert not desk.calls


def test_busy_lease_and_takeover_cannot_fall_back_or_dispatch(bound):
    rt, desk, hub, factory = bound
    other = hub.register("Codex")
    try:
        gen = other.observe(101, 42)
        with other.batch(101, 42, gen) as lease:
            assert lease.mark_started()
            run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("click", "Alternar modo"), Mock(), link_factory=factory)
            assert run.run().outcome == "blocked"
    finally:
        other.close()
    rt.human_paused.set()
    run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("click", "Alternar modo"), Mock(), link_factory=factory)
    assert run.run().outcome == "cancelled"
    assert not desk.calls


def test_timeout_after_dispatch_is_never_retried(bound, monkeypatch):
    rt, desk, _, factory = bound
    dispatch = Mock(side_effect=TimeoutError())
    monkeypatch.setattr(rt.executor, "execute", dispatch)
    run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("click", "Alternar modo"), Mock(), link_factory=factory)
    assert run.run().outcome == "uncertain"
    dispatch.assert_called_once()
    assert rt.executor.batch_stop is None and not desk.calls


def test_scope_changes_before_dispatch_are_terminal(bound, monkeypatch):
    rt, desk, _, factory = bound
    original = desk.observe
    count = 0

    def changed(**kwargs):
        nonlocal count
        count += 1
        if count == 2:
            desk._elements[2].name = "Outra coisa"
        return original(**kwargs)

    monkeypatch.setattr(desk, "observe", changed)
    run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("click", "Alternar modo"), Mock(), link_factory=factory)
    assert run.run().outcome == "blocked"
    assert not desk.calls


def test_bound_scroll_and_shortcut_use_only_executor(bound, monkeypatch):
    rt, _, _, factory = bound
    execute = Mock(wraps=rt.executor.execute)
    monkeypatch.setattr(rt.executor, "execute", execute)
    for intent in (LocalIntent("scroll", "down", 3), LocalIntent("press", "pagedown")):
        run = LocalActionRun(rt, Mode.REVIEW, intent, Mock(), link_factory=factory)
        assert run.run().outcome in ("done", "uncertain")
        assert execute.call_args.kwargs == {"allow_confirm": False, "background": True}
        assert execute.call_args.args[0].kind == intent.kind
    assert execute.call_count == 2
    assert all(local_intent(rt, mode, "Role para baixo") is None for mode in (Mode.GUIDE, Mode.DRY_RUN))
    assert local_intent(rt, Mode.REVIEW, "Abra Calculadora") is None


def test_exact_app_launch_and_no_repetition_after_uncertain_return(monkeypatch):
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    monkeypatch.setattr(rt, "fake", False)
    app = automatic_workspace.App("Calculator", "Calculator!App")
    monkeypatch.setattr(automatic_workspace, "installed_apps", lambda: [app])
    window = WindowInfo(100, "Calculator", "calculator.exe", "App", (0, 0, 100, 100))
    windows = Mock(side_effect=[[], [("hwnd:100:pid:1", window)]])
    monkeypatch.setattr(automatic_workspace, "windows_catalog", windows)
    launch = Mock(return_value=None)
    monkeypatch.setattr(automatic_workspace, "launch", launch)
    run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("open", "Calculator"), Mock())
    assert run.run() == LocalResult("done", "opened")
    launch.assert_called_once_with(rt, "Calculator", Mode.REVIEW)
    launch.reset_mock(side_effect=True)
    launch.side_effect = TimeoutError()
    run = LocalActionRun(rt, Mode.REVIEW, LocalIntent("open", "https://example.com"), Mock())
    assert run.run().outcome == "uncertain"
    launch.assert_called_once_with(rt, "https://example.com/", Mode.REVIEW)


def test_popup_local_route_only_final_independent_not_resumed(bound, monkeypatch):
    rt, _, _, _ = bound
    app = object.__new__(PopupChat)
    app.rt, app.mode, app.engine = rt, Mode.REVIEW, "codex"
    app._agenda = TaskAgenda()
    app._agenda_emergency_stop = threading.Event()
    app._closed = False
    app._start_local_action = Mock()
    app._start_engine = Mock()
    initial = Goal("Clique em Alternar modo")
    app._launch_goal(initial)
    app._start_local_action.assert_not_called()
    app._launch_goal(initial.resume(), allow_local=True)
    app._start_local_action.assert_not_called()
    app._launch_goal(initial, allow_local=True)
    app._start_local_action.assert_called_once_with(initial, LocalIntent("click", "Alternar modo"))
    app._agenda.pending.append(Goal("Outra tarefa"))
    app._launch_goal(initial, allow_local=True)
    assert app._start_local_action.call_count == 1
    assert app._start_engine.call_count == 3
