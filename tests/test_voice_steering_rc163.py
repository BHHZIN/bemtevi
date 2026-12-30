from __future__ import annotations

import json
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.popup import PopupChat
from bemtevi.runtime import Runtime
from bemtevi.voice.continuous import ContinuousListener
from bemtevi.voice.steering import SpeechRevision, SpeechSteerer


def test_agreement_replaces_hypothesis_and_delivers_one_final():
    s = SpeechSteerer()
    assert s.update("Abra") is None
    assert s.update("Abra o bloco") is None
    first = s.update("Abra o bloco de notas")
    assert first is not None and first.text == "Abra o bloco"
    assert s.update("Abra o bloco de notas e") is not None
    assert s.update("Abra a calculadora") is None
    revised = s.update("Abra a calculadora por favor")
    assert revised is not None and revised.text == "Abra a calculadora"
    final = s.update("Abra a calculadora por favor", final=True)
    assert final is not None and final.final and final.revision > revised.revision
    assert final.utterance_id == first.utterance_id
    assert s.update(final.text, final=True) is None
    s.start()
    assert s.update(final.text, final=True).utterance_id == first.utterance_id + 1


def test_control_priority_and_no_fragment_dispatch():
    s = SpeechSteerer()
    for fragment in ("Por favor", "Por favor", "Por favor abra", "Por favor abra o"):
        assert s.update(fragment) is None
    stop = s.update("Pare!")
    assert stop is not None and stop.intent == "stop"
    assert s.update("Pare!", final=True) is None
    s.start()
    hold = s.update("Pausa.")
    assert hold is not None and hold.intent == "hold"


def test_mailbox_coalesces_only_partials_and_invalidates_old_events():
    listener = ContinuousListener()
    for kind, payload in (("speech_start", None), ("partial", 1), ("partial", 2),
                          ("utterance", 3), ("speech_start", None), ("partial", 4),
                          ("partial", 5)):
        listener._enqueue(kind, payload, 0)
    assert list(listener._events) == [
        (0, "speech_start", None), (0, "utterance", 3),
        (0, "speech_start", None), (0, "partial", 5),
    ]
    listener.cancel_pending()
    listener._enqueue("utterance", 6, 0)
    assert not listener._events and not listener.generation_is_current(0)


def _revision(text, n=1, *, final=False):
    return SpeechRevision(10, n, text, final, "request")


def _runtime():
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    return Runtime(cfg, desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)


def test_pending_dive_uses_only_final_grammar_without_prompt_or_capture(monkeypatch):
    rt = _runtime()
    create = Mock(side_effect=AssertionError("provider should not be constructed for final shortcut"))
    monkeypatch.setattr("bemtevi.runtime.create_provider", create)
    first = _revision("digite segredoteste")
    res = rt.run_goal(first.text, background=True, interactive=False, voice_revision=first)
    task = rt.tasks[res["task_id"]]
    time.sleep(.05)
    assert task.runner.running and task.runner.voice_pending
    assert not rt.desktop.calls and not create.called
    assert task.snapshot()["goal"] == ""
    assert "segredoteste" not in (Path(res["run_dir"]) / "events.jsonl").read_text(encoding="utf-8")
    assert task.runner.steer_voice(_revision("rolar para baixo", 2))
    assert not task.runner.steer_voice(first)
    time.sleep(.05)
    assert not rt.desktop.calls and not create.called
    assert task.runner.steer_voice(_revision("próxima aba", 3, final=True))
    task.thread.join(3)
    assert not task.thread.is_alive() and task.runner.status == "done"
    assert rt.desktop.calls == [("press", "ctrl+tab")]
    assert not create.called
    meta = json.loads((Path(res["run_dir"]) / "run.json").read_text(encoding="utf-8"))
    assert meta["goal"] == "próxima aba"
    assert not task.runner.steer_voice(_revision("rolar para baixo", 4, final=True))


def test_cancel_provisional_dive_never_executes():
    rt = _runtime()
    first = _revision("rolar para baixo")
    task = rt.tasks[rt.run_goal(first.text, background=True, voice_revision=first)["task_id"]]
    assert task.runner.cancel_voice(first.utterance_id)
    task.thread.join(3)
    assert task.runner.status == "stopped" and not rt.desktop.calls


def test_active_dive_revision_invalidates_old_stream_and_waits_for_final(monkeypatch):
    rt = _runtime()

    class Provider:
        last_stats = {}
        def __init__(self):
            self.started = threading.Event()
            self.messages = []

        def stream_chat(self, messages, interrupted, **_):
            self.messages.append(messages)
            if len(self.messages) == 1:
                self.started.set()
                deadline = time.monotonic() + 3
                while not interrupted() and time.monotonic() < deadline:
                    time.sleep(.01)
                yield 'click #3\ndone "velho"'
            else:
                yield 'done "novo"'

    provider = Provider()
    monkeypatch.setattr("bemtevi.runtime.create_provider", lambda *a, **k: provider)
    res = rt.run_goal("analise o editor", planner="fake:demo", use_instant=False, background=True)
    task = rt.tasks[res["task_id"]]
    assert provider.started.wait(2)
    try:
        assert task.runner.steer_voice(_revision("agora faça outra coisa"))
        time.sleep(.12)
        assert len(provider.messages) == 1 and not rt.desktop.calls
        assert task.runner.voice_interrupted and not rt.executor.pause_check()
        assert task.runner.steer_voice(_revision("faça outra análise", 2, final=True))
        task.thread.join(3)
        assert task.runner.status == "done" and task.runner.summary == "novo"
        assert len(provider.messages) == 2 and not rt.desktop.calls
        assert "faça outra análise" in str(provider.messages[1])
        assert "agora faça outra coisa" not in str(provider.messages[1])
    finally:
        task.runner.stop()
        task.thread.join(3)


def _popup():
    chat = object.__new__(PopupChat)
    chat._voice_steerer = SpeechSteerer()
    chat._voice_runner = None
    chat._voice_provisional = False
    chat._voice_addressed = False
    chat._voice_confirmation = None
    chat._confirm_fut = None
    chat._followup_until = 0
    chat.busy = True
    chat.engine = "codex"
    chat.rt = _runtime()
    chat.cfg = Config()
    chat._show_subtitle = Mock()
    chat._hide_subtitle = Mock()
    chat._send = Mock()
    chat._stop_current = Mock()
    chat._resolve_confirm = Mock()
    return chat


def test_codex_receives_single_complete_instruction_and_stop_is_priority():
    chat = _popup()
    chat._begin_voice_utterance()
    chat._on_continuous_partial("na verdade use a calculadora")
    chat._on_continuous_partial("na verdade use a calculadora azul")
    chat._send.assert_not_called()
    chat._on_continuous_text("na verdade use a calculadora azul")
    chat._send.assert_called_once_with("na verdade use a calculadora azul")
    chat._begin_voice_utterance()
    chat._on_continuous_partial("bemtevi pare")
    chat._stop_current.assert_called_once()


def test_confirmation_requires_a_complete_answer_to_the_same_confirmation():
    chat = _popup()
    chat._confirm_fut = Future()
    chat._begin_voice_utterance()
    chat._on_continuous_partial("sim")
    chat._resolve_confirm.assert_not_called()
    chat._on_continuous_text("sim")
    chat._resolve_confirm.assert_called_once_with(True)
    chat._confirm_fut = None
    chat._begin_voice_utterance()
    chat._confirm_fut = Future()
    chat._on_continuous_text("sim")
    assert chat._resolve_confirm.call_count == 1
    chat._send.assert_not_called()




def test_voice_revision_interrupts_wait_in_progress(monkeypatch):
    rt = _runtime()
    waiting = threading.Event()

    class Provider:
        last_stats = {}
        def __init__(self):
            self.calls = 0

        def stream_chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                yield 'wait 30000\nclick #3\ndone "velho"'
            else:
                yield 'done "replanejado"'

    provider = Provider()
    monkeypatch.setattr("bemtevi.runtime.create_provider", lambda *a, **kw: provider)
    execute = rt.executor.execute

    def track(cmd, *args, **kwargs):
        if cmd.kind == "wait":
            waiting.set()
        return execute(cmd, *args, **kwargs)

    monkeypatch.setattr(rt.executor, "execute", track)
    task = rt.tasks[rt.run_goal("analise o editor", planner="fake:demo", use_instant=False,
                                background=True)["task_id"]]
    try:
        assert waiting.wait(2)
        assert task.runner.steer_voice(_revision("corrigir a tarefa"))
        time.sleep(.1)
        assert provider.calls == 1
        assert task.runner.steer_voice(_revision("faça outra análise", 2, final=True))
        task.thread.join(2)
        assert not task.thread.is_alive() and task.runner.summary == "replanejado"
        assert not rt.desktop.calls
    finally:
        task.runner.stop()
        task.thread.join(2)



def test_voice_never_overrides_a_pending_confirmation_denial(monkeypatch):
    rt = _runtime()
    confirming = threading.Event()
    deny = threading.Event()

    def ask(*args, **kwargs):
        confirming.set()
        assert deny.wait(2)
        return False

    class Provider:
        last_stats = {}
        def __init__(self):
            self.calls = 0

        def stream_chat(self, messages, **kwargs):
            self.calls += 1
            yield 'click #4\ndone "enviado"'

    provider = Provider()
    monkeypatch.setattr(rt.hud, "ask_confirm", ask)
    monkeypatch.setattr("bemtevi.runtime.create_provider", lambda *a, **kw: provider)
    task = rt.tasks[rt.run_goal("envie a mensagem", planner="fake:demo", use_instant=False,
                                background=True)["task_id"]]
    try:
        assert confirming.wait(2)
        assert task.runner.steer_voice(_revision("use outro botao"))
        deny.set()
        task.thread.join(2)
        assert task.runner.status == "failed" and provider.calls == 1
        assert not rt.desktop.calls
    finally:
        deny.set()
        task.runner.stop()
        task.thread.join(2)


def test_inflight_transcription_token_is_invalidated_without_microphone():
    started = threading.Event()
    release = threading.Event()
    tokens = []

    def transcribe(_audio):
        started.set()
        assert release.wait(2)
        tokens.append(listener.event_generation())

    listener = ContinuousListener(on_partial=transcribe)
    listener._thread = threading.Thread(target=listener._worker)
    listener._thread.start()
    try:
        listener._enqueue("partial", [0.1] * 16000, 0)
        assert started.wait(2)
        listener.cancel_pending()
        release.set()
    finally:
        listener.stop()
    assert tokens == [None]
