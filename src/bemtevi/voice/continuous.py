"""Hands-free continuous listening: energy-based speech segmentation, wake-word routing and partials.

Pure logic (`split_wake`, `SpeechSegmenter`) is unit-testable with synthetic arrays; `ContinuousListener`
wraps `sounddevice` (imported lazily) and emits utterance/partial events on worker threads.
"""

from __future__ import annotations

import threading
import unicodedata
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_WAKE_WORDS = (
    "bemtevi", "bem te vi", "bem-te-vi", "bemteví", "bem te ví",
    "hey bemtevi", "oi bemtevi", "ei bemtevi", "olá bemtevi", "ola bemtevi",
)
STOP_WORDS = {"parar", "pare", "stop", "cancela", "cancelar", "chega", "silencio", "silêncio"}
_WAKE_FILLERS = {"oi", "ei", "hey", "ola", "ok", "entao", "bem", "tipo", "aqui", "escuta"}


def fold(text: str) -> str:
    """Lowercase and strip accents (1:1 character mapping for Latin text)."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


def split_wake(text: str, wake_words: Any = None) -> tuple[bool, str]:
    """Return (wake_detected, command_without_wake). Keeps the original casing/accents of the command."""
    raw = (text or "").strip()
    f = fold(raw)
    words = sorted({fold(w) for w in (wake_words or DEFAULT_WAKE_WORDS) if fold(w)}, key=len, reverse=True)
    for w in words:
        idx = f.find(w)
        if not (0 <= idx <= 4):
            continue
        end = idx + len(w)
        # whole-word match only: "bemtevis" or "bemtevi2" must not trigger the wake word
        if end < len(f) and (f[end].isalnum() or f[end] == "_"):
            continue
        prefix = f[:idx].strip(" ,.!?:;-—")
        if prefix and not all(tok in _WAKE_FILLERS for tok in prefix.split()):
            continue
        rest = raw[end:].lstrip(" ,.!?:;-—")
        return True, rest.strip()
    return False, raw


def is_stop(text: str) -> bool:
    f = fold(text).strip(" ,.!?:;-—")
    if f in STOP_WORDS:
        return True
    return f in ("para tudo", "pare tudo", "para a tarefa", "cancela isso", "stop it")


@dataclass
class SegmenterConfig:
    sample_rate: int = 16000
    speech_rms: float = 0.014
    start_ms: int = 90
    silence_ms: int = 750
    max_utterance_s: float = 15.0
    preroll_ms: int = 300
    partial_interval_s: float = 1.1


class SpeechSegmenter:
    """Energy VAD state machine. Feed small blocks; get events [('partial', audio) | ('utterance', audio)]."""

    def __init__(self, cfg: SegmenterConfig | None = None):
        self.cfg = cfg or SegmenterConfig()
        self._pending: deque = deque()
        self._pending_ms = 0.0
        self._active = False
        self._buf: list = []
        self._buf_ms = 0.0
        self._speech_run_ms = 0.0
        self._silence_run_ms = 0.0
        self._last_partial_ms = 0.0
        self._tail_silence_blocks: deque = deque()

    def reset(self) -> None:
        self._pending.clear()
        self._pending_ms = 0.0
        self._active = False
        self._buf = []
        self._buf_ms = 0.0
        self._speech_run_ms = 0.0
        self._silence_run_ms = 0.0
        self._last_partial_ms = 0.0
        self._tail_silence_blocks.clear()

    @staticmethod
    def rms(block) -> float:
        try:
            import numpy as np

            if len(block) == 0:
                return 0.0
            return float(np.sqrt(np.mean(np.square(block, dtype="float32"))))
        except Exception:
            n = len(block)
            if not n:
                return 0.0
            return float((sum(float(x) * float(x) for x in block) / n) ** 0.5)

    def _concat(self, blocks: list):
        try:
            import numpy as np

            return np.concatenate(blocks).astype("float32")
        except Exception:  # pragma: no cover
            out = []
            for b in blocks:
                out.extend(list(b))
            return out

    def feed(self, block, now: float | None = None) -> list[tuple[str, Any]]:
        cfg = self.cfg
        events: list[tuple[str, Any]] = []
        n = len(block)
        if n == 0:
            return events
        block_ms = n * 1000.0 / cfg.sample_rate
        level = self.rms(block)
        loud = level >= cfg.speech_rms

        if not self._active:
            # Keep a rolling pre-roll of recent blocks.
            self._pending.append(block)
            self._pending_ms += block_ms
            max_pre = cfg.preroll_ms + cfg.start_ms + block_ms
            while self._pending and self._pending_ms > max_pre:
                old = self._pending.popleft()
                self._pending_ms -= len(old) * 1000.0 / cfg.sample_rate
            if loud:
                self._speech_run_ms += block_ms
                if self._speech_run_ms >= cfg.start_ms:
                    self._active = True
                    self._buf = list(self._pending)
                    self._buf_ms = sum(len(b) for b in self._buf) * 1000.0 / cfg.sample_rate
                    self._silence_run_ms = 0.0
                    self._tail_silence_blocks.clear()
                    self._last_partial_ms = 0.0
                    self._pending.clear()
                    self._pending_ms = 0.0
                    self._speech_run_ms = 0.0
            else:
                self._speech_run_ms = 0.0
            return events

        # Active utterance.
        self._buf.append(block)
        self._buf_ms += block_ms
        if loud:
            self._silence_run_ms = 0.0
            self._tail_silence_blocks.clear()
        else:
            self._silence_run_ms += block_ms
            self._tail_silence_blocks.append(block)

        if self._silence_run_ms >= cfg.silence_ms:
            # Trim trailing silence blocks (keep a short natural tail).
            buf = list(self._buf)
            drop = list(self._tail_silence_blocks)
            # keep up to 150 ms of trailing silence
            keep_ms = 150.0
            removed = 0.0
            for b in reversed(drop):
                if removed < (cfg.silence_ms - keep_ms):
                    if buf and buf[-1] is b:
                        buf.pop()
                    removed += len(b) * 1000.0 / cfg.sample_rate
                else:
                    break
            self._emit_utterance(events, buf)
            return events
        if self._buf_ms >= cfg.max_utterance_s * 1000.0:
            self._emit_utterance(events, list(self._buf))
            return events
        if cfg.partial_interval_s > 0 and self._buf_ms - self._last_partial_ms >= cfg.partial_interval_s * 1000.0 and self._buf_ms >= 1100.0:
            self._last_partial_ms = self._buf_ms
            events.append(("partial", self._concat(self._buf)))
        return events

    def _emit_utterance(self, events: list[tuple[str, Any]], buf: list) -> None:
        audio = self._concat(buf) if buf else self._concat(list(self._buf))
        self._active = False
        self._buf = []
        self._buf_ms = 0.0
        self._silence_run_ms = 0.0
        self._speech_run_ms = 0.0
        self._tail_silence_blocks.clear()
        self._pending.clear()
        self._pending_ms = 0.0
        self._last_partial_ms = 0.0
        if len(audio) >= int(0.25 * self.cfg.sample_rate):
            events.append(("utterance", audio))

    def flush(self) -> list[tuple[str, Any]]:
        events: list[tuple[str, Any]] = []
        if self._active:
            self._emit_utterance(events, list(self._buf))
        else:
            self.reset()
        return events


class ContinuousListener:
    """Always-on microphone listener. Callbacks run on a worker thread (safe for STT)."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        cfg: SegmenterConfig | None = None,
        on_utterance: Callable[[Any], None] | None = None,
        on_partial: Callable[[Any], None] | None = None,
        on_speech_start: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        c = cfg or SegmenterConfig()
        c.sample_rate = int(sample_rate)
        self.cfg = c
        self.segmenter = SpeechSegmenter(c)
        self.on_utterance = on_utterance or (lambda _a: None)
        self.on_partial = on_partial or (lambda _a: None)
        self.on_speech_start = on_speech_start or (lambda: None)
        self.on_error = on_error or (lambda _m: None)
        self._events: deque[tuple[int, str, Any]] = deque()
        self._event_ready = threading.Condition()
        self._generation = 0
        self._capture_generation = 0
        self._worker_event: tuple[int, str, Any] | None = None
        self._paused = threading.Event()
        self._stop = threading.Event()
        self._stream = None
        self._thread: threading.Thread | None = None
        self._was_active = False

    def start(self) -> None:
        try:
            import sounddevice as sd  # type: ignore[import-not-found]
        except Exception as exc:
            raise RuntimeError("sounddevice não instalado (extra [voice])") from exc
        try:
            self._stream = sd.InputStream(
                samplerate=self.cfg.sample_rate, channels=1, dtype="float32", callback=self._cb, blocksize=int(self.cfg.sample_rate * 0.03)
            )
            self._stream.start()
        except Exception as exc:
            self._stream = None
            raise RuntimeError(f"não consegui abrir o microfone: {exc}") from exc
        self._thread = threading.Thread(target=self._worker, name="bemtevi-continuous", daemon=True)
        self._thread.start()

    def set_paused(self, paused: bool) -> None:
        if paused and not self._paused.is_set():
            self._paused.set()
            self.cancel_pending()
        elif paused:
            return
        else:
            self._paused.clear()

    def set_threshold(self, rms: float) -> None:
        """Adjust the speech RMS gate (e.g. higher while the agent is speaking, to avoid self-triggering)."""
        try:
            self.cfg.speech_rms = max(0.003, float(rms))
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.cancel_pending()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def cancel_pending(self) -> None:
        """Discard queued audio and invalidate an in-flight STT result."""
        with self._event_ready:
            self._generation += 1
            self._events.clear()
            self._event_ready.notify_all()

    def event_generation(self) -> int | None:
        """Token for the callback currently on the worker; None if it became stale."""
        with self._event_ready:
            event = self._worker_event
            if event is not None and event[0] != self._generation:
                return None
            if self._paused.is_set() or self._stop.is_set():
                return None
            return self._generation

    def generation_is_current(self, generation: int) -> bool:
        with self._event_ready:
            return generation == self._generation and not self._paused.is_set() and not self._stop.is_set()

    def _enqueue(self, kind: str, audio, generation: int) -> None:
        with self._event_ready:
            if generation != self._generation or self._paused.is_set() or self._stop.is_set():
                return
            # Slow STT needs only the newest queued hypothesis; a final consumes
            # the pending partial of its utterance. Never cross a speech boundary.
            if self._events and self._events[-1][:2] == (generation, "partial"):
                if kind in ("partial", "utterance"):
                    self._events.pop()
            self._events.append((generation, kind, audio))
            self._event_ready.notify()

    def _cb(self, indata, _frames, _time_info, status) -> None:  # sounddevice thread: keep it light
        try:
            with self._event_ready:
                generation = self._generation
            if generation != self._capture_generation:
                self.segmenter.reset()
                self._was_active = False
                self._capture_generation = generation
            if self._paused.is_set() or self._stop.is_set():
                return
            block = indata[:, 0].copy() if getattr(indata, "ndim", 1) > 1 else indata.copy()
            events = self.segmenter.feed(block)
            active = self.segmenter._active
            if active and not self._was_active:
                self._enqueue("speech_start", None, generation)
            self._was_active = active
            for kind, audio in events:
                self._enqueue(kind, audio, generation)
        except Exception:
            pass

    def _worker(self) -> None:
        while not self._stop.is_set():
            with self._event_ready:
                self._event_ready.wait_for(lambda: self._events or self._stop.is_set())
                if self._stop.is_set():
                    break
                event = self._events.popleft()
                self._worker_event = event
            generation, kind, audio = event
            try:
                if not self.generation_is_current(generation):
                    continue
                if kind == "utterance":
                    self.on_utterance(audio)
                elif kind == "partial":
                    self.on_partial(audio)
                elif kind == "speech_start":
                    self.on_speech_start()
            except Exception as exc:
                try:
                    if self.generation_is_current(generation):
                        self.on_error(str(exc))
                except Exception:
                    pass
            finally:
                with self._event_ready:
                    self._worker_event = None
