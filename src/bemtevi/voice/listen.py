"""Microphone capture for push-to-talk (sounddevice, imported lazily)."""

from __future__ import annotations

import threading

SAMPLE_RATE = 16000


class RecorderError(RuntimeError):
    pass


class Recorder:
    def __init__(self, sample_rate: int = SAMPLE_RATE, max_seconds: float = 30.0):
        self.sample_rate = int(sample_rate)
        self.max_seconds = float(max_seconds)
        self._stream = None
        self._chunks: list = []
        self._lock = threading.Lock()
        self._recording = False
        self._overflow = False

    @property
    def recording(self) -> bool:
        return self._recording

    def start(self) -> None:
        if self._recording:
            return
        try:
            import numpy as np  # type: ignore[import-not-found]  # noqa: F401
            import sounddevice as sd  # type: ignore[import-not-found]
        except Exception as exc:  # pragma: no cover - optional dependency
            raise RecorderError(
                "captura de voz indisponível: instale o extra [voice] (sounddevice, numpy, faster-whisper)"
            ) from exc

        self._chunks = []
        self._overflow = False
        max_frames = int(self.sample_rate * self.max_seconds)

        def _cb(indata, frames, time_info, status):  # noqa: ANN001
            if status:
                pass
            with self._lock:
                if not self._recording and len(self._chunks) > 0:
                    return
                if sum(len(c) for c in self._chunks) < max_frames:
                    self._chunks.append(indata.copy())
                else:
                    self._overflow = True

        try:
            self._recording = True
            self._stream = sd.InputStream(
                samplerate=self.sample_rate, channels=1, dtype="float32", callback=_cb, blocksize=1024
            )
            self._stream.start()
        except Exception as exc:
            self._recording = False
            self._stream = None
            raise RecorderError(f"não consegui abrir o microfone: {exc}") from exc

    def stop(self):
        """Stop and return float32 mono 16 kHz samples (or empty array)."""
        import numpy as np

        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self._recording = False
        with self._lock:
            chunks = list(self._chunks)
            self._chunks = []
        if not chunks:
            return np.zeros(0, dtype="float32")
        audio = np.concatenate(chunks).reshape(-1).astype("float32")
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak > 1.0:
            audio = audio / peak
        return audio

    def cancel(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self._recording = False
        with self._lock:
            self._chunks = []


def mic_available() -> tuple[bool, str]:
    try:
        import numpy  # type: ignore[import-not-found]  # noqa: F401
        import sounddevice as sd  # type: ignore[import-not-found]

        try:
            devs = sd.query_devices()
            has_in = any(d.get("max_input_channels", 0) > 0 for d in devs)
        except Exception:
            has_in = True
        return (True, "microfone ok" if has_in else "nenhum dispositivo de entrada encontrado")
    except Exception:
        return False, "sounddevice/numpy não instalados (extra [voice])"
