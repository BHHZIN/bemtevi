"""Window-only capture for the Live transport.

The workspace binding owns the HWND, PID and monitor checks. Capture does not
share the workspace observer's mutable UIA/grid state with the executor.
"""
from __future__ import annotations

import io
import threading
import time

from PIL import Image

from ..core.screen import image_diff_score
from ..core.stream import Frame, FrameRing
from ..core.workspace import window_pixels


class BoundFrameSource:
    def __init__(self, runtime, config, *, private=False, max_width=768, quality=68, fps=8):
        self.runtime = runtime
        self.desktop = runtime.desktop
        self.binding = self.desktop.bind
        self.max_width = max(1, min(1280, max_width))
        self.quality = max(1, min(95, quality))
        self.interval = 1.0 / max(0.5, min(8.0, fps))
        self.threshold = float(config.get("stream.motion_threshold", 0.01) or 0.01)
        self.ring = FrameRing(ring_s=float(config.get("stream.ring_s", 2.0) or 2.0))
        self.mode = "bound-window"
        self._lock = threading.Lock()
        self._generation = 0
        self._seq = 0
        self._last_jpeg = None
        self._stop = threading.Event()
        self._thread = None

    def invalidate(self):
        with self._lock:
            self._generation += 1
            self._last_jpeg = None
            self.ring.clear()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return self.mode
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(self._stop,), daemon=True)
        self._thread.start()
        return self.mode

    def stop(self):
        self._stop.set()
        self.invalidate()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=0.5)

    def _valid(self):
        return (self.runtime.desktop is self.desktop and self.runtime.executor.desktop is self.desktop
                and self.desktop.bind == self.binding)

    def _capture(self):
        if not self._valid():
            raise RuntimeError("A janela vinculada mudou")
        window = self.desktop._window()
        if window.hwnd != self.binding.hwnd:
            raise RuntimeError("A janela vinculada mudou")
        pic = window_pixels(window.hwnd, window.rect)
        if not self._valid() or self.desktop._window() != window:
            raise RuntimeError("A janela vinculada mudou durante a captura")
        pic.thumbnail((self.max_width, self.max_width), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        pic.convert("RGB").save(buf, format="JPEG", quality=self.quality)
        return buf.getvalue(), pic.size

    def _loop(self, stop):
        while not stop.is_set():
            began = time.monotonic()
            with self._lock:
                generation = self._generation
            try:
                jpeg, size = self._capture()
                with self._lock:
                    if not stop.is_set() and generation == self._generation and self._valid():
                        diff = 1.0 if self._last_jpeg is None else image_diff_score(self._last_jpeg, jpeg)
                        self._last_jpeg = jpeg
                        self._seq += 1
                        self.ring.push(Frame(self._seq, began, jpeg, size, diff), motion_threshold=self.threshold)
            except Exception:
                self.invalidate()
            stop.wait(max(0.02, self.interval - (time.monotonic() - began)))
