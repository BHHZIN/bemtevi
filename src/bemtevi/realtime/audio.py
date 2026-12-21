"""Audio I/O for the realtime engine: raw PCM16 mono microphone chunks in and queued playback out."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable


class AudioIOError(RuntimeError):
    pass


class AudioIO:
    """Thin sounddevice wrapper. Lazy import so tests and typing-only mode don't need audio devices."""

    def __init__(self, input_rate: int, output_rate: int, on_input: Callable[[bytes], None]):
        self.input_rate = int(input_rate)
        self.output_rate = int(output_rate)
        self.on_input = on_input
        self._in_q: queue.Queue[bytes] = queue.Queue(maxsize=100)
        self._out_q: queue.Queue[bytes] = queue.Queue()
        self._stop = threading.Event()
        self._in_stream = None
        self._out_stream = None
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        try:
            import sounddevice as sd
        except Exception as exc:
            raise AudioIOError(f"sounddevice indisponível ({exc}); instale com `uv tool install \"bemtevi[voice]\"`") from exc
        try:
            self._in_stream = sd.RawInputStream(
                samplerate=self.input_rate, channels=1, dtype="int16",
                blocksize=max(256, self.input_rate // 25), callback=self._on_mic,
            )
            self._out_stream = sd.RawOutputStream(
                samplerate=self.output_rate, channels=1, dtype="int16",
                blocksize=max(256, self.output_rate // 25),
            )
            self._in_stream.start()
            self._out_stream.start()
        except Exception as exc:
            self.stop()
            raise AudioIOError(f"não consegui abrir microfone/alto-falante: {exc}") from exc
        for fn, name in ((self._in_loop, "bemtevi-live-in"), (self._out_loop, "bemtevi-live-out")):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def _on_mic(self, indata, frames, time_info, status) -> None:
        try:
            self._in_q.put_nowait(bytes(indata))
        except Exception:
            pass

    def _in_loop(self) -> None:
        while not self._stop.is_set():
            try:
                chunk = self._in_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if chunk:
                try:
                    self.on_input(chunk)
                except Exception:
                    pass

    def _out_loop(self) -> None:
        while not self._stop.is_set():
            try:
                chunk = self._out_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if not chunk:
                continue
            try:
                self._out_stream.write(chunk)
            except Exception:
                pass

    def play(self, pcm: bytes) -> None:
        if not pcm or self._stop.is_set():
            return
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if not pcm:
            return
        # Cap queued audio (~6 s at 20 ms chunks) so a stalled link cannot build unbounded latency.
        if self._out_q.qsize() > 300:
            try:
                self._out_q.get_nowait()
            except Exception:
                pass
        try:
            self._out_q.put_nowait(bytes(pcm))
        except Exception:
            pass

    def clear(self) -> None:
        """Drop queued audio immediately (barge-in / interrupt)."""
        while True:
            try:
                self._out_q.get_nowait()
            except queue.Empty:
                break

    def stop(self) -> None:
        self._stop.set()
        for stream in (self._in_stream, self._out_stream):
            if stream is not None:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
        self._in_stream = self._out_stream = None
        self.clear()
        for t in self._threads:
            try:
                t.join(timeout=0.6)
            except Exception:
                pass
        self._threads.clear()


__all__ = ["AudioIO", "AudioIOError"]
