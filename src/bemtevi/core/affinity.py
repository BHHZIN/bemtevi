"""Monitor affinity: keep the agent working on its monitor while the human uses another.

The pin is a lightweight snapshot of the target window and its monitor work-area rect.
It is consumed by three places:

* ``Runtime.observe`` / ``observe_with_affinity`` - capture the pinned window/monitor instead of
  blindly following whichever window is in the foreground (e.g. the human reading email on the
  other monitor);
* ``WindowsDesktop.observe`` - receives ``target_hwnd`` and records ``human_foreground`` + ``pinned``
  on the Observation;
* ``InputMonitor.scope_fn`` - decides whether physical input counts as "human took over" (only
  when the mouse/foreground is on the agent's monitor); global shortcuts/kill switch stay global.

Everything here is pure/thread-safe and testable without Tk or Win32 (callables are lazily
imported / monkeypatchable).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from typing import Any

Rect = tuple[int, int, int, int]  # left, top, right, bottom
MonitorRect = tuple[int, int, int, int]  # left, top, width, height


class TargetUnavailable(RuntimeError):
    """A pinned target was lost. Following another window requires a new binding."""


def _pid_of_hwnd(hwnd: int) -> int:
    """Owning PID of a top-level hwnd (0 if unknown). Lazy import keeps tests headless."""
    try:
        from .winapi import window_pid

        return int(window_pid(int(hwnd)) or 0)
    except Exception:
        return 0


def _rect_of_hwnd(hwnd: int) -> Rect:
    try:
        from .winapi import window_rect

        return window_rect(int(hwnd))
    except Exception:
        return (0, 0, 0, 0)


def _list_monitors() -> list[dict[str, Any]]:
    try:
        from .screen import list_monitors

        return list(list_monitors())
    except Exception:
        return []


def _monitor_tuple(mon: dict[str, Any] | None) -> MonitorRect | None:
    if not mon:
        return None
    try:
        return (
            int(mon["left"]),
            int(mon["top"]),
            int(mon["width"]),
            int(mon["height"]),
        )
    except Exception:
        return None


def point_on_monitor(mon: MonitorRect | None, x: float, y: float) -> bool:
    if not mon:
        return False
    ml, mt, mw, mh = mon
    return ml <= float(x) < ml + mw and mt <= float(y) < mt + mh


def rect_on_monitor(rect: Rect | None, mon: MonitorRect | None) -> bool:
    """True when the center of ``rect`` (window bounds) is on ``mon`` (matches monitor_for_rect)."""
    if not mon or not rect:
        return False
    l, t, r, b = rect
    if r - l <= 0 or b - t <= 0:
        return False
    return point_on_monitor(mon, (l + r) / 2.0, (t + b) / 2.0)


def monitor_for_rect(rect: Rect | None, monitors: list[dict[str, Any]] | None = None) -> MonitorRect | None:
    """Work-area tuple (l, t, w, h) of the monitor containing the center of ``rect``."""
    mons = list(monitors) if monitors is not None else _list_monitors()
    if not mons:
        return None
    if rect:
        l, t, r, b = rect
        cx, cy = (l + r) / 2.0, (t + b) / 2.0
        for m in mons:
            ml, mt, mw, mh = _monitor_tuple(m) or (0, 0, 0, 0)
            if ml <= cx < ml + mw and mt <= cy < mt + mh:
                return (ml, mt, mw, mh)
    return _monitor_tuple(mons[0])


def monitor_at_point(x: float, y: float, monitors: list[dict[str, Any]] | None = None) -> MonitorRect | None:
    mons = list(monitors) if monitors is not None else _list_monitors()
    for m in mons:
        mt = _monitor_tuple(m)
        if point_on_monitor(mt, x, y):
            return mt
    return None


@dataclass(frozen=True)
class Pin:
    """Immutable snapshot of the agent's monitor/window affinity."""

    hwnd: int = 0
    pid: int = 0
    title: str = ""
    monitor: MonitorRect | None = None
    source: str = ""
    pinned_at: float = 0.0
    touched_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": int(self.hwnd),
            "pid": int(self.pid),
            "title": self.title,
            "monitor": list(self.monitor) if self.monitor else None,
            "source": self.source,
            "pinned_at": round(float(self.pinned_at), 3),
            "touched_at": round(float(self.touched_at), 3),
        }


def _win_hwnd(win: Any) -> int:
    try:
        return int(getattr(win, "hwnd", 0) or 0)
    except Exception:
        return 0


def _win_rect(win: Any) -> Rect | None:
    try:
        r = getattr(win, "rect", None)
        if not r:
            return None
        return (int(r[0]), int(r[1]), int(r[2]), int(r[3]))
    except Exception:
        return None


def _win_pid(win: Any) -> int:
    try:
        pid = int(getattr(win, "pid", 0) or 0)
        if pid:
            return pid
    except Exception:
        pass
    return _pid_of_hwnd(_win_hwnd(win))


class MonitorAffinity:
    """Thread-safe pin + rebind rules for multi-monitor co-working.

    Disabled or unbound behaves exactly like the legacy foreground-following code (all input
    in scope, ``target_hwnd() == 0``). Single-monitor: every foreground is on the pinned monitor,
    so the target follows the foreground just like before.
    """

    def __init__(
        self,
        enabled: bool = True,
        *,
        ttl_s: float = 120.0,
        clock: Any = None,
        monitor_lister: Any = None,
    ):
        self.enabled = bool(enabled)
        self.ttl_s = max(0.0, float(ttl_s or 0.0))
        self._clock = clock or time.monotonic
        self._list_monitors = monitor_lister or _list_monitors
        self._pin: Pin | None = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ state
    @property
    def pin(self) -> Pin | None:
        with self._lock:
            return self._pin

    def release(self, reason: str = "") -> None:
        with self._lock:
            was = self._pin is not None
            self._pin = None
        del reason, was

    def _expired(self, pin: Pin, now: float, task_active: bool) -> bool:
        if task_active or self.ttl_s <= 0:
            return False
        return (now - float(pin.touched_at or pin.pinned_at)) > self.ttl_s

    def target_hwnd(self, *, task_active: bool = False, now: float | None = None) -> int:
        """HWND the next observation should target (0 = legacy follow-foreground)."""
        if not self.enabled:
            return 0
        t = float(self._clock() if now is None else now)
        with self._lock:
            pin = self._pin
            if pin is None or not pin.hwnd:
                return 0
            if self._expired(pin, t, task_active):
                self._pin = None
                return 0
            return int(pin.hwnd)

    def _pin_from_window(
        self, win: Any, monitors: list[dict[str, Any]] | None, source: str, now: float
    ) -> Pin | None:
        hwnd = _win_hwnd(win)
        if not hwnd:
            return None
        mon = monitor_for_rect(_win_rect(win), monitors or self._list_monitors())
        return Pin(
            hwnd=hwnd,
            pid=_win_pid(win),
            title=str(getattr(win, "title", "") or ""),
            monitor=mon,
            source=source,
            pinned_at=now,
            touched_at=now,
        )

    def pin_window(
        self,
        hwnd: int,
        win: Any | None = None,
        monitors: list[dict[str, Any]] | None = None,
        *,
        source: str = "focus",
        now: float | None = None,
    ) -> Pin | None:
        """Explicitly move the pin to ``win`` (used by focus/open)."""
        if not self.enabled:
            return None
        t = float(self._clock() if now is None else now)
        if win is None or _win_hwnd(win) != int(hwnd or 0):
            win = _SimpleWin(int(hwnd or 0), title="", rect=_rect_of_hwnd(int(hwnd or 0)))
        pin = self._pin_from_window(win, monitors, source, t)
        with self._lock:
            self._pin = pin
            return pin

    def sync(
        self,
        obs: Any,
        *,
        task_active: bool = False,
        monitors: list[dict[str, Any]] | None = None,
        now: float | None = None,
        source: str = "observe",
    ) -> Pin | None:
        """Apply the affinity rebinding rules to a fresh Observation."""
        if not self.enabled:
            self.release("disabled")
            return None
        t = float(self._clock() if now is None else now)
        pinned = bool(getattr(obs, "pinned", False))
        human = getattr(obs, "human_foreground", None)
        real_fg = human if (pinned and human is not None) else getattr(obs, "foreground", None)
        if real_fg is None:
            real_fg = human or getattr(obs, "foreground", None)
        with self._lock:
            old = self._pin
            if old is not None and self._expired(old, t, task_active):
                old = None
            if not pinned:
                # Target missing/dead (or legacy observe without target_hwnd): rebind to the real fg.
                new = self._pin_from_window(real_fg, monitors, source, t) if real_fg is not None else None
                self._pin = new
                return new
            # We observed a real pinned target (`fgh` is obs.foreground).
            if old is None or not old.hwnd:
                new = self._pin_from_window(real_fg, monitors, source, t) if real_fg is not None else None
                self._pin = new
                return new
            real_hwnd = _win_hwnd(real_fg)
            real_rect = _win_rect(real_fg)
            if real_hwnd and real_hwnd == old.hwnd:
                kept = replace(old, touched_at=t)
                self._pin = kept
                return kept
            # A browser process may own two independent windows on different
            # monitors. A PID alone cannot identify the human's window as our dialog.
            real_pid = _win_pid(real_fg)
            if real_pid and old.pid and real_pid == old.pid and _win_hwnd(obs.foreground) == real_hwnd:
                new = self._pin_from_window(real_fg, monitors, source, t)
                self._pin = new or old
                return self._pin
            # Foreground moved within the pinned monitor: follow (same as legacy single-monitor).
            if rect_on_monitor(real_rect, old.monitor):
                new = self._pin_from_window(real_fg, monitors, source, t)
                if new is not None:
                    new = replace(new, pinned_at=old.pinned_at, touched_at=t)
                self._pin = new or old
                return self._pin
            # Foreground is on another monitor: human is working elsewhere; keep the pin.
            kept = replace(old, touched_at=t)
            self._pin = kept
            return kept

    def on_resume(
        self,
        real_fg: Any,
        *,
        monitors: list[dict[str, Any]] | None = None,
        now: float | None = None,
    ) -> Pin | None:
        """On explicit resume after takeover, rebind only when the human is on the agent monitor."""
        if not self.enabled:
            return None
        t = float(self._clock() if now is None else now)
        with self._lock:
            old = self._pin
        if real_fg is None:
            return old
        rect = _win_rect(real_fg)
        if old is not None and old.monitor is not None and not rect_on_monitor(rect, old.monitor):
            return old
        return self.pin_window(_win_hwnd(real_fg), real_fg, monitors, source="resume", now=t)

    # ------------------------------------------------------------------ input scoping
    def input_in_scope(self, point: tuple[int, int] | None, fg_hwnd: int = 0) -> bool:
        """Whether physical input should count as human takeover (and abort in-flight actions).

        Mouse events carry ``point``; keyboard events pass ``point=None`` and the current
        foreground hwnd. Kill switch / PTT / confirmation keys never go through this filter.
        """
        if not self.enabled:
            return True
        with self._lock:
            pin = self._pin
        if pin is None or not pin.hwnd or pin.monitor is None:
            return True  # unbound/legacy
        if point is not None:
            try:
                px, py = int(point[0]), int(point[1])
            except Exception:
                return True
            if point_on_monitor(pin.monitor, px, py):
                return True
        fg = int(fg_hwnd or 0)
        if not fg:
            # Keyboard with unknown foreground: be conservative and count it; mouse outside the
            # pinned monitor with unknown foreground is the human on another screen.
            return point is None
        if fg == int(pin.hwnd):
            return True
        if pin.pid and _pid_of_hwnd(fg) == int(pin.pid):
            return True
        return rect_on_monitor(_rect_of_hwnd(fg), pin.monitor)

    def describe(self) -> str:
        with self._lock:
            pin = self._pin
        if not self.enabled:
            return "isolamento de monitor: desligado (comportamento clássico)"
        if pin is None:
            return "isolamento de monitor: ligado (sem alvo fixado)"
        mon = f"monitor {pin.monitor}" if pin.monitor else "monitor ?"
        return f"isolamento de monitor: ligado · alvo {pin.title[:40]!r} (hwnd={pin.hwnd}, {mon})"


@dataclass
class _SimpleWin:
    hwnd: int
    title: str = ""
    rect: Rect = (0, 0, 0, 0)
    pid: int = 0


def observe_with_affinity(
    desktop: Any,
    affinity: MonitorAffinity | None,
    *,
    task_active: bool = False,
    now: float | None = None,
    **kwargs: Any,
) -> Any:
    """Observe through the affinity pin, then update the pin from the resulting Observation."""
    target = affinity.target_hwnd(task_active=task_active, now=now) if affinity is not None else 0
    try:
        obs = desktop.observe(target_hwnd=target, **kwargs)
    except TypeError:
        # Custom/test desktops that predate target_hwnd.
        obs = desktop.observe(**kwargs)
        if target:
            try:
                obs.pinned = True
            except Exception:
                pass
    if affinity is not None:
        if target:
            pin = affinity.pin
            fg = getattr(obs, "foreground", None)
            pid = _win_pid(fg) if fg else 0
            if (
                _win_hwnd(fg) != target or pin is None or pin.hwnd != target
                or (pin.pid and pid and pin.pid != pid)
            ):
                # Do not expose the fallback window to the planner or bind to it.
                raise TargetUnavailable("Janela fixada indisponível. Confirme o novo destino antes de usar rebind.")
        affinity.sync(obs, task_active=task_active, now=now)
    return obs
