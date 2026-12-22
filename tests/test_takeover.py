from __future__ import annotations

import threading
import time
from typing import Any

from bemtevi.brain.loop import DiveRunner
from bemtevi.config import Config, runs_dir
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.journal import load_events, new_run
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode
from bemtevi.realtime import RealtimeSession
from bemtevi.runtime import Runtime, Task
from bemtevi.voice.intents import resume_intent

# ---------------------------------------------------------------------------
# pure intents
# ---------------------------------------------------------------------------

def test_resume_intent_matches_continue_phrases_only():
    for phrase in ("continuar", "Continue.", "pode continuar", "retoma", "Retome agora", "segue", "pode seguir", "resume"):
        assert resume_intent(phrase) is True, phrase
    for phrase in ("", "pare", "continuar andando muito longe disso tudo agora", "continuação do relatório", "abre o bloco de notas"):
        assert resume_intent(phrase) is False, phrase


# ---------------------------------------------------------------------------
# DiveRunner pause/resume
# ---------------------------------------------------------------------------

class PausingProvider:
    """First plan returns click #3, then the human grabs the mouse (runner.pause) before the next line."""

    spec, model, session_id = "test:pausing", "pausing", "ses_pausing"
    last_stats: dict[str, Any] = {}

    def __init__(self, runner_ref: list[DiveRunner]):
        self.runner_ref = runner_ref
        self.calls = 0
        self.messages_log: list[list[dict[str, Any]]] = []

    def stream_chat(self, messages, **_: Any):
        self.messages_log.append(messages)
        self.calls += 1
        if self.calls == 1:
            yield "click #3\n"
            self.runner_ref[0].pause("physical_input")
            yield "click #4\n"
            yield 'done "antigo"\n'
        else:
            yield 'done "retomado"\n'


def test_dive_runner_pauses_cancels_plan_and_resumes_with_update(tmp_path):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)  # takeover is about the classic foreground pointer
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    ref: list[DiveRunner] = []
    prov = PausingProvider(ref)
    events: list[dict[str, Any]] = []
    journal = new_run(runs_dir(), "takeover", {"goal": "tarefa", "mode": "review", "planner": "test:pausing"})
    runner = DiveRunner(
        "tarefa", desktop=desk, executor=rt.executor, config=cfg, mode=Mode.REVIEW, provider=prov,
        hud=rt.hud, max_turns=4, journal=journal, on_event=events.append,
    )
    ref.append(runner)
    result: dict[str, Any] = {}

    def run() -> None:
        result.update(runner.run())

    th = threading.Thread(target=run, name="test-dive-runner", daemon=True)
    th.start()
    # wait until the runner is paused by the simulated physical input
    t0 = time.time()
    while not runner.paused and time.time() - t0 < 3.0:
        time.sleep(0.01)
    assert runner.paused, "runner should be paused after physical input"
    # while paused nothing else executes
    assert ("click", 1040, 637, "left", 1) in desk.calls  # #3 Salvar clicked (first line before pause)
    time.sleep(0.15)
    assert not any(c[0] == "click" and c[1:3] == (1145, 637) for c in desk.calls)  # #4 Enviar never clicked
    assert th.is_alive()
    # resume: runner re-observes, consumes the injected update, finishes on the next turn
    assert runner.resume() is True
    th.join(timeout=4.0)
    assert not th.is_alive()
    assert result.get("status") == "done" and result.get("summary") == "retomado"
    assert prov.calls == 2
    second_text = prov.messages_log[1][1]["content"][0]["text"]
    assert "assumiu o controle" in second_text
    assert "USER UPDATES" in second_text
    ev = load_events(runner.journal.run_dir)
    takeovers = [e for e in ev if e["type"] == "takeover"]
    assert [t["paused"] for t in takeovers] == [True, False]
    assert any(e.get("type") == "takeover" and e.get("paused") is True for e in events)
    assert any(e.get("type") == "takeover" and e.get("paused") is False for e in events)
    rt.stop()


# ---------------------------------------------------------------------------
# Runtime controller + monitor wiring
# ---------------------------------------------------------------------------

def test_runtime_takeover_controller_pauses_tasks_and_notifies_listeners():
    cfg = Config()
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    # no active work → physical activity is ignored
    assert rt.request_takeover("physical_input") is False and not rt.human_paused.is_set()
    runner = DiveRunner(
        "tarefa", desktop=desk, executor=rt.executor, config=cfg, provider=None, hud=rt.hud,
    )
    runner.status = "running"
    task = Task(id="task_x", goal="tarefa", mode=Mode.REVIEW, planner="x", decider="local", runner=runner,
                journal=None)  # type: ignore[arg-type]
    rt.tasks[task.id] = task
    seen: list[tuple[bool, str]] = []
    rt.takeover_listeners.append(lambda paused, reason: seen.append((bool(paused), str(reason))))
    # task running → monitor.on_activity (wired by Runtime) pauses it
    assert callable(rt.monitor.on_activity)
    rt.monitor.on_activity()
    assert rt.human_paused.is_set() and runner.paused
    assert seen == [(True, "physical_input")]
    assert rt.request_takeover("again") is False  # idempotent while paused
    # while paused the executor aborts in-flight actions
    ex = rt.executor
    assert ex.pause_check is not None and ex.pause_check() is True
    assert rt.resume() is True
    assert not rt.human_paused.is_set() and not runner.paused
    assert seen[-1] == (False, "physical_input")
    assert any("assumiu o controle" in u for u in runner._drain_updates())
    # stopping everything clears a pending pause without resuming
    rt.request_takeover("physical_input")
    assert rt.human_paused.is_set()
    rt.stop_active()
    assert not rt.human_paused.is_set() and not runner.paused
    assert seen[-1] == (False, "stopped")
    rt.stop()


def test_executor_pause_check_aborts_inflight_click():
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    desk = FakeDesktop()
    ex = Executor(desk, PolicyEngine(cfg), cfg, NullHUD(), NullMonitor())
    obs = desk.observe(include_image=False)
    from bemtevi.core.grammar import parse_line

    ex.pause_check = lambda: True
    dec, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert dec.verdict.value == "allow"
    assert res.ok is False and res.detail.startswith("ação interrompida")
    assert ("click", 1040, 637, "left", 1) not in desk.calls


# ---------------------------------------------------------------------------
# Live session pause/resume
# ---------------------------------------------------------------------------

class LiveBackend:
    uses_audio = False
    supports_video = False
    input_rate = 16000
    output_rate = 24000

    def __init__(self) -> None:
        self.results: list[tuple[str, str, dict]] = []
        self.texts: list[str] = []
        self.cancels = 0
        self.session = None

    def start(self, session) -> None:
        self.session = session
        session.on_ready()

    def close(self) -> None:
        pass

    def send_audio(self, pcm: bytes) -> None:
        pass

    def send_video(self, jpeg: bytes) -> None:
        pass

    def send_text(self, text: str) -> None:
        self.texts.append(text)

    def send_cancel(self) -> None:
        self.cancels += 1

    def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        self.results.append((call_id, name, result))


def test_live_session_pause_blocks_actions_and_resume_sends_text():
    cfg = Config()
    rt = Runtime(cfg, desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    backend = LiveBackend()
    events: list[dict[str, Any]] = []
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False, on_event=events.append)
    sess.start()
    sess.obs = rt.desktop.observe(include_image=False)
    assert sess.pause_for_human("physical_input") is True
    assert sess.paused and backend.cancels == 1 and sess.obs is None
    assert any(e["type"] == "takeover" and e["paused"] is True for e in events)
    # while paused: act executes nothing and reports paused_by_user
    sess.on_tool_call("c1", "act", {"commands": "click #3\ndone \"x\""})
    t0 = time.time()
    while not backend.results and time.time() - t0 < 3.0:
        time.sleep(0.02)
    res = backend.results[0][2]
    assert res.get("paused_by_user") is True and res.get("wait_for_user") is True
    assert res["results"] == []
    assert not any(c[0] == "click" for c in rt.desktop.calls)
    # audio is dropped while paused
    sess.on_ready()
    # resuming clears the pause and re-enables text (send_text also auto-resumes)
    assert sess.resume() is True
    assert not sess.paused
    assert any(e["type"] == "takeover" and e["paused"] is False for e in events)
    sess.pause_for_human("again")
    sess.send_text("continuar")  # user typed while paused → resumes and is sent
    assert not sess.paused and backend.texts == ["continuar"]
    assert backend.cancels == 2
    sess.stop()
    rt.stop()
