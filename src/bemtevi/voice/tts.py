"""Windows SAPI text-to-speech worker (offline, no key).

Speaks asynchronously on a dedicated thread and supports **barge-in**: `stop_speaking()` purges the
current utterance immediately (used when the user starts talking over the agent).
"""

from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading


def clean_text(text: str) -> str:
    t = re.sub(r"[*_`#>\[\]]", "", text or "")
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > 280:
        t = t[:277].rsplit(" ", 1)[0] + "…"
    return t


def estimate_duration(text: str) -> float:
    t = clean_text(text)
    return min(9.0, max(1.2, len(t) * 0.07 + 0.7))


class _TtsWorker:
    def __init__(self) -> None:
        self.q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._speaking = threading.Event()
        self._generation = 0

    def _ensure(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="bemtevi-tts", daemon=True)
            self._thread.start()

    def enqueue_speak(self, text: str, voice: str = "") -> None:
        self._ensure()
        self.q.put(("speak", (text, voice)))

    def enqueue_stop(self) -> None:
        self._ensure()
        self.q.put(("stop", None))

    @property
    def speaking(self) -> bool:
        return self._speaking.is_set()

    def _run(self) -> None:
        sapi = None
        try:
            import pythoncom  # type: ignore[import-not-found]
            import win32com.client  # type: ignore[import-not-found]

            pythoncom.CoInitialize()
            sapi = win32com.client.Dispatch("SAPI.SpVoice")
        except Exception:
            sapi = None
        while True:
            item = self.q.get()
            if item is None:
                break
            kind, payload = item
            try:
                if kind == "stop":
                    if sapi is not None:
                        sapi.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak
                    self._speaking.clear()
                elif kind == "speak":
                    text, voice = payload
                    self._speaking.set()
                    if sapi is not None:
                        if voice:
                            try:
                                for tok in sapi.GetVoices():
                                    if voice.lower() in str(tok.GetDescription()).lower():
                                        sapi.Voice = tok
                                        break
                            except Exception:
                                pass
                        sapi.Speak(text, 1)  # async
                    else:
                        self._fallback_powershell(text)
            except Exception:
                self._speaking.clear()

    @staticmethod
    def _fallback_powershell(text: str) -> None:
        if sys.platform != "win32":
            return
        try:
            safe = text.replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{safe}')"
            )
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])
        except Exception:
            pass


_WORKER = _TtsWorker()


def speak(text: str, voice: str = "") -> None:
    """Speak text asynchronously (non-blocking)."""
    t = clean_text(text)
    if not t:
        return
    _WORKER.enqueue_speak(t, voice)


def stop_speaking() -> None:
    """Interrupt whatever is being spoken right now."""
    _WORKER.enqueue_stop()


def is_speaking() -> bool:
    return _WORKER.speaking
