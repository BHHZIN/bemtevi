"""Voice for the MCP/TkHUD overlay: same wake word, steering and voice confirmations as the popup.

Used by `bemtevi mcp` (OpenCode / Hermes / Claude Code): the agent draws the status pill and callouts
on screen; the human can talk back without opening the Dive Bar popup:
  - "sim" / "pode" / "confirmo" / "enter" answers a pending confirmation; "não" / "cancela" denies it;
  - "parar" stops the active Dive task (and denies a pending confirmation);
  - while a Dive task is running, speaking redirects it (`inject_user_update`);
  - "oi bemtevi, ..." launches a background Dive task (instant commands never call a model);
  - after the wake word you have ~8 s (`voice.followup_s`) to keep talking without repeating it.

If a popup is already running, or `voice.always_listen=false` / `voice.overlay=false`, the overlay voice
stays off so two processes never fight for the microphone. All messages go to stderr (MCP stdio safety).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any

from ..config import Config
from .continuous import ContinuousListener, SegmenterConfig, fold, split_wake
from .intents import confirm_intent
from .steering import SpeechSteerer, speech_intent
from .stt import parse_stt_role


class OverlayVoice:
    def __init__(self, runtime: Any, *, hud: Any | None = None, config: Config | None = None):
        self.rt = runtime
        self.cfg = config or getattr(runtime, "config", None) or Config.load()
        self.hud = hud or getattr(runtime, "hud", None)
        self._listener: ContinuousListener | None = None
        self._stt_lock = threading.Lock()
        self._followup_until = 0.0
        self._started = False
        self._last_partial_ts = 0.0
        self._steerer = SpeechSteerer()
        self._voice_runner = None
        self._speech_addressed = False
        self._speech_confirmation = False

    # -- lifecycle ------------------------------------------------------------
    def can_start(self) -> tuple[bool, str]:
        if self._started:
            return False, "já iniciado"
        if os.environ.get("BEMTEVI_NO_VOICE"):
            return False, "BEMTEVI_NO_VOICE"
        if getattr(self.rt, "fake", False) or getattr(self.rt, "headless", False):
            return False, "runtime headless/fake"
        if not bool(self.cfg.get("voice.always_listen", True)):
            return False, "voice.always_listen=false"
        if not bool(self.cfg.get("voice.overlay", True)):
            return False, "voice.overlay=false"
        if self.hud is None or not hasattr(self.hud, "resolve_confirm") or not hasattr(self.hud, "confirm_pending"):
            return False, "HUD sem suporte a confirmação"
        try:
            # One mic owner per desktop: if the Dive Bar popup is running, voice belongs to it.
            from ..popup import popup_control

            ok, _ = popup_control("status", timeout=0.25)
            if ok:
                return False, "popup em execução (a voz fica no popup)"
        except Exception:
            pass
        return True, "ok"

    def start(self) -> bool:
        ok, why = self.can_start()
        if not ok:
            if why not in (
                "runtime headless/fake", "voice.always_listen=false", "voice.overlay=false", "BEMTEVI_NO_VOICE",
                "já iniciado",
            ):
                print(f"[bemtevi] voz do overlay desligada: {why}", file=sys.stderr)
            return False
        seg = SegmenterConfig(
            sample_rate=int(self.cfg.get("voice.sample_rate", 16000)),
            speech_rms=float(self.cfg.get("voice.speech_rms", 0.014)),
            partial_interval_s=0.65 if parse_stt_role(self.cfg.role("stt"))[0] == "local" else 0,
        )
        try:
            self._listener = ContinuousListener(
                sample_rate=seg.sample_rate,
                cfg=seg,
                on_utterance=lambda audio: self._on_utterance(audio),
                on_partial=lambda audio: self._on_partial(audio),
                on_speech_start=self._on_speech_start,
                on_error=lambda m: self._status(f"voz: {m}", "error"),
            )
            self._listener.start()
        except Exception as exc:
            self._listener = None
            print(f"[bemtevi] voz do overlay indisponível: {exc}", file=sys.stderr)
            return False
        self._started = True
        print('[bemtevi] voz do overlay ativa — diga "oi bemtevi" (ou responda sim/não na confirmação)', file=sys.stderr)
        return True

    def stop(self) -> None:
        self._started = False
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

        self._cancel_speech()

    def _cancel_speech(self) -> None:
        runner, self._voice_runner = self._voice_runner, None
        self._steerer.cancel()
        if runner is not None:
            runner.cancel_voice(self._steerer.utterance_id)

    # -- helpers --------------------------------------------------------------
    def _status(self, text: str, state: str = "info") -> None:
        if self.hud is None:
            return
        try:
            self.hud.status(str(text)[:120], state)
        except Exception:
            pass

    def _arm_followup(self) -> None:
        try:
            self._followup_until = time.time() + float(self.cfg.get("voice.followup_s", 8) or 8)
        except Exception:
            self._followup_until = time.time() + 8

    def _stt_text(self, audio) -> str:
        from . import stt as stt_mod

        with self._stt_lock:
            lang = str(self.cfg.get("voice.language", "pt") or "") or None
            return stt_mod.transcribe(audio, self.cfg.role("stt"), lang, self.cfg).strip()

    def _confirm_pending(self) -> bool:
        try:
            return bool(self.hud.confirm_pending())
        except Exception:
            return False

    def _active_task(self):
        try:
            return self.rt.active_task()
        except Exception:
            return None

    def _resolve_confirm(self, answer: bool) -> None:
        try:
            self.hud.resolve_confirm(bool(answer))
        except Exception:
            pass

    # -- listener callbacks (worker threads) ----------------------------------
    def _on_speech_start(self) -> None:
        self._cancel_speech()
        self._steerer.start()
        self._speech_addressed = bool(self._active_task() is not None or time.time() < self._followup_until)
        self._speech_confirmation = self._confirm_pending()
        if self._speech_confirmation:
            self._status("Ouvindo resposta… (sim/não)", "listening")

    def _on_partial(self, audio) -> None:
        if parse_stt_role(self.cfg.role("stt"))[0] != "local":
            return
        try:
            text = self._stt_text(audio)
            listener = self._listener
            if not text or listener is None or listener.event_generation() is None:
                return
            has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
            command = rest if has_wake else text
            intent = speech_intent(command)
            if intent == "stop":
                if self._steerer.update(command) is not None:
                    self.on_text(command)
                    self._cancel_speech()
                return
            if self._confirm_pending() or self._speech_confirmation:
                return
            if not (has_wake or self._speech_addressed):
                return
            if time.time() - self._last_partial_ts >= .25:
                self._last_partial_ts = time.time()
                tail = text if len(text) <= 80 else "…" + text[-78:]
                self._status("🎤 " + tail, "listening")
            if not self.cfg.get("voice.early_start", True):
                return
            task = self._active_task()
            if intent == "hold" and task is not None:
                if self._steerer.update(command) is not None:
                    self.rt.request_takeover("voice_hold")
                return
            revision = self._steerer.update(command)
            paused = getattr(self.rt, "human_paused", None)
            if revision is not None and task is not None and revision.intent != "append" and (
                paused is None or not paused.is_set()
            ):
                if task.runner.steer_voice(revision):
                    self._voice_runner = task.runner
        except Exception:
            pass

    def _on_utterance(self, audio) -> None:
        try:
            text = self._stt_text(audio)
            listener = self._listener
            if listener is None or listener.event_generation() is None:
                return
            has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
            command = rest if has_wake else text
            revision = self._steerer.update(command, final=True)
            if self._confirm_pending():
                if self._speech_confirmation and revision is not None:
                    self.on_text(command)
                return
            if self._speech_confirmation:
                return
            if has_wake and not command:
                self.on_text(text)
                return
            if revision is None:
                return
            if revision.intent == "stop":
                self.on_text(command)
                return
            if revision.intent == "hold":
                if self._active_task() is not None:
                    self.rt.request_takeover("voice_hold")
                return
            if self._voice_runner is not None and (has_wake or self._speech_addressed):
                if self._voice_runner.steer_voice(revision):
                    self._voice_runner = None
                    self._followup_until = 0
                    return
            self.on_text(text)
        except Exception as exc:
            self._status(f"voz: {exc}", "error")
        finally:
            self._cancel_speech()

    # -- routing (public for unit tests) --------------------------------------
    def on_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        confirm_pending = self._confirm_pending()
        if confirm_pending:
            intent = confirm_intent(text)
            if intent is None and speech_intent(text) == "stop":
                intent = False
            if intent is None:
                return
            self._resolve_confirm(intent)
            self._status("Confirmado por voz." if intent else "Negado por voz.", "ok" if intent else "info")
            return
        if speech_intent(text) == "stop":
            task = self._active_task()
            if task is None:
                return
            try:
                stopped = bool(self.rt.stop_active())
            except Exception:
                stopped = False
            self._status("Parado (voz)." if stopped else "Nada para parar.", "info" if stopped else "error")
            return
        has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
        task = self._active_task()
        if has_wake:
            self._arm_followup()
            if not rest:
                self._status('Pode falar… ("oi bemtevi" ativado)', "listening")
                return
            command = rest
        elif time.time() < self._followup_until or task is not None:
            command = text
        else:
            return  # background chatter: stay silent
        self._followup_until = 0.0
        if task is not None:
            try:
                task.runner.inject_user_update(f'fala do usuário (redirecionando a tarefa): "{command}"')
                self._status(f'↪ redirecionando: "{command[:48]}"', "working")
            except Exception:
                pass
            return
        self._launch(command)

    def _launch(self, command: str) -> None:
        try:
            res = self.rt.run_goal(command, background=True, use_instant=True, interactive=False)
        except Exception as exc:
            self._status(f"erro ao iniciar: {exc}", "error")
            return
        if isinstance(res, dict) and res.get("status") == "failed" and not res.get("task_id"):
            self._status("bemtevi: " + str(res.get("summary", "falha ao iniciar"))[:90], "error")
            return


__all__ = ["OverlayVoice", "confirm_intent", "fold"]
