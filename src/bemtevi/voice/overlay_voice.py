"""Voice for the MCP/TkHUD overlay: same wake word, steering and voice confirmations as the popup.

Used by `bemtevi mcp` (OpenCode / Hermes / any MCP client): the agent draws the status pill and callouts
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
from .continuous import ContinuousListener, SegmenterConfig, fold, is_stop, split_wake
from .intents import confirm_intent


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
        try:
            if self._confirm_pending():
                self._status("Ouvindo resposta… (sim/não)", "listening")
        except Exception:
            pass

    def _on_partial(self, audio) -> None:
        # Live caption only when the speech is plausibly ours (wake word / follow-up / active task), and
        # never over a pending confirmation pill.
        try:
            if self._confirm_pending() or time.time() - self._last_partial_ts < 0.25:
                return
            text = self._stt_text(audio)
            if not text:
                return
            has_wake, _ = split_wake(text, self.cfg.get("voice.wake_words"))
            if not (has_wake or time.time() < self._followup_until or self._active_task() is not None):
                return
            self._last_partial_ts = time.time()
            tail = text if len(text) <= 80 else "…" + text[-78:]
            self._status("🎤 " + tail, "listening")
        except Exception:
            pass

    def _on_utterance(self, audio) -> None:
        try:
            text = self._stt_text(audio)
        except Exception as exc:
            self._status(f"voz: {exc}", "error")
            return
        if text:
            self.on_text(text)

    # -- routing (public for unit tests) --------------------------------------
    def on_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        confirm_pending = self._confirm_pending()
        if confirm_pending:
            intent = confirm_intent(text)
            if intent is None and is_stop(text):
                intent = False
            if intent is None:
                return
            self._resolve_confirm(intent)
            self._status("Confirmado por voz." if intent else "Negado por voz.", "ok" if intent else "info")
            return
        if is_stop(text):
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
