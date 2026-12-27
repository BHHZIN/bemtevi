from __future__ import annotations

import sys
import threading
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi import agents_ui, ui


def test_agent_values_show_target_queue_and_progress_without_content():
    ui.set_language("pt")
    row = dict(host="Hermes", hwnd=42, pid=10, state="waiting", queue_position=2, queue_size=3,
               action_count=12, completed_actions=4, last_action="private")
    assert agents_ui._agent_values(row) == ("Hermes", "42 · 10", "Em fila", "2/3", "4/12")
    row.update(hwnd=None, pid=None, queue_position=None, action_count=0)
    assert agents_ui._agent_values(row)[1:] == ("—", "Em fila", "—", "—")


def test_workspace_target_discards_title_and_revalidates_pid(monkeypatch):
    from bemtevi.core import winapi, workspace

    windows = [SimpleNamespace(hwnd=42, process=r"C:\example\app.exe", class_name="Fake", title="private")]
    monkeypatch.setattr(workspace, "workspace_windows", lambda: windows)
    monkeypatch.setattr(winapi, "window_pid", lambda hwnd: 10)
    target = agents_ui._workspace_targets()["42:10"]
    assert target == (42, 10, "app.exe", "Fake")
    assert agents_ui._verify_target(target) == 42
    monkeypatch.setattr(winapi, "window_pid", lambda hwnd: 11)
    with pytest.raises(ValueError):
        agents_ui._verify_target(target)


def test_recording_requires_visible_indicator_and_discards_if_hidden(monkeypatch):
    target = (42, 10, "app.exe", "Fake")
    monkeypatch.setattr(agents_ui, "_verify_target", lambda win: win[0])
    visible = threading.Event()
    recorder = Mock()
    factory = Mock(return_value=recorder)
    monkeypatch.setitem(sys.modules, "bemtevi.demonstrations", SimpleNamespace(DemonstrationRecorder=factory))
    assert agents_ui._start_record(target, visible) is None
    factory.assert_not_called()
    visible.set()
    recorder.start.side_effect = visible.clear
    assert agents_ui._worker(agents_ui._start_record, target, visible).result(2) is None
    factory.assert_called_once()
    assert not factory.call_args.kwargs["indicator"]()
    recorder.cancel.assert_called_once()


def test_replay_requires_verified_target_and_stop_event(monkeypatch):
    target = (42, 10, "app.exe", "Fake")
    routine, config = object(), object()
    stop = threading.Event()
    replay = Mock(return_value=2)
    monkeypatch.setitem(sys.modules, "bemtevi.demonstrations", SimpleNamespace(replay_routine=replay))
    monkeypatch.setattr(agents_ui, "_workspace_targets", lambda: {"42:10": target})
    assert agents_ui._worker(agents_ui._replay, routine, target, stop, config).result(2) == 2
    replay.assert_called_once_with(routine, 42, approved=True, stop=stop, config=config)
    stop.set()
    assert agents_ui._replay(routine, target, stop, config) == 0
    monkeypatch.setattr(agents_ui, "_workspace_targets", dict)
    with pytest.raises(ValueError):
        agents_ui._replay(routine, target, stop, config)
    assert replay.call_count == 1


def test_replay_starts_only_after_explicit_confirmation(monkeypatch):
    from tkinter import messagebox

    studio = agents_ui.AgentsStudio.__new__(agents_ui.AgentsStudio)
    studio.routine = object()
    studio.preview = {"action_count": 3}
    studio._selected_target = Mock(return_value=(42, 10, "app.exe", "Fake"))
    studio._demo_busy = Mock(return_value=False)
    studio.window = Mock()
    studio.demo_status = Mock()
    studio.config = object()
    studio.closed = False
    studio.jobs = {}
    studio.replay_stop = threading.Event()
    studio._demo_message = studio._controls = Mock()
    confirm = Mock(return_value=False)
    monkeypatch.setattr(messagebox, "askyesno", confirm)
    work = Mock(return_value=Future())
    monkeypatch.setattr(agents_ui, "_worker", work)
    studio.start_replay()
    work.assert_not_called()
    assert confirm.call_args.kwargs["default"] == "no"
    confirm.return_value = True
    studio.start_replay()
    work.assert_called_once()
    assert not studio.replay_stop.is_set()
    studio.stop_replay()
    assert studio.replay_stop.is_set()


@pytest.mark.parametrize("theme", ui.THEMES)
def test_hidden_indicator_cancels_pending_start(monkeypatch, theme):
    studio = agents_ui.AgentsStudio.__new__(agents_ui.AgentsStudio)
    studio.pal = ui.palette(theme)
    studio.indicator_visible = threading.Event()
    studio.indicator_visible.set()
    studio.indicator_window = Mock()
    studio.recorder = None
    studio.closed = False
    studio._demo_message = studio._controls = Mock()
    pending = Future()
    studio.jobs = {"record": (pending, studio._record_started, Mock())}
    recorder = Mock()
    work = Mock()
    monkeypatch.setattr(agents_ui, "_worker", work)
    studio._indicator_hidden(SimpleNamespace(widget=studio.indicator_window))
    assert not studio.indicator_visible.is_set()
    assert studio.indicator_window is None
    pending.set_result(recorder)
    work.assert_called_once_with(recorder.cancel)
