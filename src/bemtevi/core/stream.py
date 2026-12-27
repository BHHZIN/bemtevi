"""Live screen stream helpers: RAM frame ring, change-gated capture source, motion strip composer.

Used by the Live engine (adaptive frame pacing) and by the Dive loop (motion strip / settle waits).
Frames live only in memory: the ring drops anything older than `stream.ring_s` seconds and `stop()`
clears it. Nothing here writes screenshots to disk.

The native Rust core (`bemtevi-core stream_start`) is used outside Windows when available (change-gated 15-30 fps
capture with per-frame diff); otherwise a pure-Python capture thread provides the same interface.
"""
from __future__ import annotations

import io
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

THUMB_W = 64
THUMB_H = 36


@dataclass
class Frame:
    seq: int
    ts: float  # time.monotonic() when received
    image: bytes
    size: tuple[int, int] = (0, 0)
    diff: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


class FrameRing:
    """Time-bounded in-memory ring of recent frames (never written to disk)."""

    def __init__(self, ring_s: float = 2.0, max_frames: int = 240):
        self.ring_s = max(0.2, float(ring_s or 2.0))
        self.max_frames = max(4, int(max_frames or 240))
        self._frames: deque[Frame] = deque()
        self._lock = threading.Lock()
        self.last_change_ts: float = 0.0
        self.last_diff: float = 0.0
        self.peak_recent: float = 0.0

    def push(self, frame: Frame, *, motion_threshold: float = 0.01) -> None:
        with self._lock:
            self._frames.append(frame)
            cutoff = frame.ts - self.ring_s
            while self._frames and (self._frames[0].ts < cutoff or len(self._frames) > self.max_frames):
                self._frames.popleft()
            self.last_diff = float(frame.diff or 0.0)
            if frame.diff >= motion_threshold or not self._frames_before(frame.seq):
                self.last_change_ts = frame.ts
                self.peak_recent = max(self.peak_recent * 0.9, float(frame.diff or 0.0))

    def _frames_before(self, seq: int) -> bool:
        return any(f.seq < seq for f in self._frames)

    def latest(self) -> Frame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    def snapshot(self) -> list[Frame]:
        with self._lock:
            return list(self._frames)

    def since(self, ts: float) -> list[Frame]:
        with self._lock:
            return [f for f in self._frames if f.ts >= ts]

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
            self.last_change_ts = 0.0
            self.last_diff = 0.0
            self.peak_recent = 0.0

    def motion(self, now: float | None = None, *, quiet_s: float = 0.8, threshold: float = 0.01) -> dict[str, Any]:
        now = time.monotonic() if now is None else float(now)
        with self._lock:
            ago_ms = int(max(0.0, now - self.last_change_ts) * 1000) if self.last_change_ts else -1
            active = self.last_change_ts > 0 and (now - self.last_change_ts) < float(quiet_s or 0.8)
            return {
                "active": bool(active),
                "score": round(float(self.last_diff), 4),
                "peak_recent": round(float(self.peak_recent), 4),
                "last_motion_ms_ago": ago_ms,
                "threshold": float(threshold),
            }

    def wait_quiet(self, timeout_s: float, *, quiet_s: float = 0.8, poll_s: float = 0.05) -> tuple[bool, float]:
        """Wait until no motion for quiet_s. Returns (settled, waited_s)."""
        t0 = time.monotonic()
        deadline = t0 + max(0.0, float(timeout_s))
        while True:
            now = time.monotonic()
            m = self.motion(now, quiet_s=quiet_s)
            if not m["active"]:
                return True, now - t0
            if now >= deadline:
                return False, now - t0
            time.sleep(min(poll_s, max(0.005, deadline - now)))


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def glide_curve(
    start: tuple[float, float],
    end: tuple[float, float],
    duration_ms: int = 260,
    fps: int = 120,
    arc: float | None = None,
) -> list[tuple[int, int]]:
    """Fluid Skydive-like pointer path: ease-in-out cubic + a gentle perpendicular arc.

    Ends exactly at `end`; monotonic progress along the main axis (no overshoot).
    """
    import math

    dur = max(0, int(duration_ms))
    ex, ey = float(end[0]), float(end[1])
    if dur <= 0:
        return [(int(round(ex)), int(round(ey)))]
    sx, sy = float(start[0]), float(start[1])
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return [(int(round(ex)), int(round(ey)))]
    steps = max(2, int(round(dur / 1000.0 * max(1, fps))))
    bend = (min(9.0, dist * 0.045) if arc is None else float(arc))
    # gentle clockwise/perpendicular bulge, zero at both ends
    px, py = -dy / dist, dx / dist
    out: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        t = i / steps
        e = ease_in_out_cubic(t)
        k = bend * math.sin(math.pi * e)
        x = sx + dx * e + px * k
        y = sy + dy * e + py * k
        out.append((int(round(x)), int(round(y))))
    out[-1] = (int(round(ex)), int(round(ey)))
    return out


def glide_positions(
    start: tuple[float, float], end: tuple[float, float], duration_ms: int = 160, fps: int = 60
) -> list[tuple[int, int]]:
    """Cursor glide path for the overlay agent cursor: monotonic, ends exactly at `end`."""
    dur = max(0, int(duration_ms))
    if dur <= 0:
        return [(int(round(end[0])), int(round(end[1])))]
    steps = max(1, int(round(dur / 1000.0 * max(1, fps))))
    out: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        e = ease_out_cubic(i / steps)
        out.append((int(round(start[0] + (end[0] - start[0]) * e)), int(round(start[1] + (end[1] - start[1]) * e))))
    out[-1] = (int(round(end[0])), int(round(end[1])))
    return out


def compose_strip(
    frames: list[Frame | bytes],
    labels: list[str] | None = None,
    *,
    tile_w: int = 426,
    gap: int = 4,
    label_h: int = 22,
    quality: int = 66,
) -> bytes:
    """Compose 2-4 frames side by side with labels (left = oldest, right = newest) into one JPEG."""
    items = [f.image if isinstance(f, Frame) else bytes(f) for f in frames if (f.image if isinstance(f, Frame) else f)]
    if not items:
        return b""
    from PIL import Image, ImageDraw

    tiles = []
    for raw in items:
        try:
            im = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            continue
        if im.width != tile_w and im.width > 0:
            nh = max(1, round(im.height * tile_w / im.width))
            im = im.resize((tile_w, nh), Image.Resampling.LANCZOS)
        tiles.append(im)
    if not tiles:
        return b""
    tile_h = min(t.height for t in tiles)
    n = len(tiles)
    total_w = n * tile_w + max(0, n - 1) * gap
    total_h = tile_h + (label_h if label_h > 0 else 0)
    strip = Image.new("RGB", (total_w, total_h), (16, 18, 22))
    draw = ImageDraw.Draw(strip)
    for i, tile in enumerate(tiles):
        x = i * (tile_w + gap)
        strip.paste(tile.crop((0, 0, tile_w, tile_h)), (x, label_h))
        label = (labels[i] if labels and i < len(labels) else f"t-{n - 1 - i}") or ""
        if label_h > 0 and label:
            draw.text((x + 6, 4), str(label)[:60], fill=(255, 196, 64))
    buf = io.BytesIO()
    strip.save(buf, format="JPEG", quality=int(quality))
    return buf.getvalue()


class LiveFrameSource:
    """Background capture feeding `ring` and calling `on_frame(ring, frame)`.

    Native path: `bemtevi-core stream_start` (change-gated, per-frame diff computed in Rust).
    Python fallback: a thread calling `runtime.desktop.observe(include_elements=False)`.
    """

    def __init__(
        self,
        runtime: Any,
        config: Any,
        *,
        private: bool = False,
        max_width: int = 768,
        quality: int = 68,
        fps: float | None = None,
        ring_s: float | None = None,
        on_frame: Callable[[Frame], None] | None = None,
    ):
        self.runtime = runtime
        self.config = config
        self.private = bool(private)
        self.max_width = int(max_width or 768)
        self.quality = int(quality or 68)
        try:
            self.fps = float(fps if fps is not None else config.get("stream.fps", 15.0) or 15.0)
        except Exception:
            self.fps = 15.0
        self.fps = max(0.5, min(30.0, self.fps))
        try:
            rs = float(ring_s if ring_s is not None else config.get("stream.ring_s", 2.0) or 2.0)
        except Exception:
            rs = 2.0
        self.ring = FrameRing(ring_s=rs)
        self.on_frame = on_frame
        self.mode = "idle"
        self._core = None
        self._listener = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._seq = 0
        self._last_jpeg: bytes | None = None
        self._lock = threading.Lock()

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> str:
        backend = str(self.config.get("stream.backend", "auto") or "auto").lower()
        # The Rust stream bypasses the per-frame Windows privacy checks.
        if sys.platform != "win32" and backend != "python":
            try:
                from .native import get_native

                core = get_native()
            except Exception:
                core = None
            if core is not None:
                try:
                    self._listener = self._on_native_event
                    core.add_listener(self._listener)
                    core.stream_start(
                        fps=self.fps, max_width=self.max_width, quality=self.quality,
                        mode="changes", threshold=float(self.config.get("stream.motion_threshold", 0.01) or 0.01),
                        keepalive_ms=0, cursor=bool(self.config.get("capture.cursor", True)), private=self.private,
                    )
                    self._core = core
                    self.mode = "native"
                    return self.mode
                except Exception:
                    if self._listener is not None:
                        try:
                            core.remove_listener(self._listener)
                        except Exception:
                            pass
                    self._listener = None
        self._stop.clear()
        self._thread = threading.Thread(target=self._python_loop, name="bemtevi-live-source", daemon=True)
        self._thread.start()
        self.mode = "python"
        return self.mode

    def stop(self) -> None:
        core = self._core
        self._core = None
        if core is not None:
            try:
                if self._listener is not None:
                    core.remove_listener(self._listener)
            except Exception:
                pass
            try:
                core.stream_stop()
            except Exception:
                pass
        self._listener = None
        self._stop.set()
        th = self._thread
        self._thread = None
        if th is not None and th is not threading.current_thread():
            try:
                th.join(timeout=1.0)
            except Exception:
                pass
        self._last_jpeg = None
        self.ring.clear()
        self.mode = "idle"

    # -- frame ingestion -----------------------------------------------------
    def _emit(self, frame: Frame) -> None:
        self.ring.push(frame, motion_threshold=float(self.config.get("stream.motion_threshold", 0.01) or 0.01))
        cb = self.on_frame
        if cb is not None:
            try:
                cb(frame)
            except Exception:
                pass

    def _on_native_event(self, header: dict[str, Any], blob: bytes) -> None:
        if header.get("event") != "frame" or not blob:
            return
        with self._lock:
            self._seq += 1
            seq = self._seq
        self._emit(
            Frame(
                seq=seq, ts=time.monotonic(), image=blob,
                size=(int(header.get("image_w", 0) or 0), int(header.get("image_h", 0) or 0)),
                diff=float(header.get("diff", 1.0) or 0.0), meta=dict(header),
            )
        )

    def _python_loop(self) -> None:
        from .screen import image_diff_score

        interval = 1.0 / max(0.5, min(8.0, self.fps))
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                obs = self.runtime.desktop.observe(
                    private=self.private, include_image=True, include_elements=False, max_width=self.max_width
                )
                img = getattr(obs, "image", None)
                if img:
                    diff = 1.0 if self._last_jpeg is None else float(image_diff_score(self._last_jpeg, img))
                    self._last_jpeg = img
                    with self._lock:
                        self._seq += 1
                        seq = self._seq
                    self._emit(
                        Frame(seq=seq, ts=time.monotonic(), image=img, size=tuple(getattr(obs, "image_size", (0, 0))), diff=diff)
                    )
            except Exception:
                pass
            self._stop.wait(max(0.02, interval - (time.monotonic() - t0)))


__all__ = [
    "Frame", "FrameRing", "LiveFrameSource", "THUMB_W", "THUMB_H", "compose_strip", "ease_out_cubic",
    "ease_in_out_cubic", "glide_positions", "glide_curve",
]
