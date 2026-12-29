"""Continuous local window perception for explicitly opted-in MCP sessions.

The worker retains only the latest PNG in RAM and never sends anything to a
client itself. The caller must wrap ``observe`` in the AgentLink generation
bracket. That bracket ensures a frame taken inside the read cannot be reused
across another agent's mutation of the same window.
"""

from __future__ import annotations

import hashlib
import io
import math
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace

from .affinity import TargetUnavailable
from .types import Observation, WindowInfo
from .workspace import contains, window_pixels

_DEMAND_INTERVAL = 1.0 / 30  # bounded priority refresh, independent of background sampling
_MAX_REUSE_PIXELS = 4_000_000  # avoid an additional large transient raw buffer


def _window_key(window: WindowInfo) -> tuple:
    return window.hwnd, window.process.casefold(), window.class_name, tuple(window.rect), window.title


@dataclass(frozen=True)
class PerceptionFrame:
    sequence: int
    captured_at: float  # perf_counter at the start of capture, not its delivery time
    capture_ms: int
    window_key: tuple
    image: bytes
    size: tuple[int, int]
    fingerprint: bytes | None = None


class McpPerception:
    """A bounded, fail-closed capture worker, independent of UIA and input state."""

    @classmethod
    def from_config(cls, runtime, stored):
        """Require local approval of the exact window plus working physical-input hooks."""
        desktop = runtime.desktop
        binding = getattr(desktop, "bind", None)
        current = runtime.config
        if (getattr(runtime, "fake", False) or not getattr(runtime, "isolated", False)
                or binding is None or stored.get("stream.mcp_continuous", False) is not True
                or current.get("stream.mcp_continuous", False) is not True):
            return None
        selector = binding.selector.casefold()
        if any(str(config.get("desktop.workspace", "") or "").strip().casefold() != selector
               for config in (stored, current)):
            return None
        if not cls._hooks_ready(runtime.monitor):
            return None
        try:
            return cls(runtime, fps=float(stored.get("stream.mcp_fps", 8.0)))
        except (TypeError, ValueError):
            return None

    def __init__(self, runtime, *, fps=8.0, max_age_s=0.25, timeout_s=0.3, capture=None):
        if not all(math.isfinite(value) for value in (fps, max_age_s, timeout_s)):
            raise ValueError("Nonfinite perception interval")
        self.runtime = runtime
        self.desktop = runtime.desktop
        self.binding = self.desktop.bind
        self.active_binding = getattr(self.desktop, "active_binding", self.binding)
        self.scope_generation = getattr(self.desktop, "scope_generation", None)
        self.monitor = runtime.monitor
        self.interval = 1.0 / max(1.0, min(8.0, fps))
        self.max_age_s = max(0.05, min(0.5, max_age_s))
        self.timeout_s = max(0.0, min(0.5, timeout_s))
        self._capture = capture or getattr(self.desktop, "capture_pixels", None) or window_pixels
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = 0.0
        self._rect = None
        self._latest: PerceptionFrame | None = None
        self._sequence = 0
        self._encoded_frames = 0
        self._encoding_reuses = 0
        self._idle_pauses = 0
        self._reason = ""

    @staticmethod
    def _hooks_ready(monitor) -> bool:
        return bool(getattr(monitor, "hooked", False) and getattr(monitor, "_mouse_hook", None))

    def _valid_window(self) -> WindowInfo:
        if self._stop.is_set():
            raise TargetUnavailable(self._reason or "Continuous local perception stopped.")
        if (self.runtime.desktop is not self.desktop or self.runtime.executor.desktop is not self.desktop
                or self.desktop.bind != self.binding or self.runtime.monitor is not self.monitor
                or getattr(self.desktop, "active_binding", self.binding) != self.active_binding
                or getattr(self.desktop, "scope_generation", None) != self.scope_generation):
            raise TargetUnavailable("Continuous perception target changed. Restart the local session.")
        if (not self._hooks_ready(self.monitor) or self.runtime.human_paused.is_set()
                or self.monitor.physical_activity_since(self._started_at)):
            raise TargetUnavailable("Continuous perception stopped for physical input or missing hooks.")
        window = self.desktop._window()
        if window.hwnd != self.active_binding.hwnd or (self._rect is not None and window.rect != self._rect):
            raise TargetUnavailable("Continuous perception stopped because the bound window moved.")
        if window.foreground or self.desktop._dialog_visible():
            raise TargetUnavailable("Continuous perception stopped for operator focus or a dialog.")
        if not getattr(self.desktop, "detached", False):
            # Check an operator already interacting with the selected window,
            # even before a new hook event. Other windows may share its monitor.
            import win32gui

            pointer = win32gui.GetCursorPos()
            in_scope = getattr(self.desktop, "input_in_scope", None)
            if (in_scope(pointer, None) if callable(in_scope) else contains(self.binding.monitor, pointer)):
                raise TargetUnavailable("Continuous perception stopped on operator takeover.")
        return window

    def _terminate(self, reason: str) -> None:
        with self._condition:
            if not self._stop.is_set():
                self._reason = reason
                self._stop.set()
                self._wake.set()
            self._latest = None
            self._condition.notify_all()

    def _checked_window(self) -> WindowInfo:
        try:
            return self._valid_window()
        except TargetUnavailable as exc:
            self._terminate(str(exc))
            raise
        except Exception as exc:
            message = "Continuous perception could not validate the bound window."
            self._terminate(message)
            raise TargetUnavailable(message) from exc

    def start(self) -> None:
        with self._condition:
            if self._thread is not None:
                if self._stop.is_set():
                    raise TargetUnavailable(self._reason or "Continuous local perception stopped.")
                return
            self._started_at = time.perf_counter()
            window = self._checked_window()
            self._rect = window.rect
            self._thread = threading.Thread(target=self._loop, name="bemtevi-mcp-perception", daemon=True)
            try:
                self._thread.start()
            except RuntimeError as exc:
                self._terminate("Continuous perception worker unavailable.")
                raise TargetUnavailable(self._reason) from exc

    def stop(self) -> None:
        self._terminate("Continuous local perception stopped.")
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            # PrintWindow is an OS call that can block. The stop event guarantees
            # even a late capture cannot publish a frame after the session stops.
            thread.join(timeout=0.5)

    @contextmanager
    def pause_idle(self):
        """Leave capture capacity to an active batch's own visual guards.

        Explicit observations still request new frames and scope checks keep
        running. An already-started OS capture may finish normally.
        """
        with self._condition:
            self._idle_pauses += 1
        try:
            yield
        finally:
            with self._condition:
                self._idle_pauses -= 1
                if not self._idle_pauses:
                    self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._condition:
                idle_paused = bool(self._idle_pauses)
            if idle_paused and not self._wake.is_set():
                try:
                    self._checked_window()
                except TargetUnavailable:
                    return
                self._wake.wait(self.interval)
                continue
            self._wake.clear()
            began = time.perf_counter()
            try:
                window = self._checked_window()
                key = _window_key(window)
                began = time.perf_counter()
                with self._capture(window.hwnd, window.rect) as pic:
                    current = self._checked_window()
                    image, size = b"", pic.size
                    fingerprint = None
                    reused = False
                    if _window_key(current) == key:
                        # Only reuse the *encoded bytes*, not the observation.
                        # Every sample still captures this exact window and
                        # publishes its own timestamp after checking identity.
                        if pic.mode == "RGB" and pic.width * pic.height <= _MAX_REUSE_PIXELS:
                            fingerprint = hashlib.sha256(pic.tobytes()).digest()
                        with self._condition:
                            previous = self._latest
                            if (fingerprint is not None and previous is not None
                                    and previous.window_key == key and previous.size == size
                                    and previous.fingerprint == fingerprint and not self._stop.is_set()):
                                image = previous.image
                                reused = True
                        if not reused:
                            buf = io.BytesIO()
                            pic.save(buf, format="PNG", compress_level=2)
                            image = buf.getvalue()
                    current = self._checked_window()
                    with self._condition:
                        if not self._stop.is_set() and image and _window_key(current) == key:
                            self._sequence += 1
                            self._encoding_reuses += int(reused)
                            self._encoded_frames += int(not reused)
                            self._latest = PerceptionFrame(
                                self._sequence, began, round((time.perf_counter() - began) * 1000),
                                key, image, size, fingerprint,
                            )
                        else:
                            # An in-place document title change can happen while drawing.
                            # Discard this frame; a subsequent stable capture can qualify.
                            self._latest = None
                        self._condition.notify_all()
            except TargetUnavailable:
                self._terminate("Continuous perception lost the bound window or capture permission.")
                return
            except Exception:
                # Do not expose a previous frame when capture/encoding fails.
                with self._condition:
                    self._latest = None
                    self._condition.notify_all()
            # Ordinary sampling is capped at the configured background FPS.
            # A pending observation can instead request a priority refresh, but
            # even repeated requests cannot exceed 30 capture starts per second.
            # Event coalescing means concurrent demand never queues extra frames.
            wait = max(0.005, self.interval - (time.perf_counter() - began))
            if self._wake.wait(wait):
                self._stop.wait(max(0.0, _DEMAND_INTERVAL - (time.perf_counter() - began)))

    def status(self) -> dict:
        """Numeric local state for diagnostics, without window text or image bytes."""
        with self._condition:
            latest = self._latest
            return {
                "state": "stopped" if self._stop.is_set() else "running" if self._thread is not None else "idle",
                "sequence": self._sequence,
                "encoded_frames": self._encoded_frames,
                "encoding_reuses": self._encoding_reuses,
                "frame_age_ms": round((time.perf_counter() - latest.captured_at) * 1000) if latest else None,
            }

    def _check_observation(self, obs: Observation) -> WindowInfo:
        window = self._checked_window()
        l, t, r, b = window.rect
        ml, mt, mr, mb = self.active_binding.monitor
        if (not obs.private or not obs.pinned or obs.foreground is None
                or _window_key(obs.foreground) != _window_key(window)
                or obs.capture != (l, t, r - l, b - t) or obs.image_size != (r - l, b - t)
                or obs.monitor != (ml, mt, mr - ml, mb - mt)):
            raise TargetUnavailable("Continuous perception observation changed. Observe the bound window again.")
        return window

    def _wait_frame(self, obs: Observation, minimum: float) -> PerceptionFrame | None:
        key = _window_key(obs.foreground)
        limit = time.perf_counter() + self.timeout_s
        with self._condition:
            requested = False
            while not self._stop.is_set():
                current = self._latest
                now = time.perf_counter()
                if (current is not None and current.captured_at >= minimum and current.window_key == key
                        and current.size == obs.image_size and now - current.captured_at <= self.max_age_s):
                    return current
                remaining = limit - now
                if remaining <= 0:
                    return None
                if not requested:
                    # The first requested frame may expire during a slow UIA
                    # read. Wake the sampler again instead of waiting for its
                    # ordinary FPS schedule and repeating the metadata read.
                    self._wake.set()
                    requested = True
                self._condition.wait(remaining)
        raise TargetUnavailable(self._reason or "Continuous local perception stopped.")

    def observe(self, read, *, include_image=True, min_captured_at=0.0, **kwargs) -> Observation:
        """Read fresh metadata and attach only a frame captured inside this read.

        Call this within AgentLink.observe so the returned frame is also bracketed
        by the queue generation. A cache miss falls back to the same synchronous
        observation path. It never falls back after a scope or physical-input stop.
        """
        if not include_image:
            return read(include_image=False, **kwargs)
        requested_at = time.perf_counter()
        if not math.isfinite(min_captured_at) or min_captured_at > requested_at:
            raise ValueError("Invalid earliest perception timestamp")
        minimum = max(requested_at, min_captured_at)
        self.start()
        self._checked_window()
        self._wake.set()
        obs = read(include_image=False, **kwargs)
        self._check_observation(obs)
        frame = self._wait_frame(obs, minimum)
        if frame is None:
            self._checked_window()
            fresh = read(include_image=True, **kwargs)
            self._check_observation(fresh)
            return fresh
        self._check_observation(obs)
        age = time.perf_counter() - frame.captured_at
        if age > self.max_age_s:
            # A slow final scope check can expire an otherwise valid frame.
            fresh = read(include_image=True, **kwargs)
            self._check_observation(fresh)
            return fresh
        return replace(obs, image=frame.image, image_mime="image/png", capture_ms=frame.capture_ms,
                       notes=[*obs.notes, f"Local perception frame {frame.sequence}, age {round(age * 1000)} ms (MCP snapshot)."])
