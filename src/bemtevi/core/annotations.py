"""On-screen annotations: highlight boxes, arrows and anchored callout bubbles (Skydive-style).

`callout` bubbles are drawn on a transparent click-through overlay, anchored to a screen point
(with an arrow) or to an element rectangle, prefixed with a step number ("1.", "2.", ...).
Non-empty `show()` calls ADD to the current overlay; `clear()` removes everything and resets numbering.
"""

from __future__ import annotations

from typing import Any

from .winapi import IS_WINDOWS

TRANSPARENT_KEY = "#010203"
CALL_OUT_BG = "#38d66b"
CALL_OUT_FG = "#06210f"
BOX_COLOR = "#ffb000"
BOX_TEXT = "#201600"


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
        W, H = 190, 86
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
            # dark shadow + yellow label for readability on any background
            cv.create_text(hx + 33, hy + 41, text=label, anchor="w", fill="#151100", font=("Segoe UI", 10, "bold"))
            cv.create_text(hx + 32, hy + 40, text=label, anchor="w", fill="#FFD60A", font=("Segoe UI", 10, "bold"))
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
        """Anchored green speech bubble with an arrow pointing to (tx, ty)."""
        tk = self.tk
        from tkinter import font as tkfont

        text = str(it.get("text") or it.get("label") or "").strip()
        if not text:
            return None
        self.counter += 1
        text = f"{self.counter}. {text}"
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

        # Measure the wrapped text first on a temporary canvas.
        f = tkfont.Font(family="Segoe UI", size=11, weight="bold")
        wrap_px = 300
        tmp = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        tid = tmp.create_text(0, 0, text=text, font=f, width=wrap_px, anchor="nw", fill=CALL_OUT_FG)
        bx = tmp.bbox(tid) or (0, 0, 200, 20)
        tw, th = bx[2] - bx[0], bx[3] - bx[1]
        tmp.destroy()
        pad_x, pad_y = 14, 10
        bw, bh = tw + pad_x * 2, th + pad_y * 2
        gap = 30  # arrow length

        # Prefer above the target; fall back to below; clamp inside the monitor that contains the target
        # (the bubble's arrow still points at the target even if the bubble has to shift).
        bounds = _monitor_bounds_for_point(tx, ty, (sw, sh))
        bl, bt, above = _callout_layout(tx, ty, bw, bh, bounds, gap)
        # Arrow origin at nearest horizontal edge of bubble, clamped inside it.
        ax = max(bl + 18, min(tx, bl + bw - 18))
        ay = bt + bh if above else bt

        margin = 8
        origin_x = min(bl, tx - 10) - margin
        origin_y = min(bt, ty - 10) - margin - (26 if above else 0)
        cw = max(bl + bw, tx + 14) - origin_x + margin
        ch = max(bt + bh, ty + 14) - origin_y + margin
        win.geometry(f"{cw}x{ch}+{origin_x}+{origin_y}")
        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)

        def P(x: float, y: float) -> tuple[float, float]:
            return (x - origin_x, y - origin_y)

        # Arrow (triangle) + target ring.
        base_y = ay + (-2 if above else 2)
        a1, a2, a3 = P(ax - 11, base_y), P(ax + 11, base_y), P(tx, ty)
        cv.create_polygon(a1, a2, a3, fill=CALL_OUT_BG, outline=CALL_OUT_BG)
        cx, cy = P(tx, ty)
        cv.create_oval(cx - 9, cy - 9, cx + 9, cy + 9, outline=CALL_OUT_BG, width=3)
        cv.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=CALL_OUT_BG, outline=CALL_OUT_BG)
        # Rounded bubble.
        x0, y0 = P(bl, bt)
        x1, y1 = P(bl + bw, bt + bh)
        r = 14
        pts = [
            x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
        ]
        cv.create_polygon(pts, smooth=True, splinesteps=24, fill=CALL_OUT_BG, outline=CALL_OUT_BG)
        cv.create_text(x0 + pad_x, y0 + pad_y, text=text, font=f, width=wrap_px, anchor="nw", fill=CALL_OUT_FG)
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
        """AI-cursor halo: pulsing amber reticle around the point the agent is about to act on."""
        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        color = str(it.get("color", "#ffd166"))
        size = 92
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
        state = {"i": 0}

        def _draw(r: int, width: int) -> None:
            cv.delete("all")
            cv.create_oval(c - r, c - r, c + r, c + r, outline=color, width=width)
            cv.create_oval(c - 4, c - 4, c + 4, c + 4, fill=color, outline=color)
            cv.create_line(c - r - 9, c, c - r + 3, c, fill=color, width=2)
            cv.create_line(c + r - 3, c, c + r + 9, c, fill=color, width=2)
            cv.create_line(c, c - r - 9, c, c - r + 3, fill=color, width=2)
            cv.create_line(c, c + r - 3, c, c + r + 9, fill=color, width=2)

        def _tick() -> None:
            try:
                if not win.winfo_exists():
                    return
                state["i"] += 1
                _draw(25 if state["i"] % 2 == 0 else 20, 3)
                win.after(170, _tick)
            except Exception:
                pass

        _draw(22, 3)
        _exclude(win)
        try:
            win.after(170, _tick)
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
        win.configure(bg=BOX_COLOR)
        lbl = tk.Label(
            win, text="rolagem  " + text, bg="#111318", fg="#ffe08a", font=("Segoe UI", 10, "bold"), padx=9, pady=4,
        )
        lbl.pack(padx=2, pady=2)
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
        win.configure(bg=BOX_COLOR)
        key = tk.Label(
            win, text=text, bg="#f2f4f8", fg="#101318", font=("Segoe UI", 10, "bold"), padx=10, pady=4,
        )
        key.pack(padx=2, pady=2)
        win.update_idletasks()
        w, h = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
        bounds = self._bounds_for(x, y)
        px, py = _clamp_to_bounds(x + 20, y + 20, w, h, bounds)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _exclude(win)
        return win

    def _make_type_hud(self, it: dict[str, Any]):
        tk = self.tk
        x, y = int(it.get("x", 0)), int(it.get("y", 0))
        raw = str(it.get("text", ""))
        short = raw if len(raw) <= 32 else raw[:30] + "…"
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#38d66b")
        lbl = tk.Label(
            win, text='digitando: "' + short + '"', bg="#111318", fg="#d9ffe6",
            font=("Segoe UI", 10, "bold"), padx=9, pady=4,
        )
        lbl.pack(padx=2, pady=2)
        win.update_idletasks()
        w, h = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
        bounds = self._bounds_for(x, y)
        px, py = _clamp_to_bounds(x + 18, y + 22, w, h, bounds)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _exclude(win)
        return win
