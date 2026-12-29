"""MCP batches share the safety boundary of the desktop executor."""

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.config import Config, runs_dir
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.history import can_resume, list_run_history
from bemtevi.core.journal import new_run
from bemtevi.core.types import ActionResult
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


@pytest.fixture()
def runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    return Runtime(Config(), desktop=FakeDesktop(), headless=True, no_hooks=True, fake=True)


def act(runtime, commands, **options):
    server = build_server(runtime)
    args = {"commands": commands, "include_image": False, **options}
    result = asyncio.run(server.call_tool("bemtevi_act", args))
    return result.content[0].text


def test_client_cannot_override_local_pointer_isolation(runtime, monkeypatch):
    run_goal = Mock(side_effect=AssertionError("must not start a physical task"))
    monkeypatch.setattr(runtime, "run_goal", run_goal)
    assert "DENIED" in act(runtime, "drag 10 10 100 100", background=False)
    result = asyncio.run(build_server(runtime).call_tool("bemtevi_run_task", {
        "text": "draw", "background_mode": False,
    }))
    assert json.loads(result.content[0].text)["status"] == "failed"
    assert not runtime.desktop.calls and not run_goal.called


def test_unsupported_canvas_stops_batch_without_physically_retrying(runtime, monkeypatch):
    monkeypatch.setattr(runtime.desktop, "drag_background", lambda *_a, **_kw: (False, "WinUI/Paint"))
    report = act(runtime, 'drag 10 10 100 100\nclick #3')
    assert "WinUI/Paint" in report and "cancelado" in report
    assert not any(c[0] in ("drag", "click", "bg_click", "set_cursor") for c in runtime.desktop.calls)


@pytest.mark.parametrize("commands", ['click #2\ntype "missing quote', "click #3\n" * 25])
def test_invalid_batch_has_no_side_effects(runtime, commands):
    assert "INVALIDO" in act(runtime, commands)
    assert not runtime.desktop.calls


def test_blocked_click_cancels_dependent_input(runtime):
    report = act(runtime, 'click #4\ntype "not for this window"\nclick #3', mode="review")
    assert "DENIED" in report and "2 comando(s) restante(s) cancelado(s)" in report
    assert "OBSERVAÇÃO ATUAL" in report
    assert not runtime.desktop.text
    assert ("saved", "") not in runtime.desktop.calls


def test_failed_gesture_cancels_batch_without_an_in_scope_click(runtime, monkeypatch):
    calls = []

    def interrupted(cmd, *args, **kwargs):
        calls.append(cmd.kind)
        return None, ActionResult(ok=False, kind=cmd.kind, detail="movimento humano")

    monkeypatch.setattr(runtime.executor, "execute", interrupted)
    report = act(runtime, 'drag 20 30 80 90\npress enter')
    assert calls == ["drag"]
    assert "FAILED" in report and "cancelado" in report


def test_failed_focus_refresh_never_reuses_old_window(runtime, monkeypatch):
    observe = runtime.observe
    seen = []

    def flaky_observe(**kw):
        seen.append(kw["include_elements"])
        if len(seen) == 2:
            raise RuntimeError("window lost")
        return observe(**kw)

    monkeypatch.setattr(runtime, "observe", flaky_observe)
    report = act(runtime, 'focus "Bloco de Notas"\ntype "not for this window"')
    assert seen == [True, True, True]
    assert "nova janela" in report and "cancelado" in report
    assert not runtime.desktop.text


def test_physical_input_during_first_observation_stops_batch(runtime, monkeypatch):
    observe = runtime.observe
    start = []

    def detect_click(**kw):
        import time

        start.append(time.perf_counter())
        return observe(**kw)

    monkeypatch.setattr(runtime, "observe", detect_click)
    monkeypatch.setattr(runtime.monitor, "physical_activity_since", lambda t: start[0] >= t)
    assert "entrada física" in act(runtime, 'type "stale"')
    assert not runtime.desktop.text


def test_dry_run_does_not_abort_and_terminal_command_stops_batch(runtime):
    report = act(runtime, 'click #2\ntype "demo"', mode="dry-run")
    assert report.count("dry-run (") == 2 and not runtime.desktop.text
    report = act(runtime, 'done "fim"\ntype "after done"')
    assert "cancelado" in report and not runtime.desktop.text


def test_declared_task_failure_is_never_reported_as_success(runtime):
    report = act(runtime, 'fail "erro"\ntype "after failure"')
    assert "FAILED (erro)" in report and "cancelado" in report
    assert not runtime.desktop.text


def test_review_checks_coordinate_labels_before_clicking(runtime):
    report = act(runtime, "click 1130 635", mode="review")
    assert "DENIED" in report and ("sent", "") not in runtime.desktop.calls


def test_missing_pinned_window_does_not_expose_or_target_the_human_window(runtime):
    desk = runtime.desktop
    runtime.affinity.enabled = True
    runtime.affinity.pin_window(101, desk.windows[0], desk.monitors)
    desk.windows[0].hwnd = desk.foreground_hwnd = 202
    desk.windows[0].title = "human private notes"
    report = act(runtime, 'type "wrong window"')
    assert "DENIED" in report and "human private notes" not in report
    assert runtime.affinity.pin.hwnd == 101 and not desk.text


def test_password_input_is_not_echoed_or_executed(runtime):
    runtime.desktop.focused_id = 5
    report = act(runtime, 'type "private value"', mode="auto")
    assert "DENIED" in report and "private value" not in report
    assert not runtime.desktop.text


def test_mcp_history_is_metadata_only_and_cannot_resume(runtime):
    act(runtime, 'type "sample private value"\nclick #4\npress enter', mode="review")
    [run] = list_run_history(runs_dir())
    assert run["status"] == "failed" and run["commands"] == 2
    assert [s["state"] for s in run["steps"][:2]] == ["ok", "negado"]
    assert not can_resume(run)
    assert "sample private value" not in json.dumps(run)


def test_scoped_journal_reuses_one_handle_but_exposes_every_redacted_event(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from pathlib import Path

    from bemtevi.core.journal import load_events

    opened = []
    original = Path.open

    def track(path, *args, **kwargs):
        stream = original(path, *args, **kwargs)
        if path.name == "events.jsonl" and args == ("a",):
            opened.append(stream)
        return stream

    monkeypatch.setattr(Path, "open", track)
    with ExitStack() as stack:
        journal = new_run(tmp_path, "MCP", event_scope=stack)
        assert [x["type"] for x in load_events(journal.run_dir)] == ["run_start"]
        journal.add("command", kind="type", raw="private sample", args={"text": "private sample"})
        events = load_events(journal.run_dir)
        assert len(events) == 2 and "private sample" not in str(events)
        assert len(opened) == 1 and not opened[0].closed
        journal.finish("done")
        assert opened[0].closed and len(opened) == 1
        assert load_events(journal.run_dir)[-1]["status"] == "done"
    with ExitStack() as stack:
        new_run(tmp_path, "MCP", event_scope=stack)
        assert len(opened) == 2 and not opened[1].closed
    assert opened[1].closed


def test_scoped_journal_flush_failure_stops_next_action(runtime, monkeypatch):
    from bemtevi.core.journal import RunJournal

    original = RunJournal.keep_open
    streams = []

    def fail_after_start(journal, stack):
        original(journal, stack)
        streams.append(journal._stream)
        wrapped = Mock(wraps=journal._stream)
        wrapped.flush.side_effect = [None, OSError("write failed"), None]
        journal._stream = wrapped

    monkeypatch.setattr(RunJournal, "keep_open", fail_after_start)
    report = act(runtime, "click 220 250\nclick 240 265")
    assert "FAILED" in report
    assert len([event for event in runtime.desktop.calls if event[0] == "bg_click"]) == 1
    assert len(streams) == 1 and streams[0].closed


def test_type_journal_drops_raw_text_excerpts_and_nested_target(tmp_path):
    journal = new_run(tmp_path, "example")
    original = {"ok": True, "detail": "secret", "target": {"text": "secret", "x": 20, "y": 22}}
    journal.add(
        "command", raw='type "secret"', kind="type", args={"text": "secret"},
        action=original, decision={"excerpt": "secret", "verdict": "allow"},
    )
    journal.add("replan", after='type "secret"')
    assert "secret" not in journal.events_path.read_text(encoding="utf-8")
    assert original["target"]["text"] == "secret"


@pytest.mark.parametrize("target", [None, {"window_verified": False}, {"window_verified": True, "hwnd": 202}])
def test_open_needs_a_verified_window_matching_the_new_observation(runtime, monkeypatch, target):
    execute = Mock(return_value=(None, ActionResult(ok=True, kind="open", target=target)))
    monkeypatch.setattr(runtime.executor, "execute", execute)
    report = act(runtime, 'open "notepad"\ntype "wrong"')
    assert execute.call_count == 1 and "FAILED" in report and "cancelado" in report


def test_act_cannot_override_guide_with_a_per_call_mode(runtime):
    runtime.mode_override = "guide"
    report = act(runtime, 'type "no input"', mode="auto")
    assert "DENIED" in report and runtime.desktop.text == ""


def test_unknown_stop_id_does_not_cancel_a_different_task(runtime):
    runner = Mock(status="running")
    runtime.tasks["active"] = SimpleNamespace(runner=runner)
    assert not runtime.stop_active("unrelated")
    runner.stop.assert_not_called()


def test_parallel_requests_never_interleave_actions_and_stop_cancels_rest(runtime, monkeypatch):
    server = build_server(runtime)
    entered = threading.Event()
    resume = threading.Event()
    calls = []

    def execute(cmd, *args, **kw):
        calls.append(cmd.kind)
        entered.set()
        assert resume.wait(5)
        return None, ActionResult(ok=True, kind=cmd.kind)

    def call(name, **args):
        return asyncio.run(server.call_tool(name, args)).content[0].text

    monkeypatch.setattr(runtime.executor, "execute", execute)
    with ThreadPoolExecutor(max_workers=1) as worker:
        batch = worker.submit(call, "bemtevi_act", commands="wait 500\npress enter", include_image=False)
        try:
            assert entered.wait(5)
            denied = call("bemtevi_act", commands="click #2", include_image=False)
            assert "ocupado" in denied
            assert json.loads(call("bemtevi_stop"))["stopped"]
        finally:
            resume.set()
        assert "interrompido: bemtevi_stop" in batch.result(timeout=5)
    assert calls == ["wait"]
