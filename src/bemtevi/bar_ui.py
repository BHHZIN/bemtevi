"""Antialiased visuals for the bemtevi floating bar (Pillow): card, input, orb and icon buttons."""

from __future__ import annotations

import math
from collections import OrderedDict
from functools import lru_cache
from threading import RLock

from PIL import Image, ImageDraw, ImageFont

_SS = 4


def _rgb(color: str) -> tuple[int, int, int]:
    c = str(color).lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def mix(c1: str, c2: str, t: float) -> str:
    """Blend two #rrggbb colors (t=0 -> c1, t=1 -> c2)."""
    t = max(0.0, min(1.0, float(t)))
    a, b = _rgb(c1), _rgb(c2)
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


def _mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    return tuple(round(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))  # type: ignore[return-value]


def _down(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return img.resize(size, Image.Resampling.LANCZOS)


# Cache finished images, not supersampled buffers. LRU avoids flushing hot
# button states when a user resizes the panel through many intermediate sizes.
_SURFACE_CACHE: OrderedDict[tuple, Image.Image] = OrderedDict()
_CACHE_LOCK = RLock()
_CACHE_BYTES = 24 * 1024 * 1024
_CACHE_ITEMS = 192


def _pal_key(pal: dict[str, str]) -> tuple:
    return tuple(sorted((str(k), str(v)) for k, v in pal.items()))


def _cache_get(key: tuple) -> Image.Image | None:
    with _CACHE_LOCK:
        hit = _SURFACE_CACHE.get(key)
        if hit is not None:
            _SURFACE_CACHE.move_to_end(key)
        return hit


def _image_bytes(img: Image.Image) -> int:
    return img.width * img.height * len(img.getbands())


def _cache_put(key: tuple, img: Image.Image) -> Image.Image:
    size = _image_bytes(img)
    if size > _CACHE_BYTES:
        return img
    with _CACHE_LOCK:
        previous = _SURFACE_CACHE.get(key)
        if previous is not None:
            _SURFACE_CACHE.move_to_end(key)
            return previous
        total = sum(_image_bytes(value) for value in _SURFACE_CACHE.values()) + size
        while _SURFACE_CACHE and (len(_SURFACE_CACHE) >= _CACHE_ITEMS or total > _CACHE_BYTES):
            _, old = _SURFACE_CACHE.popitem(last=False)
            total -= _image_bytes(old)
        _SURFACE_CACHE[key] = img
    return img


@lru_cache(maxsize=64)
def _rounded_tile(radius: int, base: str, fill: str, outline: str, inset: int) -> Image.Image:
    """Antialias a small rounded rectangle once, including its entire border."""
    ss = 4
    edge = radius + inset + 3
    side = edge * 2 + 1
    image = Image.new("RGB", (side * ss, side * ss), base)
    pen = ImageDraw.Draw(image)
    start = inset * ss
    end = side * ss - inset * ss - 1
    pen.rounded_rectangle((start, start, end, end), radius=radius * ss,
                          fill=fill, outline=outline, width=ss)
    return _down(image, (side, side))


def _rounded_panel(w: int, h: int, radius: int, base: str, fill: str, outline: str, *, inset: int = 0) -> Image.Image:
    """Compose the native-size surface using nine slices.

    Only the corners of a card need supersampling. Rendering large rectangles
    at 3x/4x resolution on the Tk thread made typing and resizing expensive.
    """
    radius = max(1, min(int(radius), (min(w, h) - 2 * inset - 1) // 2))
    tile = _rounded_tile(radius, base, fill, outline, inset)
    edge = tile.width // 2
    if min(w, h) < tile.width:
        # Very small pills can have overlapping corners; rasterize them once.
        ss = 3
        image = Image.new("RGB", (w * ss, h * ss), base)
        ImageDraw.Draw(image).rounded_rectangle(
            (inset * ss, inset * ss, w * ss - inset * ss - 1, h * ss - inset * ss - 1),
            radius=radius * ss, fill=fill, outline=outline, width=ss,
        )
        return _down(image, (w, h))
    image = Image.new("RGB", (w, h), fill)
    side = tile.width
    # Four corners keep their original antialiasing. The straight edge strips
    # have constant colors along the stretched axis, so nearest is exact.
    for tx, x in ((0, 0), (side - edge, w - edge)):
        for ty, y in ((0, 0), (side - edge, h - edge)):
            image.paste(tile.crop((tx, ty, tx + edge, ty + edge)), (x, y))
    for ty, y in ((0, 0), (side - edge, h - edge)):
        strip = tile.crop((edge, ty, edge + 1, ty + edge))
        image.paste(strip.resize((w - 2 * edge, edge), Image.Resampling.NEAREST), (edge, y))
    for tx, x in ((0, 0), (side - edge, w - edge)):
        strip = tile.crop((tx, edge, tx + edge, edge + 1))
        image.paste(strip.resize((edge, h - 2 * edge), Image.Resampling.NEAREST), (x, edge))
    return image


def card_surface(width: int, height: int, radius: int, pal: dict[str, str]) -> Image.Image:
    """Crisp floating panel with a subtle single-pixel outline."""
    w, h = max(16, int(width)), max(16, int(height))
    key = ("card", w, h, int(radius), _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    img = _rounded_panel(w, h, int(radius), pal["BAR_SHADOW"], pal["BAR"], pal["BORDER"])
    return _cache_put(key, img)


def input_surface(width: int, height: int, pal: dict[str, str], *, focus: bool = False) -> Image.Image:
    """Rounded composer, highlighting focus without changing geometry."""
    w, h = max(16, int(width)), max(16, int(height))
    key = ("input", w, h, bool(focus), _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    outline = mix(pal["ACCENT"], pal["BAR_INPUT"], 0.15) if focus else pal["BORDER"]
    img = _rounded_panel(w, h, 14, pal["BAR"], pal["BAR_INPUT"], outline, inset=1)
    return _cache_put(key, img)


@lru_cache(maxsize=32)
def _face(size: int, bold: bool):
    names = ("C:/Windows/Fonts/seguisb.ttf", "DejaVuSans-Bold.ttf") if bold else (
        "C:/Windows/Fonts/segoeui.ttf", "DejaVuSans.ttf",
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def pill_surface(
    text: str,
    pal: dict[str, str],
    *,
    kind: str = "normal",
    height: int = 28,
    font_size: int = 8,
    bold: bool = True,
    chevron: bool = False,
    pad_x: int = 11,
    bg: str | None = None,
) -> Image.Image:
    """Antialiased rounded pill button (RGB on the bar background) with baked-in label."""
    txt = str(text or "")
    h = max(18, int(height))
    font_size = max(11, int(font_size))
    ss = 4
    key = ("pill", txt, h, kind, font_size, bold, chevron, pad_x, _pal_key(pal), bg or "")
    hit = _cache_get(key)
    if hit is not None:
        return hit
    gear = txt.strip() in ("⚙", "⚙︎")
    dots_only = txt.strip() in ("⋯", "...", "•••")
    if gear:
        tw = (font_size + 1) * ss
    elif dots_only:
        tw = 13 * ss
    else:
        font = _face(font_size * ss, bold)
        tw = round(font.getlength(txt)) if txt else 0
    chev_w = 12 * ss if chevron else 0
    w = max(h, int((tw + chev_w + pad_x * 2 * ss + ss - 1) // ss))
    # keep deterministic logical width across calls with the same text
    W, H = w * ss, h * ss
    base_bg = bg or pal["BAR"]
    img = Image.new("RGB", (W, H), base_bg)
    d = ImageDraw.Draw(img)
    if kind == "accent":
        fill = pal["ACCENT"]
        outline = pal["ACCENT"]
        fg = pal["ACCENT_FG"]
    elif kind == "hover":
        fill = mix(pal["BAR_HOVER"], pal["FG"], 0.10)
        outline = mix(pal["BAR_HOVER"], pal["FG"], 0.24)
        fg = pal["FG"]
    elif kind == "danger":
        fill = mix(pal["ERR"], pal["BAR"], 0.58)
        outline = pal["ERR"]
        fg = "#ffe9e9"
    elif kind == "ghost":
        fill = pal["BAR"]
        outline = mix(pal["BORDER"], pal["BAR"], 0.25)
        fg = pal["DIM"]
    else:
        fill = pal["BAR_HOVER"]
        outline = pal["BORDER"]
        fg = pal["FG"]
    r = min(9 * ss, H // 2 - ss)
    d.rounded_rectangle((ss // 2, ss // 2, W - 1 - ss // 2, H - 1 - ss // 2), radius=max(2, r), fill=fill, outline=outline, width=ss)
    if gear:
        _draw_gear(d, (W - chev_w) / 2, H / 2, min(H, tw * 1.6), ss, fg, fill)
    elif dots_only:
        r = max(1, int(1.5 * ss))
        gap = int(5.0 * ss)
        cx = W // 2
        cy = H // 2
        for dx in (-gap, 0, gap):
            d.ellipse((cx + dx - r, cy - r, cx + dx + r, cy + r), fill=fg)
    elif txt:
        tx = (W - (tw + chev_w)) // 2
        bbox = d.textbbox((0, 0), txt, font=font)
        th = bbox[3] - bbox[1]
        ty = (H - th) // 2 - bbox[1]
        d.text((tx, ty), txt, font=font, fill=fg)
    if chevron:
        cx = W - pad_x * ss - 4 * ss
        cy = H // 2
        s = 3 * ss
        d.polygon([(cx - s, cy - s // 2), (cx + s, cy - s // 2), (cx, cy + s)], fill=fg)
    return _cache_put(key, _down(img, (w, h)))


def orb_logo(size: int, pal: dict[str, str], *, active: str | None = None) -> Image.Image:
    """Glossy orb badge in the accent color (RGB on the bar background)."""
    s = max(14, int(size))
    key = ("orb", s, active, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    ss = _SS
    S = s * ss
    img = Image.new("RGB", (S, S), pal["BAR"])
    d = ImageDraw.Draw(img)
    c = S / 2.0
    accent = active or pal["ACCENT"]
    # soft outer glow
    for frac, t in ((0.48, 0.12), (0.44, 0.22)):
        rr = S * frac
        d.ellipse((c - rr, c - rr, c + rr, c + rr), fill=mix(pal["BAR"], accent, t))
    # dark body + ring
    br = S * 0.36
    d.ellipse((c - br, c - br, c + br, c + br), fill=mix(pal["BAR_INPUT"], accent, 0.10), outline=mix(accent, pal["BAR"], 0.20), width=max(ss, round(S * 0.035)))
    # glossy radial sphere (light coming from top-left)
    for i in range(14):
        t = i / 13.0
        rr = S * (0.27 * (1.0 - 0.78 * t))
        cx = c - S * 0.045 * t
        cy = c - S * 0.045 * t
        col = _mix_rgb(_rgb(accent), (255, 250, 235), 0.10 + 0.62 * t)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=col)
    # specular highlight
    hr = S * 0.055
    hx, hy = c - S * 0.11, c - S * 0.12
    d.ellipse((hx - hr, hy - hr * 0.8, hx + hr, hy + hr * 0.8), fill="#fffdf5")
    return _cache_put(key, _down(img, (s, s)))


def mic_icon(
    size: int, pal: dict[str, str], *, listening: bool = False, recording: bool = False, hover: bool = False
) -> Image.Image:
    """Circular microphone button (RGB on the bar background)."""
    s = max(22, int(size))
    key = ("mic", s, listening, recording, hover, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    ss = _SS
    S = s * ss
    img = Image.new("RGB", (S, S), pal["BAR"])
    d = ImageDraw.Draw(img)
    m = S * 0.08
    if recording:
        fill = mix(pal["ERR"], pal["BAR"], 0.52)
        outline = pal["ERR"]
        fg = "#fff4f4"
    elif listening:
        fill = mix(pal["OK"], pal["BAR"], 0.72)
        outline = mix(pal["OK"], pal["BAR"], 0.18)
        fg = "#effff5"
    else:
        fill = mix(pal["BAR_HOVER"], pal["FG"], 0.06 if hover else 0.0)
        outline = mix(pal["BORDER"], pal["FG"], 0.18 if hover else 0.02)
        fg = mix(pal["DIM"], pal["FG"], 0.42 if hover else 0.12)
        if s >= 36:
            fill = mix(pal["BAR"], pal["ACCENT"], .15 if hover else .035)
            outline = fg = pal["ACCENT"] if _rgb(pal["BAR"])[0] < 175 else pal["FG"]
    d.ellipse((m, m, S - m, S - m), fill=fill, outline=outline, width=max(ss, round(S * 0.035)))
    cx, cy = S / 2.0, S / 2.0
    # capsule
    cw, ch = S * 0.155, S * 0.31
    d.rounded_rectangle((cx - cw / 2, cy - S * 0.215, cx + cw / 2, cy - S * 0.215 + ch), radius=cw / 2, fill=fg)
    # cradle arc
    aw = max(2 * ss, round(S * 0.055))
    d.arc((cx - S * 0.18, cy - S * 0.16, cx + S * 0.18, cy + S * 0.16), start=0, end=180, fill=fg, width=aw)
    # stem + base
    d.line((cx, cy + S * 0.135, cx, cy + S * 0.225), fill=fg, width=aw)
    d.line((cx - S * 0.115, cy + S * 0.225, cx + S * 0.115, cy + S * 0.225), fill=fg, width=aw)
    return _cache_put(key, _down(img, (s, s)))


def send_icon(
    size: int, pal: dict[str, str], *, mode: str = "send", enabled: bool = True, hover: bool = False
) -> Image.Image:
    """Circular send / stop button (RGB on the bar background)."""
    s = max(22, int(size))
    key = ("send", s, mode, enabled, hover, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    ss = _SS
    S = s * ss
    img = Image.new("RGB", (S, S), pal["BAR"])
    d = ImageDraw.Draw(img)
    m = S * 0.06
    cx, cy = S / 2.0, S / 2.0
    if mode == "stop":
        fill = mix(pal["ERR"], pal["BAR"], 0.50 if hover else 0.66)
        outline = mix(pal["ERR"], pal["BAR"], 0.05 if hover else 0.22)
        fg = "#ffecec"
        d.ellipse((m, m, S - m, S - m), fill=fill, outline=outline, width=max(ss, round(S * 0.04)))
        q = S * 0.145
        d.rounded_rectangle((cx - q, cy - q, cx + q, cy + q), radius=S * 0.04, fill=fg)
    else:
        if enabled:
            fill = mix(pal["ACCENT"], "#ffffff", 0.16 if hover else 0.0)
            outline = mix(pal["ACCENT"], "#ffffff", 0.30)
            fg = pal["ACCENT_FG"]
        else:
            fill = mix(pal["BAR_HOVER"], pal["BAR"], 0.20)
            outline = mix(pal["BORDER"], pal["BAR"], 0.25)
            fg = mix(pal["DIM"], pal["BAR"], 0.40)
        d.ellipse((m, m, S - m, S - m), fill=fill, outline=outline, width=max(ss, round(S * 0.035)))
        lw = max(2 * ss, round(S * 0.06))
        top = cy - S * 0.17
        bottom = cy + S * 0.17
        d.line((cx, top, cx, bottom), fill=fg, width=lw)
        head = [(cx - S * 0.155, top + S * 0.145), (cx, top), (cx + S * 0.155, top + S * 0.145)]
        d.line(head, fill=fg, width=lw, joint="curve")
        # round caps
        for px, py in head + [(cx, bottom)]:
            rr = lw / 2.0
            d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=fg)
    return _cache_put(key, _down(img, (s, s)))


def chat_icon(size: int, pal: dict[str, str], *, hover: bool = False) -> Image.Image:
    """Circular conversation/history button (speech bubble with dots; RGB on the bar background)."""
    s = max(22, int(size))
    key = ("chat", s, hover, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    ss = _SS
    S = s * ss
    img = Image.new("RGB", (S, S), pal["BAR"])
    d = ImageDraw.Draw(img)
    m = S * 0.08
    if hover:
        fill = mix(pal["BAR_HOVER"], pal["FG"], 0.06)
        outline = mix(pal["BORDER"], pal["FG"], 0.18)
        fg = mix(pal["DIM"], pal["FG"], 0.45)
    else:
        fill = pal["BAR_HOVER"]
        outline = mix(pal["BORDER"], pal["FG"], 0.02)
        fg = mix(pal["DIM"], pal["FG"], 0.26)
    d.ellipse((m, m, S - m, S - m), fill=fill, outline=outline, width=max(ss, round(S * 0.035)))
    cx, cy = S / 2.0, S / 2.0 - S * 0.01
    bw, bh = S * 0.46, S * 0.33
    d.rounded_rectangle((cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2), radius=S * 0.11, fill=fg)
    # little tail bottom-left
    d.polygon(
        [
            (cx - bw * 0.24, cy + bh / 2 - S * 0.03),
            (cx - bw * 0.42, cy + bh / 2 + S * 0.115),
            (cx - bw * 0.02, cy + bh / 2 - S * 0.015),
        ],
        fill=fg,
    )
    # three dots punched in the button fill colour
    r = S * 0.036
    for k in (-1, 0, 1):
        dx = cx + k * S * 0.125
        d.ellipse((dx - r, cy - r, dx + r, cy + r), fill=fill)
    return _cache_put(key, _down(img, (s, s)))


def gear_icon(size: int, pal: dict[str, str], *, hover: bool = False) -> Image.Image:
    """Circular settings button (8-tooth gear ring, RGB on the bar background; mini chat pill)."""
    s = max(22, int(size))
    key = ("gear", s, hover, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    ss = _SS
    S = s * ss
    img = Image.new("RGB", (S, S), pal["BAR"])
    d = ImageDraw.Draw(img)
    m = S * 0.08
    if hover:
        fill = mix(pal["BAR_HOVER"], pal["FG"], 0.06)
        outline = mix(pal["BORDER"], pal["FG"], 0.18)
        fg = mix(pal["DIM"], pal["FG"], 0.45)
    else:
        fill = pal["BAR_HOVER"]
        outline = mix(pal["BORDER"], pal["FG"], 0.02)
        fg = mix(pal["DIM"], pal["FG"], 0.26)
    d.ellipse((m, m, S - m, S - m), fill=fill, outline=outline, width=max(ss, round(S * 0.035)))
    _draw_gear(d, S / 2, S / 2, S, ss, fg, fill)
    return _cache_put(key, _down(img, (s, s)))


def _draw_gear(d, cx, cy, size, ss, fg, fill):
    """Use the same eight teeth on every platform, including systems without symbol fonts."""
    r_ring = size * 0.215
    r_tip = size * 0.31
    tooth_w = max(2 * ss, round(size * 0.115))
    for i in range(8):
        ang = i * math.pi / 4 + math.pi / 8
        x1, y1 = cx + math.cos(ang) * r_ring, cy + math.sin(ang) * r_ring
        x2, y2 = cx + math.cos(ang) * r_tip, cy + math.sin(ang) * r_tip
        d.line((x1, y1, x2, y2), fill=fg, width=tooth_w)
        rr = tooth_w / 2.0
        d.ellipse((x2 - rr, y2 - rr, x2 + rr, y2 + rr), fill=fg)
    r0 = size * 0.24
    d.ellipse((cx - r0, cy - r0, cx + r0, cy + r0), fill=fg)
    hole = size * 0.095
    d.ellipse((cx - hole, cy - hole, cx + hole, cy + hole), fill=fill)


def app_icon(size: int = 64, pal: dict[str, str] | None = None) -> Image.Image:
    """A great kiskadee in flight, with its white eyebrow against a warm sun."""
    pal = pal or {}
    accent = pal.get("ACCENT", "#ffbf36")
    # The light theme uses a dark accent for typography. Keep the badge golden.
    if pal.get("ACCENT_FG") == "#ffffff":
        accent = "#ffbf36"
    s = max(16, int(size))
    key = ("brand", s, _pal_key(pal))
    hit = _cache_get(key)
    if hit is not None:
        return hit
    side = s * _SS
    img = Image.new("RGBA", (side, side))
    d = ImageDraw.Draw(img)
    unit = side / 100

    def path(points, color):
        d.polygon([(x * unit, y * unit) for x, y in points], fill=color)

    def disc(x, y, r, color):
        d.ellipse(((x-r)*unit, (y-r)*unit, (x+r)*unit, (y+r)*unit), fill=color)

    ink = "#101a29"
    disc(50, 50, 48, ink)
    end = mix(accent, "#e1630b" if accent == "#ffbf36" else ink, 0.4)
    for i in range(72):
        t = i / 71
        tone = mix(end, accent, t * 2) if t < 0.5 else mix(accent, "#fff7d9", (t - 0.5) * 1.25)
        disc(50 - 8*t, 50 - 21*t, 44 - 39*t, tone)
    # Swept wing and forked tail, drawn on a shared 100-unit grid.
    path([(13, 71), (34, 57), (26, 52), (42, 51), (53, 41), (65, 36),
          (76, 44), (89, 48), (75, 51), (66, 60), (57, 66), (48, 69),
          (36, 69), (21, 79), (27, 68)], ink)
    disc(64, 45, 12, ink)
    path([(36, 60), (18, 27), (34, 32), (47, 39), (56, 48), (59, 53),
          (53, 60), (45, 62)], ink)
    path([(46, 51), (57, 41), (64, 38), (71, 39), (74, 42), (65, 42), (57, 45)], "#fffdf3")
    disc(67, 46, 1.9, "#fffdf3")
    path([(39, 63), (54, 60), (62, 55), (66, 52), (74, 51), (67, 58),
          (58, 63), (48, 65)], "#fff4d7")
    return _cache_put(key, _down(img, (s, s)))


def line_icon(name: str, color: str, size: int = 18) -> Image.Image:
    """Small monochrome images work independently of emoji and symbol fonts."""
    key = ("line", name, color, size)
    hit = _cache_get(key)
    if hit is not None:
        return hit
    scale = size * _SS / 24
    img = Image.new("RGBA", (size * _SS, size * _SS))
    pen = ImageDraw.Draw(img)
    stroke = max(2, round(scale * 1.8))

    def coords(*values):
        return tuple(round(val * scale) for val in values)

    def line(*values):
        pen.line(coords(*values), fill=color, width=stroke, joint="curve")

    if name == "collapse":
        line(5, 12, 19, 12)
    elif name == "menu":
        for x in (5, 12, 19):
            pen.ellipse(coords(x-1.5, 10.5, x+1.5, 13.5), fill=color)
    elif name == "settings":
        _draw_gear(pen, 12*scale, 12*scale, 25*scale, _SS, color, (0, 0, 0, 0))
    elif name == "log":
        for y in (6, 12, 18):
            line(4, y, 6, y)
            line(9, y, 21, y)
    elif name == "pause":
        for x in (7, 15):
            pen.rounded_rectangle(coords(x, 5, x + 3, 19), radius=scale, fill=color)
    elif name == "play":
        pen.polygon(coords(6, 4, 20, 12, 6, 20), fill=color)
    elif name == "history":
        pen.arc(coords(3, 3, 21, 21), 207, 513, fill=color, width=stroke)
        line(3, 3, 3, 9, 9, 9)
        line(12, 7, 12, 12, 16, 15)
    elif name == "close":
        line(6, 6, 18, 18)
        line(6, 18, 18, 6)
    elif name == "plus":
        line(12, 4, 12, 20)
        line(4, 12, 20, 12)
    elif name == "stop":
        pen.rounded_rectangle(coords(5, 5, 19, 19), radius=scale * 3, fill=color)
    elif name in ("sound", "mute"):
        line(2, 9, 6, 9, 12, 4, 12, 20, 6, 15, 2, 15, 2, 9)
        if name == "sound":
            for radius in (5, 9):
                pen.arc(coords(12-radius, 12-radius, 12+radius, 12+radius), -49, 49, fill=color, width=stroke)
        else:
            line(16, 9, 22, 15)
            line(22, 9, 16, 15)
    elif name == "screen":
        pen.rounded_rectangle(coords(2, 3, 22, 17), radius=scale * 3, outline=color, width=stroke)
        line(12, 17, 12, 21)
        line(7, 21, 17, 21)
    elif name == "guide":
        pen.ellipse(coords(2, 2, 22, 22), outline=color, width=stroke)
        line(8, 16, 10, 10, 16, 8, 14, 14, 8, 16)
    elif name == "edit":
        line(4, 20, 5, 15, 17, 3, 21, 7, 9, 19, 4, 20)
        line(14, 6, 18, 10)
        line(13, 20, 21, 20)
    elif name == "shield":
        line(12, 2, 21, 6, 20, 14, 17, 18, 12, 22, 7, 18, 4, 14, 3, 6, 12, 2)
        line(8, 11, 11, 14, 16, 9)
    elif name == "arrow":
        line(6, 18, 18, 6, 7, 6)
        line(18, 6, 18, 17)
    else:
        raise ValueError(name)
    return _cache_put(key, _down(img, (size, size)))


def welcome_art(pal: dict[str, str], height: int = 100) -> Image.Image:
    """Subtle orbital paths around the brand mark on the empty conversation."""
    w, h = 320 * 3, 100 * 3
    art = Image.new("RGB", (w, h), pal["BAR"])
    pen = ImageDraw.Draw(art)
    for i in range(100):
        x, y = (100 - i) * 4, (100 - i) * 1.5
        pen.ellipse((w/2-x, h/2-y, w/2+x, h/2+y), fill=mix(pal["BAR"], pal["ACCENT"], 0.105 * (i / 100)**2))
    quiet = mix(pal["BAR"], pal["ACCENT"], 0.26)
    for x, y in ((218, 102), (148, 60)):
        pen.ellipse((x, y, w-x, h-y), outline=quiet, width=2)
    for x, y, r in [(248, 92, 8), (710, 125, 5), (630, 231, 7), (330, 230, 4)]:
        pen.ellipse((x-r, y-r, x+r, y+r), fill=pal["ACCENT"])
    for x, y, r in [(286, 162, 16), (588, 48, 11), (774, 172, 12)]:
        pen.polygon([(x, y-r), (x+r*.22, y-r*.24), (x+r, y), (x+r*.22, y+r*.24),
                     (x, y+r), (x-r*.22, y+r*.24), (x-r, y), (x-r*.22, y-r*.24)], fill=pal["ACCENT"])
    mark = app_icon(240, pal)
    art.paste(mark, ((w-240)//2, (h-240)//2), mark)
    return _down(art, (round(height * 3.2), height))


__all__ = ["card_surface", "input_surface", "orb_logo", "mic_icon", "send_icon", "app_icon", "mix", "line_icon", "welcome_art"]
