"""Antialiased visuals for the bemtevi floating bar (Pillow): card, input, orb and icon buttons."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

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


_SURFACE_CACHE: dict[tuple, Image.Image] = {}


def _pal_key(pal: dict[str, str]) -> tuple:
    return tuple(sorted((str(k), str(v)) for k, v in pal.items()))


def _cache_put(key: tuple, img: Image.Image) -> Image.Image:
    if len(_SURFACE_CACHE) > 160:
        for old in list(_SURFACE_CACHE)[:80]:
            _SURFACE_CACHE.pop(old, None)
    _SURFACE_CACHE[key] = img
    return img


def card_surface(width: int, height: int, radius: int, pal: dict[str, str]) -> Image.Image:
    """Rounded card (RGB on the transparent-key shadow color) used as the window background.

    Rendered antialiased once per size/theme and cached, so expanding the drawer or growing the
    composer does not re-run PIL on the Tk thread on every resize.
    """
    w, h = max(16, int(width)), max(16, int(height))
    key = ("card", w, h, int(radius), _pal_key(pal))
    hit = _SURFACE_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 3
    W, H = w * ss, h * ss
    img = Image.new("RGB", (W, H), pal["BAR_SHADOW"])
    d = ImageDraw.Draw(img)
    r = int(radius * ss)
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=r, fill=pal["BAR"])
    # crisp border + subtle inner top highlight / bottom shade for a layered "glass" feel
    border = mix(pal["BORDER"], pal["FG"], 0.16)
    d.rounded_rectangle((ss, ss, W - 1 - ss, H - 1 - ss), radius=max(1, r - ss), outline=border, width=ss)
    hi = mix(pal["BAR"], pal["FG"], 0.07)
    lo = mix(pal["BAR"], pal["BAR_SHADOW"], 0.55)
    try:
        d.line((r, 2 * ss + ss // 2, W - r, 2 * ss + ss // 2), fill=hi, width=max(1, ss // 2))
        d.line((r, H - 2 * ss - ss // 2, W - r, H - 2 * ss - ss // 2), fill=lo, width=max(1, ss // 2))
    except Exception:
        pass
    return _cache_put(key, _down(img, (w, h)))


def input_surface(width: int, height: int, pal: dict[str, str], *, focus: bool = False) -> Image.Image:
    """Rounded composer field background (RGB on the bar background), cached per size/theme."""
    w, h = max(16, int(width)), max(16, int(height))
    key = ("input", w, h, bool(focus), _pal_key(pal))
    hit = _SURFACE_CACHE.get(key)
    if hit is not None:
        return hit
    ss = _SS
    W, H = w * ss, h * ss
    img = Image.new("RGB", (W, H), pal["BAR"])
    d = ImageDraw.Draw(img)
    r = 15 * ss
    if focus:
        outline = mix(pal["ACCENT"], pal["BAR_INPUT"], 0.46)
    else:
        outline = mix(pal["BORDER"], pal["BAR_INPUT"], 0.55)
    d.rounded_rectangle((ss, ss, W - 1 - ss, H - 1 - ss), radius=r, fill=pal["BAR_INPUT"], outline=outline, width=ss)
    # faint inner top highlight for depth
    hi = mix(pal["BAR_INPUT"], pal["FG"], 0.07)
    d.arc((ss * 2, ss * 2, W - 1 - ss * 2, H - 1 - ss * 2), start=200, end=340, fill=hi, width=ss)
    return _cache_put(key, _down(img, (w, h)))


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
    from PIL import ImageFont

    txt = str(text or "")
    h = max(18, int(height))
    ss = 4
    gear = txt.strip() in ("⚙", "⚙︎")
    try:
        if gear:
            # Segoe UI/Segoe UI Bold lack U+2699; Segoe UI Symbol has a real gear glyph.
            font = ImageFont.truetype("C:/Windows/Fonts/seguisym.ttf", max(12, int(round(int(font_size) * ss * 1.22))))
        else:
            font = ImageFont.truetype(
                "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf", int(font_size) * ss,
            )
    except Exception:
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", int(font_size) * ss)
        except Exception:
            font = ImageFont.load_default()
    tmp = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    dots_only = txt.strip() in ("⋯", "...", "•••")
    if dots_only:
        tw = 13 * ss
    else:
        tw = int(tmp.textlength(txt, font=font)) if txt else 0
    chev_w = 12 * ss if chevron else 0
    w = max(h, int((tw + chev_w + pad_x * 2 * ss + ss - 1) // ss))
    # keep deterministic logical width across calls with the same text
    W, H = w * ss, h * ss
    key = ("pill", txt, w, h, kind, font_size, bold, chevron, pad_x, _pal_key(pal), bg or "")
    hit = _SURFACE_CACHE.get(key)
    if hit is not None:
        return hit
    base_bg = bg or pal["BAR"]
    img = Image.new("RGB", (W, H), base_bg)
    d = ImageDraw.Draw(img)
    if kind == "accent":
        fill = pal["ACCENT"]
        outline = mix(pal["ACCENT"], "#ffffff", 0.28)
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
        outline = mix(pal["BAR_HOVER"], pal["FG"], 0.14)
        fg = pal["FG"]
    r = H // 2 - ss
    d.rounded_rectangle((ss // 2, ss // 2, W - 1 - ss // 2, H - 1 - ss // 2), radius=max(2, r), fill=fill, outline=outline, width=ss)
    # subtle top highlight
    try:
        d.arc((ss * 2, ss, W - 1 - ss * 2, H - ss), start=205, end=335, fill=mix(fill, "#ffffff", 0.16), width=max(1, ss // 2))
    except Exception:
        pass
    if dots_only:
        r = max(1, int(1.5 * ss))
        gap = int(5.0 * ss)
        cx = W // 2
        cy = H // 2
        for dx in (-gap, 0, gap):
            d.ellipse((cx + dx - r, cy - r, cx + dx + r, cy + r), fill=fg)
    elif txt:
        tx = (W - (tw + chev_w)) // 2 + (chev_w // 2 if chevron else 0)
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
    return _down(img, (s, s))


def mic_icon(
    size: int, pal: dict[str, str], *, listening: bool = False, recording: bool = False, hover: bool = False
) -> Image.Image:
    """Circular microphone button (RGB on the bar background)."""
    s = max(22, int(size))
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
    return _down(img, (s, s))


def send_icon(
    size: int, pal: dict[str, str], *, mode: str = "send", enabled: bool = True, hover: bool = False
) -> Image.Image:
    """Circular send / stop button (RGB on the bar background)."""
    s = max(22, int(size))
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
    return _down(img, (s, s))


def chat_icon(size: int, pal: dict[str, str], *, hover: bool = False) -> Image.Image:
    """Circular conversation/history button (speech bubble with dots; RGB on the bar background)."""
    s = max(22, int(size))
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
    return _down(img, (s, s))


def gear_icon(size: int, pal: dict[str, str], *, hover: bool = False) -> Image.Image:
    """Circular settings button (8-tooth gear ring, RGB on the bar background; mini chat pill)."""
    s = max(22, int(size))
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
    cx = cy = S / 2.0
    r_ring = S * 0.215
    r_tip = S * 0.31
    tooth_w = max(2 * ss, round(S * 0.115))
    for i in range(8):
        ang = i * math.pi / 4 + math.pi / 8
        x1, y1 = cx + math.cos(ang) * r_ring, cy + math.sin(ang) * r_ring
        x2, y2 = cx + math.cos(ang) * r_tip, cy + math.sin(ang) * r_tip
        d.line((x1, y1, x2, y2), fill=fg, width=tooth_w)
        rr = tooth_w / 2.0
        d.ellipse((x2 - rr, y2 - rr, x2 + rr, y2 + rr), fill=fg)
    r0 = S * 0.24
    d.ellipse((cx - r0, cy - r0, cx + r0, cy + r0), fill=fg)
    hole = S * 0.095
    d.ellipse((cx - hole, cy - hole, cx + hole, cy + hole), fill=fill)
    return _down(img, (s, s))


def app_icon(size: int = 64, pal: dict[str, str] | None = None) -> Image.Image:
    """RGBA application/tray icon: dark rounded badge with the glowing bemtevi orb."""
    pal = pal or {}
    bar = pal.get("BAR", "#11151f")
    accent = pal.get("ACCENT", "#ffb000")
    s = max(16, int(size))
    S = s * _SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = S * 0.06
    d.ellipse((m, m, S - m, S - m), fill=_rgb(bar) + (255,), outline=_rgb(accent) + (255,), width=max(_SS, int(S * 0.045)))
    # orb: radial glossy layers
    c = S / 2.0
    for i in range(14):
        t = i / 13.0
        rr = S * (0.31 * (1.0 - 0.78 * t))
        cx = c - S * 0.05 * t
        cy = c - S * 0.05 * t
        col = _mix_rgb(_rgb(accent), (255, 250, 235), 0.08 + 0.62 * t)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=col + (255,))
    hr = S * 0.06
    hx, hy = c - S * 0.125, c - S * 0.135
    d.ellipse((hx - hr, hy - hr * 0.8, hx + hr, hy + hr * 0.8), fill=(255, 253, 245, 255))
    return img.resize((s, s), Image.Resampling.LANCZOS)


__all__ = ["card_surface", "input_surface", "orb_logo", "mic_icon", "send_icon", "app_icon", "mix"]
