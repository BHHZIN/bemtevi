"""On-screen annotations: highlight boxes, arrows and anchored callout bubbles (Skydive-style).

`callout` bubbles are dark rounded capsules with a numbered amber badge, anchored to a screen point
(arrow + target ring) or an element rectangle. Non-empty `show()` calls ADD to the current overlay;
`clear()` removes everything and resets numbering. Every overlay is click-through and excluded from
captures.
"""

from __future__ import annotations

import time
from typing import Any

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


class AnnotationLayer:
    def __init__(self, root, tk):
        self.root = root
        self.tk = tk
        self.windows: list[Any] = []
        self.jobs: list[Any] = []
        self.counter = 0
        self._callout_wins: set[Any] = set()

    # ------------------------------------------------------------------ clearing
    def clear(self) -> None:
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

    # ------------------------------------------------------------------ adding
    def show(self, items: list[dict[str, Any]], ttl_s: float = 2.6) -> None:
        if not items:
            self.clear()
            return
        group: list[Any] = []
        for it in items:
            kind = str(it.get("kind", "rect"))
            try:
                if kind == "callout":
                    w = self._make_callout(it)
                elif kind == "ring":
                    w = self._make_ring(it)
                elif kind == "point":
                    w = self._make_point(it)
                elif kind == "halo":
                    w = self._make_halo(it)
                elif kind == "ripple":
                    w = self._make_ripple(it)
                elif kind == "trail":
                    w = self._make_trail(it)
                elif kind == "scroll":
                    w = self._make_scroll(it)
                elif kind == "key":
                    w = self._make_key(it)
                elif kind == "type":
                    w = self._make_type_hud(it)
                elif kind == "cursor":
                    w = self._make_cursor(it)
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
    def _make_ring(self, it: dict[str, Any]):
        """Small transient ring showing where the agent is clicking/typing (visual feedback)."""
        tk = self.tk
        x, y = int(it["x"]), int(it["y"])
        r = int(it.get("r", 15))
        color = str(it.get("color", BOX_COLOR))
        pad = r + 7
        size = pad * 2
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        win.geometry(f"{size}x{size}+{x - pad}+{y - pad}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        cv.create_oval(pad - r, pad - r, pad + r, pad + r, outline=color, width=3)
        cv.create_oval(pad - 3, pad - 3, pad + 3, pad + 3, fill=color, outline=color)
        _exclude(win)
        return win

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

    def _make_cursor(self, it: dict[str, Any]):
        """Visible agent cursor (Skydive-style): bright yellow arrow with a soft glow that glides
        along an eased, slightly curved 120 Hz path to (x, y).

        Click-through, topmost, excluded from capture. Used in guide mode, annotations and background
        actions where the real pointer does not travel. Removed by the regular annotation TTL.
        """
        import math
        import time

        from .stream import glide_curve

        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        ms = max(0, int(it.get("ms", 260) or 0))
        label = str(it.get("label", "") or "")[:24]
        fx = it.get("from_x")
        fy = it.get("from_y")
        if fx is None or fy is None:
            fx, fy = float(x - 90), float(y - 34)
        fx, fy = float(fx), float(fy)

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
            win.attributes("-alpha", 1.0)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        W, H = 236, 96
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0, width=W, height=H)
        cv.pack()

        # Hot spot at (6, 6) inside the canvas; classic pointer arrow drawn in bright yellow.
        hx, hy = 6, 6
        arrow = [
            (hx, hy), (hx, hy + 33), (hx + 8.5, hy + 25.5), (hx + 14.5, hy + 39),
            (hx + 20.5, hy + 36.2), (hx + 14.6, hy + 23), (hx + 26, hy + 23),
        ]
        # Soft glow: a few progressively larger pale-yellow arrow silhouettes behind the pointer.
        def _scaled(pts: list[tuple[float, float]], grow: float) -> list[float]:
            out: list[float] = []
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            for px, py in pts:
                dx, dy = px - cx, py - cy
                d = math.hypot(dx, dy) or 1.0
                out.extend([px + dx / d * grow, py + dy / d * grow])
            return out
        for grow, color in ((6.0, "#FFF3A6"), (4.0, "#FFE766"), (2.2, "#FFDD33")):
            cv.create_polygon(_scaled(arrow, grow), fill=color, outline=color)
        # Crisp outline + bright yellow fill + subtle highlight.
        flat = [c for pt in arrow for c in pt]
        cv.create_polygon(flat, fill="#FFD60A", outline="#1B1600", width=2.4, joinstyle="round")
        cv.create_line(hx + 3.2, hy + 5.0, hx + 3.2, hy + 26.0, fill="#FFF6B8", width=1.5)
        # landing ring (shown once the pointer arrives)
        ring = cv.create_oval(-20, -20, 20, 20, outline="#FFD60A", width=2.5, state="hidden")
        if label:
            # dark rounded label pill with amber border for readability on any background
            from tkinter import font as _tkfont

            lf = _tkfont.Font(family="Segoe UI", size=9, weight="bold")
            lw = max(34, int(lf.measure(label)) + 22)
            lx, ly = hx + 30, hy + 34
            lh = 22
            r = lh // 2
            x0, y0, x1, y1 = lx, ly, lx + lw, ly + lh
            pts = [
                x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
                x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
            ]
            # shadow + pill + amber accent dot
            cv.create_polygon([px + 1 for px in pts[::2]], smooth=True, splinesteps=24, fill="#05070c", outline="#05070c")
            cv.create_polygon(pts, smooth=True, splinesteps=24, fill=CALLOUT_BG, outline=CALLOUT_BORDER)
            cv.create_oval(x0 + 8, y0 + lh // 2 - 3, x0 + 14, y0 + lh // 2 + 3, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT)
            cv.create_text(x0 + 19, y0 + lh // 2, text=label, anchor="w", fill=CALLOUT_FG, font=lf)
        _exclude(win)

        path = glide_curve((fx, fy), (float(x), float(y)), duration_ms=ms, fps=120)

        def _place(px: int, py: int) -> None:
            try:
                # the window moves with the hot spot; the arrow is drawn relative to (hx, hy)
                win.geometry(f"+{int(px) - hx}+{int(py) - hy}")
            except Exception:
                pass

        if not path or ms <= 0:
            _place(int(x), int(y))
            try:
                cv.coords(ring, hx - 15, hy - 15, hx + 15, hy + 15)
                cv.itemconfigure(ring, state="normal")
            except Exception:
                pass
            return win

        _place(*path[0])
        t0 = time.perf_counter()
        dur_s = max(0.016, ms / 1000.0)
        state = {"job": None, "ring_t": 0.0}

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
            except Exception:
                return
            elapsed = time.perf_counter() - t0
            if elapsed >= dur_s:
                _place(int(x), int(y))
                return
            idx = min(len(path) - 1, max(0, int(round(elapsed / dur_s * (len(path) - 1)))))
            _place(*path[idx])
            try:
                state["job"] = self.root.after(8, _tick)
                self.jobs.append(state["job"])
            except Exception:
                pass

        def _pulse() -> None:
            # subtle expanding landing ring right after arrival (2-3 frames)
            try:
                if not win.winfo_exists():
                    return
            except Exception:
                return
            state["ring_t"] += 0.045
            r = 10 + 20 * state["ring_t"]
            try:
                cv.coords(ring, hx - r, hy - r, hx + r, hy + r)
                cv.itemconfigure(ring, state="normal")
            except Exception:
                return
            if state["ring_t"] < 0.9:
                try:
                    self.jobs.append(self.root.after(16, _pulse))
                except Exception:
                    pass
            else:
                try:
                    cv.itemconfigure(ring, state="hidden")
                except Exception:
                    pass

        try:
            self.jobs.append(self.root.after(8, _tick))
            self.jobs.append(self.root.after(ms + 8, _pulse))
        except Exception:
            _place(int(x), int(y))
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

    # ------------------------------------------------------------------ rich action feedback
    def _bounds_for(self, x: int, y: int) -> tuple[int, int, int, int]:
        try:
            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
        except Exception:
            sw, sh = 1920, 1080
        return _monitor_bounds_for_point(int(x), int(y), (sw, sh))

    def _make_halo(self, it: dict[str, Any]):
        """AI-cursor halo: smoothly pulsing amber reticle around the point the agent is about to act on."""
        import math
        import time

        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        color = str(it.get("color", "#ffd166"))
        size = 104
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        win.geometry(f"{size}x{size}+{x - size // 2}+{y - size // 2}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        c = size // 2
        t0 = time.monotonic()

        def _draw(phase: float) -> None:
            pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * phase)
            r = int(19 + 7 * pulse)
            width = int(2 + 2 * pulse)
            cv.delete("all")
            cv.create_oval(c - r, c - r, c + r, c + r, outline=color, width=width)
            r2 = r + 7
            cv.create_oval(c - r2, c - r2, c + r2, c + r2, outline="#5b4310", width=1)
            cv.create_oval(c - 3, c - 3, c + 3, c + 3, fill=color, outline=color)
            cv.create_line(c - r - 8, c, c - r + 4, c, fill=color, width=2)
            cv.create_line(c + r - 4, c, c + r + 8, c, fill=color, width=2)
            cv.create_line(c, c - r - 8, c, c - r + 4, fill=color, width=2)
            cv.create_line(c, c + r - 4, c, c + r + 8, fill=color, width=2)

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
                _draw(((time.monotonic() - t0) / 0.85) % 1.0)
                win.after(40, _tick)
            except Exception:
                pass

        _draw(0.0)
        _exclude(win)
        try:
            win.after(40, _tick)
        except Exception:
            pass
        return win

    def _make_ripple(self, it: dict[str, Any]):
        """Expanding ring that plays right after a real click/double/right click."""
        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        color = str(it.get("color", "#ffd166"))
        size = 124
        c = size // 2
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        win.geometry(f"{size}x{size}+{x - c}+{y - c}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        steps = 13
        state = {"i": 0}

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
                i = state["i"]
                state["i"] += 1
                cv.delete("all")
                if i <= steps:
                    t = i / steps
                    r = int(6 + 44 * t)
                    width = max(1, int(round(4 - 3 * t)))
                    cv.create_oval(c - r, c - r, c + r, c + r, outline=color, width=width)
                    cv.create_oval(c - 4, c - 4, c + 4, c + 4, fill=color, outline=color)
                    win.after(34, _tick)
                else:
                    win.destroy()
            except Exception:
                pass

        _exclude(win)
        _tick()
        return win

    def _make_trail(self, it: dict[str, Any]):
        """Animated drag path from (x1,y1) to (x2,y2), with dashed guide and moving dot."""
        tk = self.tk
        x1, y1 = int(it.get("x1", 0)), int(it.get("y1", 0))
        x2, y2 = int(it.get("x2", 0)), int(it.get("y2", 0))
        color = str(it.get("color", "#ffd166"))
        pad = 36
        left, top = min(x1, x2) - pad, min(y1, y2) - pad
        w = max(1, abs(x2 - x1)) + pad * 2
        h = max(1, abs(y2 - y1)) + pad * 2
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        win.geometry(f"{w}x{h}+{left}+{top}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)

        def P(x: float, y: float) -> tuple[float, float]:
            return x - left, y - top

        def _draw(progress: float) -> None:
            cv.delete("all")
            cv.create_line(*P(x1, y1), *P(x2, y2), fill="#aab2c5", width=2, dash=(7, 5))
            sx, sy = P(x1, y1)
            ex, ey = P(x2, y2)
            cv.create_oval(sx - 6, sy - 6, sx + 6, sy + 6, outline=color, width=3)
            cv.create_oval(ex - 8, ey - 8, ex + 8, ey + 8, outline=color, width=3)
            px, py = P(x1 + (x2 - x1) * progress, y1 + (y2 - y1) * progress)
            cv.create_line(sx, sy, px, py, fill=color, width=4)
            cv.create_oval(px - 7, py - 7, px + 7, py + 7, fill=color, outline=color)

        steps = 12
        state = {"i": 0}

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
                i = state["i"]
                state["i"] += 1
                _draw(min(1.0, i / steps))
                if i < steps:
                    win.after(28, _tick)
            except Exception:
                pass

        _draw(0.0)
        _exclude(win)
        try:
            win.after(28, _tick)
        except Exception:
            pass
        return win

    def _make_scroll(self, it: dict[str, Any]):
        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        dx, dy = int(it.get("dx", 0)), int(it.get("dy", 0))
        parts: list[str] = []
        if dy:
            parts.append(("↓ " if dy > 0 else "↑ ") + str(abs(dy)))
        if dx:
            parts.append(("→ " if dx > 0 else "← ") + str(abs(dx)))
        text = "  ".join(parts) or "rolagem"
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=CALLOUT_BORDER)
        lbl = tk.Label(
            win, text="rolagem  " + text, bg=CALLOUT_BG, fg=CALLOUT_ACCENT, font=("Segoe UI", 10, "bold"), padx=10, pady=4,
        )
        lbl.pack(padx=1, pady=1)
        win.update_idletasks()
        w, h = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
        bounds = self._bounds_for(x, y)
        px, py = _clamp_to_bounds(x + 18, y + 16, w, h, bounds)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _exclude(win)
        return win

    def _make_key(self, it: dict[str, Any]):
        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        text = _pretty_keys(str(it.get("text", "")))
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#05070c")
        key = tk.Label(
            win, text=text, bg="#f4f6fb", fg="#0b0e14", font=("Segoe UI", 10, "bold"), padx=11, pady=5,
            highlightthickness=1, highlightbackground="#aeb7c8",
        )
        key.pack(padx=2, pady=3)
        win.update_idletasks()
        w, h = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
        bounds = self._bounds_for(x, y)
        px, py = _clamp_to_bounds(x + 20, y + 20, w, h, bounds)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _exclude(win)
        return win

    def _make_type_hud(self, it: dict[str, Any]):
        """Live typing capsule: reveals the text character by character while it is typed."""
        tk = self.tk
        from tkinter import font as tkfont

        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        raw = " ".join(str(it.get("text", "")).split())
        short = raw if len(raw) <= 56 else raw[:53].rstrip() + "…"
        label_txt = 'digitando: "' + short + '"'
        f = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        tmp = tk.Canvas(self.root, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        tid = tmp.create_text(0, 0, text=label_txt, font=f, anchor="nw", fill=CALLOUT_FG)
        bx = tmp.bbox(tid) or (0, 0, 200, 20)
        tw, th = max(80, bx[2] - bx[0]), max(18, bx[3] - bx[1])
        tmp.destroy()
        pad_x, pad_y = 14, 9
        dot_w = 14
        w, h = int(tw + pad_x * 2 + dot_w), int(th + pad_y * 2)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass
        win.configure(bg=TRANSPARENT_KEY)
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0, width=w, height=h)
        cv.pack(fill="both", expand=True)
        r = 13
        pts = [
            r, 1, w - r, 1, w - 1, 1, w - 1, r, w - 1, h - r, w - 1, h - 1,
            w - r, h - 1, r, h - 1, 1, h - 1, 1, h - r, 1, r, 1, 1,
        ]
        cv.create_polygon(pts, smooth=True, splinesteps=24, fill=CALLOUT_BG, outline=CALLOUT_BORDER, width=1)
        cv.create_oval(pad_x - 3, pad_y + th // 2 - 3, pad_x + 3, pad_y + th // 2 + 3, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT)
        text_item = cv.create_text(pad_x + dot_w, pad_y, text="", font=f, anchor="nw", fill=CALLOUT_FG)
        caret = cv.create_oval(0, 0, 0, 0, fill=CALLOUT_ACCENT, outline=CALLOUT_ACCENT, state="hidden")
        bounds = self._bounds_for(x, y)
        px, py = _clamp_to_bounds(x + 18, y + 24, w, h, bounds)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _exclude(win)
        n = len(label_txt)
        dur_ms = int(max(220, min(1800, n * 12)))
        t0 = time.monotonic()
        state = {"done": False}

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
                elapsed = (time.monotonic() - t0) * 1000.0
                k = n if elapsed >= dur_ms else max(1, int(n * elapsed / dur_ms))
                cv.itemconfigure(text_item, text=label_txt[:k])
                if k < n:
                    lx, ly, _, _ = cv.bbox(text_item)
                    cv.coords(caret, lx + 4, pad_y + th // 2 - 4, lx + 10, pad_y + th // 2 + 4)
                    cv.itemconfigure(caret, state="normal")
                    win.after(40, _tick)
                else:
                    cv.itemconfigure(caret, state="hidden")
                    state["done"] = True
            except Exception:
                pass

        _tick()
        return win
