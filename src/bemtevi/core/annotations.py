"""On-screen annotations: highlight boxes, arrows and anchored callout bubbles (Skydive-style).

`callout` bubbles are dark rounded capsules with a numbered amber badge, anchored to a screen point
(arrow + target ring) or an element rectangle. Non-empty `show()` calls ADD to the current overlay;
`clear()` removes everything and resets numbering. Every overlay is click-through and excluded from
captures.
"""

from __future__ import annotations

import math
import sys
import time
from typing import Any

from .stream import ease_in_out_cubic
from .winapi import IS_WINDOWS

TRANSPARENT_KEY = "#010203"
CALLOUT_BG = "#0b0e14"
CALLOUT_BORDER = "#2b3345"
CALLOUT_FG = "#f4f6fb"
CALLOUT_ACCENT = "#ffd60a"
CALLOUT_ACCENT_FG = "#1c1300"
CALL_OUT_BG = CALLOUT_BG  # legacy aliases
CALL_OUT_FG = CALLOUT_FG
BOX_COLOR = "#ffd60a"
BOX_TEXT = "#1c1300"

# Persistent agent cursor geometry (hot spot = pointer tip at CURSOR_HX/CURSOR_HY).
CURSOR_W = 60
CURSOR_H = 64
CURSOR_HX = 18
CURSOR_HY = 18
CURSOR_TICK_MS = 5
CURSOR_VISUAL_MS = 22
CURSOR_IDLE_TICK_MS = 33
# Human-fast defaults: minimum-jerk glide, Fitts-style timing, subtle click press.
CURSOR_PROFILE_DEFAULT = "human_fast"
CURSOR_PRESS_MS = 75
CURSOR_PRESS_TICK_MS = 12
CURSOR_PRESS_SCALE = 0.90
CURSOR_LEAN_MAX_DEG = 11.0
CURSOR_LEAN_TAU_S = 0.085
CURSOR_VEL_TAU_S = 0.05
CURSOR_BREATH_PERIOD_S = 2.6
FITTS_A_MS = 45.0
FITTS_B_MS = 95.0
FITTS_DEFAULT_TARGET_PX = 32.0
FITTS_MIN_TARGET_PX = 24.0

# Original navy pointer sprite (tip at local (0, 0), y grows downward).
_CURSOR_SS = 2  # supersampling factor for the sprite raster
_CURSOR_ARROW = (
    (0.0, 0.0), (0.0, 25.4), (6.9, 19.9), (11.5, 30.4),
    (16.7, 28.3), (12.0, 17.6), (22.0, 17.6),
)
_CURSOR_BREATH_PHASES = 24
_CURSOR_FRAME_CACHE: dict[tuple, tuple[Any, bytes]] = {}
_CURSOR_FRAME_CACHE_MAX = 192


def _exclude(win) -> None:
    import os

    if not IS_WINDOWS or os.environ.get("BEMTEVI_CAPTURE_DEBUG"):
        return
    try:
        import ctypes

        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE = -20
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x80 | 0x08000000)
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
    except Exception:
        pass


def _monitor_bounds_for_point(x: int, y: int, fallback: tuple[int, int]) -> tuple[int, int, int, int]:
    """Work-area bounds (left, top, width, height) of the monitor containing (x, y).

    Handles multi-monitor virtual desktops with negative coordinates (secondary monitor left/above the
    primary); falls back to the primary screen dimensions when Win32 is unavailable.
    """
    if IS_WINDOWS:
        try:
            import ctypes
            from ctypes import wintypes

            class POINT(ctypes.Structure):
                _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG),
                ]

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD),
                ]

            pt = POINT(int(x), int(y))
            user32 = ctypes.windll.user32
            hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork
                return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
        except Exception:
            pass
    sw, sh = fallback
    return 0, 0, int(sw), int(sh)


def _callout_layout(
    tx: int, ty: int, bw: int, bh: int, bounds: tuple[int, int, int, int], gap: int = 30
) -> tuple[int, int, bool]:
    """Bubble top-left + 'above' flag inside the target monitor's work area (never clipped at another screen)."""
    ml, mt, mw, mh = bounds
    above = ty - gap - bh - 12 >= mt + 4
    if above:
        bl, bt = tx - bw // 2, ty - gap - bh
    else:
        bl, bt = tx - bw // 2, ty + gap
    bl = max(ml + 6, min(bl, ml + mw - bw - 6))
    bt = max(mt + 6, min(bt, mt + mh - bh - 6))
    return bl, bt, above


def _clamp_to_bounds(
    x: int, y: int, w: int, h: int, bounds: tuple[int, int, int, int], margin: int = 6
) -> tuple[int, int]:
    """Clamp a window's top-left so it stays inside the monitor work area, even on negative-coordinate monitors."""
    ml, mt, mw, mh = bounds
    lo_x, hi_x = ml + margin, ml + mw - int(w) - margin
    lo_y, hi_y = mt + margin, mt + mh - int(h) - margin
    if hi_x < lo_x:
        x = lo_x
    else:
        x = max(lo_x, min(int(x), hi_x))
    if hi_y < lo_y:
        y = lo_y
    else:
        y = max(lo_y, min(int(y), hi_y))
    return int(x), int(y)


def rect_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection-over-union of two (left, top, right, bottom) rectangles (0.0 when disjoint)."""
    ax1, ay1, ax2, ay2 = (int(v) for v in a)
    bx1, by1, bx2, by2 = (int(v) for v in b)
    iw = max(0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    union = area_a + area_b - inter
    return float(inter) / float(union) if union > 0 else 0.0


def clip_rect(
    rect: tuple[int, int, int, int], bounds: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    """Intersect a rectangle with bounds (left, top, right, bottom); None when nothing remains."""
    l, t, r, b = (int(v) for v in rect)
    bl, bt, br, bb = (int(v) for v in bounds)
    cl, ct, cr, cb = max(l, bl), max(t, bt), min(r, br), min(b, bb)
    if cr <= cl or cb <= ct:
        return None
    return (cl, ct, cr, cb)


def merge_overlapping_rects(
    rects: list[tuple[int, int, int, int]], *, iou_threshold: float = 0.55
) -> list[tuple[int, int, int, int]]:
    """Union rectangles that overlap heavily (IoU >= threshold), keeping first-seen order.

    Used to group UI elements that describe the same on-screen section (a button and its
    inner label, a panel and its near-identical child) into a single annotation box.
    """
    try:
        threshold = max(0.0, min(1.0, float(iou_threshold)))
    except (TypeError, ValueError):
        threshold = 0.55
    items: list[tuple[int, int, int, int]] = []
    for raw in rects or []:
        try:
            l, t, r, b = (int(v) for v in raw)
        except (TypeError, ValueError):
            continue
        if r > l and b > t:
            items.append((l, t, r, b))
    if len(items) < 2:
        return items
    changed = True
    while changed:
        changed = False
        out: list[tuple[int, int, int, int]] = []
        for rect in items:
            for i, kept in enumerate(out):
                if rect_iou(rect, kept) >= threshold:
                    out[i] = (
                        min(kept[0], rect[0]), min(kept[1], rect[1]),
                        max(kept[2], rect[2]), max(kept[3], rect[3]),
                    )
                    changed = True
                    break
            else:
                out.append(rect)
        items = out
    return items


def anchored_pill_position(
    anchor: tuple[int, int] | None,
    bounds: tuple[int, int, int, int],
    w: int, h: int,
    *,
    gap: int = 16,
    margin: int = 6,
) -> tuple[int, int]:
    """Position a confirm pill next to `anchor` (below if it fits, else above), clamped to the monitor."""
    ml, mt, mw, mh = bounds
    w, h = int(w), int(h)
    if anchor is None:
        return _clamp_to_bounds(ml + (mw - w) // 2, mt + 18, w, h, bounds, margin=margin)
    ax, ay = int(anchor[0]), int(anchor[1])
    x = ax - w // 2
    below = ay + gap
    above = ay - gap - h
    if below + h <= mt + mh - margin:
        y = below
    elif above >= mt + margin:
        y = above
    else:
        # Neither side fully fits (tiny work area): pick whichever has more room after clamping.
        y = below if (mt + mh - margin - below) >= (mt + margin - above) else above
    return _clamp_to_bounds(x, y, w, h, bounds, margin=margin)


def _pretty_keys(combo: str) -> str:
    nice = {
        "ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "windows": "Win",
        "cmd": "Cmd", "super": "Super", "enter": "Enter", "return": "Enter", "esc": "Esc", "escape": "Esc",
        "tab": "Tab", "space": "Space", "backspace": "Backspace", "delete": "Delete", "del": "Delete",
        "insert": "Insert", "ins": "Insert", "home": "Home", "end": "End", "pageup": "PgUp", "pgup": "PgUp",
        "pagedown": "PgDn", "pgdn": "PgDn", "up": "↑", "down": "↓", "left": "←", "right": "→",
        "printscreen": "PrtSc", "prtsc": "PrtSc", "pause": "Pause", "plus": "+", "minus": "-",
    }
    out: list[str] = []
    for tok in str(combo or "").replace(" ", "+").split("+"):
        t = tok.strip()
        if not t:
            continue
        low = t.lower()
        if low in nice:
            out.append(nice[low])
        elif len(t) == 1:
            out.append(t.upper())
        else:
            out.append(t[:1].upper() + t[1:])
    return " + ".join(out) or str(combo)


def minimum_jerk(t: float) -> float:
    """Quintic minimum-jerk progress s(t) = 10t³ - 15t⁴ + 6t⁵.

    Models a human reach: bell-shaped velocity, zero velocity/acceleration at both ends,
    exact 0 at t=0 and 1 at t=1.
    """
    tt = max(0.0, min(1.0, float(t)))
    return tt * tt * tt * (10.0 + tt * (-15.0 + 6.0 * tt))


def fitts_duration_ms(
    distance_px: float,
    target_size_px: float | None = None,
    *,
    speed: float = 1.0,
    min_ms: int = 65,
    max_ms: int = 260,
) -> int:
    """Fitts's-law style glide duration: clamp(a + b*log2(D/W + 1), min, max) * speed.

    W is the target's smallest side clamped to at least 24 px (32 px when no element rect
    is known), so wider targets are quicker to hit and longer distances take longer.
    """
    try:
        d = max(0.0, float(distance_px))
        if not math.isfinite(d):
            d = 0.0
    except (TypeError, ValueError):
        d = 0.0
    w = FITTS_DEFAULT_TARGET_PX
    if target_size_px is not None:
        try:
            tw = float(target_size_px)
            if math.isfinite(tw) and tw > 0:
                w = max(FITTS_MIN_TARGET_PX, tw)
        except (TypeError, ValueError):
            pass
    try:
        sp = float(speed)
        if not (math.isfinite(sp) and sp > 0):
            sp = 1.0
    except (TypeError, ValueError):
        sp = 1.0
    lo = max(0, int(min_ms))
    hi = max(lo, int(max_ms))
    raw = FITTS_A_MS + FITTS_B_MS * math.log2(d / w + 1.0)
    base = max(lo, min(hi, raw))
    return max(1, int(round(base * sp)))


def cursor_arc_point(
    start: tuple[float, float],
    end: tuple[float, float],
    t: float,
    arc: float | None = None,
    *,
    profile: str = CURSOR_PROFILE_DEFAULT,
) -> tuple[float, float]:
    """Sub-frame pointer position along a human-fast path with a gentle perpendicular arc.

    Pure, time-based counterpart of `stream.glide_curve`: `t` is the normalized time in [0, 1].
    Default profile "human_fast" uses a minimum-jerk (quintic smootherstep) distance curve,
    giving a bell-shaped velocity (smooth launch and deceleration). "classic" keeps the old
    cubic ease-in-out and "linear" moves at constant speed. Exact at both endpoints; the
    perpendicular bulge is zero at both ends (no overshoot along the main axis).
    """
    tt = max(0.0, min(1.0, float(t)))
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    if tt <= 0.0:
        return sx, sy
    if tt >= 1.0:
        return ex, ey
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 1e-9:
        return ex, ey
    key = str(profile or CURSOR_PROFILE_DEFAULT).strip().lower()
    if key in ("linear", "line"):
        e = tt
    elif key in ("classic", "cubic", "ease", "ease_in_out"):
        e = ease_in_out_cubic(tt)
    else:  # human_fast / minimum_jerk / unknown -> human-fast default
        e = minimum_jerk(tt)
    bend = min(9.0, dist * 0.045) if arc is None else float(arc)
    px, py = -dy / dist, dx / dist
    k = bend * math.sin(math.pi * e)
    return sx + dx * e + px * k, sy + dy * e + py * k


class CursorGlide:
    """Pure time-based glide state used by `AgentCursor` (no Tk dependency).

    `position(now)` is analytic in time, so skipped Tk ticks still land on schedule and
    `retarget(...)` starts exactly at the current in-flight position (no jump).
    """

    def __init__(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        duration_ms: float = 260,
        *,
        arc: float | None = None,
        started_at: float | None = None,
        profile: str = CURSOR_PROFILE_DEFAULT,
    ):
        self.start = (float(start[0]), float(start[1]))
        self.end = (float(end[0]), float(end[1]))
        try:
            self.duration_ms = max(0, int(duration_ms))
        except (TypeError, ValueError):
            self.duration_ms = 0
        self.duration_s = self.duration_ms / 1000.0
        self.arc = arc
        self.profile = str(profile or CURSOR_PROFILE_DEFAULT)
        self.started_at = time.perf_counter() if started_at is None else float(started_at)

    def progress(self, now: float | None = None) -> float:
        t_now = time.perf_counter() if now is None else float(now)
        if self.duration_s <= 0:
            return 1.0
        elapsed = t_now - self.started_at
        if elapsed <= 0.0:
            return 0.0
        if elapsed >= self.duration_s - 1e-9:
            return 1.0
        return min(1.0, elapsed / self.duration_s)

    def done(self, now: float | None = None) -> bool:
        return self.progress(now) >= 1.0

    def position(self, now: float | None = None) -> tuple[float, float]:
        t = self.progress(now)
        if t <= 0.0:
            return self.start
        if t >= 1.0:
            return self.end
        return cursor_arc_point(self.start, self.end, t, self.arc, profile=self.profile)

    def retarget(
        self,
        end: tuple[float, float],
        duration_ms: float = 260,
        *,
        now: float | None = None,
    ) -> CursorGlide:
        t_now = time.perf_counter() if now is None else float(now)
        return CursorGlide(
            self.position(t_now),
            (float(end[0]), float(end[1])),
            duration_ms,
            arc=self.arc,
            started_at=t_now,
            profile=self.profile,
        )


def _profile_ease(t: float, profile: str = CURSOR_PROFILE_DEFAULT) -> float:
    """Ease curve for CursorPath segments (same profiles as CursorGlide)."""
    tt = max(0.0, min(1.0, float(t)))
    key = str(profile or CURSOR_PROFILE_DEFAULT).strip().lower()
    if key in ("linear", "line"):
        return tt
    if key in ("classic", "cubic", "ease", "ease_in_out"):
        return ease_in_out_cubic(tt)
    return minimum_jerk(tt)


class CursorPath:
    """Time-based multi-segment cursor glide along a polyline (drag paths, drawing).

    Same interface as :class:`CursorGlide` (``position``/``progress``/``done``/``end``) so
    ``AgentCursor._tick`` can animate it. The cursor first glides from ``start`` to
    ``points[0]`` during ``lead_ms`` (when non-zero and different), then traverses the path
    through the remaining points using the human-fast ease curve, landing exactly on
    ``points[-1]``.
    """

    def __init__(
        self,
        start: tuple[float, float],
        points: Any,
        duration_ms: float = 260,
        *,
        lead_ms: float = 0,
        started_at: float | None = None,
        profile: str = CURSOR_PROFILE_DEFAULT,
    ):
        sx, sy = float(start[0]), float(start[1])
        self.start = (sx, sy)
        pts: list[tuple[float, float]] = []
        for pt in points or []:
            try:
                x, y = float(pt[0]), float(pt[1])
            except (TypeError, ValueError, IndexError):
                continue
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if not pts or abs(x - pts[-1][0]) > 0.01 or abs(y - pts[-1][1]) > 0.01:
                pts.append((x, y))
        if not pts:
            pts = [(sx, sy)]
        self.points = tuple(pts)
        self.end = pts[-1]
        try:
            self.duration_ms = max(0, int(duration_ms))
        except (TypeError, ValueError):
            self.duration_ms = 0
        self.duration_s = self.duration_ms / 1000.0
        try:
            self.lead_ms = max(0, min(self.duration_ms, int(lead_ms)))
        except (TypeError, ValueError):
            self.lead_ms = 0
        self.profile = str(profile or CURSOR_PROFILE_DEFAULT)
        self.started_at = time.perf_counter() if started_at is None else float(started_at)
        self._segments: list[tuple[tuple[float, float], tuple[float, float], float, float]] = []
        if self.duration_ms > 0:
            first = pts[0]
            lead_dist = math.hypot(first[0] - sx, first[1] - sy)
            tail = pts[1:] if (lead_dist <= 0.01 and len(pts) > 1) else pts
            tail = list(tail)
            if lead_dist > 0.01:
                # Path including the start → first point lead-in; if no explicit lead_ms,
                # share the full duration proportionally.
                if self.lead_ms > 0 and self.lead_ms < self.duration_ms:
                    lead_dur = float(self.lead_ms)
                    rest = self.duration_ms - lead_dur
                    tail_pairs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
                    self._segments.append((self.start, first, 0.0, lead_dur))
                    self._segments.extend(self._split_pairs(tail_pairs, lead_dur, rest))
                else:
                    pairs = [(self.start, first)] + [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
                    self._segments = self._split_pairs(pairs, 0.0, self.duration_ms)
            else:
                pairs = [(tail[i], tail[i + 1]) for i in range(len(tail) - 1)] if len(tail) > 1 else []
                self._segments = self._split_pairs(pairs, 0.0, self.duration_ms)
        self._total_s = sum(max(0.0, t1 - t0) for _a, _b, t0, t1 in self._segments)

    def _split_pairs(
        self, pairs: list[tuple[tuple[float, float], tuple[float, float]]], start_ms: float, total_ms: float
    ) -> list[tuple[tuple[float, float], tuple[float, float], float, float]]:
        if not pairs or total_ms <= 0:
            return []
        lens = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in pairs]
        total_len = sum(lens)
        out: list[tuple[tuple[float, float], tuple[float, float], float, float]] = []
        t = float(start_ms)
        if total_len <= 1e-9:
            return []
        for (a, b), ln in zip(pairs, lens, strict=False):
            if ln <= 1e-9:
                continue
            dur = float(total_ms) * (ln / total_len)
            out.append((a, b, t, t + dur))
            t += dur
        return out

    def progress(self, now: float | None = None) -> float:
        if self.duration_ms <= 0 or self._total_s <= 0:
            return 1.0
        t_now = time.perf_counter() if now is None else float(now)
        elapsed = (t_now - self.started_at) * 1000.0
        if elapsed <= 0.0:
            return 0.0
        if elapsed >= self._total_s - 1e-9:
            return 1.0
        return max(0.0, min(1.0, elapsed / float(self._total_s)))

    def done(self, now: float | None = None) -> bool:
        return self.progress(now) >= 1.0

    def position(self, now: float | None = None) -> tuple[float, float]:
        if not self._segments:
            return self.end
        t_now = time.perf_counter() if now is None else float(now)
        elapsed = (t_now - self.started_at) * 1000.0
        if elapsed <= 0.0:
            return self.start
        if elapsed >= self._total_s - 1e-9:
            return self.end
        for a, b, t0, t1 in self._segments:
            if elapsed <= t1 + 1e-9:
                u = 0.0 if t1 <= t0 else max(0.0, min(1.0, (elapsed - t0) / (t1 - t0)))
                e = _profile_ease(u, self.profile)
                return (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e)
        return self.end


def cursor_lean_for_velocity(
    vx: float, vy: float, *, max_deg: float = CURSOR_LEAN_MAX_DEG
) -> float:
    """Target lean in degrees (+ = clockwise on screen) so the pointer leans into motion.

    Pure helper: horizontal motion dominates and vertical motion contributes a slight lean;
    very slow/zero velocity settles to 0.
    """
    try:
        vx, vy = float(vx), float(vy)
    except (TypeError, ValueError):
        return 0.0
    if not (math.isfinite(vx) and math.isfinite(vy)):
        return 0.0
    speed = math.hypot(vx, vy)
    if speed < 5.0:
        return 0.0
    denom = abs(vx) + abs(vy)
    if denom < 1e-9:
        return 0.0
    direction = max(-1.0, min(1.0, (vx - 0.35 * vy) / denom))
    ramp = min(1.0, speed / 850.0)
    return max(-max_deg, min(max_deg, float(max_deg) * direction * ramp))


def _rounded_polygon(
    pts: list[tuple[float, float]] | tuple[tuple[float, float], ...],
    radius: float,
    steps: int = 6,
    *,
    sharp: tuple[int, ...] = (0,),
) -> list[tuple[float, float]]:
    """Round the corners of a closed polygon with quadratic corner arcs (pure)."""
    n = len(pts)
    out: list[tuple[float, float]] = []
    for i in range(n):
        p0, p1, p2 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        rr = 0.0 if i in sharp else min(float(radius), l1 * 0.45, l2 * 0.45)
        if rr <= 0.01 or l1 < 1e-9 or l2 < 1e-9:
            out.append((float(p1[0]), float(p1[1])))
            continue
        a = (p1[0] + v1[0] / l1 * rr, p1[1] + v1[1] / l1 * rr)
        b = (p1[0] + v2[0] / l2 * rr, p1[1] + v2[1] / l2 * rr)
        for s in range(steps + 1):
            t = s / float(steps)
            mt = 1.0 - t
            out.append((
                mt * mt * a[0] + 2.0 * mt * t * p1[0] + t * t * b[0],
                mt * mt * a[1] + 2.0 * mt * t * p1[1] + t * t * b[1],
            ))
    return out


_CURSOR_ARROW_ROUNDED = _rounded_polygon(_CURSOR_ARROW, 2.6, 7)


def _cursor_arrow_polygon(
    hx: float, hy: float, scale: float, lean_deg: float, ss: int
) -> list[tuple[float, float]]:
    rad = math.radians(float(lean_deg))
    c, s = math.cos(rad), math.sin(rad)
    k = float(scale) * float(ss)
    cx, cy = float(hx) * ss, float(hy) * ss
    return [
        (cx + (x * c - y * s) * k, cy + (x * s + y * c) * k)
        for x, y in _CURSOR_ARROW_ROUNDED
    ]


def render_cursor_frame(
    *,
    breath: float = 0.0,
    lean_deg: float = 0.0,
    arrow_scale: float = 1.0,
    motion_scale: float = 1.0,
    size: tuple[int, int] = (CURSOR_W, CURSOR_H),
    hotspot: tuple[float, float] = (CURSOR_HX, CURSOR_HY),
) -> Any:
    """Render one original agent-pointer frame (RGBA PIL image, pre-multiplied later).

    The pointer is a rounded dark-navy arrow with a blue gradient, a crisp golden-amber rim
    and a slightly lighter inner facet; a soft drop shadow plus a faint breathing warm-yellow
    halo keep it legible on light and dark desktops without any cloud/orb body, rings or
    labels. The arrow tip stays exactly at `hotspot` for every lean/scale.
    """
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    w, h = int(size[0]), int(size[1])
    hx, hy = float(hotspot[0]), float(hotspot[1])
    ss = _CURSOR_SS
    W, H = w * ss, h * ss
    b = max(-1.0, min(1.0, float(breath)))
    scale = max(0.5, min(1.25, float(arrow_scale) * float(motion_scale + 0.012 * b)))
    pts = _cursor_arrow_polygon(hx, hy, scale, lean_deg, ss)

    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # 1) Faint breathing warm-yellow halo (glow colour only; the navy body stays unchanged).
    halo_mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(halo_mask).polygon(pts, fill=255)
    halo_blur = (4.4 + 0.9 * b) * ss
    halo_mask = halo_mask.filter(ImageFilter.GaussianBlur(halo_blur))
    halo_peak = max(0.0, min(1.0, 0.36 + 0.10 * b))
    halo_lut = [int(round(v * halo_peak)) for v in range(256)]
    halo_mask = halo_mask.point(halo_lut)
    halo = Image.new("RGBA", (W, H), (255, 196, 70, 0))
    halo.putalpha(halo_mask)
    canvas = Image.alpha_composite(canvas, halo)

    # 2) Soft drop shadow offset down-right for light backgrounds.
    shadow_mask = Image.new("L", (W, H), 0)
    ox, oy = 1.4 * ss, 1.8 * ss
    ImageDraw.Draw(shadow_mask).polygon([(x + ox, y + oy) for x, y in pts], fill=255)
    shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(1.9 * ss))
    shadow_mask = shadow_mask.point([int(round(v * 0.46)) for v in range(256)])
    shadow = Image.new("RGBA", (W, H), (3, 8, 24, 0))
    shadow.putalpha(shadow_mask)
    canvas = Image.alpha_composite(canvas, shadow)

    # 3) Arrow body: vertical navy-to-royal-blue gradient clipped by the rounded silhouette.
    shape_mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shape_mask).polygon(pts, fill=255)
    grad = Image.linear_gradient("L").resize((W, H), Image.BILINEAR)
    # remap gradient so the top third stays deep navy and the tail picks up royal blue
    grad = grad.point([int(round(255 * ((v / 255.0) ** 1.35))) for v in range(256)])
    top_rgb, bot_rgb = (7, 17, 40), (25, 58, 128)
    r_ch = grad.point([int(round(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * v / 255.0)) for v in range(256)])
    g_ch = grad.point([int(round(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * v / 255.0)) for v in range(256)])
    b_ch = grad.point([int(round(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * v / 255.0)) for v in range(256)])
    body = Image.merge("RGBA", (r_ch, g_ch, b_ch, shape_mask))

    # 4) Subtle lighter facet along the left wing for a rounded, dimensional look.
    rad = math.radians(float(lean_deg))
    c, s = math.cos(rad), math.sin(rad)
    k = scale * ss
    cx, cy = hx * ss, hy * ss

    def loc(x: float, y: float) -> tuple[float, float]:
        return (cx + (x * c - y * s) * k, cy + (x * s + y * c) * k)

    facet_mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(facet_mask).polygon(
        [loc(0.6, 2.2), loc(0.6, 21.6), loc(5.6, 17.7), loc(2.4, 8.4)], fill=255
    )
    facet_mask = ImageChops.multiply(facet_mask, shape_mask)
    facet_mask = facet_mask.filter(ImageFilter.GaussianBlur(0.7 * ss)).point(
        [int(round(v * 0.55)) for v in range(256)]
    )
    facet = Image.new("RGBA", (W, H), (104, 170, 255, 0))
    facet.putalpha(facet_mask)
    body = Image.alpha_composite(body, facet)

    # 5) Crisp golden-amber rim stroke (keeps the pointer visible on dark desktops).
    rim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    closed = pts + [pts[0]]
    rd.line(closed, fill=(255, 208, 102, 215), width=max(1, int(round(1.25 * ss))), joint="curve")
    # tiny bright specular tick near the tip edge
    rd.line(
        [loc(1.4, 4.2), loc(1.4, 11.0)], fill=(255, 244, 196, 180),
        width=max(1, int(round(0.9 * ss))),
    )
    body = Image.alpha_composite(body, rim)
    canvas = Image.alpha_composite(canvas, body)
    return canvas.resize((w, h), Image.LANCZOS)


def cursor_premultiplied_bgra(img: Any) -> bytes:
    """Convert a RGBA PIL image to premultiplied BGRA bytes for Win32 UpdateLayeredWindow."""
    raw = img.convert("RGBa").tobytes()
    n = len(raw)
    out = bytearray(n)
    out[0::4] = raw[2::4]
    out[1::4] = raw[1::4]
    out[2::4] = raw[0::4]
    out[3::4] = raw[3::4]
    return bytes(out)


def cursor_frame_for(
    breath_idx: int, lean_deg: float, arrow_scale: float, motion_scale: float
) -> tuple[Any, bytes]:
    """Cached quantized sprite frame: (RGBA image, premultiplied BGRA bytes)."""
    bi = int(breath_idx) % _CURSOR_BREATH_PHASES
    lean_q = round(float(lean_deg) * 2.0) / 2.0
    scale_q = round(float(arrow_scale) / 0.02) * 0.02
    motion_q = round(float(motion_scale) / 0.01) * 0.01
    key = (bi, lean_q, round(scale_q, 2), round(motion_q, 2))
    hit = _CURSOR_FRAME_CACHE.get(key)
    if hit is not None:
        return hit
    breath = math.sin(2.0 * math.pi * bi / float(_CURSOR_BREATH_PHASES))
    img = render_cursor_frame(
        breath=breath, lean_deg=lean_q, arrow_scale=scale_q, motion_scale=motion_q
    )
    packed = (img, cursor_premultiplied_bgra(img))
    if len(_CURSOR_FRAME_CACHE) >= _CURSOR_FRAME_CACHE_MAX:
        _CURSOR_FRAME_CACHE.clear()
    _CURSOR_FRAME_CACHE[key] = packed
    return packed


_LAYERED_API_CACHE: Any = None


def _win32_layered_api() -> dict[str, Any] | None:
    """Lazily configure Win32 layered-window (UpdateLayeredWindow + DIB) ctypes APIs."""
    global _LAYERED_API_CACHE
    if _LAYERED_API_CACHE is not None:
        return _LAYERED_API_CACHE or None
    if sys.platform != "win32":
        _LAYERED_API_CACHE = False
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte),
            ]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
            wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
            ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
        ]
        user32.UpdateLayeredWindow.restype = wintypes.BOOL
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.DeleteDC.restype = wintypes.BOOL
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        _LAYERED_API_CACHE = {
            "ctypes": ctypes, "wintypes": wintypes, "user32": user32, "gdi32": gdi32,
            "BLENDFUNCTION": BLENDFUNCTION, "BITMAPINFO": BITMAPINFO,
            "BITMAPINFOHEADER": BITMAPINFOHEADER,
        }
    except Exception:
        _LAYERED_API_CACHE = False
    return _LAYERED_API_CACHE or None


class _LayeredSurface:
    """Per-window 32bpp premultiplied DIB pushed via UpdateLayeredWindow (per-pixel alpha)."""

    def __init__(self, api: dict[str, Any], hwnd: int, w: int, h: int):
        self.api = api
        self.hwnd = int(hwnd)
        self.w, self.h = int(w), int(h)
        ctypes = api["ctypes"]
        user32, gdi32 = api["user32"], api["gdi32"]
        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        bmi = api["BITMAPINFO"]()
        bmi.bmiHeader.biSize = ctypes.sizeof(api["BITMAPINFOHEADER"])
        bmi.bmiHeader.biWidth = self.w
        bmi.bmiHeader.biHeight = -self.h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        self.bits = ctypes.c_void_p()
        self.hbitmap = gdi32.CreateDIBSection(
            self.screen_dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0
        )
        self._old = None
        self._alive = False
        self._destroyed = False
        if not self.screen_dc or not self.mem_dc or not self.hbitmap or not self.bits:
            self.destroy()
            raise OSError("layered surface allocation failed")
        self._old = gdi32.SelectObject(self.mem_dc, self.hbitmap)
        self.blend = api["BLENDFUNCTION"](0, 0, 255, 1)
        self._alive = True

    def update(self, packed_bgra: bytes, x: int, y: int) -> bool:
        if not self._alive or not packed_bgra:
            return False
        if len(packed_bgra) != self.w * self.h * 4:
            return False
        ctypes = self.api["ctypes"]
        wintypes = self.api["wintypes"]
        ctypes.memmove(self.bits, packed_bgra, len(packed_bgra))
        pt_dst = wintypes.POINT(int(x), int(y))
        pt_src = wintypes.POINT(0, 0)
        size = wintypes.SIZE(self.w, self.h)
        ok = self.api["user32"].UpdateLayeredWindow(
            self.hwnd, self.screen_dc, ctypes.byref(pt_dst), ctypes.byref(size),
            self.mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(self.blend), 0x2,  # ULW_ALPHA
        )
        return bool(ok)

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._alive = False
        gdi32 = self.api["gdi32"]
        try:
            if self._old is not None and self.mem_dc:
                gdi32.SelectObject(self.mem_dc, self._old)
        except Exception:
            pass
        try:
            if self.hbitmap:
                gdi32.DeleteObject(self.hbitmap)
        except Exception:
            pass
        try:
            if self.mem_dc:
                gdi32.DeleteDC(self.mem_dc)
        except Exception:
            pass
        try:
            if self.screen_dc:
                self.api["user32"].ReleaseDC(None, self.screen_dc)
        except Exception:
            pass


def _apply_layered_exstyle(hwnd: int) -> bool:
    """Add WS_EX_LAYERED + click-through/tool flags to a window; False if unsupported."""
    api = _win32_layered_api()
    if api is None or not hwnd:
        return False
    try:
        ctypes = api["ctypes"]
        wintypes = api["wintypes"]
        user32 = api["user32"]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_ssize_t
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        user32.SetWindowLongW.restype = ctypes.c_ssize_t
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x80000
        WS_EX_TRANSPARENT = 0x20
        WS_EX_TOOLWINDOW = 0x80
        WS_EX_NOACTIVATE = 0x08000000
        style = int(user32.GetWindowLongW(int(hwnd), GWL_EXSTYLE))
        new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        user32.SetWindowLongW(int(hwnd), GWL_EXSTYLE, new_style)
        return bool(int(user32.GetWindowLongW(int(hwnd), GWL_EXSTYLE)) & WS_EX_LAYERED)
    except Exception:
        return False


def _time_begin_1ms() -> None:
    """Raise Windows timer resolution while the cursor animates (balanced by `_time_end_1ms`)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass


def _time_end_1ms() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


_WIN32_MOVE_API: tuple[Any, Any] | None = None


def _win32_move_api():
    """Lazily configure (GetParent, SetWindowPos) with 64-bit-safe argtypes."""
    global _WIN32_MOVE_API
    if _WIN32_MOVE_API is None:
        if sys.platform != "win32":
            _WIN32_MOVE_API = (None, None)
        else:
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                get_parent = user32.GetParent
                get_parent.argtypes = [wintypes.HWND]
                get_parent.restype = wintypes.HWND
                set_window_pos = user32.SetWindowPos
                set_window_pos.argtypes = [
                    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                    ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                ]
                set_window_pos.restype = wintypes.BOOL
                _WIN32_MOVE_API = (get_parent, set_window_pos)
            except Exception:
                _WIN32_MOVE_API = (None, None)
    return _WIN32_MOVE_API


def _resolve_hwnd(win) -> int:
    """Win32 HWND of a Tk Toplevel's wrapper window (0 when unavailable/unmapped/non-Windows)."""
    if sys.platform != "win32":
        return 0
    try:
        get_parent, _swp = _win32_move_api()
        if get_parent is None:
            return 0
        wid = int(win.winfo_id())
        parent = int(get_parent(wid) or 0)
        # Only the wrapper window moves the whole Toplevel; an unmapped Toplevel has no parent
        # yet, so report 0 and let callers fall back to Tk geometry until it is mapped.
        return parent
    except Exception:
        return 0


def _native_set_window_pos(hwnd: int, x: int, y: int) -> bool:
    """Move a Win32 window without resizing, re-stacking or activating it.

    Much cheaper than Tk's `win.geometry(...)` per animation frame; returns False so callers
    can fall back to geometry on non-Windows or any API failure.
    """
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        _gp, set_window_pos = _win32_move_api()
        if set_window_pos is None:
            return False
        swp_nosize, swp_nozorder, swp_noactivate = 0x0001, 0x0004, 0x0010
        ok = set_window_pos(
            int(hwnd), 0, int(x), int(y), 0, 0, swp_nosize | swp_nozorder | swp_noactivate
        )
        return bool(ok)
    except Exception:
        return False


class AgentCursor:
    """Single persistent click-through agent cursor overlay.

    One Tk Toplevel is created lazily and reused for every move; motion is a time-based
    human-fast minimum-jerk glide with a gentle perpendicular arc, ticked at ~200 Hz while
    active. On Windows the same Toplevel is rendered with per-pixel alpha
    (UpdateLayeredWindow + premultiplied 32bpp DIB) as an original dark-navy rounded pointer
    with a subtle breathing warm-yellow halo; on other platforms a Tk-canvas vector fallback draws
    the same pointer. A new target mid-flight retargets from the current interpolated position
    without jumping; velocity leans the arrow into motion, the pointer has a subtle arrival
    settle and click presses briefly squash the arrow (no labels, rings, ripples or waves).
    Hidden by `hide()`/`AnnotationLayer.clear()` and destroyed only by `destroy()`/root teardown.
    """

    def __init__(self, root, tk, *, tick_ms: int = CURSOR_TICK_MS, clock: Any = None):
        self.root = root
        self.tk = tk
        self.tick_ms = max(1, int(tick_ms))
        self._clock = clock or time.perf_counter
        self.win: Any = None
        self.canvas: Any = None
        self.label = ""  # labels are no longer displayed (kept for compatibility)
        self._hwnd = 0
        self._layered = False
        self._surface: _LayeredSurface | None = None
        self._visual_xy: tuple[int, int] = (0, 0)
        self._frame_key: Any = None
        self._last_visual_at = 0.0
        self._pos: tuple[float, float] = (0.0, 0.0)
        self._has_pos = False
        self._glide: CursorGlide | None = None
        self._breath_origin = self._clock()
        self._breath_phase = 0.0
        self.moves = 0
        self.frames = 0
        self.visual_updates = 0
        self.presses = 0
        self._anim_job: Any = None
        self._visual_job: Any = None
        self._press_job: Any = None
        self._press_started = 0.0
        self._pending_press = False
        self._arrow_scale = 1.0
        self._motion_scale = 1.0
        self._settle_started = 0.0
        self._lean_deg = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._last_sample: tuple[float, float, float] | None = None
        self._timer_active = False

    # ------------------------------------------------------------------ state
    @property
    def pos(self) -> tuple[float, float]:
        """Current screen position of the arrow tip (float x, y), live during animation."""
        glide = self._glide
        if glide is not None:
            try:
                return glide.position(self._clock())
            except Exception:
                pass
        return self._pos

    @property
    def visible(self) -> bool:
        win = self.win
        if win is None:
            return False
        try:
            if not win.winfo_exists():
                return False
            return str(win.state()) != "withdrawn"
        except Exception:
            return False

    @property
    def arrow_scale(self) -> float:
        """Current arrow press scale (1.0 idle, ~0.90 at the start of a click press)."""
        return self._arrow_scale

    @property
    def pressing(self) -> bool:
        return self._press_job is not None

    def _alive(self) -> bool:
        win = self.win
        if win is None:
            return False
        try:
            return bool(win.winfo_exists())
        except Exception:
            return False

    # ------------------------------------------------------------------ window
    def _ensure_window(self) -> bool:
        if self._alive():
            return True
        self.win = None
        self.canvas = None
        self._hwnd = 0
        self._layered = False
        self._surface = None
        self._frame_key = None
        self._arrow_scale = 1.0
        self._motion_scale = 1.0
        tk = self.tk
        try:
            win = tk.Toplevel(self.root)
        except Exception:
            return False
        try:
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=TRANSPARENT_KEY)
            win.geometry(f"{CURSOR_W}x{CURSOR_H}")
            self.win = win
            px, py = self._pos if self._has_pos else (0.0, 0.0)
            self._place(px, py)

            layered = False
            api = _win32_layered_api()
            if api is not None:
                try:
                    win.deiconify()
                    win.update_idletasks()
                    hwnd = _resolve_hwnd(win)
                    if hwnd and _apply_layered_exstyle(hwnd):
                        self._hwnd = hwnd
                        self._surface = _LayeredSurface(api, hwnd, CURSOR_W, CURSOR_H)
                        self._layered = True
                        layered = True
                except Exception:
                    try:
                        if self._surface is not None:
                            self._surface.destroy()
                    except Exception:
                        pass
                    self._surface = None
                    self._layered = False

            if not layered:
                # Tk canvas fallback (non-Windows or layered API unavailable).
                try:
                    win.withdraw()
                    win.attributes("-transparentcolor", TRANSPARENT_KEY)
                    win.attributes("-alpha", 1.0)
                except Exception:
                    pass
                cv = tk.Canvas(
                    win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0,
                    width=CURSOR_W, height=CURSOR_H,
                )
                cv.pack()
                self.canvas = cv
                self._draw_sprite()
                win.deiconify()
                win.update_idletasks()

            _exclude(win)
            if not self._hwnd:
                self._hwnd = _resolve_hwnd(win)
            self._place(px, py)
            win.lift()
            self._frame_key = None
            if self._layered:
                self._push_visual(force=True)
            return True
        except Exception:
            try:
                if self._surface is not None:
                    self._surface.destroy()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass
            self.win = None
            self.canvas = None
            self._hwnd = 0
            self._layered = False
            self._surface = None
            return False

    def _wake_window(self) -> bool:
        """Show a withdrawn window again; returns True when it actually had to be re-shown."""
        win = self.win
        if win is None:
            return False
        try:
            if not win.winfo_exists():
                return False
            woken = False
            if str(win.state()) == "withdrawn":
                win.deiconify()
                woken = True
                try:
                    win.update_idletasks()
                except Exception:
                    pass
                if self._layered:
                    try:
                        new_hwnd = _resolve_hwnd(win)
                    except Exception:
                        new_hwnd = 0
                    if new_hwnd:
                        self._hwnd = new_hwnd
                        if self._surface is not None:
                            self._surface.hwnd = new_hwnd
                        _apply_layered_exstyle(new_hwnd)
                    try:
                        _exclude(win)
                    except Exception:
                        pass
            win.lift()
            return woken
        except Exception:
            return False

    def _place(self, px: float, py: float) -> None:
        if not self._alive():
            return
        try:
            wx = int(round(float(px))) - CURSOR_HX
            wy = int(round(float(py))) - CURSOR_HY
        except Exception:
            return
        self._visual_xy = (wx, wy)
        hwnd = self._hwnd
        if not hwnd:
            hwnd = _resolve_hwnd(self.win)
            if hwnd:
                self._hwnd = hwnd
        if hwnd and _native_set_window_pos(hwnd, wx, wy):
            return
        try:
            self.win.geometry(f"{wx:+d}{wy:+d}")
        except Exception:
            pass

    def _draw_sprite(self) -> None:
        """Tk-canvas fallback sprite: same original dark-navy rounded pointer silhouette."""
        cv = self.canvas
        if cv is None:
            return
        hx, hy = CURSOR_HX, CURSOR_HY

        def _grow(pts, grow: float) -> list[float]:
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            out: list[float] = []
            for px, py in pts:
                dx, dy = px - cx, py - cy
                d = math.hypot(dx, dy) or 1.0
                out.extend([hx + px + dx / d * grow, hy + py + dy / d * grow])
            return out

        shadow = [(x + 1.4, y + 1.8) for x, y in _CURSOR_ARROW]
        cv.create_polygon(_grow(shadow, 0.0), fill="#0a1428", outline="#0a1428", tags="shadow")
        for grow, color in ((3.0, "#6e4b12"), (1.8, "#d9a52b")):
            cv.create_polygon(_grow(_CURSOR_ARROW, grow), fill=color, outline=color, tags="halo")
        pts = [(hx + x, hy + y) for x, y in _CURSOR_ARROW_ROUNDED]
        cv.create_polygon(
            [c for p in pts for c in p], fill="#0d2148", outline="#ffd36b", width=1.4,
            joinstyle="round", tags="arrow",
        )
        cv.create_polygon(
            [hx + 1.2, hy + 3.0, hx + 1.2, hy + 21.0, hx + 5.8, hy + 17.6],
            fill="#2c5ea8", outline="", tags="arrow",
        )
        self._arrow_scale = 1.0

    def _set_arrow_scale(self, factor: float) -> None:
        """Scale only the pointer arrow around its tip (press squash, no ring/waves)."""
        try:
            target = max(0.5, min(1.25, float(factor)))
        except (TypeError, ValueError):
            return
        cur = self._arrow_scale
        # The penultimate press frame can be arbitrarily close to 1.0. Always
        # restore the exact resting scale, including on the Tk canvas.
        if target == cur:
            return
        cv = self.canvas
        if cv is not None:
            try:
                ratio = target / cur
                cv.scale("arrow", CURSOR_HX, CURSOR_HY, ratio, ratio)
            except Exception:
                pass
        self._arrow_scale = target

    # ------------------------------------------------------------------ visual frames
    def _push_visual(self, *, force: bool = False, now: float | None = None) -> None:
        """Push a new premultiplied frame to the layered window when the look changed."""
        if not self._layered or self._surface is None or not self._alive():
            return
        t = self._clock() if now is None else float(now)
        if not force and (t - self._last_visual_at) * 1000.0 < CURSOR_VISUAL_MS:
            return
        bi = int(self._breath_phase * _CURSOR_BREATH_PHASES) % _CURSOR_BREATH_PHASES
        lean_q = round(self._lean_deg * 2.0) / 2.0
        scale_q = round(self._arrow_scale / 0.02) * 0.02
        motion_q = round(self._motion_scale / 0.01) * 0.01
        key = (bi, lean_q, round(scale_q, 2), round(motion_q, 2))
        if not force and key == self._frame_key:
            return
        try:
            _img, packed = cursor_frame_for(bi, lean_q, scale_q, motion_q)
        except Exception:
            return
        wx, wy = self._visual_xy
        try:
            ok = self._surface.update(packed, wx, wy)
        except Exception:
            ok = False
        if ok:
            self._frame_key = key
            self._last_visual_at = t
            self.visual_updates += 1

    # ------------------------------------------------------------------ jobs / 1ms timer
    def _begin_timer(self) -> None:
        if self._timer_active:
            return
        self._timer_active = True
        _time_begin_1ms()

    def _end_timer(self) -> None:
        if not self._timer_active:
            return
        self._timer_active = False
        _time_end_1ms()

    def _cancel_job(self, attr: str) -> None:
        job = getattr(self, attr, None)
        setattr(self, attr, None)
        if job is None:
            return
        try:
            self.root.after_cancel(job)
        except Exception:
            pass

    # ------------------------------------------------------------------ press feedback
    def _schedule_press(self) -> None:
        if not self._alive():
            self._press_job = None
            self._finish_press()
            return
        try:
            elapsed = max(0.0, (self._clock() - self._press_started) * 1000.0)
            remain = max(1, int(round(CURSOR_PRESS_MS - elapsed)))
            self._press_job = self.root.after(min(CURSOR_PRESS_TICK_MS, remain), self._press_tick)
        except Exception:
            self._press_job = None
            self._finish_press()

    def _start_press(self) -> None:
        """Click feedback: briefly squash just the arrow (no ring, ripple or halo wave)."""
        self._cancel_job("_press_job")
        self._press_started = self._clock()
        self.presses += 1
        self._set_arrow_scale(CURSOR_PRESS_SCALE)
        self._push_visual(force=True)
        self._schedule_press()

    def _press_tick(self) -> None:
        self._press_job = None
        if not self._alive():
            self._arrow_scale = 1.0
            return
        elapsed = (self._clock() - self._press_started) * 1000.0
        if elapsed >= CURSOR_PRESS_MS - 1e-6:
            self._finish_press()
            return
        k = max(0.0, min(1.0, elapsed / float(CURSOR_PRESS_MS)))
        # squash-on-press then smooth recovery to full size (no overshoot)
        scale = 1.0 - (1.0 - CURSOR_PRESS_SCALE) * ((1.0 - k) ** 2)
        self._set_arrow_scale(scale)
        self._push_visual(force=True)
        self._schedule_press()

    def _finish_press(self) -> None:
        self._press_job = None
        self._set_arrow_scale(1.0)
        self._push_visual(force=True)

    def _cancel_press(self) -> None:
        self._cancel_job("_press_job")
        self._pending_press = False
        if self._arrow_scale != 1.0:
            self._set_arrow_scale(1.0)

    # ------------------------------------------------------------------ idle breathing / settle
    def _schedule_visual(self) -> None:
        if self._visual_job is not None:
            return
        if not self._alive():
            return
        try:
            self._visual_job = self.root.after(CURSOR_IDLE_TICK_MS, self._visual_tick)
        except Exception:
            self._visual_job = None

    def _visual_tick(self) -> None:
        self._visual_job = None
        if not self._alive():
            return
        try:
            if str(self.win.state()) == "withdrawn":
                return
        except Exception:
            return
        if self._glide is not None:
            return  # motion ticks drive visuals
        now = self._clock()
        self._breath_phase = ((now - self._breath_origin) / CURSOR_BREATH_PERIOD_S) % 1.0
        # lean and arrival settle decay smoothly to rest while the halo keeps breathing
        if self._lean_deg != 0.0:
            a = 1.0 - math.exp(-(CURSOR_IDLE_TICK_MS / 1000.0) / CURSOR_LEAN_TAU_S)
            lean = self._lean_deg * (1.0 - a)
            self._lean_deg = 0.0 if abs(lean) < 0.15 else lean
        if self._motion_scale != 1.0:
            k = max(0.0, min(1.0, (now - self._settle_started) / 0.15))
            self._motion_scale = 0.955 + (1.0 - 0.955) * (1.0 - (1.0 - k) ** 3)
            if k >= 1.0:
                self._motion_scale = 1.0
        self._push_visual(now=now)
        self._schedule_visual()

    # ------------------------------------------------------------------ animation
    def move_to(
        self,
        x: float,
        y: float,
        ms: float | None = 260,
        from_x: float | None = None,
        from_y: float | None = None,
        label: str | None = None,
        *,
        press: bool = False,
        profile: str = CURSOR_PROFILE_DEFAULT,
    ) -> None:
        """Animate the single cursor to (x, y).

        Once positioned, motion always continues from the cursor's current position (including
        mid-flight) and `from_x/from_y` are ignored, so it never respawns at the human pointer.
        `from_x/from_y` only seed the very first placement; `ms <= 0` or same spot snaps.
        `press=True` plays the subtle click squash on arrival (or immediately on a snap).
        `profile` selects the motion curve ("human_fast" default, "classic", "linear").
        `label` is accepted for compatibility but never displayed.
        """
        try:
            tx, ty = float(x), float(y)
        except (TypeError, ValueError):
            return
        if not (math.isfinite(tx) and math.isfinite(ty)):
            return
        call_now = self._clock()
        self.moves += 1

        prev = self._glide
        if self._has_pos:
            cur = prev.position(call_now) if prev is not None else self._pos
            start = (float(cur[0]), float(cur[1]))
        else:
            try:
                fx = float(from_x) if from_x is not None else tx - 90.0
                fy = float(from_y) if from_y is not None else ty - 34.0
                if not (math.isfinite(fx) and math.isfinite(fy)):
                    raise ValueError
            except (TypeError, ValueError):
                fx, fy = tx - 90.0, ty - 34.0
            start = (fx, fy)
        self._pos = start
        self._has_pos = True

        self._cancel_job("_anim_job")
        self._cancel_job("_visual_job")
        self._cancel_press()
        self._glide = None
        self._pending_press = bool(press)
        self._last_sample = None

        if not self._ensure_window():
            self._glide = None
            self._pending_press = False
            self._pos = (tx, ty)
            self._end_timer()
            return
        self._place(start[0], start[1])
        woken = self._wake_window()
        if woken:
            self._frame_key = None
            self._push_visual(force=True, now=call_now)
        self._breath_phase = ((call_now - self._breath_origin) / CURSOR_BREATH_PERIOD_S) % 1.0

        try:
            ms_i = max(0, int(ms if ms is not None else 260))
        except (TypeError, ValueError):
            ms_i = 260
        same = abs(tx - start[0]) < 0.5 and abs(ty - start[1]) < 0.5
        if ms_i <= 0 or same:
            self._glide = None
            self._pos = (tx, ty)
            self._end_timer()
            self._place(tx, ty)
            self._vel_x = self._vel_y = 0.0
            self._lean_deg = 0.0
            self._motion_scale = 1.0
            if self._pending_press:
                self._pending_press = False
                self._start_press()
            else:
                self._push_visual(force=True, now=call_now)
            self._schedule_visual()
            return

        anim_now = self._clock()
        self._glide = CursorGlide(
            start, (tx, ty), ms_i, started_at=anim_now, profile=profile
        )
        self._begin_timer()
        try:
            self._anim_job = self.root.after(self.tick_ms, self._tick)
        except Exception:
            self._glide = None
            self._pos = (tx, ty)
            self._end_timer()
            self._place(tx, ty)
            self._schedule_visual()

    def move_path(
        self,
        points: Any,
        ms: float | None = 260,
        *,
        lead_ms: float = 0,
        from_x: float | None = None,
        from_y: float | None = None,
        press: bool = False,
        profile: str = CURSOR_PROFILE_DEFAULT,
    ) -> None:
        """Animate the single cursor along a polyline (drag/drawing paths).

        Consecutive points are normalized; the final point is the landing hotspot. Motion is
        time-analytic (minimum-jerk profile by default), retargets from the current in-flight
        position without jumping, and plays the same subtle press squash on arrival.
        """
        pts: list[tuple[float, float]] = []
        norm: list[tuple[float, float]] = []
        for pt in points or []:
            try:
                x, y = float(pt[0]), float(pt[1])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(x) and math.isfinite(y):
                norm.append((x, y))
                if not pts or abs(x - pts[-1][0]) > 0.01 or abs(y - pts[-1][1]) > 0.01:
                    pts.append((x, y))
        if not pts:
            return
        tx, ty = pts[-1]
        call_now = self._clock()
        self.moves += 1

        prev = self._glide
        if self._has_pos:
            cur = prev.position(call_now) if prev is not None else self._pos
            start = (float(cur[0]), float(cur[1]))
        else:
            try:
                fx = float(from_x) if from_x is not None else float(pts[0][0]) - 90.0
                fy = float(from_y) if from_y is not None else float(pts[0][1]) - 34.0
                if not (math.isfinite(fx) and math.isfinite(fy)):
                    raise ValueError
            except (TypeError, ValueError):
                fx, fy = float(pts[0][0]) - 90.0, float(pts[0][1]) - 34.0
            start = (fx, fy)
        self._pos = start
        self._has_pos = True

        self._cancel_job("_anim_job")
        self._cancel_job("_visual_job")
        self._cancel_press()
        self._glide = None
        self._pending_press = bool(press)
        self._last_sample = None

        if not self._ensure_window():
            self._glide = None
            self._pending_press = False
            self._pos = (tx, ty)
            self._end_timer()
            return
        self._place(start[0], start[1])
        woken = self._wake_window()
        if woken:
            self._frame_key = None
            self._push_visual(force=True, now=call_now)
        self._breath_phase = ((call_now - self._breath_origin) / CURSOR_BREATH_PERIOD_S) % 1.0

        try:
            ms_i = max(0, int(ms if ms is not None else 260))
        except (TypeError, ValueError):
            ms_i = 260
        path = CursorPath(
            start, norm, ms_i, lead_ms=lead_ms, started_at=self._clock(), profile=profile
        )
        if ms_i <= 0 or not path._segments:
            self._glide = None
            self._pos = (tx, ty)
            self._end_timer()
            self._place(tx, ty)
            self._vel_x = self._vel_y = 0.0
            self._lean_deg = 0.0
            self._motion_scale = 1.0
            if self._pending_press:
                self._pending_press = False
                self._start_press()
            else:
                self._push_visual(force=True, now=call_now)
            self._schedule_visual()
            return

        anim_now = self._clock()
        path.started_at = anim_now
        self._glide = path
        self._begin_timer()
        try:
            self._anim_job = self.root.after(self.tick_ms, self._tick)
        except Exception:
            self._glide = None
            self._pos = (tx, ty)
            self._end_timer()
            self._place(tx, ty)
            self._schedule_visual()

    # Convenience alias in case callers use the "animate" verb.
    animate_to = move_to

    def _tick(self) -> None:
        self._anim_job = None
        glide = self._glide
        if glide is None:
            self._end_timer()
            return
        if not self._alive():
            self._glide = None
            self._end_timer()
            return
        now = self._clock()
        px, py = glide.position(now)

        # Smoothed velocity drives the arrow's lean into motion.
        sample = self._last_sample
        if sample is not None:
            lx, ly, lt = sample
            dt = now - lt
            if 0.0005 < dt < 0.12:
                ivx, ivy = (px - lx) / dt, (py - ly) / dt
                a_v = 1.0 - math.exp(-dt / CURSOR_VEL_TAU_S)
                self._vel_x += (ivx - self._vel_x) * a_v
                self._vel_y += (ivy - self._vel_y) * a_v
        self._last_sample = (px, py, now)
        target_lean = cursor_lean_for_velocity(self._vel_x, self._vel_y)
        step_s = min(0.08, max(0.001, self.tick_ms / 1000.0))
        a_l = 1.0 - math.exp(-step_s / CURSOR_LEAN_TAU_S)
        self._lean_deg += (target_lean - self._lean_deg) * a_l
        if abs(self._lean_deg) < 0.05:
            self._lean_deg = 0.0
        prog = glide.progress(now)
        self._motion_scale = 1.0 - 0.03 * math.sin(math.pi * prog)
        self._breath_phase = ((now - self._breath_origin) / CURSOR_BREATH_PERIOD_S) % 1.0

        self._pos = (px, py)
        self._place(px, py)
        self._push_visual(now=now)
        self.frames += 1
        if glide.done(now):
            target = glide.end
            self._glide = None
            self._pos = (target[0], target[1])
            self._place(target[0], target[1])
            self._end_timer()
            self._last_sample = None
            self._vel_x = self._vel_y = 0.0
            self._motion_scale = 0.955  # gentle arrival settle (scale only; hotspot stays exact)
            self._settle_started = now
            if self._pending_press:
                self._pending_press = False
                self._motion_scale = 1.0  # press squash only on click arrival
                self._start_press()
            else:
                self._push_visual(force=True, now=now)
            self._schedule_visual()
            return
        try:
            self._anim_job = self.root.after(self.tick_ms, self._tick)
        except Exception:
            self._glide = None
            self._pos = (glide.end[0], glide.end[1])
            self._end_timer()
            self._place(glide.end[0], glide.end[1])

    # ------------------------------------------------------------------ visibility / lifecycle
    def hide(self) -> None:
        """Withdraw the sprite without destroying its window; cancels glides and timers."""
        glide = self._glide
        if glide is not None:
            try:
                self._pos = glide.position(self._clock())
            except Exception:
                pass
        self._glide = None
        self._cancel_job("_anim_job")
        self._cancel_job("_visual_job")
        self._cancel_press()
        self._motion_scale = 1.0
        self._lean_deg = 0.0
        self._vel_x = self._vel_y = 0.0
        self._last_sample = None
        self._end_timer()
        if self._alive():
            try:
                self.win.withdraw()
            except Exception:
                pass

    def destroy(self) -> None:
        """Cancel animation, release layered surfaces and destroy the single Toplevel (idempotent)."""
        self.hide()
        win = self.win
        self.win = None
        self.canvas = None
        self._hwnd = 0
        self._layered = False
        self._frame_key = None
        surface = self._surface
        self._surface = None
        if surface is not None:
            try:
                surface.destroy()
            except Exception:
                pass
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass


class AnnotationLayer:
    def __init__(self, root, tk):
        self.root = root
        self.tk = tk
        self.windows: list[Any] = []
        self.jobs: list[Any] = []
        self.counter = 0
        self._callout_wins: set[Any] = set()
        self.cursor_sprite: AgentCursor | None = None

    # ------------------------------------------------------------------ clearing
    def clear(self) -> None:
        sprite = self.cursor_sprite
        if sprite is not None:
            try:
                sprite.hide()
            except Exception:
                pass
        for job in self.jobs:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self.jobs.clear()
        for w in self.windows:
            try:
                w.destroy()
            except Exception:
                pass
        self.windows.clear()
        self._callout_wins.clear()
        self.counter = 0

    def destroy(self) -> None:
        """Clear annotations and destroy the persistent cursor window (layer teardown)."""
        self.clear()
        sprite = self.cursor_sprite
        if sprite is not None:
            try:
                sprite.destroy()
            except Exception:
                pass

    # ------------------------------------------------------------------ adding
    def show(self, items: list[dict[str, Any]], ttl_s: float = 2.6) -> None:
        if not items:
            self.clear()
            return
        try:
            iterator = list(items)
        except Exception:
            return
        group: list[Any] = []
        for it in iterator:
            w = None
            kind = ""
            try:
                if not isinstance(it, dict):
                    continue
                kind = str(it.get("kind", "rect"))
                if kind == "cursor":
                    self._show_cursor(it)
                    continue
                if kind == "cursor_path":
                    self._show_cursor_path(it)
                    continue
                if kind in ("halo", "ripple", "trail", "scroll", "key", "type", "ring"):
                    continue  # automatic action-feedback noise is retired
                if kind == "callout":
                    w = self._make_callout(it)
                elif kind == "point":
                    w = self._make_point(it)
                else:
                    w = self._make_rect(it)
            except Exception:
                w = None
            if w is not None:
                group.append(w)
                self.windows.append(w)
                if kind == "callout":
                    self._callout_wins.add(w)
        if group:
            self._schedule_ttl(group, ttl_s)

    def _show_cursor(self, it: dict[str, Any]) -> None:
        if self.cursor_sprite is None:
            self.cursor_sprite = AgentCursor(self.root, self.tk)
        self.cursor_sprite.move_to(
            it.get("x", 0),
            it.get("y", 0),
            ms=it.get("ms", 260),
            from_x=it.get("from_x"),
            from_y=it.get("from_y"),
            press=bool(it.get("press", False)),
            profile=str(it.get("profile", CURSOR_PROFILE_DEFAULT) or CURSOR_PROFILE_DEFAULT),
        )


    def _show_cursor_path(self, it: dict[str, Any]) -> None:
        if self.cursor_sprite is None:
            self.cursor_sprite = AgentCursor(self.root, self.tk)
        self.cursor_sprite.move_path(
            it.get("points") or [],
            ms=it.get("ms", 260),
            lead_ms=it.get("lead_ms", 0),
            from_x=it.get("from_x"),
            from_y=it.get("from_y"),
            press=bool(it.get("press", False)),
        )

    def _schedule_ttl(self, group: list[Any], ttl_s: float) -> None:
        if ttl_s <= 0:
            return

        def _expire() -> None:
            for w in list(group):
                try:
                    w.destroy()
                except Exception:
                    pass
                if w in self.windows:
                    self.windows.remove(w)
                self._callout_wins.discard(w)
            if self._callout_wins and not any(w in self.windows for w in self._callout_wins):
                self._callout_wins.clear()
            if not self._callout_wins:
                self.counter = 0

        job = self.root.after(int(ttl_s * 1000), _expire)
        self.jobs.append(job)

    # ------------------------------------------------------------------ primitives
    def _make_rect(self, it: dict[str, Any]):
        tk = self.tk
        l, t, r, b = it["l"], it["t"], it["r"], it["b"]
        w, h = max(8, r - l), max(8, b - t)
        label = str(it.get("label", ""))[:60]
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        win.geometry(f"{w + 8}x{h + 8}+{l - 4}+{t - 4}")
        for side in ("top", "bottom", "left", "right"):
            if side in ("top", "bottom"):
                tk.Frame(win, bg=BOX_COLOR, bd=0, highlightthickness=0).place(
                    x=0, y=0 if side == "top" else h + 4, width=w + 8, height=4
                )
            else:
                tk.Frame(win, bg=BOX_COLOR, bd=0, highlightthickness=0).place(
                    x=0 if side == "left" else w + 4, y=0, width=4, height=h + 8
                )
        if label:
            tk.Label(win, text=label, bg=BOX_COLOR, fg=BOX_TEXT, font=("Segoe UI", 9, "bold"), padx=6).place(
                x=6, y=-20 if t > 40 else 6
            )
        _exclude(win)
        return win

    def _make_point(self, it: dict[str, Any]):
        tk = self.tk
        x, y = it["x"], it["y"]
        label = str(it.get("label", ""))[:60]
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        tk.Label(
            win, text=("→ " + label) if label else "→", bg=BOX_COLOR, fg=BOX_TEXT,
            font=("Segoe UI", 10, "bold"), padx=8, pady=3,
        ).pack()
        win.update_idletasks()
        win.geometry(f"+{int(x + 14)}+{int(y + 10)}")
        _exclude(win)
        return win

    def _make_callout(self, it: dict[str, Any]):
        """Anchored dark response bubble with a numbered amber badge + arrow to the target (Skydive-style)."""
        tk = self.tk
        from tkinter import font as tkfont

        body = str(it.get("text") or it.get("label") or "").strip()
        if not body:
            return None
        self.counter += 1
        step = self.counter
        tx, ty = int(it.get("tx", 0)), int(it.get("ty", 0))
        try:
            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
        except Exception:
            sw, sh = 1920, 1080

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)

        # Measure the wrapped body first on a temporary canvas (badge lives in the left padding).
        f = tkfont.Font(family="Segoe UI", size=11, weight="normal")
        fb = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        wrap_px = 320
        tmp = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        tid = tmp.create_text(0, 0, text=body, font=f, width=wrap_px, anchor="nw", fill=CALLOUT_FG)
        bx = tmp.bbox(tid) or (0, 0, 200, 20)
        tw, th = bx[2] - bx[0], bx[3] - bx[1]
        tmp.destroy()
        pad_l, pad_r, pad_y = 46, 16, 11
        bw, bh = tw + pad_l + pad_r, max(40, th + pad_y * 2)
        gap = 30  # arrow length

        bounds = _monitor_bounds_for_point(tx, ty, (sw, sh))
        bl, bt, above = _callout_layout(tx, ty, bw, bh, bounds, gap)
        ax = max(bl + 20, min(tx, bl + bw - 20))
        ay = bt + bh if above else bt

        margin = 10
        origin_x = min(bl, tx - 12) - margin
        origin_y = min(bt, ty - 12) - margin - (30 if above else 0)
        cw = max(bl + bw, tx + 16) - origin_x + margin
        ch = max(bt + bh, ty + 16) - origin_y + margin + 4
        win.geometry(f"{cw}x{ch}+{origin_x}+{origin_y}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)

        def P(x: float, y: float) -> tuple[float, float]:
            return (x - origin_x, y - origin_y)

        # Arrow (amber) + target ring/dot anchored on the real screen point.
        base_y = ay + (-2 if above else 2)
        a1, a2, a3 = P(ax - 10, base_y), P(ax + 10, base_y), P(tx, ty)
        cv.create_polygon(a1, a2, a3, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT)
        cx, cy = P(tx, ty)
        cv.create_oval(cx - 10, cy - 10, cx + 10, cy + 10, outline=CALLOUT_ACCENT, width=2)
        cv.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT)

        # Soft step shadow then rounded dark capsule.
        x0, y0 = P(bl, bt)
        x1, y1 = P(bl + bw, bt + bh)
        r = 16

        def _pts(ox: float = 0.0, oy: float = 0.0) -> list[float]:
            return [
                x0 + r + ox, y0 + oy, x1 - r + ox, y0 + oy, x1 + ox, y0 + oy, x1 + ox, y0 + r + oy,
                x1 + ox, y1 - r + oy, x1 + ox, y1 + oy, x1 - r + ox, y1 + oy, x0 + r + ox, y1 + oy,
                x0 + ox, y1 + oy, x0 + ox, y1 - r + oy, x0 + ox, y0 + r + oy, x0 + ox, y0 + oy,
            ]

        cv.create_polygon(_pts(0, 2), smooth=True, splinesteps=28, fill="#05070c", outline="#05070c")
        cv.create_polygon(_pts(), smooth=True, splinesteps=28, fill=CALLOUT_BG, outline=CALLOUT_BORDER, width=1.2)
        # subtle top highlight
        cv.create_line(x0 + r + 2, y0 + 1.5, x1 - r - 2, y0 + 1.5, fill="#1b2130", width=1)
        # numbered amber badge
        bx_c, by_c = x0 + 24, y0 + bh / 2.0
        cv.create_oval(bx_c - 12, by_c - 12, bx_c + 12, by_c + 12, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT)
        cv.create_text(bx_c, by_c - 0.5, text=str(step), font=fb, fill=CALLOUT_ACCENT_FG)
        cv.create_text(x0 + pad_l, y0 + pad_y, text=body, font=f, width=wrap_px, anchor="nw", fill=CALLOUT_FG)
        _exclude(win)
        return win
