from __future__ import annotations

import time

from bemtevi.config import Config
from bemtevi.voice.overlay_voice import OverlayVoice


class FakeHUD:
    def __init__(self, pending: bool = False):
        self.pending = pending
        self.resolved: list[bool] = []
        self.statuses: list[tuple[str, str]] = []

    def confirm_pending(self) -> bool:
        return self.pending

    def resolve_confirm(self, answer: bool) -> None:
        self.resolved.append(bool(answer))
        self.pending = False

    def status(self, text: str, state: str = "info") -> None:
        self.statuses.append((str(text), state))


class FakeRunner:
    def __init__(self):
        self.updates: list[str] = []

    def inject_user_update(self, text: str) -> None:
        self.updates.append(text)


class FakeTask:
    def __init__(self):
        self.runner = FakeRunner()


class FakeRuntime:
    def __init__(self, hud: FakeHUD | None = None):
        self.config = Config()
        self.hud = hud or FakeHUD()
        self.task = None
        self.runs: list[tuple[str, dict]] = []
        self.stop_calls = 0
        self.fake = False
        self.headless = False
        self.assume_yes = False

    def active_task(self):
        return self.task

    def run_goal(self, command: str, **kwargs):
        self.runs.append((command, kwargs))
        return {"task_id": "task_1", "status": "running", "run_dir": "x"}

    def stop_active(self) -> bool:
        self.stop_calls += 1
        if self.task is not None:
            self.task = None
            return True
        return False


def test_overlay_voice_confirm_answers():
    hud = FakeHUD(pending=True)
    rt = FakeRuntime(hud)
    ov = OverlayVoice(rt)
    ov.on_text("sim")
    assert hud.resolved == [True] and hud.statuses[-1][1] == "ok"
    hud.pending = True
    ov.on_text("não")
    assert hud.resolved == [True, False] and hud.statuses[-1][1] == "info"
    hud.pending = True
    ov.on_text("cancelar isso")
    assert hud.resolved == [True, False, False]
    hud.pending = True
    ov.on_text("parar")  # stop during a pending confirmation denies it
    assert hud.resolved == [True, False, False, False]
    hud.pending = True
    ov.on_text("talvez")  # not an answer: leaves the confirmation pending
    assert hud.resolved == [True, False, False, False] and hud.pending is True
    assert rt.runs == []


def test_overlay_voice_wake_word_launches_task_and_followup():
    rt = FakeRuntime()
    ov = OverlayVoice(rt)
    ov.on_text("oi bemtevi, abra o bloco de notas")
    assert len(rt.runs) == 1
    cmd, kw = rt.runs[0]
    assert cmd == "abra o bloco de notas"
    assert kw == {"background": True, "use_instant": True, "interactive": False}
    # While the task runs, follow-up speech steers it without repeating the wake word.
    task = FakeTask()
    rt.task = task
    ov.on_text("e escreva olá")
    assert len(rt.runs) == 1 and task.runner.updates and "e escreva olá" in task.runner.updates[0]
    # Once nothing is running (and the one-shot follow-up was consumed), background speech is ignored silently.
    rt.task = None
    n_status = len(rt.hud.statuses)
    ov.on_text("qualquer conversa ambiente")
    assert len(rt.runs) == 1 and len(rt.hud.statuses) == n_status


def test_overlay_voice_wake_word_only_arms_followup():
    rt = FakeRuntime()
    ov = OverlayVoice(rt)
    ov.on_text("oi bemtevi")
    assert rt.runs == [] and "Pode falar" in rt.hud.statuses[-1][0]
    ov.on_text("abra a calculadora")
    assert [c for c, _ in rt.runs] == ["abra a calculadora"]


def test_overlay_voice_followup_expires():
    rt = FakeRuntime()
    rt.config.set("voice.followup_s", 0.05)
    ov = OverlayVoice(rt)
    ov.on_text("oi bemtevi")
    time.sleep(0.09)
    ov.on_text("abra algo")
    assert rt.runs == []


def test_overlay_voice_background_chatter_is_silent():
    rt = FakeRuntime()
    ov = OverlayVoice(rt)
    ov.on_text("olá, tudo bem por aí?")
    assert rt.runs == [] and rt.hud.statuses == []


def test_overlay_voice_steers_and_stops_active_task():
    rt = FakeRuntime()
    task = FakeTask()
    rt.task = task
    ov = OverlayVoice(rt)
    ov.on_text("na verdade clique em salvar")
    assert rt.runs == [] and task.runner.updates and "clique em salvar" in task.runner.updates[0]
    assert "redirecionando" in rt.hud.statuses[-1][0]
    ov.on_text("parar")
    assert rt.stop_calls == 1 and rt.task is None
    assert rt.hud.statuses[-1] == ("Parado (voz).", "info")
    # Stop with no active task is silent.
    n = len(rt.hud.statuses)
    ov.on_text("parar")
    assert len(rt.hud.statuses) == n


def test_overlay_voice_can_start_rules(monkeypatch):
    hud = FakeHUD()
    rt = FakeRuntime(hud)
    ov = OverlayVoice(rt)
    # conftest sets BEMTEVI_NO_VOICE=1 for the whole suite
    assert ov.can_start() == (False, "BEMTEVI_NO_VOICE")
    monkeypatch.delenv("BEMTEVI_NO_VOICE", raising=False)
    rt.headless = True
    assert ov.can_start() == (False, "runtime headless/fake")
    rt.headless = False
    rt.config.set("voice.always_listen", False)
    assert ov.can_start() == (False, "voice.always_listen=false")
    rt.config.set("voice.always_listen", True)
    rt.config.set("voice.overlay", False)
    assert ov.can_start() == (False, "voice.overlay=false")
    rt.config.set("voice.overlay", True)
    ok, why = ov.can_start()
    assert ok is True and why == "ok"


def test_overlay_voice_start_wires_listener(monkeypatch):
    monkeypatch.delenv("BEMTEVI_NO_VOICE", raising=False)
    created = {}

    class FakeListener:
        def __init__(self, **kw):
            created.update(kw)
            self.started = False
            self.stopped = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

    monkeypatch.setattr("bemtevi.voice.overlay_voice.ContinuousListener", FakeListener)
    rt = FakeRuntime()
    ov = OverlayVoice(rt)
    assert ov.start() is True
    listener = ov._listener
    assert isinstance(listener, FakeListener) and listener.started
    assert callable(created["on_utterance"]) and callable(created["on_partial"]) and callable(created["on_speech_start"])
    ov.stop()
    assert listener.stopped and ov._listener is None


def test_overlay_voice_launch_failure_reports_error():
    rt = FakeRuntime()
    rt.run_goal = lambda command, **kw: {"status": "failed", "summary": "consentimento não registrado"}
    ov = OverlayVoice(rt)
    ov.on_text("oi bemtevi, abra o bloco de notas")
    assert rt.hud.statuses[-1][1] == "error" and "consentimento" in rt.hud.statuses[-1][0]
