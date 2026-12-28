"""Skydive-style on-screen layers: typewriter response caption + top-center presence orb.

Both layers are owned by the floating app but are independent topmost, click-through and
capture-excluded windows (they stay visible even when the bar is hidden, mirroring Skydive's
always-on "response window" and top-center orb):

* ``CaptionOverlay`` streams the agent's text into a dark rounded bubble pinned top-center,
  revealing it with a typewriter rhythm and a caret dot, growing line by line (single instance,
  never duplicated), then fading out after a reading-time dwell.
* ``PresenceOrb`` is a small breathing orb + "bemtevi" label + state dot pinned at the top-center
  while the agent is working/listening/paused/confirming.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import speed as speed_mod

KEY = "#010203"
CAPTION_BG = "#0b0e14"
CAPTION_BORDER = "#2b3345"
CAPTION_FG = "#f4f6fb"
CAPTION_PAD_X = 16
CAPTION_PAD_Y = 11
CAPTION_MAX_W = 460
CAPTION_MIN_W = 240
CAPTION_MAX_SCALE_W = 1100
CAPTION_FONT_PX = 15
CAPTION_MIN_FONT_PX = 11
CAPTION_MAX_FONT_PX = 28
CAPTION_LINE_H = 21
CAPTION_RADIUS = 14
CAPTION_TOP_OFFSET = 74
CAPTION_AUTOFIT_MARGIN_X = 12
CAPTION_AUTOFIT_MARGIN_BOTTOM = 12
CAPTION_GRIP_ROOM = 30
CAPTION_CARET_ROOM = 12
CAPTION_LINE_FACTOR = 1.34
ORB_SIZE = 46
ORB_LABEL_H = 24


def clamp_caption_style(width: float, font_px: float) -> tuple[int, int]:
    """Clamp the user-resizable caption width (px) and font size (px)."""
    try:
        w = int(round(float(width)))
    except Exception:
        w = CAPTION_MAX_W
    try:
        f = int(round(float(font_px)))
    except Exception:
        f = CAPTION_FONT_PX
    return max(CAPTION_MIN_W, min(CAPTION_MAX_SCALE_W, w)), max(CAPTION_MIN_FONT_PX, min(CAPTION_MAX_FONT_PX, f))


# ---------------------------------------------------------------------------
# Pure helpers (unit-testable without Tk)
# ---------------------------------------------------------------------------

def dwell_seconds(text: str, *, minimum: float = 4.2, maximum: float = 12.0) -> float:
    """How long a finished caption stays on screen (more text => longer reading time)."""
    n = len(" ".join(str(text or "").split()))
    return max(minimum, min(maximum, 3.6 + n * 0.034))


def wrap_lines(text: str, measure: Callable[[str], float], max_width: float) -> list[str]:
    """Greedy word-wrap using a pixel measure callable. Keeps explicit newlines and splits long words."""
    out: list[str] = []
    max_w = max(40.0, float(max_width))
    for para in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        words = para.split(" ")
        cur = ""
        for word in words:
            if word == "":
                if not cur:
                    continue
                continue
            cand = word if not cur else cur + " " + word
            if measure(cand) <= max_w:
                cur = cand
                continue
            if cur:
                out.append(cur)
                cur = ""
            # A single word longer than max_width: hard-split by binary search.
            while measure(word) > max_w and len(word) > 1:
                lo, hi = 1, len(word)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if measure(word[:mid]) <= max_w:
                        lo = mid
                    else:
                        hi = mid - 1
                out.append(word[:lo])
                word = word[lo:]
            cur = word
        out.append(cur)
    return out or [""]


def tail_lines(lines: list[str], max_lines: int) -> list[str]:
    """Keep the newest ``max_lines`` lines (the caption grows then scrolls its oldest line out)."""
    if max_lines <= 0:
        return list(lines)
    return list(lines[-max_lines:]) if len(lines) > max_lines else list(lines)


@dataclass(frozen=True)
class CaptionLayout:
    """How a caption should be laid out for the current text and free screen area."""

    font_px: int
    width: int
    wrap_w: float
    lines: tuple[str, ...]
    line_h: int
    big: bool = False
    clipped: bool = False


def fit_caption_layout(
    text: str,
    measure_at: Callable[[int, str], float],
    line_h_at: Callable[[int], int],
    *,
    base_font_px: int,
    base_width: int,
    base_max_lines: int,
    avail_w: int,
    avail_h: int,
    min_font_px: int = CAPTION_MIN_FONT_PX,
    max_font_px: int = CAPTION_MAX_FONT_PX,
    pad_x: int = CAPTION_PAD_X,
    pad_y: int = CAPTION_PAD_Y,
    pad_right: int = CAPTION_GRIP_ROOM,
    caret_room: int = CAPTION_CARET_ROOM,
    wrap_fn: Callable[[int, str, float], list[str]] | None = None,
) -> CaptionLayout:
    """Fit a caption on screen without cutting big answers to a few lines.

    - Short texts keep the user's style (same width/font/line budget).
    - Bigger texts first spread wider (up to ``avail_w``) keeping the font, then grow taller up
      to ``avail_h``, and only shrink the font if still too tall. Multi-line lists keep a snug
      width instead of stretching a short line across the whole monitor.
    - If even the smallest readable font doesn't fit, ``clipped`` is True and the caller shows
      the tail that fits.
    """
    room = float(pad_x + pad_right + caret_room)
    font0 = max(int(min_font_px), min(int(max_font_px), int(base_font_px)))
    avail_w = max(160, int(avail_w))
    avail_h = max(40, int(avail_h))
    base_w = max(120, min(int(base_width), avail_w))
    min_font = int(min_font_px)

    def wrap(font: int, outer_w: int) -> list[str]:
        limit = max(48.0, float(outer_w) - room)
        if wrap_fn is not None:
            return wrap_fn(font, text, limit)
        return wrap_lines(text, lambda s: measure_at(font, s), limit)

    def make(font: int, outer_w: int, lines: list[str], *, big: bool, clipped: bool = False) -> CaptionLayout:
        return CaptionLayout(
            font_px=int(font),
            width=int(outer_w),
            wrap_w=max(48.0, float(outer_w) - room),
            lines=tuple(lines),
            line_h=int(line_h_at(font)),
            big=big,
            clipped=clipped,
        )

    def height(lines: list[str], font: int) -> int:
        return len(lines) * int(line_h_at(font)) + 2 * pad_y

    def content_width(font: int, lines: list[str]) -> int:
        widest = max((measure_at(font, ln) for ln in lines), default=0.0)
        return int(max(120, min(avail_w, max(base_w, int(widest + room + 0.999)))))

    base_lines = wrap(font0, base_w)
    if base_max_lines <= 0 or len(base_lines) <= base_max_lines:
        return make(font0, base_w, base_lines, big=False)

    # 1) Same font, spread wider until the text fits the preferred line count.
    wide_lines = wrap(font0, avail_w)
    if len(wide_lines) <= base_max_lines:
        lo, hi = base_w, avail_w
        best = wide_lines
        while lo < hi:
            mid = (lo + hi) // 2
            candidate = wrap(font0, mid)
            if len(candidate) <= base_max_lines:
                hi, best = mid, candidate
            else:
                lo = mid + 1
        return make(font0, hi, best, big=True)

    # 2) Use the full available width and let the bubble grow taller.
    if height(wide_lines, font0) <= avail_h:
        width = content_width(font0, wide_lines)
        lines = wide_lines if width >= avail_w else wrap(font0, width)
        if height(lines, font0) <= avail_h:
            return make(font0, width, lines, big=True)

    # 3) Shrink the font (at full width) until the whole text fits the screen height.
    for font in range(font0 - 1, min_font - 1, -1):
        lines = wrap(font, avail_w)
        if height(lines, font) <= avail_h:
            width = content_width(font, lines)
            snug = lines if width >= avail_w else wrap(font, width)
            if height(snug, font) > avail_h:
                width, snug = avail_w, lines
            return make(font, width, snug, big=True)

    # 4) Even the smallest readable font is too tall: show the newest lines that fit.
    return make(min_font, avail_w, wrap(min_font, avail_w), big=True, clipped=True)


class TypewriterBuffer:
    """Incremental revealed/target text buffer with adaptive speed.

    Streaming deltas keep the base pace (~85 cps, readable like Skydive's typing captions) while a
    big backlog (a complete answer arriving at once) catches up fast so it never lags behind.
    """

    def __init__(self, cps: float = 100.0, catchup_cps: float = 1400.0):
        self.cps = max(10.0, float(cps))
        self.catchup_cps = max(self.cps, float(catchup_cps))
        self.target = ""
        self.shown = 0
        self._carry = 0.0

    def reset(self) -> None:
        self.target = ""
        self.shown = 0
        self._carry = 0.0

    def set_text(self, text: str) -> None:
        self.target = str(text or "")
        self.shown = 0
        self._carry = 0.0

    def append(self, chunk: str, *, newline: bool = False) -> None:
        if newline and self.target and not self.target.endswith("\n"):
            self.target += "\n"
        self.target += str(chunk or "")
        # Bound memory on long answers: keep the most recent part; preserve the shown counter.
        if len(self.target) > 4000:
            cut = len(self.target) - 3000
            self.target = self.target[cut:]
            self.shown = max(0, self.shown - cut)

    @property
    def revealed(self) -> str:
        return self.target[: self.shown]

    @property
    def done(self) -> bool:
        return self.shown >= len(self.target)

    @property
    def backlog(self) -> int:
        return max(0, len(self.target) - self.shown)

    def advance(self, dt_s: float) -> int:
        """Reveal characters for the elapsed time. Returns how many characters were revealed."""
        backlog = self.backlog
        if backlog <= 0:
            return 0
        dt = max(0.0, min(0.25, float(dt_s)))
        if backlog > 160:
            rate = self.catchup_cps
        elif backlog > 48:
            rate = max(self.cps, min(self.catchup_cps, 360.0))
        else:
            rate = self.cps
        self._carry += rate * dt
        n = int(self._carry)
        self._carry -= n
        if n <= 0 and dt >= 0.03 and backlog > 0:
            n = 1  # always make visible progress each tick while something is pending
        n = min(backlog, max(0, n))
        self.shown += n
        return n


def _pil_font(size: int, bold: bool = False):
    from PIL import ImageFont

    names = (
        ("C:/Windows/Fonts/seguisb.ttf", "C:/Windows/Fonts/segoeuib.ttf")
        if bold else ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/seguisb.ttf")
    )
    for path in names:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except Exception:
        return ImageFont.load_default()


def bubble_surface(width: int, height: int, *, fill: str = CAPTION_BG, outline: str = CAPTION_BORDER,
                   radius: int = CAPTION_RADIUS, grip: bool = True) -> Any:
    """Antialiased rounded bubble RGB image on the transparent key color (for Tk -transparentcolor)."""
    from PIL import Image, ImageDraw

    w, h = max(16, int(width)), max(16, int(height))
    ss = 3 if max(w, h) <= 900 else 2
    W, H = w * ss, h * ss
    img = Image.new("RGB", (W, H), KEY)
    d = ImageDraw.Draw(img)
    r = max(2, int(radius)) * ss
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=r, fill=fill, outline=outline, width=ss)
    # faint inner top highlight for depth (1 logical px, kept inside the border)
    hi = "#1a2030" if fill.lower() != "#ffffff" else "#ffffff"
    try:
        d.arc((ss * 2, ss * 2, W - 1 - ss * 2, H - 1 - ss * 2), start=200, end=340, fill=hi, width=ss)
    except Exception:
        pass
    if grip and w >= 70 and h >= 34:
        # tiny diagonal resize grip at the bottom-right corner
        gc = "#77839a"
        gr = max(1, int(1.6 * ss))
        for ox, oy in ((21, 9), (15, 15), (9, 21)):
            cx, cy = W - ox * ss, H - oy * ss
            d.ellipse((cx - gr, cy - gr, cx + gr, cy + gr), fill=gc)
    return img.resize((w, h), Image.Resampling.LANCZOS)


def orb_frame(size: int, pal: dict[str, str], phase: float = 0.0, state: str = "working", bg: str = KEY) -> Any:
    """Breathing orb image (transparent key or a matching bar background). ``phase`` in [0,1)."""
    import math

    from PIL import Image, ImageDraw

    s = max(24, int(size))
    ss = 3
    S = s * ss
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    c = S / 2.0
    pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * float(phase))
    accent = str(pal.get("ACCENT", "#ffb000") or "#ffb000")
    if state == "confirm":
        accent = "#ffffff"
    elif state == "paused":
        accent = str(pal.get("MUTED", "#6d788e") or "#6d788e")
    elif state == "listening":
        accent = "#ff7a45"
    elif state == "ok":
        accent = str(pal.get("OK", "#5ad67d") or "#5ad67d")
    elif state == "error":
        accent = str(pal.get("ERR", "#ff6b6b") or "#ff6b6b")

    def rgb(hex_color: str) -> tuple[int, int, int]:
        h = hex_color.lstrip("#")
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    def mixc(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
        t = max(0.0, min(1.0, t))
        return round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t)

    base = rgb(accent)
    if state == "idle":
        # calmer, slightly desaturated amber while resting so "working" pops
        base = mixc(base, (134, 128, 118), 0.34)
    deep = mixc(base, (12, 14, 20), 0.72)
    mid = mixc(base, (255, 255, 255), 0.18)
    bright = mixc(base, (255, 253, 240), 0.72)
    # soft outer ring (breathing)
    r_glow = S * (0.43 + 0.025 * pulse)
    d.ellipse((c - r_glow, c - r_glow, c + r_glow, c + r_glow), fill=deep)
    r_outer = S * (0.355 + 0.012 * pulse)
    d.ellipse((c - r_outer, c - r_outer, c + r_outer, c + r_outer), fill=base)
    # radial glossy sphere
    r_body = S * 0.30
    for i in range(18):
        t = i / 17.0
        rr = r_body * (1.0 - 0.78 * t)
        cx = c - S * 0.035 * t
        cy = c - S * 0.045 * t
        col = mixc(base if t < 0.35 else mid, bright, 0.10 + 0.78 * t)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=col)
    # specular highlight
    hr = S * 0.06
    hx, hy = c - S * 0.085, c - S * 0.095
    d.ellipse((hx - hr, hy - hr * 0.72, hx + hr, hy + hr * 0.72), fill="#fffdf5")
    return img.resize((s, s), Image.Resampling.LANCZOS)


def orb_badge_frame(size: int, pal: dict[str, str], phase: float = 0.0, state: str = "working", bg: str = "#04060a") -> Any:
    """The same bird as the taskbar, with a subtle state ring on the transparent key."""
    import math

    from PIL import Image, ImageDraw

    from ..bar_ui import app_icon, mix

    s = max(24, int(size))
    rim = {
        "confirm": pal["WARN"], "paused": pal["MUTED"], "listening": "#ff7a45",
        "ok": pal["OK"], "error": pal["ERR"],
    }.get(state, pal["ACCENT"])
    pulse = 0.5 - 0.5 * math.cos(2 * math.pi * float(phase))
    side = s * 3
    img = Image.new("RGB", (side, side), bg)
    pen = ImageDraw.Draw(img)
    pen.ellipse((3, 3, side-4, side-4), fill=pal["BAR"],
                outline=mix(rim, pal["BAR"], 0.03 + 0.24 * pulse), width=4 + round(2 * pulse))
    mark = app_icon(round(side * 0.86), pal)
    margin = (side - mark.width) // 2
    img.paste(mark, (margin, margin), mark)
    return img.resize((s, s), Image.Resampling.LANCZOS)


def _exclude_capture_only(win) -> None:
    """Keep a layer out of captures but interactive (mouse drag/wheel for the resizable caption)."""
    import os

    try:
        import sys

        if sys.platform != "win32" or os.environ.get("BEMTEVI_CAPTURE_DEBUG"):
            return
        import ctypes

        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        # WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED (no WS_EX_TRANSPARENT: mouse events work)
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
        ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x80 | 0x08000000 | 0x80000)
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Tk layers
# ---------------------------------------------------------------------------

class CaptionOverlay:
    """Single persistent on-screen response bubble (typewriter text + caret)."""

    def __init__(self, root, tk, *, cfg: Any = None, bounds_fn: Callable[[], tuple[int, int, int, int]] | None = None,
                 anchor_fn: Callable[[], tuple[int, int] | None] | None = None):
        self.root = root
        self.tk = tk
        self.cfg = cfg
        self.bounds_fn = bounds_fn
        self.anchor_fn = anchor_fn
        self.win = None
        self.cv = None
        self._bg_item = None
        self._text_item = None
        self._caret_item = None
        self._bg_key: tuple[int, int] | None = None
        self._photo = None
        self._base_cps = self._cfg_float("popup.caption_cps", 100.0)
        self._base_catchup = self._cfg_float("popup.caption_catchup_cps", 1400.0)
        prof = speed_mod.resolve(self.cfg)
        self._buf = TypewriterBuffer(
            cps=self._base_cps * prof.caption_scale,
            catchup_cps=self._base_catchup * prof.catchup_scale,
        )
        self._max_lines = max(1, int(self._cfg_float("popup.caption_max_lines", 4)))
        self._width, self._font_px = clamp_caption_style(
            self._cfg_float("popup.caption_width", CAPTION_MAX_W),
            self._cfg_float("popup.caption_font_px", CAPTION_FONT_PX),
        )
        self._max_width = self._width
        # A custom width (or a width drag) makes the bubble full-width instead of shrink-wrapped.
        self._full_width = int(self._width) != CAPTION_MAX_W
        self._hover = False
        self._cps = self._cfg_float("popup.caption_cps", 100.0) * prof.caption_scale
        self._resize: dict[str, Any] | None = None
        self._save_job = None
        self._target_for_size = ""
        self._visible = False
        self._alpha = 0.0
        self._fade_to = 0.0
        self._fade_at = 0.0
        self._tick_job = None
        self._last_tick = 0.0
        self._last_change = 0.0
        self._finished = True
        self._done_at = 0.0
        self._caret_on = True
        self._shown_lines: list[str] = [""]
        self._destroyed = False
        self._dirty = True
        self._top_offset = int(self._cfg_float("popup.caption_top", CAPTION_TOP_OFFSET))
        self._font = self._make_font()
        self._fonts: dict[int, Any] = {int(self._font_px): self._font}
        self._word_cache: dict[tuple[int, str], float] = {}
        self._space_cache: dict[int, float] = {}
        self._fit: CaptionLayout | None = None
        self._fit_key: tuple[Any, ...] | None = None
        self._layout_wrap_w = float(self._width)
        self._layout_line_h = CAPTION_LINE_H
        self._layout_font = self._font

    def _make_font(self, px: int | None = None):
        try:
            from tkinter import font as tkfont

            size = -int(self._font_px if px is None else px)
            return tkfont.Font(root=self.root, family="Segoe UI", size=size, weight="bold")
        except Exception:
            return None

    def _font_for(self, px: int):
        """Cached Tk font for a pixel size (autofit shrinks the font for very long answers)."""
        px = int(px)
        fonts = getattr(self, "_fonts", None)
        if fonts is None:
            fonts = self._fonts = {}
        if px in fonts:
            return fonts[px]
        if px == int(getattr(self, "_font_px", px)):
            font = getattr(self, "_font", None) or self._make_font(px)
        else:
            font = self._make_font(px)
        fonts[px] = font
        return font

    def _measure_at(self, px: int, text: str) -> float:
        font = self._font_for(px)
        if font is not None:
            try:
                return float(font.measure(text))
            except Exception:
                pass
        return len(text) * float(px) * 0.56

    def _line_h_at(self, px: int) -> int:
        font = self._font_for(px)
        if font is not None:
            try:
                return int(font.metrics("linespace"))
            except Exception:
                pass
        return int(round(float(px) * CAPTION_LINE_FACTOR))

    def _word_w(self, px: int, word: str) -> float:
        key = (int(px), word)
        cache = getattr(self, "_word_cache", None)
        if cache is None:
            cache = self._word_cache = {}
        w = cache.get(key)
        if w is None:
            w = self._measure_at(px, word)
            if len(cache) >= 24000:
                cache.clear()
            cache[key] = w
        return w

    def _wrap_cached(self, px: int, text: str, wrap_w: float) -> list[str]:
        """Word-wrap with cached per-word widths: one Tk measure per unique word, so redraws stay fast."""
        px = int(px)
        max_w = max(40.0, float(wrap_w))
        spaces = getattr(self, "_space_cache", None)
        if spaces is None:
            spaces = self._space_cache = {}
        space = spaces.get(px)
        if space is None:
            space = self._measure_at(px, " ")
            spaces[px] = space
        out: list[str] = []
        src = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        for para in src.split("\n"):
            cur = ""
            cur_w = 0.0
            for word in para.split(" "):
                if not word:
                    continue
                ww = self._word_w(px, word)
                if cur:
                    cand_w = cur_w + space + ww
                    if cand_w <= max_w:
                        cur += " " + word
                        cur_w = cand_w
                        continue
                    out.append(cur)
                    cur, cur_w = "", 0.0
                if ww <= max_w:
                    cur, cur_w = word, ww
                    continue
                # A single word longer than the line: hard-split with exact prefix widths.
                rest = word
                while len(rest) > 1 and self._measure_at(px, rest) > max_w:
                    lo, hi = 1, len(rest)
                    while lo < hi:
                        mid = (lo + hi + 1) // 2
                        if self._measure_at(px, rest[:mid]) <= max_w:
                            lo = mid
                        else:
                            hi = mid - 1
                    out.append(rest[:lo])
                    rest = rest[lo:]
                if rest:
                    cur, cur_w = rest, self._measure_at(px, rest)
            out.append(cur)
        return out or [""]

    def _reset_fit(self) -> None:
        self._fit = None
        self._fit_key = None

    def _cfg_bool(self, path: str, default: bool) -> bool:
        try:
            if self.cfg is None:
                return default
            val = self.cfg.get(path, default)
            if isinstance(val, str):
                return val.strip().lower() not in ("0", "false", "no", "off", "")
            return bool(val)
        except Exception:
            return default

    def reload_speed(self) -> None:
        """Apply the current speed profile to the typewriter without recreating the bubble."""
        prof = speed_mod.resolve(self.cfg)
        cps = max(10.0, self._base_cps * prof.caption_scale)
        cap = max(cps, self._base_catchup * prof.catchup_scale)
        self._buf.cps = cps
        self._buf.catchup_cps = cap
        self._cps = cps

    def _save_style(self, *, immediate: bool = True) -> None:
        self._max_width = int(self._width)
        if immediate and self.cfg is not None:
            try:
                self.cfg.set("popup.caption_width", int(self._width))
                self.cfg.set("popup.caption_font_px", int(self._font_px))
                self.cfg.save()
            except Exception:
                pass

    def _schedule_save_style(self) -> None:
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        try:
            self._save_job = self.root.after(600, lambda: (self._save_job and self._save_style(immediate=True)))
        except Exception:
            self._save_job = None

    # -- interactive resize (drag the corner grip or mouse-wheel to scale text) -------------
    def _grip_hit(self, x: int, y: int) -> bool:
        if self.win is None:
            return False
        try:
            w = int(self.win.winfo_width())
            h = int(self.win.winfo_height())
        except Exception:
            return False
        return x >= w - 32 and y >= h - 24

    def _on_motion(self, event) -> None:
        try:
            self.cv.configure(cursor="size_nwse" if self._grip_hit(int(event.x), int(event.y)) else "arrow")
        except Exception:
            pass

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        if self._visible and self._fade_to < 1.0 and self._buf.target.strip():
            # reading/grabbing the bubble keeps it on screen instead of fading away
            self._fade_to = 1.0
            self._fade_at = time.monotonic()
            self._schedule_tick()

    def _on_leave(self, _event=None) -> None:
        self._hover = False

    def _bubble_size(self) -> tuple[int, int]:
        try:
            if self.win is not None:
                w, h = int(self.win.winfo_width()), int(self.win.winfo_height())
                if w > 20 and h > 14:
                    return w, h
        except Exception:
            pass
        return int(self._width), 40

    def _on_press(self, event) -> None:
        if self._grip_hit(int(event.x), int(event.y)):
            bw, _bh = self._bubble_size()
            self._resize = {
                "x": int(event.x_root), "y": int(event.y_root),
                "w": max(CAPTION_MIN_W, min(CAPTION_MAX_SCALE_W, bw)),
                "px": int(self._font_px), "moved": False,
            }

    def _on_drag(self, event) -> None:
        r = self._resize
        if not r:
            return
        dx = int(event.x_root) - int(r["x"])
        dy = int(event.y_root) - int(r["y"])
        if not r.get("moved"):
            if abs(dx) < 2 and abs(dy) < 2:
                return
            r["moved"] = True
        # The bubble is centered, so a right-edge drag grows width by 2*dx; vertical drag scales the font.
        new_w, new_px = clamp_caption_style(r["w"] + dx * 2, r["px"] + dy / 9.0)
        if new_w != self._width or new_px != self._font_px or not self._full_width:
            self._width, self._font_px = new_w, new_px
            self._max_width = new_w
            self._full_width = True
            if new_px != getattr(self, "_last_font_px", self._font_px):
                self._font = self._make_font()
            self._fonts[int(self._font_px)] = self._font
            self._reset_fit()
            self._dirty = True
            try:
                self._redraw()
            except Exception:
                pass
            self._schedule_tick()

    def _on_release(self, _event) -> None:
        r = self._resize
        self._resize = None
        if r and r.get("moved"):
            self._last_font_px = self._font_px
            self._save_style(immediate=True)

    def _on_wheel(self, event):
        delta = 1 if int(getattr(event, "delta", 0) or 0) > 0 else -1
        _new_w, new_px = clamp_caption_style(self._width, self._font_px + delta)
        if new_px != self._font_px:
            self._font_px = new_px
            self._font = self._make_font()
            self._fonts[int(self._font_px)] = self._font
            self._last_font_px = new_px
            self._reset_fit()
            self._dirty = True
            try:
                self._redraw()
            except Exception:
                pass
            self._schedule_tick()
            self._schedule_save_style()
        return "break"

    def _cfg_float(self, path: str, default: float) -> float:
        try:
            return float(self.cfg.get(path, default)) if self.cfg is not None else float(default)
        except Exception:
            return float(default)

    def _measure(self, text: str) -> float:
        if self._font is not None:
            try:
                return float(self._font.measure(text))
            except Exception:
                pass
        return len(text) * 7.2

    def _line_h(self) -> int:
        if self._font is not None:
            try:
                return int(self._font.metrics("linespace"))
            except Exception:
                pass
        return CAPTION_LINE_H

    def _bounds(self) -> tuple[int, int, int, int]:
        if self.bounds_fn is not None:
            try:
                b = self.bounds_fn()
                if b and len(b) == 4:
                    return int(b[0]), int(b[1]), int(b[2]), int(b[3])
            except Exception:
                pass
        try:
            return 0, 0, int(self.root.winfo_screenwidth()), int(self.root.winfo_screenheight())
        except Exception:
            return 0, 0, 1920, 1080

    def _ensure_win(self) -> None:
        if self.win is not None and not self._destroyed:
            try:
                if self.win.winfo_exists():
                    return
            except Exception:
                pass
        tk = self.tk
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", KEY)
        except Exception:
            pass
        try:
            win.attributes("-alpha", 0.01)
        except Exception:
            pass
        win.configure(bg=KEY)
        cv = tk.Canvas(win, bg=KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        self.win, self.cv = win, cv
        self._bg_item = None
        self._text_item = None
        self._caret_item = None
        self._bg_key = None
        self._alpha = 0.0
        self._visible = False
        self._last_font_px = self._font_px
        try:
            cv.bind("<ButtonPress-1>", self._on_press)
            cv.bind("<B1-Motion>", self._on_drag)
            cv.bind("<ButtonRelease-1>", self._on_release)
            cv.bind("<Motion>", self._on_motion)
            cv.bind("<MouseWheel>", self._on_wheel)
            cv.bind("<Enter>", self._on_enter)
            cv.bind("<Leave>", self._on_leave)
        except Exception:
            pass
        _exclude_capture_only(win)

    def _surface(self, w: int, h: int, pal: dict[str, str] | None = None):
        key = (w, h)
        if self._bg_key == key and self._photo is not None:
            return self._photo
        fill = CAPTION_BG
        outline = CAPTION_BORDER
        if pal:
            fill = CAPTION_BG if str(pal.get("BAR", "#11151f")).lower() != "#ffffff" else "#ffffff"
            outline = str(pal.get("BORDER", CAPTION_BORDER)) if fill != "#ffffff" else "#c4cfdd"
        from PIL import ImageTk

        img = bubble_surface(w, h, fill=fill, outline=outline, grip=True)
        photo = ImageTk.PhotoImage(img)
        self._photo = photo
        self._bg_key = key
        return photo

    def _place(self, w: int, h: int, *, big: bool = False) -> tuple[int, int]:
        ml, mt, mw, mh = self._bounds()
        anchor = None
        if not big and self.anchor_fn is not None:
            try:
                anchor = self.anchor_fn()
            except Exception:
                anchor = None
        if anchor is not None:
            # OpenAI-style: the response bubble hangs right under the movable mini chat pill.
            cx, top = int(anchor[0]), int(anchor[1])
            x = max(ml + 4, min(cx - w // 2, ml + mw - w - 4))
            y = max(mt + 4, min(top, mt + mh - h - 8))
            return int(x), int(y)
        x = ml + max(4, (mw - w) // 2)
        y = mt + self._top_offset
        if y + h > mt + mh - 8:
            y = max(mt + 8, mt + mh - h - 8)
        return int(x), int(y)

    def refresh_anchor(self) -> None:
        """Re-place the bubble (e.g. the mini chat pill was dragged or toggled)."""
        if self.win is None or not self._visible:
            return
        self._dirty = True
        try:
            self._redraw()
        except Exception:
            pass

    # -- public API -----------------------------------------------------------
    def begin(self) -> None:
        """Start a new agent turn: clear any previous response bubble."""
        self._buf.reset()
        self._target_for_size = ""
        self._finished = True
        self._shown_lines = [""]
        self._reset_fit()
        self._dirty = True
        self.fade_out()

    def append_stream(self, chunk: str) -> None:
        text = str(chunk or "")
        if not text:
            return
        was_empty = not self._buf.target.strip()
        self._buf.append(text)
        self._last_change = time.monotonic()
        self._finished = False
        if was_empty or not self._visible:
            self.show()
        self._dirty = True
        self._schedule_tick()

    def say(self, text: str, *, ttl_s: float | None = None) -> None:
        """Show a complete/standalone line (bemtevi ``say``); appends to the current bubble when fresh.

        Line breaks are preserved (normalizing extra spaces per line) so longer standalone answers
        with short bullets/paragraphs keep their shape when the caption spreads them on screen.
        """
        raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        t = "\n".join(" ".join(ln.split()) for ln in raw.split("\n")).strip()
        while "\n\n\n" in t:
            t = t.replace("\n\n\n", "\n\n")
        if not t:
            return
        now = time.monotonic()
        fresh = self._visible and (now - self._last_change) < 4.5 and self._buf.target.strip()
        if fresh:
            self._buf.append(t, newline=True)
            self._finished = False
        else:
            self._buf.set_text(t)
            self._finished = False
            self._reset_fit()
        self._last_change = now
        self.show()
        self._dirty = True
        self._schedule_tick()

    def finish(self, text: str | None = None, *, ttl_s: float | None = None) -> None:
        """Mark the current message finished (start dwell countdown)."""
        if text:
            t = str(text).strip()
            cur = self._buf.target.strip()
            if t and not cur:
                self._buf.set_text(t)
                self._reset_fit()
                self._dirty = True
                self.show()
        self._finished = True
        self._done_at = time.monotonic()
        self._last_change = self._done_at
        if self._visible:
            self._schedule_tick()

    def show(self) -> None:
        if self._destroyed:
            return
        self._ensure_win()
        self._visible = True
        self._fade_to = 1.0
        self._fade_at = time.monotonic()
        try:
            self.win.deiconify()
            self.win.lift()
        except Exception:
            pass

    def fade_out(self) -> None:
        if not self._visible:
            return
        self._fade_to = 0.0
        self._fade_at = time.monotonic()
        self._schedule_tick()

    def hide_now(self) -> None:
        self._fade_to = 0.0
        self._alpha = 0.0
        self._visible = False
        if self.win is not None:
            try:
                self.win.withdraw()
            except Exception:
                pass
        self._cancel_tick()

    def destroy(self) -> None:
        self._destroyed = True
        self._cancel_tick()
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None

    # -- ticker ----------------------------------------------------------------
    def _cancel_tick(self) -> None:
        job = self._tick_job
        self._tick_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _schedule_tick(self) -> None:
        if self._destroyed or self._tick_job is not None:
            return
        try:
            self._tick_job = self.root.after(33, self._tick)
        except Exception:
            self._tick_job = None

    def _apply_alpha(self) -> None:
        if self.win is None:
            return
        try:
            self.win.attributes("-alpha", max(0.0, min(1.0, float(self._alpha))))
        except Exception:
            pass

    def _tick(self) -> None:
        self._tick_job = None
        if self._destroyed:
            return
        now = time.monotonic()
        dt = 0.033 if self._last_tick <= 0 else max(0.001, min(0.25, now - self._last_tick))
        self._last_tick = now
        if not self._visible:
            return
        # fade
        if self._fade_at:
            step = dt / (0.14 if self._fade_to > self._alpha else 0.22)
            if self._fade_to > self._alpha:
                self._alpha = min(self._fade_to, self._alpha + step)
            else:
                self._alpha = max(self._fade_to, self._alpha - step)
            self._apply_alpha()
            if self._alpha <= 0.001 and self._fade_to <= 0.0:
                self._fade_at = 0.0
                self._visible = False
                try:
                    self.win.withdraw()
                except Exception:
                    pass
                return
            if abs(self._alpha - self._fade_to) < 0.01:
                self._fade_at = 0.0
        # typewriter
        if not self._buf.done:
            if self._buf.advance(dt) > 0:
                self._dirty = True
        # dwell / fade-out when finished
        if self._finished and self._buf.done:
            if self._done_at <= 0:
                self._done_at = now
            dwell_cfg = self._cfg_float("popup.caption_dwell_s", 0.0)
            dwell = dwell_cfg if dwell_cfg > 0 else dwell_seconds(self._buf.target) * speed_mod.resolve(self.cfg).dwell_scale
            if (
                now - self._done_at >= dwell and self._fade_to > 0
                and not getattr(self, "_hover", False) and self._resize is None
            ):
                self.fade_out()
        # caret blink (solid while typing, blinks briefly after done)
        if self._finished and self._buf.done:
            want = ((now - self._done_at) % 0.8) < 0.55
        else:
            want = True
        if want != self._caret_on:
            self._caret_on = want
            self._dirty = True
        if self._dirty:
            self._redraw()
        self._schedule_tick()

    def _redraw(self) -> None:
        self._dirty = False
        if self.win is None or self.cv is None:
            return
        try:
            if not self.win.winfo_exists():
                return
        except Exception:
            return
        revealed = self._buf.revealed
        target = self._buf.target
        caret_room = CAPTION_CARET_ROOM
        pad_right = CAPTION_GRIP_ROOM  # room for the resize grip dots
        ml, mt, mw, mh = self._bounds()
        avail_w = max(200, int(mw) - 2 * CAPTION_AUTOFIT_MARGIN_X)
        avail_h = max(80, int(mh) - int(self._top_offset) - CAPTION_AUTOFIT_MARGIN_BOTTOM)
        autofit = self._cfg_bool("popup.caption_autofit", True)
        layout: CaptionLayout | None = None
        if autofit:
            key = (int(self._font_px), int(self._width), int(self._max_lines), avail_w, avail_h)
            if getattr(self, "_fit_key", None) != key:
                self._fit = None
                self._fit_key = key
            layout = getattr(self, "_fit", None)
            need_fit = layout is None and bool(target)
            if layout is not None and target:
                if layout.big:
                    probe = self._wrap_cached(layout.font_px, target, layout.wrap_w)
                    if not layout.clipped and len(probe) * layout.line_h + 2 * CAPTION_PAD_Y > avail_h:
                        need_fit = True
                else:
                    probe = self._wrap_cached(layout.font_px, target, layout.wrap_w)
                    if self._max_lines > 0 and len(probe) > self._max_lines:
                        need_fit = True
            if need_fit:
                layout = fit_caption_layout(
                    target, self._measure_at, self._line_h_at,
                    base_font_px=self._font_px, base_width=self._width, base_max_lines=self._max_lines,
                    avail_w=avail_w, avail_h=avail_h, pad_right=pad_right, caret_room=caret_room,
                    wrap_fn=self._wrap_cached,
                )
                self._fit = layout
        big = bool(layout is not None and layout.big)
        if big:
            fpx = int(layout.font_px)
            active_font = self._font_for(fpx)
            wrap_w = float(layout.wrap_w)
            w = max(120, min(int(layout.width), avail_w))

            def measure(s: str, _px: int = fpx) -> float:
                return self._measure_at(_px, s)

            shown_lines_all = self._wrap_cached(fpx, revealed, wrap_w)
            max_fit_lines = max(1, (avail_h - 2 * CAPTION_PAD_Y) // max(1, int(layout.line_h)))
            shown = tail_lines(shown_lines_all, max_fit_lines)
            full_lines_all = self._wrap_cached(fpx, target, wrap_w)
            lh = int(layout.line_h)
        else:
            active_font = self._font
            if getattr(self, "_full_width", False):
                # User-sized bubble: fixed width, wrap inside the padding.
                wrap_w = max(120.0, float(self._width - CAPTION_PAD_X - pad_right - caret_room))
                w = int(self._width)
            else:
                wrap_w = float(self._max_width)
                w = 0
            shown_lines_all = wrap_lines(revealed, self._measure, wrap_w)
            shown = tail_lines(shown_lines_all, self._max_lines)
            full_lines_all = wrap_lines(target, self._measure, wrap_w)
            if not w:
                # Shrink-wrap: width follows the full target's wrapped lines so it stays stable while typing.
                widest = max((self._measure(ln) for ln in full_lines_all), default=0.0)
                content_w = min(float(self._max_width), max(40.0, widest))
                w = int(round(content_w + CAPTION_PAD_X + pad_right + caret_room))
            lh = self._line_h()
            measure = self._measure
        h = int(len(shown) * lh + CAPTION_PAD_Y * 2)
        pal = getattr(self.root, "_bemtevi_pal", None)
        photo = self._surface(w, h, pal)
        x, y = self._place(w, h, big=big)
        try:
            if self._bg_item is None or self.cv is None:
                self.cv.delete("all")
                self._bg_item = self.cv.create_image(0, 0, anchor="nw", image=photo)
                self._text_item = self.cv.create_text(
                    CAPTION_PAD_X, CAPTION_PAD_Y, anchor="nw", text="", font=active_font, fill=CAPTION_FG, justify="left",
                )
                self._caret_item = self.cv.create_oval(0, 0, 0, 0, fill="#ffffff", outline="#ffffff", state="hidden")
            else:
                self.cv.itemconfigure(self._bg_item, image=photo)
            txt = "\n".join(shown)
            self.cv.itemconfigure(self._text_item, text=txt, font=active_font)
            self.cv.coords(self._text_item, CAPTION_PAD_X, CAPTION_PAD_Y)
            if self._caret_on and shown:
                last = shown[-1]
                cx = CAPTION_PAD_X + measure(last) + 6
                cy = CAPTION_PAD_Y + (len(shown) - 1) * lh + lh / 2.0
                self.cv.coords(self._caret_item, cx - 3, cy - 3, cx + 3, cy + 3)
                self.cv.itemconfigure(self._caret_item, state="normal")
            else:
                self.cv.itemconfigure(self._caret_item, state="hidden")
            self.win.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass


class PresenceOrb:
    """Top-center breathing orb + 'bemtevi' label + state dot (Skydive-like agent presence)."""

    def __init__(self, root, tk, *, cfg: Any = None, bounds_fn: Callable[[], tuple[int, int, int, int]] | None = None,
                 pal: dict[str, str] | None = None):
        self.root = root
        self.tk = tk
        self.cfg = cfg
        self.bounds_fn = bounds_fn
        self.pal = dict(pal or {})
        self.win = None
        self.cv = None
        self._orb_item = None
        self._label_item = None
        self._shadow_item = None
        self._dot_item = None
        self._frames: list[Any] = []
        self._frame_idx = 0
        self._active = False
        self._state = "idle"
        self._alpha = 0.0
        self._fade_to = 0.0
        self._fade_at = 0.0
        self._tick_job = None
        self._last_tick = 0.0
        self._destroyed = False
        self._w = 150
        self._h = ORB_SIZE + ORB_LABEL_H + 10

    def _cfg_str(self, path: str, default: str) -> str:
        try:
            return str(self.cfg.get(path, default) or default).strip().lower() if self.cfg is not None else default
        except Exception:
            return default

    def _bounds(self) -> tuple[int, int, int, int]:
        if self.bounds_fn is not None:
            try:
                b = self.bounds_fn()
                if b and len(b) == 4:
                    return int(b[0]), int(b[1]), int(b[2]), int(b[3])
            except Exception:
                pass
        try:
            return 0, 0, int(self.root.winfo_screenwidth()), int(self.root.winfo_screenheight())
        except Exception:
            return 0, 0, 1920, 1080

    def _ensure_win(self) -> None:
        if self.win is not None and not self._destroyed:
            try:
                if self.win.winfo_exists():
                    return
            except Exception:
                pass
        tk = self.tk
        w, h = self._w, self._h
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", KEY)
        except Exception:
            pass
        try:
            win.attributes("-alpha", 0.01)
        except Exception:
            pass
        win.configure(bg=KEY)
        cv = tk.Canvas(win, width=w, height=h, bg=KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        self.win, self.cv = win, cv
        self._orb_item = cv.create_image(w // 2, 4 + ORB_SIZE // 2, anchor="center")
        self._shadow_item = cv.create_text(
            w // 2 + 1, 4 + ORB_SIZE + 11, text="bemtevi", font=("Segoe UI", 9, "bold"), fill="#05070c", anchor="center",
        )
        self._label_item = cv.create_text(
            w // 2, 4 + ORB_SIZE + 10, text="bemtevi", font=("Segoe UI", 9, "bold"), fill="#f4f6fb", anchor="center",
        )
        self._dot_item = cv.create_oval(0, 0, 0, 0, outline=KEY, width=2)
        self._frames = []
        self._frame_idx = 0
        self._alpha = 0.0
        self._fade_at = 0.0
        self._place()
        from .annotations import _exclude

        _exclude(win)

    def _place(self) -> None:
        if self.win is None:
            return
        ml, mt, mw, _mh = self._bounds()
        x = ml + max(4, (mw - self._w) // 2)
        y = mt + 12
        try:
            self.win.geometry(f"{self._w}x{self._h}+{int(x)}+{int(y)}")
        except Exception:
            pass

    def _dot_color(self) -> str:
        if self._state == "confirm":
            return "#ffffff"
        if self._state == "listening":
            return "#ff7a45"
        if self._state == "paused":
            return str(self.pal.get("MUTED", "#6d788e"))
        if self._state == "ok":
            return str(self.pal.get("OK", "#5ad67d"))
        if self._state == "error":
            return str(self.pal.get("ERR", "#ff6b6b"))
        return "#ffd60a"

    def _frame_at(self, index: int):
        """Render only the frame needed for this tick, on the UI thread."""
        if not self._frames:
            self._frames = [None] * 28
        index %= len(self._frames)
        photo = self._frames[index]
        if photo is None:
            from PIL import ImageTk

            image = orb_frame(ORB_SIZE, self.pal, phase=index / len(self._frames), state=self._state)
            photo = self._frames[index] = ImageTk.PhotoImage(image, master=self.win)
        return photo

    def _apply_alpha(self) -> None:
        if self.win is None:
            return
        try:
            self.win.attributes("-alpha", max(0.0, min(1.0, float(self._alpha))))
        except Exception:
            pass

    def set_active(self, active: bool, state: str = "working") -> None:
        if self._destroyed:
            return
        if self.win is None and not active and not self._is_always():
            self._active = False
            self._state = state
            return
        active = bool(active)
        state = str(state or "working").lower()
        if active == self._active and state == self._state and self.win is not None:
            try:
                if self.win.winfo_exists():
                    return
            except Exception:
                pass
        self._active = active
        if state != self._state:
            self._frames = []
            self._frame_idx = 0
        self._state = state
        if self._active:
            self._ensure_win()
            self.cv.itemconfigure(self._orb_item, image=self._frame_at(self._frame_idx))
            self._fade_to = 1.0
            self._fade_at = time.monotonic()
            try:
                self.win.deiconify()
                self.win.lift()
            except Exception:
                pass
            if self.cv is not None:
                try:
                    self.cv.itemconfigure(self._label_item, fill="#f4f6fb")
                except Exception:
                    pass
            self._schedule_tick()
        else:
            if self._visible_alpha() > 0.001:
                self._fade_to = 0.0
                self._fade_at = time.monotonic()
                self._schedule_tick()

    def _visible_alpha(self) -> float:
        return float(self._alpha)

    def _is_always(self) -> bool:
        return self._cfg_str("overlay.presence", "auto") == "always"

    def _cancel_tick(self) -> None:
        job = self._tick_job
        self._tick_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _schedule_tick(self) -> None:
        if self._destroyed or self._tick_job is not None:
            return
        try:
            self._tick_job = self.root.after(80, self._tick)
        except Exception:
            self._tick_job = None

    def _tick(self) -> None:
        self._tick_job = None
        if self._destroyed or self.win is None:
            return
        now = time.monotonic()
        dt = 0.08 if self._last_tick <= 0 else max(0.001, min(0.3, now - self._last_tick))
        self._last_tick = now
        try:
            if not self.win.winfo_exists():
                return
        except Exception:
            return
        # fade
        if self._fade_at:
            step = dt / (0.16 if self._fade_to > self._alpha else 0.22)
            if self._fade_to > self._alpha:
                self._alpha = min(self._fade_to, self._alpha + step)
            else:
                self._alpha = max(self._fade_to, self._alpha - step)
            self._apply_alpha()
            if self._alpha <= 0.001 and self._fade_to <= 0.0:
                self._fade_at = 0.0
                try:
                    self.win.withdraw()
                except Exception:
                    pass
                return
            if abs(self._alpha - self._fade_to) < 0.01:
                self._fade_at = 0.0
        if not self._active and self._alpha <= 0.01:
            return
        # Faster pulse while listening / confirming. At most one new frame
        # per tick, irrespective of how many times the state was changed.
        speed = 2 if self._state in ("listening", "confirm") else 1
        self._frame_idx = (self._frame_idx + speed) % 28
        try:
            self.cv.itemconfigure(self._orb_item, image=self._frame_at(self._frame_idx))
        except Exception:
            pass
        # label + status dot
        label = "bemtevi"
        if self._state == "paused":
            label = "bemtevi · pausado"
        elif self._state == "confirm":
            label = "bemtevi · confirme"
        elif self._state == "listening":
            label = "bemtevi · ouvindo"
        try:
            self.cv.itemconfigure(self._label_item, text=label)
            self.cv.itemconfigure(self._shadow_item, text=label)
            tw = 0
            try:
                tw = int(self.cv.bbox(self._label_item)[2] - self.cv.bbox(self._label_item)[0])
            except Exception:
                tw = len(label) * 6
            dx = self._w // 2 + tw // 2 + 7
            dy = 4 + ORB_SIZE + 10
            self.cv.coords(self._dot_item, dx - 3, dy - 3, dx + 3, dy + 3)
            self.cv.itemconfigure(self._dot_item, fill=self._dot_color(), state="normal")
        except Exception:
            pass
        self._schedule_tick()

    def destroy(self) -> None:
        self._destroyed = True
        self._cancel_tick()
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None
        self._frames = []
