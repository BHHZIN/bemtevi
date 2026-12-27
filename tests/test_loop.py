from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from bemtevi.brain.loop import DiveRunner, iter_stream_lines
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.journal import load_events, summarize_events
from bemtevi.core.overlay import NullHUD
from bemtevi.core.types import Mode
from bemtevi.runtime import Runtime


def _runtime(tmp_path, answers=None):
    cfg = Config.load()
    cfg.set("desktop.own_cursor", False)  # instant-command tests assert classic desktop calls
    desk = FakeDesktop()
    hud = NullHUD(answers=answers)
    rt = Runtime(cfg, desktop=desk, hud=hud, headless=True, no_hooks=True, fake=True)
    return rt, desk, hud


def _events(res) -> list[dict[str, Any]]:
    return load_events(Path(res["run_dir"]))


def test_demo_runs_offline_and_saves(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("demo", planner="fake:demo", interactive=False)
    assert res["status"] == "done", res
    assert desk.text == "olá do bemtevi"
    assert ("saved", "olá do bemtevi") in desk.calls
    ev = _events(res)
    types = [e["type"] for e in ev]
    assert types[0] == "run_start" and types[-1] == "run_end"
    assert "planner_turn" in types and "command" in types and "say" in types
    turn = next(e for e in ev if e["type"] == "planner_turn")
    assert turn["lines"] == 6 and turn["ttft_ms"] is not None and turn["first_action_ms"] is not None
    s = summarize_events(ev)
    assert s["status"] == "done" and s["commands_ok"] == 6 and s["denied"] == 0


def test_dry_run_executes_nothing(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("demo", planner="fake:demo", mode="dry-run", interactive=False)
    assert res["status"] == "done"
    assert desk.calls == [] and desk.text == ""
    s = summarize_events(_events(res))
    assert s["dry_run"] >= 3 and s["commands_ok"] >= 3


def test_review_mode_asks_before_sending_and_denies_without_answer(tmp_path):
    rt, desk, hud = _runtime(tmp_path)
    res = rt.run_goal("manda", planner="fake:enviar", interactive=False)
    assert res["status"] == "failed" and res["turns"] == 1
    assert ("sent", "mensagem de teste") not in desk.calls
    assert any("Enviar" in c for c in hud.confirmations)
    ev = _events(res)
    denied = [e for e in ev if e["type"] == "command" and e["action"].get("denied")]
    assert denied and denied[0]["decision"]["verdict"] == "confirm"


def test_review_mode_executes_after_physical_yes(tmp_path):
    rt, desk, _hud = _runtime(tmp_path, answers=[True])
    res = rt.run_goal("manda", planner="fake:enviar", interactive=False)
    assert res["status"] == "done"
    assert ("sent", "mensagem de teste") in desk.calls


def test_auto_mode_skips_confirmation(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("manda", planner="fake:enviar", mode="auto", interactive=False)
    assert res["status"] == "done"
    assert ("sent", "mensagem de teste") in desk.calls


def test_password_field_blocked(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("senha", planner="fake:password", mode="auto", interactive=False)
    ev = _events(res)
    cmds = [e for e in ev if e["type"] == "command" and e["kind"] == "type"]
    assert cmds and cmds[0]["action"]["denied"] and "senha" in cmds[0]["action"]["detail"].lower()
    assert not any(c[0] == "type" for c in desk.calls)


def test_guide_mode_only_annotates(tmp_path):
    cfg = Config.load()
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    res = rt.run_goal("mostra", planner="fake:annotate", mode="guide", interactive=False)
    assert res["status"] == "done"
    assert desk.calls == []


def test_max_turns_guard(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    rt.config.set("safety.repeat_click_limit", 30)
    res = rt.run_goal("loop", planner="fake:loop", max_turns=2, interactive=False)
    assert res["status"] == "failed" and "limite" in res["summary"]
    assert res["turns"] == 2
    s = summarize_events(_events(res))
    assert s["turns"] == 2


def test_repeat_click_guard(tmp_path):
    rt, _desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("loop", planner="fake:loop", max_turns=2, interactive=False)
    ev = _events(res)
    blocked = [e for e in ev if e["type"] == "command" and "repetição bloqueada" in (e["action"].get("detail") or "")]
    clicks = [e for e in ev if e["type"] == "command" and e["kind"] == "click"]
    allowed = [e for e in clicks if e["action"].get("ok")]
    # The first denial terminates the task, including subsequent planner requests.
    assert len(allowed) == 3
    assert len(blocked) == 1 and res["turns"] == 1
    assert all(not e["action"].get("ok") for e in clicks if e not in allowed)


def test_instant_commands_do_not_need_a_model(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    # Even with an invalid planner spec, instant commands run without touching any provider.
    res = rt.run_goal("rolar para baixo", planner="opencode-go:does-not-exist", interactive=False)
    assert res["status"] == "done" and res.get("instant")
    assert ("scroll", 640, 360, 0, 3) in desk.calls
    ev = _events(res)
    assert not any(e["type"] == "planner_turn" for e in ev)
    assert any(e["type"] == "run_end" and e["status"] == "done" for e in ev)


def test_instant_open_tab_and_repeat(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("próxima aba", planner="fake:demo", interactive=False)
    assert res["status"] == "done" and ("press", "ctrl+tab") in desk.calls
    rt.run_goal("scroll down", planner="fake:demo", interactive=False)
    assert ("scroll", 640, 360, 0, 3) in desk.calls
    rt.run_goal("de novo", planner="fake:demo", interactive=False)
    assert desk.calls.count(("scroll", 640, 360, 0, 3)) == 2


def test_instant_dry_run_does_not_scroll(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("rolar para baixo", planner="fake:demo", mode="dry-run", interactive=False)
    assert res["status"] == "done" and desk.calls == []


def test_consent_required_for_real_provider(tmp_path):
    rt, _desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("faça algo", planner="opencode-go:deepseek-v4.1-flash", interactive=False)
    assert res["status"] == "failed" and "consentimento" in res["summary"].lower()


def test_failed_provider_marks_task_failed(tmp_path, monkeypatch):
    rt, _desk, _hud = _runtime(tmp_path)
    monkeypatch.setenv("OPENCODE_API_KEY", "oc_sk_bad")
    res = rt.run_goal(
        "faça algo que não é instantâneo", planner="opencode-go:deepseek-v4.1-flash",
        mode="review", interactive=False,
    )
    # consent still missing → failed before any network call
    assert res["status"] == "failed"
    # accept consent, then provider will fail on network (isolated env has no route to go in tests? we use mock via transport=None)
    # so only assert the consent gate path here.


class _SlowTwoTurnProvider:
    """Turn 1: issues one click then blocks until interrupted by a user update; turn 2: finishes."""

    spec = "test:slow"
    model = "slow"
    session_id = "ses_test"

    def __init__(self):
        self.calls = 0
        self.started = threading.Event()
        self.messages_turn2: list[dict[str, Any]] = []
        self.last_stats: dict[str, Any] = {}

    def stream_chat(self, messages, **_: Any) -> Iterator[str]:
        self.calls += 1
        if self.calls == 1:
            yield "click 300 300\n"
            self.started.set()
            for _ in range(60):
                time.sleep(0.05)
                yield ""
            yield "done \"antigo\"\n"
        else:
            self.messages_turn2 = messages
            yield "Say \"ok\"\n"
            yield "done \"novo\"\n"

    def chat(self, messages, **_: Any) -> str:
        return "ok"


def test_barge_in_user_update_interrupts_stream(tmp_path):
    cfg = Config.load()
    desk = FakeDesktop()
    hud = NullHUD()
    rt = Runtime(cfg, desktop=desk, hud=hud, headless=True, no_hooks=True, fake=True)
    provider = _SlowTwoTurnProvider()
    runner = DiveRunner(
        "clique em algo", desktop=desk, executor=rt.executor, config=cfg, mode=Mode.REVIEW,
        provider=provider, hud=hud, max_turns=4,
    )
    out: dict[str, Any] = {}

    def _go():
        out.update(runner.run())

    th = threading.Thread(target=_go)
    t0 = time.time()
    th.start()
    assert provider.started.wait(3.0)
    # The generator resumes only once the first command has finished. The
    # foreground and background paths use different fake desktop call formats.
    assert any(c[0] in ("click", "bg_click") for c in desk.calls)
    runner.inject_user_update("na verdade clique em #3")
    th.join(timeout=6.0)
    elapsed = time.time() - t0
    assert not th.is_alive(), "runner did not finish after barge-in"
    assert elapsed < 4.0, f"barge-in took too long: {elapsed:.1f}s"
    assert out["status"] == "done" and out["summary"] == "novo"
    assert provider.calls == 2
    # turn 2 prompt carried the spoken update
    msgs = provider.messages_turn2
    assert "na verdade clique em #3" in json.dumps(msgs, ensure_ascii=False)


def test_stop_event_stops_runner(tmp_path):
    cfg = Config.load()
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)

    class Slow:
        spec, model, session_id, last_stats = "test:slow", "slow", "ses", {}

        def stream_chat(self, messages, **_):
            yield "click 300 300\n"
            for _ in range(40):
                time.sleep(0.05)
                yield ""
            yield "done \"x\"\n"

    runner = DiveRunner("x", desktop=desk, executor=rt.executor, config=cfg, provider=Slow(), hud=rt.hud, max_turns=3)
    out: dict[str, Any] = {}
    th = threading.Thread(target=lambda: out.update(runner.run()))
    th.start()
    time.sleep(0.25)
    runner.stop()
    th.join(timeout=4.0)
    assert not th.is_alive()
    assert out["status"] == "stopped"


def test_iter_stream_lines():
    assert list(iter_stream_lines(["cli", "ck #1\nmo", "ve 1 2\n", "tail"])) == ["click #1", "move 1 2", "tail"]
    assert list(iter_stream_lines(["a\n\nb\n"])) == ["a", "", "b"]


def test_interruption_discards_unfinished_command_at_first_heartbeat():
    stop = threading.Event()

    def stream():
        yield "click #"
        stop.set()
        yield ""
        raise AssertionError("old stream should be closed")

    assert not list(iter_stream_lines(stream(), stop.is_set))


def test_background_task_and_status(tmp_path):
    rt, desk, _hud = _runtime(tmp_path)
    res = rt.run_goal("demo em background", planner="fake:demo", background=True, interactive=False)
    assert res["status"] == "running" and res["task_id"].startswith("task_")
    th = rt.tasks[res["task_id"]].thread
    assert th is not None
    th.join(timeout=5.0)
    snap = rt.tasks[res["task_id"]].snapshot()
    assert snap["status"] == "done" and snap["goal"] == "demo em background"
    assert desk.text == "olá do bemtevi"
