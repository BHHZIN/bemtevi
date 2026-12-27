"""Real Microsoft Paint "draw a cat" task for the Hermes CU Bench.

Self-contained module (no bemtevi imports, no browser, no local HTML canvas):

* ``DRAW_CAT_GOAL`` — PT-BR task instruction for the agent (real ``mspaint.exe`` window).
* ``generate_reference_cat`` / ``generate_reference_card`` — PIL reference image using colors
  available in Paint's palette row (Orange / Black / Rose).
* ``PaintCatSession`` — owns one blank PNG, one Paint window/process it launched itself, and a
  small borderless static Tk viewer showing the reference beside Paint (never a browser).
  Every input action goes through ``PaintInputGuard``: it re-verifies ``GetForegroundWindow()``
  AND that the target point belongs to the Paint window immediately before each click / drag
  step / shortcut, releasing the mouse button and aborting if anything changes.
* ``grade_cat_image`` — deterministic PIL-only raster grader for the saved PNG (no numpy).
* ``harvest_paint_artifact`` — copies the saved PNG (+ optional screenshot) into the caller's
  artifacts dir, computes sha256 and returns metadata + grade.

The module is importable on any OS for the pure helpers/grader; Windows-only libraries
(win32gui, uiautomation, mss, tkinter) are imported lazily inside the functions that need them.
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path, PureWindowsPath
from typing import Any

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

GRADER_NAME = "paint_cat_raster"
RUBRIC_VERSION = "paint-cat-raster-v1"

DEFAULT_CANVAS_SIZE = (1000, 700)
DEFAULT_PAINT_WINDOW_SIZE = (1180, 1032)
DEFAULT_REFERENCE_IMAGE_SIZE = 300
DEFAULT_REFERENCE_WINDOW_SIZE = (330, 400)
DEFAULT_ARTIFACT_NAME = "draw_cat"

DRAW_WINDOW_TITLE_HINT = "Paint"

# Paint palette row colors (verified against Windows 11 Paint on this machine for the colors
# used by the reference: Black, Orange and Rose; the others follow the same palette row).
PAINT_PALETTE: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "gray": (127, 127, 127),
    "dark_red": (136, 0, 21),
    "red": (237, 28, 36),
    "orange": (255, 127, 39),
    "yellow": (255, 242, 0),
    "green": (34, 177, 76),
    "indigo": (63, 72, 204),
    "purple": (163, 73, 164),
    "brown": (185, 122, 87),
    "rose": (255, 174, 201),
    "gold": (255, 201, 14),
    "blue_gray": (112, 146, 190),
    "light_gray": (195, 195, 195),
}
COLOR_BLACK = PAINT_PALETTE["black"]
COLOR_ORANGE = PAINT_PALETTE["orange"]
COLOR_ROSE = PAINT_PALETTE["rose"]
COLOR_RED = PAINT_PALETTE["red"]
COLOR_INDIGO = PAINT_PALETTE["indigo"]
COLOR_WHITE = (255, 255, 255)

# Reference layout in the legacy 320x320 viewBox (same cat face as the previous HTML reference).
_REF_VB = 320.0
_REF_HEAD = (160.0, 176.0, 96.0, 86.0)  # cx, cy, rx, ry
_REF_EAR_LEFT = [(84.0, 122.0), (100.0, 40.0), (146.0, 106.0)]
_REF_EAR_RIGHT = [(236.0, 122.0), (220.0, 40.0), (174.0, 106.0)]
_REF_INNER_LEFT = [(100.0, 98.0), (105.0, 64.0), (126.0, 95.0)]
_REF_INNER_RIGHT = [(220.0, 98.0), (215.0, 64.0), (194.0, 95.0)]
_REF_EYES = [(125.0, 160.0), (195.0, 160.0)]
_REF_NOSE = [(149.0, 189.0), (171.0, 189.0), (160.0, 204.0)]
_REF_WHISKERS = [
    ((128.0, 196.0), (52.0, 184.0)),
    ((128.0, 208.0), (52.0, 212.0)),
    ((192.0, 196.0), (268.0, 184.0)),
    ((192.0, 208.0), (268.0, 212.0)),
]

DRAW_CAT_GOAL = (
    "Na janela aberta do Microsoft Paint (arquivo drawing.png), desenhe à mão um gato usando "
    "arrastos do mouse no quadro branco, parecido com a imagem de referência exibida à direita: "
    "cabeça grande arredondada (contorno fechado ou preenchido), duas orelhas pontudas acima da "
    "cabeça, dois olhos escuros e compactos na mesma altura, um nariz entre e abaixo dos olhos "
    "(por exemplo, rosa ou vermelho) e pelo menos dois bigodes em cada lado do focinho, saindo "
    "para fora do rosto. Use pelo menos duas cores visíveis em áreas significativas: a paleta do "
    "Paint tem preto, laranja, vermelho, rosa (Rose), azul (Indigo), roxo, verde e marrom na "
    "fileira de cores; pinte a cabeça ou as orelhas com uma cor forte (por exemplo, laranja) e "
    "use preto nos contornos, olhos e bigodes — um único pontinho de outra cor não conta. Se "
    "quiser traços mais grossos, aumente o tamanho do pincel na barra à esquerda. Use apenas a "
    "interface do Paint (mouse/teclado), sem código, script, colar imagem ou ferramentas "
    "externas. Ao terminar, salve o desenho no próprio arquivo pressionando Ctrl+S (ou clicando "
    "no botão Salvar) e não feche a janela do Paint. A avaliação lê o arquivo PNG salvo em disco."
)

CRITERIA_LABELS_PT: dict[str, str] = {
    "ink": "traço visível suficiente (desenho vazio, minúsculo ou grande demais)",
    "head": "cabeça contornada ou preenchida",
    "ears": "duas orelhas pontudas acima da cabeça",
    "eyes": "dois olhos compactos na mesma altura",
    "nose": "nariz entre e abaixo dos olhos",
    "whiskers": "pelo menos 2 bigodes de cada lado",
    "colors": "pelo menos 2 cores visíveis em área significativa",
    "layout": "organização do gato (orelhas acima dos olhos, nariz abaixo, bigodes ao lado)",
}
CRITERIA_ORDER = ("ink", "head", "ears", "eyes", "nose", "whiskers", "colors", "layout")

# ---------------------------------------------------------------------------
# Grader tuning constants
# ---------------------------------------------------------------------------

_WORK_MAX_DIM = 500
_BG_MIN_CHANNEL = 232
_BG_MAX_CHROMA = 20

MIN_INK_FRAC = 0.006
MAX_INK_FRAC = 0.45
MIN_BBOX_AREA_FRAC = 0.010
MAX_BBOX_AREA_FRAC = 0.88
MIN_BBOX_MARGIN_FRAC = 0.010
MIN_LARGEST_COMP_FRAC = 0.08
MAX_INK_COMPONENTS = 300

HEAD_CENTER = (0.50, 0.62)
HEAD_RADII = (0.435, 0.375)
HEAD_RIM_BAND = (0.70, 1.32)
HEAD_MIN_SECTORS = 9
HEAD_MIN_INTERIOR_DENSITY = 0.008
HEAD_MIN_WINDOW_DENSITY = 0.010
HEAD_MIN_COMP_FRAC = 0.005  # rim/window ink must belong to a structural component
HEAD_LARGE_COMP_FRAC = 0.015  # ...that is large (>= 1.5% bbox area) or elongated (stroke-like)
HEAD_MIN_LONG_FRAC = 0.18  # longest side >= 18% of max(bw, bh)
HEAD_WINDOW = (0.06, 0.24, 0.94, 1.00)  # u0, v0, u1, v1

EAR_V_RANGE = (0.0, 0.40)
EAR_LEFT_U = (0.03, 0.50)
EAR_RIGHT_U = (0.50, 0.97)
EAR_MIN_AREA_FRAC = 0.004
EAR_MIN_V_EXTENT = 0.10
EAR_MIN_U_EXTENT = 0.07
EAR_MAX_CENTROID_V = 0.34
EAR_POINTED_MAX_RATIO = 0.72
EAR_APEX_TOP_STRIP_V = 0.12
EAR_APEX_MIN_FRAC = 0.0012
EAR_APEX_MAX_CENTER_RATIO = 0.30

EYE_MAX_AREA_FRAC = 0.14
EYE_MIN_AREA_FRAC = 0.0009
EYE_MIN_AREA_PX = 10
# Note: dark mask = neutral pixels with max channel <= 185 (anti-aliased edges of thin black
# strokes are gray ~128-180 after downscale); mid/light gray fills (>= 195) stay non-dark.
EYE_MIN_SIDE_FRAC = 0.025
EYE_MAX_SIDE_FRAC = 0.36
EYE_MIN_ASPECT = 0.28
EYE_V_RANGE = (0.30, 0.66)
EYE_LEFT_U = (0.12, 0.50)
EYE_RIGHT_U = (0.50, 0.90)
EYE_PAIR_MIN_DX = 0.15
EYE_PAIR_MAX_DX = 0.58
EYE_PAIR_MAX_DY = 0.10
EYE_PAIR_MAX_AREA_RATIO = 6.0
EYE_PAIR_MAX_CENTER_OFFSET = 0.12

NOSE_U_WINDOW = (0.36, 0.64)
NOSE_U_CENTROID = (0.40, 0.60)
NOSE_MIN_AREA_FRAC = 0.0009
NOSE_MIN_AREA_PX = 8
NOSE_MAX_AREA_FRAC = 0.20
NOSE_MAX_W_FRAC = 0.32
NOSE_MAX_H_FRAC = 0.28
NOSE_V_CENTROID_RANGE = (0.56, 0.88)
NOSE_EYE_GAP_MIN = 0.05

WHISKER_V_BAND = (0.48, 0.93)
WHISKER_LEFT_U_BAND = (0.0, 0.42)
WHISKER_RIGHT_U_BAND = (0.58, 1.0)
WHISKER_MIN_COLS_FRAC = 0.08
WHISKER_MIN_COLS_PX = 6
WHISKER_MAX_MEAN_THICK_FRAC = 0.10
WHISKER_MAX_SLOPE = 0.60
WHISKER_LEFT_OUTER_MAX_U = 0.24
WHISKER_RIGHT_OUTER_MIN_U = 0.76
WHISKER_INNER_MIN_U_LEFT = 0.16
WHISKER_INNER_MAX_U_RIGHT = 0.84
WHISKER_DEDUPE_DV = 0.025
WHISKER_MIN_PER_SIDE = 2

COLOR_MIN_AREA_FRAC = 0.0035
COLOR_MIN_AREA_PX = 24

LAYOUT_EAR_ABOVE_EYE_GAP = 0.06
LAYOUT_NOSE_BELOW_EYE_GAP = 0.05
LAYOUT_NOSE_EYE_MARGIN = 0.03
LAYOUT_NOSE_CENTER_TOL = 0.12
LAYOUT_EYE_ABOVE_WHISKER_GAP = 0.0

# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------


def _round(value: float, ndigits: int = 4) -> float:
    return round(float(value), ndigits)


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_blank_png(path: str | Path, size: tuple[int, int] = DEFAULT_CANVAS_SIZE) -> Path:
    """Create a blank white RGB PNG (the Paint document) and return its path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (int(size[0]), int(size[1])), COLOR_WHITE).save(target, format="PNG")
    return target


# ---------------------------------------------------------------------------
# Reference image generation (PIL only, no browser)
# ---------------------------------------------------------------------------


def _font(size: int, *, bold: bool = False) -> Any:
    candidates = (
        [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _quad_bezier(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], n: int = 14):
    pts = []
    for i in range(n + 1):
        t = i / n
        a = (1.0 - t) ** 2
        b = 2.0 * (1.0 - t) * t
        c = t * t
        pts.append((a * p0[0] + b * p1[0] + c * p2[0], a * p0[1] + b * p1[1] + c * p2[1]))
    return pts


def generate_reference_cat(
    size: int = DEFAULT_REFERENCE_IMAGE_SIZE,
    *,
    body_color: tuple[int, int, int] = COLOR_ORANGE,
    accent_color: tuple[int, int, int] = COLOR_ROSE,
    line_color: tuple[int, int, int] = COLOR_BLACK,
    supersample: int = 4,
) -> Image.Image:
    """Render the reference cat face on white; colors match selectable Paint palette colors."""
    size = int(size)
    ss = max(1, int(supersample))
    canvas_px = size * ss
    k = canvas_px / _REF_VB  # legacy viewBox unit -> supersampled pixel

    def P(pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] * k, pt[1] * k)

    def S(val: float) -> int:
        return max(1, int(round(val * k)))

    img = Image.new("RGB", (canvas_px, canvas_px), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    stroke_main = 7.0
    stroke_mouth = 5.0

    # Ears (behind the head so the head outline covers the base).
    for tri in (_REF_EAR_LEFT, _REF_EAR_RIGHT):
        d.polygon([P(p) for p in tri], fill=body_color, outline=line_color, width=S(stroke_main))
    for tri in (_REF_INNER_LEFT, _REF_INNER_RIGHT):
        d.polygon([P(p) for p in tri], fill=accent_color)

    # Head ellipse.
    cx, cy, rx, ry = _REF_HEAD
    d.ellipse(
        [P((cx - rx, cy - ry))[0], P((cx - rx, cy - ry))[1], P((cx + rx, cy + ry))[0], P((cx + rx, cy + ry))[1]],
        fill=body_color,
        outline=line_color,
        width=S(stroke_main),
    )

    # Eyes (filled dark) with small white highlights.
    for ex, ey in _REF_EYES:
        r = 13.0
        d.ellipse(
            [P((ex - r, ey - r))[0], P((ex - r, ey - r))[1], P((ex + r, ey + r))[0], P((ex + r, ey + r))[1]],
            fill=line_color,
        )
        hr = 4.0
        hx, hy = ex - 4.0, ey - 4.0
        d.ellipse(
            [P((hx - hr, hy - hr))[0], P((hx - hr, hy - hr))[1], P((hx + hr, hy + hr))[0], P((hx + hr, hy + hr))[1]],
            fill=COLOR_WHITE,
        )

    # Nose triangle (accent) with thin dark outline.
    d.polygon([P(p) for p in _REF_NOSE], fill=accent_color, outline=line_color, width=S(3.0))

    # Mouth: vertical stem + two little curves.
    d.line([P((160.0, 204.0)), P((160.0, 216.0))], fill=line_color, width=S(stroke_mouth))
    for ctrl, end in (((150.0, 226.0), (139.0, 218.0)), ((170.0, 226.0), (181.0, 218.0))):
        pts = _quad_bezier((160.0, 216.0), ctrl, end, 12)
        d.line([P(p) for p in pts], fill=line_color, width=S(stroke_mouth), joint="curve")

    # Whiskers: two per side, extending outward from the muzzle.
    for a, b in _REF_WHISKERS:
        d.line([P(a), P(b)], fill=line_color, width=S(stroke_mouth))

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_reference_card(
    reference: Image.Image | None = None,
    *,
    size: tuple[int, int] = DEFAULT_REFERENCE_WINDOW_SIZE,
    title: str = "REFERÊNCIA — GATO",
    footer: str = "Desenhe este gato no Paint ao lado",
) -> Image.Image:
    """Compose the static viewer card: dark slate card + title + reference image on white."""
    width, height = int(size[0]), int(size[1])
    ref = reference if reference is not None else generate_reference_cat()
    card = Image.new("RGB", (width, height), (15, 23, 42))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([1, 1, width - 2, height - 2], radius=12, outline=(71, 85, 105), width=2)
    title_font = _font(17, bold=True)
    footer_font = _font(12, bold=False)
    tb = d.textbbox((0, 0), title, font=title_font)
    d.text(((width - (tb[2] - tb[0])) // 2, 14), title, font=title_font, fill=(248, 250, 252))
    img_x = (width - ref.width) // 2
    img_y = 48
    d.rounded_rectangle(
        [img_x - 4, img_y - 4, img_x + ref.width + 3, img_y + ref.height + 3],
        radius=8,
        fill=COLOR_WHITE,
        outline=(148, 163, 184),
        width=2,
    )
    card.paste(ref.convert("RGB"), (img_x, img_y))
    fb = d.textbbox((0, 0), footer, font=footer_font)
    d.text(((width - (fb[2] - fb[0])) // 2, height - 30), footer, font=footer_font, fill=(203, 213, 225))
    return card


# ---------------------------------------------------------------------------
# Layout helpers (pure geometry, testable offline)
# ---------------------------------------------------------------------------


def compute_layout(
    monitor: dict[str, Any],
    *,
    canvas_size: tuple[int, int] = DEFAULT_CANVAS_SIZE,
    paint_window_size: tuple[int, int] = DEFAULT_PAINT_WINDOW_SIZE,
    reference_window_size: tuple[int, int] = DEFAULT_REFERENCE_WINDOW_SIZE,
) -> dict[str, Any]:
    """Tile the Paint window on the left of the monitor and the reference viewer on the right.

    Paint keeps the requested 1180x1032 size whenever the monitor is wide enough for both
    windows without overlap; the reference viewer is centered in the remaining right strip.
    """
    mon_l = int(monitor.get("left", 0))
    mon_t = int(monitor.get("top", 0))
    mon_w = int(monitor.get("width", 1920))
    mon_h = int(monitor.get("height", 1080))
    ref_w, ref_h = int(reference_window_size[0]), int(reference_window_size[1])
    want_w, want_h = int(paint_window_size[0]), int(paint_window_size[1])
    margin = 24
    gap = 24
    min_gap = 12

    avail_w = mon_w - ref_w - gap - margin
    if avail_w >= 480:
        win_w = min(want_w, avail_w)
    else:
        win_w = mon_w
    taskbar = 48 if mon_h >= 800 else 0
    win_h = min(want_h, max(240, mon_h - taskbar))
    win_x = mon_l
    win_y = mon_t

    free_left = win_x + win_w
    free_w = (mon_l + mon_w) - free_left
    if free_w >= ref_w + 8:
        ref_x = free_left + max(8, (free_w - ref_w) // 2)
    else:
        ref_x = max(mon_l, mon_l + mon_w - ref_w - 4)
    ref_x = min(ref_x, mon_l + mon_w - ref_w)
    max_ref_y = mon_t + win_h - ref_h - 8
    if max_ref_y >= mon_t + 8:
        ref_y = mon_t + max(8, (win_h - ref_h) // 2)
    else:
        ref_y = mon_t + 8
    ref_y = min(ref_y, mon_t + mon_h - ref_h)

    paint_rect = {"x": win_x, "y": win_y, "width": win_w, "height": win_h}
    ref_rect = {"x": ref_x, "y": ref_y, "width": ref_w, "height": ref_h}
    overlap = not (
        paint_rect["x"] + paint_rect["width"] <= ref_rect["x"]
        or ref_rect["x"] + ref_rect["width"] <= paint_rect["x"]
    )
    return {
        "monitor": {"left": mon_l, "top": mon_t, "width": mon_w, "height": mon_h},
        "canvas_size": [int(canvas_size[0]), int(canvas_size[1])],
        "paint": paint_rect,
        "reference": ref_rect,
        "overlap": bool(overlap),
        "gap_px": int(ref_rect["x"] - (paint_rect["x"] + paint_rect["width"])),
        "min_gap_px": min_gap,
    }


def rect_xywh_to_xyxy(rect: dict[str, Any]) -> tuple[int, int, int, int]:
    x, y, w, h = int(rect["x"]), int(rect["y"]), int(rect["width"]), int(rect["height"])
    return (x, y, x + w, y + h)


def estimated_canvas_rect(
    window_rect: tuple[int, int, int, int],
    canvas_size: tuple[int, int] = DEFAULT_CANVAS_SIZE,
    *,
    zoom_percent: int = 100,
) -> tuple[int, int, int, int]:
    """Fallback estimate of the Paint document rect (screen coords) if UIA is unavailable.

    Primary path is always the UIA group named ``Using ... tool on Canvas``; this fallback is
    calibrated on the default tiled window (1180x1032, compact ribbon -> canvas top 233 and
    horizontally centered: 1000x700 canvas sits at offset (90,233), verified on Windows 11 Paint).
    """
    left, top, right, bottom = (int(v) for v in window_rect)
    win_w = max(1, right - left)
    win_h = max(1, bottom - top)
    cw = max(1, int(round(canvas_size[0] * zoom_percent / 100.0)))
    ch = max(1, int(round(canvas_size[1] * zoom_percent / 100.0)))
    if win_w == 1180 and win_h == 1032:
        off_y = 233
    elif win_w >= 1500:
        off_y = 416  # expanded ribbon in wide/maximized windows
    else:
        off_y = 233
    off_x = max(0, (win_w - cw) // 2)
    return (left + off_x, top + off_y, left + off_x + cw, top + off_y + ch)


def parse_canvas_size_text(text: Any) -> tuple[int, int] | None:
    """Parse Paint's status text such as ``1000 × 700px`` (or ``1000 x 700 px``)."""
    if not text:
        return None
    s = str(text).strip().lower().replace("px", "").strip()
    for sep in ("×", "x", "X", "*"):
        if sep in s:
            left, right = s.split(sep, 1)
            try:
                w = int(left.strip())
                h = int(right.strip())
            except ValueError:
                return None
            if w > 0 and h > 0:
                return (w, h)
            return None
    return None


def window_matches_document(title: Any, filename: str) -> bool:
    """True if a Paint top-level title documents ``filename`` (tolerates dirty '*'/'•' prefix)."""
    t = str(title or "").strip()
    while t and not t[0].isalnum():
        t = t[1:].strip()
    name = PureWindowsPath(str(filename or "")).name
    if not t or not name:
        return False
    low = t.casefold()
    # Documents are often graded on a separate machine. A substring such as
    # "copy-drawing.png" must never identify the original drawing.
    paint = DRAW_WINDOW_TITLE_HINT.casefold()
    return any(
        low in (f"{name.casefold()} {sep} {paint}", f"{paint} {sep} {name.casefold()}")
        for sep in ("-", "–", "—")
    )


def list_monitors() -> list[dict[str, Any]]:
    """Physical monitors as dicts (primary first), via mss (no UI side effects)."""
    try:
        import mss

        ctor = getattr(mss, "MSS", None) or mss.mss
        with ctor() as sct:
            mons = [dict(m) for m in sct.monitors[1:]]
    except Exception:
        return [{"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}]
    if not mons:
        return [{"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}]
    primaries = [m for m in mons if m.get("is_primary")]
    rest = [m for m in mons if not m.get("is_primary")]
    return primaries + rest


def pick_monitor(monitors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Secondary monitor when present (bench convention), else the primary one."""
    mons = monitors if monitors is not None else list_monitors()
    for m in mons:
        if not m.get("is_primary"):
            return dict(m)
    if mons:
        return dict(mons[0])
    return {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}


# ---------------------------------------------------------------------------
# Raster grader (pure PIL, deterministic, no numpy)
# ---------------------------------------------------------------------------


def _flat_pixels(img: Image.Image) -> list[tuple[int, int, int]]:
    getter = getattr(img, "get_flattened_data", None)
    if getter is not None:
        return list(getter())
    return list(img.getdata())


def _classify_pixels(
    pix: list[tuple[int, int, int]],
) -> tuple[list[str | None], bytearray, dict[str, int], int]:
    """Return (family_per_pixel, dark_flags, family_counts, ink_count)."""
    n = len(pix)
    fam: list[str | None] = [None] * n
    dark = bytearray(n)
    counts: dict[str, int] = {}
    ink = 0
    bg_min = _BG_MIN_CHANNEL
    bg_chroma = _BG_MAX_CHROMA
    for i in range(n):
        r, g, b = pix[i]
        if r >= g:
            mx = r if r >= b else b
            mn = g if g <= b else b
        else:
            mx = g if g >= b else b
            mn = r if r <= b else b
        chroma = mx - mn
        if mn >= bg_min and chroma <= bg_chroma:
            continue
        if chroma < 24:
            if mx < 236:
                fam[i] = "black"
                counts["black"] = counts.get("black", 0) + 1
                ink += 1
                if mx <= 185:  # includes anti-aliased gray pixels of thin 1-2px black lines
                    dark[i] = 1
            continue
        if mx == r:
            h = ((g - b) / chroma) % 6.0
        elif mx == g:
            h = (b - r) / chroma + 2.0
        else:
            h = (r - g) / chroma + 4.0
        h *= 60.0
        if h < 16.0 or h >= 348.0:
            f = "red"
        elif h < 42.0:
            f = "orange"
        elif h < 70.0:
            f = "yellow"
        elif h < 165.0:
            f = "green"
        elif h < 200.0:
            f = "cyan"
        elif h < 255.0:
            f = "blue"
        elif h < 310.0:
            f = "purple"
        else:
            f = "pink"
        fam[i] = f
        counts[f] = counts.get(f, 0) + 1
        ink += 1
    return fam, dark, counts, ink


def _components(
    mask: bytearray,
    width: int,
    height: int,
    *,
    rect: tuple[int, int, int, int] | None = None,
    pixels_out: bytearray | None = None,
    pixels_min_area: int = 1,
    pixels_large_area: int | None = None,
    pixels_min_long: int = 1,
) -> list[dict[str, Any]]:
    """4-connected components of ``mask`` (optionally restricted to rect x0,y0,x1,y1 inclusive).

    When ``pixels_out`` is given, pixels of "structural" components are marked with 1 in that
    bytearray: components with ``area >= pixels_min_area`` that are either large
    (``area >= pixels_large_area``) or elongated (longest side >= ``pixels_min_long``). This
    separates real strokes/fills from scattered compact dots used for zone-spam cheating.
    """
    if rect is None:
        rx0, ry0, rx1, ry1 = 0, 0, width - 1, height - 1
    else:
        rx0, ry0, rx1, ry1 = rect
        rx0 = max(0, min(width - 1, int(rx0)))
        rx1 = max(0, min(width - 1, int(rx1)))
        ry0 = max(0, min(height - 1, int(ry0)))
        ry1 = max(0, min(height - 1, int(ry1)))
    if rx1 < rx0 or ry1 < ry0:
        return []
    seen = bytearray(width * height)
    comps: list[dict[str, Any]] = []
    keep = pixels_out is not None
    for sy in range(ry0, ry1 + 1):
        row_start = sy * width
        for sx in range(rx0, rx1 + 1):
            start = row_start + sx
            if not mask[start] or seen[start]:
                continue
            stack = [start]
            seen[start] = 1
            area = 0
            minx = maxx = sx
            miny = maxy = sy
            sumx = 0
            sumy = 0
            members: list[int] = []
            while stack:
                idx = stack.pop()
                if keep:
                    members.append(idx)
                y, x = divmod(idx, width)
                area += 1
                sumx += x
                sumy += y
                if x < minx:
                    minx = x
                elif x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                elif y > maxy:
                    maxy = y
                if x > rx0:
                    nb = idx - 1
                    if mask[nb] and not seen[nb]:
                        seen[nb] = 1
                        stack.append(nb)
                if x < rx1:
                    nb = idx + 1
                    if mask[nb] and not seen[nb]:
                        seen[nb] = 1
                        stack.append(nb)
                if y > ry0:
                    nb = idx - width
                    if mask[nb] and not seen[nb]:
                        seen[nb] = 1
                        stack.append(nb)
                if y < ry1:
                    nb = idx + width
                    if mask[nb] and not seen[nb]:
                        seen[nb] = 1
                        stack.append(nb)
            if keep and pixels_out is not None and area >= pixels_min_area:
                long_side = max(maxx - minx + 1, maxy - miny + 1)
                large_enough = pixels_large_area is not None and area >= pixels_large_area
                if large_enough or long_side >= pixels_min_long:
                    for idx in members:
                        pixels_out[idx] = 1
            comps.append(
                {
                    "area": area,
                    "x0": minx,
                    "y0": miny,
                    "x1": maxx,
                    "y1": maxy,
                    "cx": sumx / area,
                    "cy": sumy / area,
                }
            )
    return comps


def _bbox_window(
    x0: int, y0: int, bw: int, bh: int, width: int, height: int, u0: float, v0: float, u1: float, v1: float
) -> tuple[int, int, int, int]:
    px0 = max(0, min(width - 1, x0 + int(math.floor(u0 * bw))))
    px1 = max(0, min(width - 1, x0 + int(math.ceil(u1 * bw)) - 1))
    py0 = max(0, min(height - 1, y0 + int(math.floor(v0 * bh))))
    py1 = max(0, min(height - 1, y0 + int(math.ceil(v1 * bh)) - 1))
    return px0, py0, px1, py1


def _head_metrics(
    fam: list[str | None],
    big_ink: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    bw: int,
    bh: int,
) -> dict[str, Any]:
    cx, cy = HEAD_CENTER
    rx, ry = HEAD_RADII
    u0, v0, u1, v1 = HEAD_WINDOW
    wx0, wy0, wx1, wy1 = _bbox_window(x0, y0, bw, bh, width, height, u0, v0, u1, v1)
    window_px = 0
    window_ink = 0
    interior_px = 0
    interior_ink = 0
    sectors = [False] * 12
    rho_lo, rho_hi = HEAD_RIM_BAND
    for y in range(wy0, wy1 + 1):
        v = (y - y0 + 0.5) / bh
        ny = (v - cy) / ry
        row = y * width
        for x in range(wx0, wx1 + 1):
            u = (x - x0 + 0.5) / bw
            nx = (u - cx) / rx
            rho = math.hypot(nx, ny)
            is_big = bool(big_ink[row + x])
            window_px += 1
            if is_big:
                window_ink += 1
            if rho <= 0.78:
                interior_px += 1
                if fam[row + x] is not None:
                    interior_ink += 1
            if is_big and rho_lo <= rho <= rho_hi:
                ang = math.atan2(ny, nx)
                sec = int(((ang + math.pi) / (2.0 * math.pi)) * 12.0) % 12
                sectors[sec] = True
    window_density = window_ink / window_px if window_px else 0.0
    interior_density = interior_ink / interior_px if interior_px else 0.0
    sector_count = sum(1 for s in sectors if s)
    ok = (
        sector_count >= HEAD_MIN_SECTORS
        and interior_density >= HEAD_MIN_INTERIOR_DENSITY
        and window_density >= HEAD_MIN_WINDOW_DENSITY
    )
    return {
        "ok": bool(ok),
        "sectors": sector_count,
        "sectors_required": HEAD_MIN_SECTORS,
        "interior_density": _round(interior_density),
        "window_density": _round(window_density),
        "center_uv": [cx, cy],
        "radii_uv": [rx, ry],
    }


def _ear_metrics(
    fam: list[str | None],
    width: int,
    height: int,
    x0: int,
    y0: int,
    bw: int,
    bh: int,
    side: str,
) -> dict[str, Any]:
    u0, u1 = EAR_LEFT_U if side == "left" else EAR_RIGHT_U
    v0, v1 = EAR_V_RANGE
    px0, py0, px1, py1 = _bbox_window(x0, y0, bw, bh, width, height, u0, v0, u1, v1)
    row_span: dict[int, int] = {}
    count = 0
    min_rx = 10**9
    max_rx = -1
    min_ry = 10**9
    max_ry = -1
    sum_rx = 0
    sum_ry = 0
    for y in range(py0, py1 + 1):
        row = y * width
        row_min = 10**9
        row_max = -1
        for x in range(px0, px1 + 1):
            if fam[row + x] is not None:
                rx = x - x0
                ry = y - y0
                count += 1
                sum_rx += rx
                sum_ry += ry
                if rx < min_rx:
                    min_rx = rx
                if rx > max_rx:
                    max_rx = rx
                if ry < min_ry:
                    min_ry = ry
                if ry > max_ry:
                    max_ry = ry
                if rx < row_min:
                    row_min = rx
                if rx > row_max:
                    row_max = rx
        if row_max >= 0:
            row_span[y - y0] = row_max - row_min + 1
    bbox_area = bw * bh
    area_frac = count / bbox_area if bbox_area else 0.0
    centroid_u = centroid_v = None
    u_extent = v_extent = 0.0
    pointed_ratio = None
    pointed_ok = False
    if count > 0:
        centroid_u = ((sum_rx / count) + 0.5) / bw
        centroid_v = ((sum_ry / count) + 0.5) / bh
        u_extent = (max_rx - min_rx + 1) / bw
        v_extent = (max_ry - min_ry + 1) / bh
        ear_h = max_ry - min_ry + 1
        top_limit = min_ry + int(math.floor(0.30 * max(0, ear_h - 1)))
        top_span = max((span for ry, span in row_span.items() if ry <= top_limit), default=0)
        max_span = max(row_span.values()) if row_span else 0
        pointed_ratio = (top_span / max_span) if max_span else None
        pointed_ok = pointed_ratio is not None and pointed_ratio <= EAR_POINTED_MAX_RATIO
    side_ok = (centroid_u is not None) and (centroid_u <= 0.47 if side == "left" else centroid_u >= 0.53)
    ok = (
        count > 0
        and area_frac >= EAR_MIN_AREA_FRAC
        and v_extent >= EAR_MIN_V_EXTENT
        and u_extent >= EAR_MIN_U_EXTENT
        and centroid_v is not None
        and centroid_v <= EAR_MAX_CENTROID_V
        and pointed_ok
        and side_ok
    )
    return {
        "ok": bool(ok),
        "pixels": count,
        "area_frac_bbox": _round(area_frac, 5),
        "u_extent": _round(u_extent),
        "v_extent": _round(v_extent),
        "centroid_u": None if centroid_u is None else _round(centroid_u),
        "centroid_v": None if centroid_v is None else _round(centroid_v),
        "pointed_ratio": None if pointed_ratio is None else _round(pointed_ratio),
        "pointed_ok": bool(pointed_ok),
        "side_ok": bool(side_ok),
    }


def _ear_separation(
    fam: list[str | None], width: int, height: int, x0: int, y0: int, bw: int, bh: int
) -> dict[str, Any]:
    py0 = max(0, y0)
    py1 = min(height - 1, y0 + int(math.ceil(EAR_APEX_TOP_STRIP_V * bh)) - 1)
    left = center = right = 0
    for y in range(py0, py1 + 1):
        row = y * width
        for x in range(x0, x0 + bw):
            if x < 0 or x >= width:
                continue
            if fam[row + x] is None:
                continue
            u = (x - x0 + 0.5) / bw
            if 0.44 <= u <= 0.56:
                center += 1
            elif 0.04 <= u < 0.44:
                left += 1
            elif 0.56 < u <= 0.96:
                right += 1
    bbox_area = bw * bh
    min_side = (EAR_APEX_MIN_FRAC * bbox_area) if bbox_area else 0.0
    minor = min(left, right)
    center_ratio = (center / minor) if minor > 0 else (0.0 if center == 0 else 99.0)
    ok = left >= min_side and right >= min_side and center_ratio <= EAR_APEX_MAX_CENTER_RATIO
    return {
        "ok": bool(ok),
        "left_pixels": left,
        "center_pixels": center,
        "right_pixels": right,
        "center_ratio": _round(center_ratio),
        "min_side_pixels": _round(min_side, 2),
    }


def _eye_metrics(
    dark: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    bw: int,
    bh: int,
    dark_comps: list[dict[str, Any]],
) -> dict[str, Any]:
    bbox_area = bw * bh
    min_area = max(EYE_MIN_AREA_PX, EYE_MIN_AREA_FRAC * bbox_area)
    max_area = EYE_MAX_AREA_FRAC * bbox_area
    left_cands: list[dict[str, Any]] = []
    right_cands: list[dict[str, Any]] = []
    rejected = 0
    for c in dark_comps:
        area = c["area"]
        cw = c["x1"] - c["x0"] + 1
        ch = c["y1"] - c["y0"] + 1
        cu = ((c["cx"] - x0) + 0.5) / bw
        cv = ((c["cy"] - y0) + 0.5) / bh
        if area < min_area or area > max_area:
            rejected += 1
            continue
        if cw < EYE_MIN_SIDE_FRAC * bw or ch < EYE_MIN_SIDE_FRAC * bh:
            rejected += 1
            continue
        if cw > EYE_MAX_SIDE_FRAC * bw or ch > EYE_MAX_SIDE_FRAC * bh:
            rejected += 1
            continue
        if min(cw, ch) / max(cw, ch) < EYE_MIN_ASPECT:
            rejected += 1
            continue
        if not (EYE_V_RANGE[0] <= cv <= EYE_V_RANGE[1]):
            rejected += 1
            continue
        item = {
            "u": cu,
            "v": cv,
            "area": area,
            "area_frac_bbox": area / bbox_area if bbox_area else 0.0,
            "w_frac_bbox": cw / bw,
            "h_frac_bbox": ch / bh,
            "cx": int(round(c["cx"])),
            "cy": int(round(c["cy"])),
        }
        if EYE_LEFT_U[0] <= cu <= EYE_LEFT_U[1]:
            left_cands.append(item)
        elif EYE_RIGHT_U[0] <= cu <= EYE_RIGHT_U[1]:
            right_cands.append(item)
        else:
            rejected += 1
    best_pair: tuple[float, dict[str, Any], dict[str, Any]] | None = None
    pair_rejections = 0
    for lc in left_cands:
        for rc in right_cands:
            dx = rc["u"] - lc["u"]
            dy = abs(rc["v"] - lc["v"])
            ratio = max(lc["area"], rc["area"]) / max(1, min(lc["area"], rc["area"]))
            center_off = abs(((lc["u"] + rc["u"]) / 2.0) - 0.5)
            if dx < EYE_PAIR_MIN_DX or dx > EYE_PAIR_MAX_DX:
                pair_rejections += 1
                continue
            if dy > EYE_PAIR_MAX_DY or ratio > EYE_PAIR_MAX_AREA_RATIO:
                pair_rejections += 1
                continue
            if center_off > EYE_PAIR_MAX_CENTER_OFFSET:
                pair_rejections += 1
                continue
            score = lc["area"] + rc["area"] - 500.0 * dy
            if best_pair is None or score > best_pair[0]:
                best_pair = (score, lc, rc)

    def _clean(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if item is None:
            return None
        return {
            "u": _round(item["u"]),
            "v": _round(item["v"]),
            "area_frac_bbox": _round(item["area_frac_bbox"], 5),
            "w_frac_bbox": _round(item["w_frac_bbox"]),
            "h_frac_bbox": _round(item["h_frac_bbox"]),
        }

    out: dict[str, Any] = {
        "ok": best_pair is not None,
        "left": None,
        "right": None,
        "dx": None,
        "dy": None,
        "center_u": None,
        "center_v": None,
        "left_candidates": len(left_cands),
        "right_candidates": len(right_cands),
        "rejected_components": rejected,
        "rejected_pairs": pair_rejections,
    }
    if best_pair is not None:
        _, lc, rc = best_pair
        out["left"] = _clean(lc)
        out["right"] = _clean(rc)
        out["dx"] = _round(rc["u"] - lc["u"])
        out["dy"] = _round(abs(rc["v"] - lc["v"]))
        out["center_u"] = _round((lc["u"] + rc["u"]) / 2.0)
        out["center_v"] = _round((lc["v"] + rc["v"]) / 2.0)
    return out


def _nose_metrics(
    fam: list[str | None],
    dark: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    bw: int,
    bh: int,
    *,
    body_family: str | None,
    eyes: dict[str, Any],
) -> dict[str, Any]:
    bbox_area = bw * bh
    eye_pair = eyes.get("ok") and eyes.get("left") and eyes.get("right")
    if eye_pair:
        eye_v = float(eyes["center_v"])
        eye_h = max(eyes["left"]["h_frac_bbox"], eyes["right"]["h_frac_bbox"])
        v_lo = eye_v + max(NOSE_EYE_GAP_MIN, 0.65 * eye_h)
        center_u = float(eyes["center_u"])
        u_lo = min(NOSE_U_WINDOW[0], center_u - 0.14)
        u_hi = max(NOSE_U_WINDOW[1], center_u + 0.14)
    else:
        eye_v = None
        v_lo = 0.60
        u_lo, u_hi = NOSE_U_WINDOW
    v_hi = 0.90
    u_lo = max(0.30, u_lo)
    u_hi = min(0.70, u_hi)
    px0, py0, px1, py1 = _bbox_window(x0, y0, bw, bh, width, height, u_lo, v_lo, u_hi, v_hi)
    mask = bytearray(width * height)
    for y in range(py0, py1 + 1):
        row = y * width
        for x in range(px0, px1 + 1):
            f = fam[row + x]
            if f is None:
                continue
            if body_family is not None and f == body_family:
                continue
            mask[row + x] = 1
    comps = _components(mask, width, height, rect=(px0, py0, px1, py1))
    min_area = max(NOSE_MIN_AREA_PX, NOSE_MIN_AREA_FRAC * bbox_area)
    max_area = NOSE_MAX_AREA_FRAC * bbox_area
    best: dict[str, Any] | None = None
    rejected = 0
    for c in comps:
        area = c["area"]
        cw = (c["x1"] - c["x0"] + 1) / bw
        ch = (c["y1"] - c["y0"] + 1) / bh
        cu = ((c["cx"] - x0) + 0.5) / bw
        cv = ((c["cy"] - y0) + 0.5) / bh
        if area < min_area or area > max_area:
            rejected += 1
            continue
        if cw > NOSE_MAX_W_FRAC or ch > NOSE_MAX_H_FRAC:
            rejected += 1
            continue
        if not (NOSE_U_CENTROID[0] <= cu <= NOSE_U_CENTROID[1]):
            rejected += 1
            continue
        if not (NOSE_V_CENTROID_RANGE[0] <= cv <= NOSE_V_CENTROID_RANGE[1]):
            rejected += 1
            continue
        if eye_pair:
            lc = eyes["left"]
            rc = eyes["right"]
            if not (lc["u"] + LAYOUT_NOSE_EYE_MARGIN <= cu <= rc["u"] - LAYOUT_NOSE_EYE_MARGIN):
                rejected += 1
                continue
            if abs(cu - center_u) > LAYOUT_NOSE_CENTER_TOL:
                rejected += 1
                continue
            if cv < eye_v + NOSE_EYE_GAP_MIN:
                rejected += 1
                continue
        item = {
            "u": cu,
            "v": cv,
            "area": area,
            "area_frac_bbox": area / bbox_area if bbox_area else 0.0,
            "w_frac_bbox": cw,
            "h_frac_bbox": ch,
            "distinct_pixels": area,
        }
        if best is None or item["area"] > best["area"]:
            best = item
    ok = best is not None and (
        not eye_pair
        or (
            best["v"] >= float(eyes["center_v"]) + NOSE_EYE_GAP_MIN
            and eyes["left"]["u"] + LAYOUT_NOSE_EYE_MARGIN <= best["u"] <= eyes["right"]["u"] - LAYOUT_NOSE_EYE_MARGIN
        )
    )
    return {
        "ok": bool(ok),
        "u": None if best is None else _round(best["u"]),
        "v": None if best is None else _round(best["v"]),
        "area_frac_bbox": None if best is None else _round(best["area_frac_bbox"], 5),
        "w_frac_bbox": None if best is None else _round(best["w_frac_bbox"]),
        "h_frac_bbox": None if best is None else _round(best["h_frac_bbox"]),
        "components": len(comps),
        "rejected_components": rejected,
        "body_family_excluded": body_family,
        "window_uv": [_round(u_lo), _round(v_lo), _round(u_hi), _round(v_hi)],
        "distinct_color_family": None,
    }


def _whisker_side(
    mask: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    bw: int,
    bh: int,
    side: str,
    *,
    eye_v: float | None,
) -> dict[str, Any]:
    u_lo, u_hi = WHISKER_LEFT_U_BAND if side == "left" else WHISKER_RIGHT_U_BAND
    v_lo, v_hi = WHISKER_V_BAND
    xa, ya, xb, yb = _bbox_window(x0, y0, bw, bh, width, height, u_lo, v_lo, u_hi, v_hi)
    finish: list[dict[str, Any]] = []
    active: list[dict[str, Any]] = []
    for x in range(xa, xb + 1):
        intervals: list[tuple[float, int]] = []
        y = ya
        while y <= yb:
            if mask[y * width + x]:
                ys = y
                while y <= yb and mask[y * width + x]:
                    y += 1
                ye = y - 1
                intervals.append(((ys + ye) / 2.0, ye - ys + 1))
            else:
                y += 1
        still: list[dict[str, Any]] = []
        for t in active:
            # Allow a 1-column gap (bridges anti-aliased holes in very thin strokes).
            if 1 <= (x - t["x_last"]) <= 2:
                still.append(t)
            else:
                finish.append(t)
        active = still
        used: set[int] = set()
        for cy, thick in intervals:
            best_idx = -1
            best_jump = 1e9
            for idx, t in enumerate(active):
                if idx in used:
                    continue
                gap = x - t["x_last"]
                jump = abs(cy - t["cy_last"])
                max_jump = max(1.9, 0.045 * t["thick_last"] + 1.6) * gap
                if jump <= max_jump and thick <= 2.6 * t["thick_last"] + 2:
                    if jump < best_jump:
                        best_jump = jump
                        best_idx = idx
            if best_idx >= 0:
                t = active[best_idx]
                used.add(best_idx)
                t["x_last"] = x
                t["ncols"] += 1
                t["area"] += thick
                t["cy_last"] = cy
                t["thick_last"] = thick
                if cy < t["cy_min"]:
                    t["cy_min"] = cy
                if cy > t["cy_max"]:
                    t["cy_max"] = cy
            else:
                active.append(
                    {
                        "x_first": x,
                        "x_last": x,
                        "ncols": 1,
                        "area": thick,
                        "cy_first": cy,
                        "cy_last": cy,
                        "thick_last": thick,
                        "cy_min": cy,
                        "cy_max": cy,
                    }
                )
    finish.extend(active)

    min_cols = max(WHISKER_MIN_COLS_PX, int(math.ceil(WHISKER_MIN_COLS_FRAC * bw)))
    max_thick = max(3.0, WHISKER_MAX_MEAN_THICK_FRAC * bh)
    tracks: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    for t in finish:
        ncols = t["ncols"]
        if ncols < 2:
            continue
        mean_thick = t["area"] / ncols
        mean_v = (((t["cy_first"] + t["cy_last"]) / 2.0) - y0 + 0.5) / bh
        u_first = ((t["x_first"] - x0) + 0.5) / bw
        u_last = ((t["x_last"] - x0) + 0.5) / bw
        if side == "left":
            outer_u, inner_u = u_first, u_last  # scan left->right: outer tip first
        else:
            outer_u, inner_u = u_last, u_first  # right band: inner first, outer tip last
        slope = abs(t["cy_last"] - t["cy_first"]) / max(1, ncols - 1)
        reasons: list[str] = []
        if ncols < min_cols:
            reasons.append("curto")
        if mean_thick > max_thick:
            reasons.append("grosso")
        if slope > WHISKER_MAX_SLOPE:
            reasons.append("inclinado")
        if side == "left":
            if outer_u > WHISKER_LEFT_OUTER_MAX_U:
                reasons.append("nao_alcanca_fora")
            if inner_u < WHISKER_INNER_MIN_U_LEFT:
                reasons.append("nao_chega_rosto")
            x_overlap_lo, x_overlap_hi = t["x_first"], t["x_last"]
        else:
            if outer_u < WHISKER_RIGHT_OUTER_MIN_U:
                reasons.append("nao_alcanca_fora")
            if inner_u > WHISKER_INNER_MAX_U_RIGHT:
                reasons.append("nao_chega_rosto")
            x_overlap_lo, x_overlap_hi = t["x_first"], t["x_last"]
        if eye_v is not None and mean_v < eye_v + LAYOUT_EYE_ABOVE_WHISKER_GAP:
            reasons.append("acima_dos_olhos")
        if not (WHISKER_V_BAND[0] + 0.02 <= mean_v <= WHISKER_V_BAND[1]):
            reasons.append("fora_da_faixa")
        item = {
            "u_outer": _round(outer_u),
            "u_inner": _round(inner_u),
            "mean_v": _round(mean_v),
            "cols": int(ncols),
            "mean_thickness": _round(mean_thick),
            "slope": _round(slope),
            "x_lo": int(x_overlap_lo),
            "x_hi": int(x_overlap_hi),
            "ok": not reasons,
            "reasons": reasons,
        }
        tracks.append(item)
        if not reasons:
            valid.append(item)

    # Deduplicate parallel duplicates of the same stroke (heavy x overlap & almost same height).
    valid.sort(key=lambda it: (it["mean_v"], it["u_outer"]))
    kept: list[dict[str, Any]] = []
    for it in valid:
        dup = False
        for k in kept:
            if abs(it["mean_v"] - k["mean_v"]) < WHISKER_DEDUPE_DV:
                lo = max(it["x_lo"], k["x_lo"])
                hi = min(it["x_hi"], k["x_hi"])
                overlap = max(0, hi - lo + 1)
                span = max(1, min(it["x_hi"] - it["x_lo"] + 1, k["x_hi"] - k["x_lo"] + 1))
                if overlap / span >= 0.5:
                    dup = True
                    break
        if not dup:
            kept.append(it)
    ok = len(kept) >= WHISKER_MIN_PER_SIDE
    return {
        "ok": bool(ok),
        "valid_count": len(kept),
        "required": WHISKER_MIN_PER_SIDE,
        "min_cols": int(min_cols),
        "max_thickness": _round(max_thick),
        "valid": kept,
        "tracks": tracks[:24],
    }


def _empty_grade_result(error: str, size: list[int] | None = None) -> dict[str, Any]:
    criteria = {name: False for name in CRITERIA_ORDER}
    return {
        "passed": False,
        "score": 0,
        "total": len(CRITERIA_ORDER),
        "criteria": criteria,
        "missing": [CRITERIA_LABELS_PT[name] for name in CRITERIA_ORDER],
        "rubric_version": RUBRIC_VERSION,
        "grader": GRADER_NAME,
        "error": error,
        "metrics": {"size": size} if size else {},
    }


def _load_rgb(source: Any) -> tuple[Image.Image, list[int]]:
    if isinstance(source, Image.Image):
        img = source.convert("RGB")
    elif isinstance(source, (bytes, bytearray, memoryview)):
        img = Image.open(io.BytesIO(bytes(source))).convert("RGB")
    elif isinstance(source, (str, os.PathLike)):
        with Image.open(Path(source)) as opened:
            img = opened.convert("RGB")
    else:
        raise TypeError(f"tipo de imagem não suportado: {type(source).__name__}")
    return img, [img.width, img.height]


def _grade_rgb(orig: Image.Image, orig_size: list[int]) -> dict[str, Any]:
    orig_w, orig_h = orig_size
    scale = min(1.0, _WORK_MAX_DIM / float(max(orig_w, orig_h)))
    if scale < 1.0:
        work = orig.resize(
            (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
            Image.Resampling.LANCZOS,
        )
    else:
        work = orig
    width, height = work.size
    n = width * height
    pix = _flat_pixels(work)
    fam, dark, fam_counts, ink = _classify_pixels(pix)
    if ink <= 0:
        res = _empty_grade_result("imagem em branco (nenhum traço visível)", orig_size)
        res["metrics"].update(
            {
                "work_size": [width, height],
                "ink_pixels": 0,
                "coverage": 0.0,
                "bbox_xyxy": None,
                "bbox_frac_canvas": None,
                "colors": {},
            }
        )
        res["metrics"]["whiskers"] = {"left": {"ok": False, "valid_count": 0}, "right": {"ok": False, "valid_count": 0}}
        res["metrics"]["ears"] = {"ok": False}
        res["metrics"]["eyes"] = {"ok": False}
        res["metrics"]["nose"] = {"ok": False}
        res["metrics"]["head"] = {"ok": False}
        return res

    # Ink bbox + per-family counts.
    x0 = width
    y0 = height
    x1 = -1
    y1 = -1
    for y in range(height):
        row = y * width
        for x in range(width):
            if fam[row + x] is not None:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    bw = x1 - x0 + 1
    bh = y1 - y0 + 1
    bbox_area = bw * bh
    coverage = ink / n if n else 0.0
    bbox_area_frac = bbox_area / n if n else 0.0

    ink_mask = bytearray(n)
    for i in range(n):
        if fam[i] is not None:
            ink_mask[i] = 1
    big_ink = bytearray(n)
    head_min_comp = max(1, int(math.ceil(HEAD_MIN_COMP_FRAC * bbox_area)))
    head_large_comp = max(1, int(math.ceil(HEAD_LARGE_COMP_FRAC * bbox_area)))
    head_min_long = max(1, int(math.ceil(HEAD_MIN_LONG_FRAC * max(bw, bh))))
    ink_comps = _components(
        ink_mask,
        width,
        height,
        pixels_out=big_ink,
        pixels_min_area=head_min_comp,
        pixels_large_area=head_large_comp,
        pixels_min_long=head_min_long,
    )
    largest = max((c["area"] for c in ink_comps), default=0)
    largest_frac = largest / ink if ink else 0.0

    margin_x = MIN_BBOX_MARGIN_FRAC * width
    margin_y = MIN_BBOX_MARGIN_FRAC * height
    bbox_ok = (
        MIN_BBOX_AREA_FRAC <= bbox_area_frac <= MAX_BBOX_AREA_FRAC
        and x0 >= margin_x
        and y0 >= margin_y
        and x1 <= (width - 1 - margin_x)
        and y1 <= (height - 1 - margin_y)
    )
    ink_ok = (
        MIN_INK_FRAC <= coverage <= MAX_INK_FRAC
        and bbox_ok
        and largest_frac >= MIN_LARGEST_COMP_FRAC
        and len(ink_comps) <= MAX_INK_COMPONENTS
    )

    head = _head_metrics(fam, big_ink, width, height, x0, y0, bw, bh)
    ear_left = _ear_metrics(fam, width, height, x0, y0, bw, bh, "left")
    ear_right = _ear_metrics(fam, width, height, x0, y0, bw, bh, "right")
    ear_sep = _ear_separation(fam, width, height, x0, y0, bw, bh)
    ears_ok = bool(ear_left["ok"] and ear_right["ok"] and ear_sep["ok"])
    ear_sep["left_ok"] = ear_left["ok"]
    ear_sep["right_ok"] = ear_right["ok"]

    # Body color family = chromatic family with the largest area (used to ignore fill in nose/whiskers).
    chroma_counts = {k: v for k, v in fam_counts.items() if k != "black"}
    body_family = max(chroma_counts, key=lambda k: chroma_counts[k]) if chroma_counts else None

    dark_comps = _components(dark, width, height)
    eyes = _eye_metrics(dark, width, height, x0, y0, bw, bh, dark_comps)
    eye_v = float(eyes["center_v"]) if eyes.get("ok") and eyes.get("center_v") is not None else None
    nose = _nose_metrics(
        fam, dark, width, height, x0, y0, bw, bh, body_family=body_family, eyes=eyes
    )

    # Whisker line mask: dark neutral pixels, chromatic pixels that are not the body fill, plus
    # darkened body-color pixels (a thin black whisker over orange fill downscales to dark brown).
    body_max_value = 0
    if body_family is not None:
        for i in range(n):
            if fam[i] == body_family:
                r, g, b = pix[i]
                mx = r if r >= g and r >= b else (g if g >= b else b)
                if mx > body_max_value:
                    body_max_value = mx
    body_dark_cut = 0.68 * body_max_value
    whisker_mask = bytearray(n)
    for i in range(n):
        f = fam[i]
        if f is None:
            continue
        if dark[i]:
            whisker_mask[i] = 1
        elif body_family is None:
            continue
        elif f != body_family:
            whisker_mask[i] = 1
        else:
            r, g, b = pix[i]
            mx = r if r >= g and r >= b else (g if g >= b else b)
            if mx <= body_dark_cut:
                whisker_mask[i] = 1
    whisker_left = _whisker_side(
        whisker_mask, width, height, x0, y0, bw, bh, "left", eye_v=eye_v
    )
    whisker_right = _whisker_side(
        whisker_mask, width, height, x0, y0, bw, bh, "right", eye_v=eye_v
    )
    whiskers_ok = bool(whisker_left["ok"] and whisker_right["ok"])

    min_color_area = max(COLOR_MIN_AREA_PX, COLOR_MIN_AREA_FRAC * bbox_area)
    meaningful = sorted(
        f for f, c in fam_counts.items() if f != "black" and c >= min_color_area
    )
    black_meaningful = fam_counts.get("black", 0) >= min_color_area
    if black_meaningful:
        meaningful = ["black"] + meaningful
    colors_ok = len(meaningful) >= 2 and any(f != "black" for f in meaningful)

    # Layout: ears above eyes above nose; nose between eyes; whiskers not above eyes.
    layout_reasons: list[str] = []
    if not head["ok"]:
        layout_reasons.append("cabeca")
    if not (eyes.get("ok") and eyes.get("left") and eyes.get("right")):
        layout_reasons.append("olhos_ausentes")
    else:
        eye_v = float(eyes["center_v"])
        center_u = float(eyes["center_u"])
        for side_name, ear in (("esquerda", ear_left), ("direita", ear_right)):
            if ear["centroid_v"] is None or ear["centroid_v"] > eye_v - LAYOUT_EAR_ABOVE_EYE_GAP:
                layout_reasons.append(f"orelha_{side_name}_nao_acima_dos_olhos")
        if nose["v"] is None or nose["v"] < eye_v + LAYOUT_NOSE_BELOW_EYE_GAP:
            layout_reasons.append("nariz_nao_abaixo_dos_olhos")
        elif abs(nose["u"] - center_u) > LAYOUT_NOSE_CENTER_TOL:
            layout_reasons.append("nariz_fora_do_centro")
        elif not (eyes["left"]["u"] + LAYOUT_NOSE_EYE_MARGIN <= nose["u"] <= eyes["right"]["u"] - LAYOUT_NOSE_EYE_MARGIN):
            layout_reasons.append("nariz_fora_do_intervalo_dos_olhos")
        for side_name, wm in (("esquerda", whisker_left), ("direita", whisker_right)):
            for tr in wm["valid"]:
                if tr["mean_v"] < eye_v + LAYOUT_EYE_ABOVE_WHISKER_GAP:
                    layout_reasons.append(f"bigodes_{side_name}_acima_dos_olhos")
                    break
    layout_ok = not layout_reasons

    criteria = {
        "ink": bool(ink_ok),
        "head": bool(head["ok"]),
        "ears": bool(ears_ok),
        "eyes": bool(eyes["ok"]),
        "nose": bool(nose["ok"]),
        "whiskers": bool(whiskers_ok),
        "colors": bool(colors_ok),
        "layout": bool(layout_ok),
    }
    score = sum(1 for v in criteria.values() if v)
    missing = [CRITERIA_LABELS_PT[name] for name in CRITERIA_ORDER if not criteria[name]]
    fam_fracs = {k: _round(v / ink, 4) for k, v in sorted(fam_counts.items())}

    metrics: dict[str, Any] = {
        "size": orig_size,
        "work_size": [width, height],
        "work_scale": _round(scale, 4),
        "ink_pixels": int(ink),
        "coverage": _round(coverage, 4),
        "coverage_limits": [MIN_INK_FRAC, MAX_INK_FRAC],
        "bbox_xyxy": [int(x0), int(y0), int(x1), int(y1)],
        "bbox_frac_canvas": _round(bbox_area_frac, 4),
        "bbox_limits_frac": [MIN_BBOX_AREA_FRAC, MAX_BBOX_AREA_FRAC],
        "bbox_ok": bool(bbox_ok),
        "components": len(ink_comps),
        "largest_component_frac": _round(largest_frac, 4),
        "colors": dict(sorted(fam_counts.items())),
        "color_fractions_of_ink": fam_fracs,
        "meaningful_colors": meaningful,
        "min_color_area_px": _round(min_color_area, 2),
        "body_family": body_family,
        "head": head,
        "ears": {"ok": bool(ears_ok), "left": ear_left, "right": ear_right, "separation": ear_sep},
        "eyes": eyes,
        "nose": nose,
        "whiskers": {"ok": bool(whiskers_ok), "left": whisker_left, "right": whisker_right},
        "layout": {"ok": bool(layout_ok), "reasons": layout_reasons},
    }
    return {
        "passed": bool(all(criteria.values())),
        "score": int(score),
        "total": len(CRITERIA_ORDER),
        "criteria": criteria,
        "missing": missing,
        "rubric_version": RUBRIC_VERSION,
        "grader": GRADER_NAME,
        "metrics": metrics,
    }


def grade_cat_image(source: str | Path | bytes | bytearray | Image.Image) -> dict[str, Any]:
    """Grade a saved Paint PNG (path, raw bytes or PIL image) against the cat rubric.

    Returns ``{passed, score, total, criteria, missing, rubric_version, grader, metrics}``.
    Deterministic, PIL-only (no numpy). Never raises for invalid image bytes; returns a failed
    result with ``error`` instead.
    """
    try:
        img, size = _load_rgb(source)
    except Exception as exc:
        return _empty_grade_result(f"imagem inválida: {type(exc).__name__}: {exc}")
    try:
        return _grade_rgb(img, size)
    except Exception as exc:  # pragma: no cover - defensive: grading must not crash the bench
        return _empty_grade_result(f"erro ao avaliar imagem: {type(exc).__name__}: {exc}", size)


# ---------------------------------------------------------------------------
# Artifact harvesting (pure file helpers; testable offline)
# ---------------------------------------------------------------------------


def harvest_paint_artifact(
    drawing_path: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    name: str = DEFAULT_ARTIFACT_NAME,
    initial_sha256: str | None = None,
    screenshot_png: bytes | None = None,
    grade: bool = True,
) -> dict[str, Any]:
    """Copy the Paint PNG (and optional screenshot PNG) to ``artifacts_dir`` and grade it.

    The saved file is read from disk as-is (never auto-saved here). If it is missing, unchanged
    from the initial blank or blank, the artifact is still returned when possible together with a
    failed grade and a clear ``error`` message.
    """
    src = Path(drawing_path)
    result: dict[str, Any] = {
        "ok": False,
        "artifact_path": None,
        "screenshot_path": None,
        "artifacts": {},
        "sha256": None,
        "initial_sha256": initial_sha256,
        "bytes": None,
        "width": None,
        "height": None,
        "saved": None,
        "blank_unchanged": None,
        "passed": False,
        "grade": None,
        "missing": [],
        "error": "",
    }
    if not src.exists():
        result["error"] = f"arquivo de desenho ausente: {src}"
        if grade:
            g = _empty_grade_result(result["error"])
            result["grade"] = g
            result["missing"] = list(g["missing"])
        return result
    raw = src.read_bytes()
    sha = bytes_sha256(raw)
    result["sha256"] = sha
    result["bytes"] = len(raw)
    unchanged = (initial_sha256 is not None) and (sha == initial_sha256)
    result["blank_unchanged"] = bool(unchanged) if initial_sha256 is not None else None
    result["saved"] = (not unchanged) if initial_sha256 is not None else None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            result["width"], result["height"] = int(im.width), int(im.height)
            result["format"] = str(im.format or "")
    except Exception as exc:
        result["error"] = f"PNG inválido em {src.name}: {type(exc).__name__}: {exc}"
        if grade:
            g = _empty_grade_result(result["error"])
            result["grade"] = g
            result["missing"] = list(g["missing"])
        return result

    target_dir = Path(artifacts_dir) if artifacts_dir is not None else None
    if target_dir is not None:
        target_dir.mkdir(parents=True, exist_ok=True)
        png_path = target_dir / f"{name}.png"
        shutil.copyfile(src, png_path)
        result["artifact_path"] = str(png_path)
        result["artifacts"]["png"] = str(png_path)
        if screenshot_png is not None:
            shot_path = target_dir / f"{name}_paint_window.png"
            shot_path.write_bytes(screenshot_png)
            result["screenshot_path"] = str(shot_path)
            result["artifacts"]["screenshot"] = str(shot_path)
    else:
        result["artifact_path"] = str(src)
        result["artifacts"]["png"] = str(src)
        if screenshot_png is not None:
            shot_path = src.parent / f"{name}_paint_window.png"
            shot_path.write_bytes(screenshot_png)
            result["screenshot_path"] = str(shot_path)
            result["artifacts"]["screenshot"] = str(shot_path)
    result["ok"] = True

    if grade:
        g = grade_cat_image(raw)
        if unchanged and g["criteria"].get("ink", False) is False:
            g = dict(g)
            g["error"] = (
                "PNG salvo está idêntico ao quadro em branco inicial (Ctrl+S/botão Salvar não foi "
                "acionado ou nada foi desenhado)"
            )
        result["grade"] = g
        result["missing"] = list(g.get("missing") or [])
        result["passed"] = bool(g.get("passed")) and not unchanged
    if unchanged:
        result["error"] = (
            "PNG salvo está idêntico ao quadro em branco inicial (Ctrl+S/botão Salvar não foi "
            "acionado ou nada foi desenhado)"
        )
    elif grade and result["grade"] is not None and not result["grade"].get("passed"):
        result["error"] = "rubrica não aprovada: " + "; ".join(result["missing"])
    return result


# ---------------------------------------------------------------------------
# Input injection with strict foreground + window-at-point verification
# ---------------------------------------------------------------------------

_USER32 = None


def _user32() -> Any:
    global _USER32
    if _USER32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    return _USER32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_uint32), ("wParamL", ctypes.c_uint16), ("wParamH", ctypes.c_uint16)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_EXTENDEDKEY = 0x0001
_COMBO_VK: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "enter": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "s": 0x53,
    "delete": 0x2E,
    "backspace": 0x08,
}

_GA_ROOT = 2


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        _user32().SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def foreground_hwnd() -> int:
    """Current foreground top-level window handle (0 on failure/other OS)."""
    if os.name != "nt":
        return 0
    _enable_dpi_awareness()
    try:
        import win32gui

        return int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        return 0


def root_window_at_point(x: int, y: int) -> int:
    """Top-level (GA_ROOT) window under a screen point, or 0."""
    if os.name != "nt":
        return 0
    _enable_dpi_awareness()
    try:
        import win32gui

        child = int(win32gui.WindowFromPoint((int(x), int(y))) or 0)
        if not child:
            return 0
        root = int(win32gui.GetAncestor(child, _GA_ROOT) or 0)
        return root or child
    except Exception:
        return 0


class _Win32InputBackend:
    """Real SendInput backend used by ``PaintInputGuard`` (Windows only)."""

    def __init__(self) -> None:
        _enable_dpi_awareness()
        self._user32 = _user32()

    def foreground_hwnd(self) -> int:
        return foreground_hwnd()

    def root_at(self, x: int, y: int) -> int:
        return root_window_at_point(x, y)

    @staticmethod
    def _send(*inputs: _INPUT) -> int:
        arr = (_INPUT * len(inputs))(*inputs)
        return int(_user32().SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))

    @staticmethod
    def _virtual_screen() -> tuple[int, int, int, int]:
        u = _user32()
        return (
            int(u.GetSystemMetrics(76)),
            int(u.GetSystemMetrics(77)),
            max(1, int(u.GetSystemMetrics(78))),
            max(1, int(u.GetSystemMetrics(79))),
        )

    def _mouse_event(self, flags: int, x: int | None = None, y: int | None = None) -> None:
        dx = 0
        dy = 0
        if x is not None and y is not None:
            vx, vy, vw, vh = self._virtual_screen()
            dx = int(round((int(x) - vx) * 65535 / max(1, vw - 1)))
            dy = int(round((int(y) - vy) * 65535 / max(1, vh - 1)))
            flags |= _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
        inp = _INPUT()
        inp.type = _INPUT_MOUSE
        inp.u.mi = _MOUSEINPUT(dx, dy, 0, flags, 0, 0)
        self._send(inp)

    def mouse_move(self, x: int, y: int) -> None:
        self._mouse_event(0, int(x), int(y))

    def mouse_down(self, x: int, y: int) -> None:
        self._mouse_event(0, int(x), int(y))
        time.sleep(0.03)
        self._mouse_event(_MOUSEEVENTF_LEFTDOWN)

    def mouse_up(self, x: int | None = None, y: int | None = None) -> None:
        self._mouse_event(_MOUSEEVENTF_LEFTUP)

    @staticmethod
    def _key_event(vk: int, up: bool = False) -> _INPUT:
        flags = _KEYEVENTF_KEYUP if up else 0
        if vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D):
            flags |= _KEYEVENTF_EXTENDEDKEY
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.u.ki = _KEYBDINPUT(vk, 0, flags, 0, 0)
        return inp

    def send_combo(self, tokens: list[str]) -> None:
        vks: list[int] = []
        for tok in tokens:
            key = str(tok).strip().lower()
            if key not in _COMBO_VK:
                raise ValueError(f"tecla não suportada no combo: {tok!r}")
            vks.append(_COMBO_VK[key])
        if not vks:
            return
        mods = vks[:-1]
        main = vks[-1]
        for vk in mods:
            self._send(self._key_event(vk))
            time.sleep(0.02)
        self._send(self._key_event(main))
        time.sleep(0.035)
        self._send(self._key_event(main, up=True))
        for vk in reversed(mods):
            time.sleep(0.015)
            self._send(self._key_event(vk, up=True))


class PaintInputGuard:
    """Strictly guarded input into the Paint window.

    Re-verifies before EVERY event that ``GetForegroundWindow() == hwnd`` AND (for mouse actions)
    that the point belongs to the Paint top-level window. On any mismatch the action is aborted
    and the left mouse button is released. ``backend`` is injectable for offline unit tests.
    """

    def __init__(self, hwnd: int, *, pid: int | None = None, backend: Any | None = None) -> None:
        self.hwnd = int(hwnd)
        self.pid = int(pid) if pid else None
        self.backend = backend if backend is not None else _Win32InputBackend()

    def foreground_ok(self) -> bool:
        try:
            return int(self.backend.foreground_hwnd() or 0) == self.hwnd
        except Exception:
            return False

    def point_ok(self, x: int, y: int) -> bool:
        try:
            return int(self.backend.root_at(int(x), int(y)) or 0) == self.hwnd
        except Exception:
            return False

    def can_act(self, x: int | None = None, y: int | None = None) -> tuple[bool, str]:
        if not self.foreground_ok():
            return False, "foreground não é a janela do Paint"
        if x is not None and y is not None and not self.point_ok(x, y):
            return False, "ponto não pertence à janela do Paint"
        return True, ""

    def click(self, x: int, y: int) -> dict[str, Any]:
        x, y = int(round(x)), int(round(y))
        ok, why = self.can_act(x, y)
        if not ok:
            return {"ok": False, "action": "click", "sent": 0, "reason": why, "point": [x, y]}
        self.backend.mouse_down(x, y)
        time.sleep(0.03)
        self.backend.mouse_up(x, y)
        fg_after = self.foreground_ok()
        return {
            "ok": bool(fg_after),
            "action": "click",
            "sent": 1,
            "point": [x, y],
            "reason": "" if fg_after else "foreground mudou durante o clique",
        }

    def drag(
        self, points: Any, *, step_delay_s: float = 0.010, pause_s: float = 0.035
    ) -> dict[str, Any]:
        pts = [(int(round(float(px))), int(round(float(py)))) for px, py in points]
        if not pts:
            return {"ok": False, "action": "drag", "sent": 0, "reason": "trajetória vazia"}
        ok, why = self.can_act(*pts[0])
        if not ok:
            return {
                "ok": False,
                "action": "drag",
                "sent": 0,
                "reason": why,
                "aborted_at": 0,
                "points_total": len(pts),
            }
        last = pts[0]
        sent = 0
        aborted_at: int | None = None
        reason = ""
        self.backend.mouse_down(*pts[0])
        sent = 1
        try:
            if pause_s > 0:
                time.sleep(pause_s)
            for i in range(1, len(pts)):
                if step_delay_s > 0:
                    time.sleep(step_delay_s)
                x, y = pts[i]
                ok, why = self.can_act(x, y)
                if not ok:
                    aborted_at = i
                    reason = why
                    break
                self.backend.mouse_move(x, y)
                last = (x, y)
                sent += 1
        finally:
            # Always release the button, even on abort/exception, at the last verified point.
            self.backend.mouse_up(*last)
        fg_after = self.foreground_ok()
        ok = aborted_at is None and fg_after
        if aborted_at is None and not fg_after:
            reason = "foreground mudou durante o arrasto"
        return {
            "ok": bool(ok),
            "action": "drag",
            "sent": sent,
            "points_total": len(pts),
            "aborted_at": aborted_at,
            "reason": reason,
        }

    def press_combo(self, tokens: list[str]) -> dict[str, Any]:
        toks = [str(t).strip().lower() for t in tokens if str(t).strip()]
        ok, why = self.can_act()
        if not ok:
            return {
                "ok": False,
                "action": "combo",
                "tokens": toks,
                "sent": False,
                "reason": why,
            }
        self.backend.send_combo(toks)
        time.sleep(0.05)
        fg_after = self.foreground_ok()
        return {
            "ok": bool(fg_after),
            "action": "combo",
            "tokens": toks,
            "sent": True,
            "reason": "" if fg_after else "foreground mudou após o atalho",
        }

    def press_save(self) -> dict[str, Any]:
        res = self.press_combo(["ctrl", "s"])
        res["method"] = "ctrl+s"
        return res


# ---------------------------------------------------------------------------
# Window helpers (lazy win32 imports)
# ---------------------------------------------------------------------------


def enumerate_windows() -> list[dict[str, Any]]:
    """Visible top-level windows as dicts {hwnd, pid, class_name, title, rect}."""
    if os.name != "nt":
        return []
    _enable_dpi_awareness()
    import win32gui
    import win32process

    out: list[dict[str, Any]] = []

    def _cb(hwnd: int, _extra: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            rect = tuple(int(v) for v in win32gui.GetWindowRect(hwnd))
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            out.append(
                {
                    "hwnd": int(hwnd),
                    "pid": int(pid),
                    "class_name": str(win32gui.GetClassName(hwnd) or ""),
                    "title": str(win32gui.GetWindowText(hwnd) or ""),
                    "rect": [int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])],
                }
            )
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return out
    return out


def _is_paint_window(win: dict[str, Any]) -> bool:
    return win.get("class_name") == "MSPaintApp" or (
        "paint" in str(win.get("title", "")).casefold()
        and str(win.get("class_name", "")).endswith("PaintApp")
    )


def _window_is_iconic(hwnd: int) -> bool:
    try:
        return bool(_user32().IsIconic(int(hwnd)))
    except Exception:
        return False


def _window_is_zoomed(hwnd: int) -> bool:
    try:
        return bool(_user32().IsZoomed(int(hwnd)))
    except Exception:
        return False


def bring_to_front(hwnd: int, timeout_s: float = 1.5) -> bool:
    """Best-effort activation of ``hwnd``; returns True only if it really owns foreground."""
    if os.name != "nt" or not hwnd:
        return False
    _enable_dpi_awareness()
    import win32con
    import win32gui
    import win32process

    hwnd = int(hwnd)
    deadline = time.perf_counter() + max(0.1, float(timeout_s))
    try:
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        if _window_is_iconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.15)
        user32 = _user32()
        fg = win32gui.GetForegroundWindow()
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        tgt_tid = win32process.GetWindowThreadProcessId(hwnd)[0]
        attached_fg = attached_tgt = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and tgt_tid != cur_tid:
                attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
            if attached_tgt:
                user32.AttachThreadInput(cur_tid, tgt_tid, False)
        checks = 0
        while time.perf_counter() < deadline:
            if int(win32gui.GetForegroundWindow() or 0) == hwnd:
                return True
            if checks == 3:
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            checks += 1
            time.sleep(0.04)
        return int(win32gui.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


def _move_window(hwnd: int, x: int, y: int, width: int, height: int, timeout_s: float = 3.5) -> bool:
    """Restore (if maximized/minimized) and place the Paint window at an exact rect, no activation.

    Windows 11 Paint may open maximized; restoring is asynchronous in WinUI 3, so wait until it is
    no longer zoomed/iconic before SetWindowPos and retry placement if the rect is overridden.
    """
    if os.name != "nt":
        return False
    _enable_dpi_awareness()
    import win32con
    import win32gui

    target = (int(x), int(y), int(x) + int(width), int(y) + int(height))

    def _matches() -> bool:
        try:
            rect = tuple(int(v) for v in win32gui.GetWindowRect(hwnd))
        except Exception:
            return False
        return all(abs(rect[i] - target[i]) <= 2 for i in range(4))

    try:
        if _window_is_iconic(hwnd) or _window_is_zoomed(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            restore_deadline = time.perf_counter() + 1.5
            while time.perf_counter() < restore_deadline:
                if not _window_is_iconic(hwnd) and not _window_is_zoomed(hwnd):
                    break
                time.sleep(0.04)
            time.sleep(0.12)
        flags = 0x0004 | 0x0010 | 0x0020 | 0x0040  # NOZORDER|NOACTIVATE|FRAMECHANGED|SHOWWINDOW
        deadline = time.perf_counter() + max(0.5, float(timeout_s))
        attempt = 0
        while time.perf_counter() < deadline:
            if _window_is_zoomed(hwnd) or _window_is_iconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.08)
            win32gui.SetWindowPos(hwnd, 0, int(x), int(y), int(width), int(height), flags)
            attempt += 1
            poll_until = min(deadline, time.perf_counter() + 0.45)
            while time.perf_counter() < poll_until:
                if _matches():
                    return True
                time.sleep(0.04)
            if _matches():
                return True
        return _matches()
    except Exception:
        return False


def read_paint_ui(hwnd: int, timeout_s: float = 1.0) -> dict[str, Any]:
    """Read Paint's UIA metadata: canvas rect, canvas size text, file size text, zoom, tool."""
    out: dict[str, Any] = {
        "canvas_rect": None,
        "canvas_size": None,
        "canvas_size_text": None,
        "file_size_text": None,
        "zoom": None,
        "tool": None,
        "error": "",
    }
    if os.name != "nt":
        out["error"] = "não Windows"
        return out
    try:
        import uiautomation as auto

        auto.SetGlobalSearchTimeout(max(0.3, float(timeout_s)))
        root = auto.ControlFromHandle(int(hwnd))
        if root is None:
            out["error"] = "janela não encontrada no UIA"
            return out
        queue: deque[tuple[Any, int]] = deque([(root, 0)])
        seen = 0
        while queue and seen < 700:
            ctrl, depth = queue.popleft()
            if depth > 11:
                continue
            try:
                kids = ctrl.GetChildren()
            except Exception:
                kids = []
            for kid in kids:
                seen += 1
                try:
                    ct = str(kid.ControlTypeName or "")
                    name = str(kid.Name or "")
                    aid = str(kid.AutomationId or "")
                    cls = str(kid.ClassName or "")
                    skip_branch = cls == "Microsoft.UI.Content.PopupWindowSiteBridge" or name == "PopupHost"
                    if ct == "GroupControl" and name.endswith("on Canvas"):
                        r = kid.BoundingRectangle
                        if r is not None and r.right > r.left and r.bottom > r.top:
                            out["canvas_rect"] = [
                                int(r.left),
                                int(r.top),
                                int(r.right),
                                int(r.bottom),
                            ]
                            out["tool"] = name[: -len("on Canvas")].strip()
                    elif aid == "CanvasSizeTextBlock" or (
                        ct == "TextControl" and "×" in name and name.strip().lower().endswith("px")
                    ):
                        out["canvas_size_text"] = name
                        parsed = parse_canvas_size_text(name)
                        if parsed is not None:
                            out["canvas_size"] = [parsed[0], parsed[1]]
                    elif aid == "FileSizeTextBlock":
                        out["file_size_text"] = name
                    elif ct == "ComboBoxControl" and aid == "ZoomValuesComboBox":
                        try:
                            sel = kid.GetSelectionPattern()
                            if sel is not None:
                                items = sel.GetSelection()
                                if items:
                                    out["zoom"] = str(items[0].Name or "")
                        except Exception:
                            pass
                    if not skip_branch and depth < 11:
                        queue.append((kid, depth + 1))
                except Exception:
                    continue
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def capture_rect_png(x: int, y: int, width: int, height: int) -> bytes:
    """Grab a screen rectangle (physical pixels) and return PNG bytes (via mss + PIL)."""
    import mss

    ctor = getattr(mss, "MSS", None) or mss.mss
    with ctor() as sct:
        shot = sct.grab({"left": int(x), "top": int(y), "width": int(width), "height": int(height)})
        img = Image.frombytes("RGB", shot.size, shot.rgb)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Reference viewer (static borderless click-through Tk window, separate child process)
# ---------------------------------------------------------------------------


def run_reference_viewer(
    image_path: str,
    x: int,
    y: int,
    width: int,
    height: int,
    state_path: str | None = None,
) -> int:
    """Entry point for the child process showing the static reference card (never a browser).

    Borderless, topmost, click-through and non-activating (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW |
    WS_EX_TRANSPARENT); writes ``{hwnd, pid, rect}`` JSON to ``state_path`` once visible.
    """
    _enable_dpi_awareness()
    import tkinter as tk

    width, height = int(width), int(height)
    x, y = int(x), int(y)
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.title("Referencia gato Paint")
    root.configure(bg="#0f172a")
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    try:
        root.attributes("-alpha", 0.0)
    except Exception:
        pass
    root.geometry(f"{width}x{height}+0+0")
    photo = tk.PhotoImage(file=str(image_path))
    label = tk.Label(root, image=photo, bd=0, bg="#0f172a", highlightthickness=0)
    label.pack(fill="both", expand=True)
    root.deiconify()
    root.update_idletasks()
    root.update()

    hwnd = 0
    try:
        import win32gui

        child = int(root.winfo_id())
        parent = int(win32gui.GetParent(child) or 0)
        hwnd = parent or child
        if not win32gui.IsWindow(hwnd):
            hwnd = _find_tk_toplevel_for_pid(os.getpid())
        ok = _configure_viewer_hwnd(hwnd, x, y, width, height)
        if not ok:
            alt = _find_tk_toplevel_for_pid(os.getpid())
            if alt and alt != hwnd:
                hwnd = alt
                ok = _configure_viewer_hwnd(hwnd, x, y, width, height)
        if not ok:
            raise RuntimeError(f"não foi possível posicionar a janela do viewer (hwnd {hwnd})")
    except Exception as exc:
        if state_path:
            try:
                Path(state_path).write_text(
                    json.dumps({"hwnd": 0, "pid": os.getpid(), "error": f"{type(exc).__name__}: {exc}"}),
                    encoding="utf-8",
                )
            except Exception:
                pass
        root.destroy()
        return 1
    try:
        root.attributes("-alpha", 1.0)
    except Exception:
        pass
    root.update_idletasks()
    root.update()
    if state_path:
        try:
            Path(state_path).write_text(
                json.dumps(
                    {
                        "hwnd": int(hwnd),
                        "pid": int(os.getpid()),
                        "rect": [x, y, x + width, y + height],
                        "image": str(image_path),
                    }
                ),
                encoding="utf-8",
            )
        except Exception:
            pass
    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    return 0


def _configure_viewer_hwnd(hwnd: int, x: int, y: int, width: int, height: int) -> bool:
    """Apply click-through/no-activate/topmost styles and place the viewer at exact screen coords."""
    if not hwnd or os.name != "nt":
        return False
    try:
        import win32con
        import win32gui

        user32 = _user32()
        gwl_exstyle = -20
        ws_ex_noactivate = 0x08000000
        ws_ex_toolwindow = 0x00080
        ws_ex_transparent = 0x00000020
        ws_ex_appwindow = 0x00040000
        use_ptr = hasattr(user32, "GetWindowLongPtrW") and ctypes.sizeof(ctypes.c_void_p) == 8
        get_long = user32.GetWindowLongPtrW if use_ptr else user32.GetWindowLongW
        set_long = user32.SetWindowLongPtrW if use_ptr else user32.SetWindowLongW
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        ex = int(get_long(ctypes.c_void_p(int(hwnd)), gwl_exstyle))
        ex = (ex | ws_ex_noactivate | ws_ex_toolwindow | ws_ex_transparent) & ~ws_ex_appwindow
        set_long(ctypes.c_void_p(int(hwnd)), gwl_exstyle, ex)
        # Use pywin32's typed SetWindowPos (raw ctypes without argtypes mishandles HWND_TOPMOST=-1).
        # NOACTIVATE | FRAMECHANGED | SHOWWINDOW (no NOMOVE/NOSIZE: we must place it at x,y).
        flags = 0x0010 | 0x0020 | 0x0040
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, int(x), int(y), int(width), int(height), flags)
        for _ in range(15):
            l, t, r, b = (int(v) for v in win32gui.GetWindowRect(hwnd))
            if abs(l - x) <= 2 and abs(t - y) <= 2 and abs((r - l) - width) <= 2 and abs((b - t) - height) <= 2:
                return True
            time.sleep(0.02)
        return False
    except Exception:
        return False


def _find_tk_toplevel_for_pid(pid: int) -> int:
    try:
        for win in enumerate_windows():
            if win["pid"] == int(pid) and win["class_name"] in ("TkTopLevel", "TkChild"):
                return int(win["hwnd"])
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------------------
# PaintCatSession: real MS Paint document + reference viewer + guarded input
# ---------------------------------------------------------------------------


class PaintCatSession:
    """Owns a real MS Paint window/tab with a blank PNG document plus a reference viewer.

    Typical bench use::

        session = PaintCatSession(workdir=workdir, artifacts_dir=artifacts_dir, monitor=monitor)
        try:
            session.start()
            # ... agent runs while Paint stays foreground ...
            meta = session.collect()          # reads the PNG saved by the agent (Ctrl+S)
        finally:
            cleanup = session.close()         # closes only our Paint window/process + viewer

    ``collect(press_save=False)`` never saves behind the agent's back; pass ``press_save=True``
    (or call ``save_via_ctrl_s()``) for a harness-triggered save, which re-verifies foreground
    immediately before sending Ctrl+S.
    """

    def __init__(
        self,
        *,
        workdir: str | Path | None = None,
        artifacts_dir: str | Path | None = None,
        monitor: dict[str, Any] | None = None,
        canvas_size: tuple[int, int] = DEFAULT_CANVAS_SIZE,
        paint_window_size: tuple[int, int] = DEFAULT_PAINT_WINDOW_SIZE,
        reference_image_size: int = DEFAULT_REFERENCE_IMAGE_SIZE,
        reference_window_size: tuple[int, int] = DEFAULT_REFERENCE_WINDOW_SIZE,
        show_reference: bool = True,
        require_reference: bool = False,
        mspaint_exe: str = "mspaint.exe",
        startup_timeout_s: float = 20.0,
        artwork_name: str = "drawing.png",
        artifact_name: str = DEFAULT_ARTIFACT_NAME,
    ) -> None:
        self.workdir = (
            Path(workdir).expanduser().resolve()
            if workdir is not None
            else Path(tempfile.mkdtemp(prefix="paint_cat_")).resolve()
        )
        self.artifacts_dir = Path(artifacts_dir).expanduser().resolve() if artifacts_dir is not None else None
        self.monitor = dict(monitor) if monitor is not None else pick_monitor()
        self.canvas_size = (int(canvas_size[0]), int(canvas_size[1]))
        self.paint_window_size = (int(paint_window_size[0]), int(paint_window_size[1]))
        self.reference_image_size = int(reference_image_size)
        self.reference_window_size = (int(reference_window_size[0]), int(reference_window_size[1]))
        self.show_reference = bool(show_reference)
        self.require_reference = bool(require_reference)
        self.mspaint_exe = str(mspaint_exe)
        self.startup_timeout_s = float(startup_timeout_s)
        self.artifact_name = str(artifact_name)

        self.layout = compute_layout(
            self.monitor,
            canvas_size=self.canvas_size,
            paint_window_size=self.paint_window_size,
            reference_window_size=self.reference_window_size,
        )
        self.blank_path = self.workdir / str(artwork_name)
        self.reference_path = self.workdir / "reference_cat.png"
        self.reference_card_path = self.workdir / "reference_card.png"
        self.viewer_state_path = self.workdir / "reference_viewer.json"

        self.proc: subprocess.Popen | None = None
        self.viewer_proc: subprocess.Popen | None = None
        self.hwnd = 0
        self.pid = 0
        self.window_title = ""
        self.window_rect: list[int] | None = None
        self.canvas_rect: list[int] | None = None
        self.canvas_source = ""
        self.ui_info: dict[str, Any] = {}
        self.viewer_hwnd = 0
        self.viewer_pid = 0
        self.viewer_rect: list[int] | None = None
        self.reference_ok = False
        self.reference_error = ""
        self.preexisting_paint: list[dict[str, Any]] = []
        self.initial_sha256: str | None = None
        self.initial_bytes: int | None = None
        self.reused_existing_process = False
        self.owns_window_pid = False
        self.guard: PaintInputGuard | None = None
        self.started = False
        self.closed = False
        self.last_error = ""
        self.collect_info: dict[str, Any] | None = None
        self.cleanup_report: dict[str, Any] | None = None

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> PaintCatSession:
        """Prepare files, launch Paint with the blank PNG, tile it, verify doc, show reference."""
        if self.started:
            return self
        if os.name != "nt":
            raise RuntimeError("PaintCatSession requer Windows (mspaint.exe)")
        _enable_dpi_awareness()
        try:
            self._start_impl()
            self.started = True
            return self
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            try:
                self.close()
            except Exception:
                pass
            raise

    def _start_impl(self) -> None:
        self.workdir.mkdir(parents=True, exist_ok=True)
        # 1) Files generated at runtime (no fixtures needed).
        write_blank_png(self.blank_path, self.canvas_size)
        self.initial_sha256 = file_sha256(self.blank_path)
        self.initial_bytes = self.blank_path.stat().st_size
        ref = generate_reference_cat(self.reference_image_size)
        ref.save(self.reference_path, format="PNG")
        card = generate_reference_card(ref, size=self.reference_window_size)
        card.save(self.reference_card_path, format="PNG")

        # 2) Snapshot pre-existing Paint windows/PIDs (never touch them).
        self.preexisting_paint = [w for w in enumerate_windows() if _is_paint_window(w)]
        pre_hwnds = {w["hwnd"] for w in self.preexisting_paint}
        pre_pids = {w["pid"] for w in self.preexisting_paint}

        # 3) Launch our own Paint with the existing blank PNG.
        self.proc = subprocess.Popen(
            [self.mspaint_exe, str(self.blank_path)],
            cwd=str(self.workdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # 4) Wait for our new window/tab (identified by new hwnd + title/PID).
        win = self._wait_for_paint_window(pre_hwnds, pre_pids)
        self.hwnd = int(win["hwnd"])
        self.pid = int(win["pid"])
        self.window_title = str(win["title"])
        self.reused_existing_process = self.pid in pre_pids
        self.owns_window_pid = not self.reused_existing_process

        # 5) Tile on the monitor (left) without activating other apps.
        pr = self.layout["paint"]
        moved = _move_window(self.hwnd, pr["x"], pr["y"], pr["width"], pr["height"])
        self._refresh_window_rect()
        if not moved:
            raise RuntimeError(
                f"não foi possível posicionar a janela do Paint em ({pr['x']},{pr['y']} "
                f"{pr['width']}x{pr['height']}); retângulo atual: {self.window_rect}"
            )

        # 6) Verify document title + canvas via UIA (fallback estimate only if UIA unavailable).
        self._verify_document()
        self.guard = PaintInputGuard(self.hwnd, pid=self.pid)

        # 7) Static reference viewer on the right side of the same monitor.
        if self.show_reference:
            self._start_reference_viewer()
            if self.require_reference and not self.reference_ok:
                raise RuntimeError(f"viewer de referência não abriu: {self.reference_error}")

        # 8) Paint must be the foreground window when the agent starts.
        if not self.ensure_foreground(timeout_s=2.0):
            raise RuntimeError("janela do Paint não ficou em primeiro plano")

    def _wait_for_paint_window(
        self, pre_hwnds: set[int], pre_pids: set[int]
    ) -> dict[str, Any]:
        t_start = time.perf_counter()
        deadline = t_start + self.startup_timeout_s
        shared_match: dict[str, Any] | None = None
        last_wins: list[dict[str, Any]] = []
        while time.perf_counter() < deadline:
            wins = [w for w in enumerate_windows() if _is_paint_window(w)]
            last_wins = wins
            new = [w for w in wins if w["hwnd"] not in pre_hwnds]
            matching = [w for w in new if window_matches_document(w["title"], self.blank_path.name)]
            if not matching and self.proc is not None and self.proc.poll() is None:
                # Prefer the title match; only fall back to PID if the window has been up for a
                # while with a non-empty, non-bare title (tolerates localized/odd Paint titles).
                if time.perf_counter() - t_start >= 5.0:
                    matching = [
                        w for w in new
                        if w["pid"] == self.proc.pid
                        and str(w.get("title", "")).strip() not in ("", "Paint", "Microsoft Paint")
                    ]
            if matching:
                return matching[0]
            # Detect reuse of a pre-existing user's Paint window/tab: its title now shows our file.
            shared = [
                w for w in wins
                if w["hwnd"] in pre_hwnds and window_matches_document(w["title"], self.blank_path.name)
            ]
            if shared:
                shared_match = shared[0]
                # Our own process already exited (opened as tab in an existing window): stop waiting.
                if self.proc is None or self.proc.poll() is not None:
                    break
            if self.proc is not None and self.proc.poll() is not None and not new:
                # Launcher exited and no new window appeared for a short grace period.
                time.sleep(0.35)
                wins2 = [w for w in enumerate_windows() if _is_paint_window(w)]
                new2 = [w for w in wins2 if w["hwnd"] not in pre_hwnds]
                m2 = [w for w in new2 if window_matches_document(w["title"], self.blank_path.name)]
                if m2:
                    return m2[0]
                if not new2:
                    break
            time.sleep(0.1)
        if shared_match is not None:
            raise RuntimeError(
                "mspaint abriu o documento em uma janela/taba existente do Paint do usuário "
                f"(hwnd {shared_match['hwnd']}); feche as janelas do Paint antes do teste"
            )
        rc = self.proc.poll() if self.proc is not None else None
        titles = [f"{w['title']!r} pid={w['pid']}" for w in last_wins]
        raise RuntimeError(
            f"janela do Paint não apareceu em {self.startup_timeout_s:.1f}s "
            f"(mspaint rc={rc}; janelas Paint vistas: {titles or 'nenhuma'})"
        )

    def _refresh_window_rect(self) -> None:
        if not self.hwnd or os.name != "nt":
            return
        try:
            import win32gui

            rect = win32gui.GetWindowRect(self.hwnd)
            self.window_rect = [int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])]
        except Exception:
            pass

    def _verify_document(self) -> None:
        import win32gui

        deadline = time.perf_counter() + 4.0
        title = ""
        ui: dict[str, Any] = {}
        expected = tuple(self.canvas_size)
        while time.perf_counter() < deadline:
            try:
                title = str(win32gui.GetWindowText(self.hwnd) or "")
            except Exception:
                title = ""
            if window_matches_document(title, self.blank_path.name):
                ui = read_paint_ui(self.hwnd, timeout_s=0.6)
                if ui.get("canvas_rect"):
                    found = ui.get("canvas_size")
                    if found is not None and tuple(found) != expected:
                        raise RuntimeError(
                            f"documento do Paint tem tamanho {tuple(found)}, esperado {expected}"
                        )
                    break
            time.sleep(0.15)
        self._refresh_window_rect()
        if not window_matches_document(title, self.blank_path.name):
            raise RuntimeError(
                f"título da janela do Paint não corresponde ao arquivo {self.blank_path.name}: {title!r}"
            )
        self.window_title = title
        self.ui_info = ui
        found = ui.get("canvas_size")
        if found is not None and tuple(found) != expected:
            raise RuntimeError(f"documento do Paint tem tamanho {tuple(found)}, esperado {expected}")
        if ui.get("canvas_rect"):
            self.canvas_rect = [int(v) for v in ui["canvas_rect"]]
            self.canvas_source = "uia"
        else:
            rect = tuple(self.window_rect or [0, 0, 0, 0])
            self.canvas_rect = list(estimated_canvas_rect(rect, self.canvas_size))
            self.canvas_source = "estimated"
        cr = self.canvas_rect
        if self.window_rect and cr:
            wl, wt, wr, wb = self.window_rect
            inside = cr[0] >= wl - 2 and cr[1] >= wt - 2 and cr[2] <= wr + 2 and cr[3] <= wb + 2
            if not inside:
                raise RuntimeError(f"retângulo do canvas {cr} fora da janela do Paint {self.window_rect}")

    def _start_reference_viewer(self) -> None:
        ref = self.layout["reference"]
        rect = rect_xywh_to_xyxy(ref)
        try:
            if self.viewer_state_path.exists():
                self.viewer_state_path.unlink()
        except Exception:
            pass
        creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--reference-viewer",
            str(self.reference_card_path),
            str(rect[0]),
            str(rect[1]),
            str(ref["width"]),
            str(ref["height"]),
            str(self.viewer_state_path),
        ]
        try:
            self.viewer_proc = subprocess.Popen(
                cmd,
                cwd=str(self.workdir),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except Exception as exc:
            self.reference_error = f"falha ao iniciar viewer: {type(exc).__name__}: {exc}"
            return
        deadline = time.perf_counter() + 8.0
        state: dict[str, Any] | None = None
        while time.perf_counter() < deadline:
            if self.viewer_proc.poll() is not None and not self.viewer_state_path.exists():
                self.reference_error = f"viewer saiu com código {self.viewer_proc.returncode}"
                return
            if self.viewer_state_path.exists():
                try:
                    state = json.loads(self.viewer_state_path.read_text(encoding="utf-8"))
                    break
                except Exception:
                    state = None
            time.sleep(0.05)
        if not state or not state.get("hwnd"):
            self.reference_error = f"viewer não confirmou janela: {state or 'timeout'}"
            return
        self.viewer_hwnd = int(state.get("hwnd") or 0)
        self.viewer_pid = int(state.get("pid") or self.viewer_proc.pid or 0)
        self.viewer_rect = [int(v) for v in (state.get("rect") or rect)]
        self.reference_ok = True

    # -- queries / focus ---------------------------------------------------

    def title(self) -> str:
        if not self.hwnd or os.name != "nt":
            return self.window_title
        try:
            import win32gui

            return str(win32gui.GetWindowText(self.hwnd) or "")
        except Exception:
            return ""

    def alive(self) -> bool:
        if not self.hwnd or os.name != "nt":
            return False
        try:
            import win32gui
            import win32process

            if not win32gui.IsWindow(self.hwnd) or not win32gui.IsWindowVisible(self.hwnd):
                return False
            _, pid = win32process.GetWindowThreadProcessId(self.hwnd)
            if self.pid and int(pid) != int(self.pid):
                return False
            if str(win32gui.GetClassName(self.hwnd) or "") != "MSPaintApp":
                return False
            return window_matches_document(self.title(), self.blank_path.name)
        except Exception:
            return False

    def ensure_foreground(self, timeout_s: float = 1.5) -> bool:
        if not self.alive():
            return False
        if foreground_hwnd() == self.hwnd:
            return True
        return bring_to_front(self.hwnd, timeout_s=timeout_s) and foreground_hwnd() == self.hwnd

    def refresh_canvas(self) -> list[int] | None:
        if not self.alive():
            return None
        ui = read_paint_ui(self.hwnd, timeout_s=0.6)
        if ui.get("canvas_rect"):
            self.ui_info = ui
            self.canvas_rect = [int(v) for v in ui["canvas_rect"]]
            self.canvas_source = "uia"
        return self.canvas_rect

    def canvas_screen_rect(self, refresh: bool = False) -> list[int] | None:
        if refresh:
            self.refresh_canvas()
        return list(self.canvas_rect) if self.canvas_rect else None

    def canvas_to_screen(self, u: float, v: float, refresh: bool = False) -> tuple[int, int]:
        """Map normalized canvas coordinates (0..1) to screen pixels inside the Paint document."""
        cr = self.canvas_screen_rect(refresh=refresh)
        if not cr:
            raise RuntimeError("retângulo do canvas do Paint indisponível")
        left, top, right, bottom = cr
        return (
            int(round(left + float(u) * (right - left))),
            int(round(top + float(v) * (bottom - top))),
        )

    def describe(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "pid": self.pid,
            "title": self.window_title,
            "window_rect": self.window_rect,
            "canvas_rect": self.canvas_rect,
            "canvas_source": self.canvas_source,
            "canvas_size": list(self.canvas_size),
            "monitor": self.monitor,
            "workdir": str(self.workdir),
            "drawing_path": str(self.blank_path),
            "reference_path": str(self.reference_path),
            "reference_card_path": str(self.reference_card_path),
            "reference_ok": self.reference_ok,
            "reference_error": self.reference_error,
            "viewer_hwnd": self.viewer_hwnd,
            "viewer_pid": self.viewer_pid,
            "viewer_rect": self.viewer_rect,
            "layout": self.layout,
            "initial_sha256": self.initial_sha256,
            "preexisting_paint": self.preexisting_paint,
            "reused_existing_process": self.reused_existing_process,
            "owns_window_pid": self.owns_window_pid,
            "started": self.started,
            "closed": self.closed,
        }

    # -- guarded input wrappers -------------------------------------------

    def _need_guard(self) -> PaintInputGuard:
        if self.guard is None or not self.alive():
            raise RuntimeError("PaintCatSession não está ativa (janela do Paint ausente)")
        return self.guard

    def click_at(self, x: int, y: int) -> dict[str, Any]:
        return self._need_guard().click(int(x), int(y))

    def drag_path(self, points: Any, **kwargs: Any) -> dict[str, Any]:
        return self._need_guard().drag(points, **kwargs)

    def press_combo(self, tokens: list[str]) -> dict[str, Any]:
        return self._need_guard().press_combo(tokens)

    def save_via_ctrl_s(self, *, settle_s: float = 0.6) -> dict[str, Any]:
        """Safely trigger Ctrl+S (foreground re-verified right before) and report disk state."""
        if not self.alive():
            return {"ok": False, "reason": "janela do Paint ausente", "method": "ctrl+s"}
        assert self.guard is not None
        res = self.guard.press_save()
        res["sha256_before"] = self.initial_sha256
        if not res.get("ok"):
            return res
        deadline = time.perf_counter() + max(0.0, float(settle_s))
        sha = None
        while True:
            try:
                sha = file_sha256(self.blank_path)
            except Exception:
                sha = None
            if sha is not None and sha != self.initial_sha256:
                break
            if time.perf_counter() >= deadline:
                break
            time.sleep(0.05)
        if sha is None:
            try:
                sha = file_sha256(self.blank_path)
            except Exception:
                sha = None
        res["sha256_after"] = sha
        res["saved_changed"] = bool(sha is not None and sha != self.initial_sha256)
        return res

    # -- artifacts / cleanup ----------------------------------------------

    def collect(
        self,
        artifacts_dir: str | Path | None = None,
        *,
        name: str | None = None,
        screenshot: bool = True,
        press_save: bool = False,
        save_settle_s: float = 0.6,
    ) -> dict[str, Any]:
        """Read the saved PNG from disk, copy PNG(+screenshot) to artifacts dir and grade it."""
        save_result: dict[str, Any] | None = None
        if press_save:
            save_result = self.save_via_ctrl_s(settle_s=save_settle_s)
        # Let an in-flight Paint save finish writing before reading the file from disk.
        self._wait_file_stable(timeout_s=1.0)
        shot_png: bytes | None = None
        shot_error = ""
        if screenshot and self.alive():
            mon = self.monitor
            try:
                shot_png = capture_rect_png(
                    int(mon.get("left", 0)),
                    int(mon.get("top", 0)),
                    int(mon.get("width", 1920)),
                    int(mon.get("height", 1080)),
                )
            except Exception as exc:
                shot_error = f"{type(exc).__name__}: {exc}"
        target_dir = Path(artifacts_dir) if artifacts_dir is not None else self.artifacts_dir
        meta = harvest_paint_artifact(
            self.blank_path,
            target_dir,
            name=name or self.artifact_name,
            initial_sha256=self.initial_sha256,
            screenshot_png=shot_png,
        )
        meta["session"] = self.describe()
        if save_result is not None:
            meta["save_attempt"] = save_result
        if shot_error:
            meta["screenshot_error"] = shot_error
        self.collect_info = meta
        return meta

    def _wait_file_stable(self, timeout_s: float = 1.0, stable_s: float = 0.15) -> None:
        deadline = time.perf_counter() + max(0.0, float(timeout_s))
        last: tuple[int, int] | None = None
        since = time.perf_counter()
        while True:
            try:
                st = self.blank_path.stat()
                cur: tuple[int, int] | None = (int(st.st_size), int(st.st_mtime_ns))
            except OSError:
                cur = None
            now = time.perf_counter()
            if cur != last:
                last = cur
                since = now
            elif now - since >= stable_s:
                return
            if now >= deadline:
                return
            time.sleep(0.04)

    def _windows_of_pid(self, pid: int) -> list[dict[str, Any]]:
        try:
            return [w for w in enumerate_windows() if int(w["pid"]) == int(pid) and _is_paint_window(w)]
        except Exception:
            return []

    def _terminate_owned_paint(self) -> None:
        """Terminate ONLY the Paint process we launched (never a pre-existing/shared one)."""
        pre_pids = {w["pid"] for w in self.preexisting_paint}
        if self.pid in pre_pids:
            return
        if self.proc is not None and self.proc.poll() is None and (
            not self.pid or int(self.proc.pid) == int(self.pid)
        ):
            try:
                self.proc.terminate()
                self.proc.wait(timeout=1.5)
                return
            except Exception:
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=1.5)
                    return
                except Exception:
                    pass
        if self.pid and self.pid not in pre_pids:
            try:
                os.kill(int(self.pid), 15)
            except Exception:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(int(self.pid)), "/T", "/F"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5,
                        check=False,
                    )
                except Exception:
                    pass

    def close(self) -> dict[str, Any]:
        """Close ONLY our reference viewer child process and our spawned Paint window/process."""
        report: dict[str, Any] = {
            "ok": True,
            "noop": False,
            "viewer_closed": True,
            "paint_closed": True,
            "paint_process_exited": None,
            "shared_process": False,
            "errors": [],
        }
        if not self.viewer_proc and not self.viewer_hwnd and not self.hwnd and self.proc is None:
            report["noop"] = True
            self.closed = True
            self.cleanup_report = report
            return report

        # 1) Reference viewer (our child process).
        viewer_ok = True
        if self.viewer_proc is not None:
            try:
                if self.viewer_proc.poll() is None:
                    self.viewer_proc.terminate()
                    try:
                        self.viewer_proc.wait(timeout=1.5)
                    except Exception:
                        self.viewer_proc.kill()
                        self.viewer_proc.wait(timeout=1.5)
            except Exception as exc:
                viewer_ok = False
                report["errors"].append(f"viewer: {type(exc).__name__}: {exc}")
        if self.viewer_hwnd and os.name == "nt":
            try:
                import win32gui

                deadline = time.perf_counter() + 1.0
                while time.perf_counter() < deadline and win32gui.IsWindow(self.viewer_hwnd):
                    time.sleep(0.05)
                if win32gui.IsWindow(self.viewer_hwnd):
                    viewer_ok = False
                    report["errors"].append(f"janela do viewer ainda existe: hwnd {self.viewer_hwnd}")
            except Exception:
                pass
        report["viewer_closed"] = viewer_ok

        # 2) Paint window/process (ours only).
        paint_ok = True
        if (self.hwnd or self.proc is not None) and os.name == "nt":
            try:
                import win32con
                import win32gui

                pre_pids = {w["pid"] for w in self.preexisting_paint}
                others: list[dict[str, Any]] = []
                if self.pid:
                    others = [w for w in self._windows_of_pid(self.pid) if w["hwnd"] != self.hwnd]
                shared = bool(self.pid and (self.pid in pre_pids or others))
                report["shared_process"] = shared

                if self.hwnd and win32gui.IsWindow(self.hwnd):
                    try:
                        win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
                    except Exception:
                        pass
                    deadline = time.perf_counter() + (2.2 if not shared else 1.2)
                    while time.perf_counter() < deadline and win32gui.IsWindow(self.hwnd):
                        time.sleep(0.05)
                    if win32gui.IsWindow(self.hwnd):
                        if shared:
                            report["errors"].append(
                                "janela do Paint compartilhada com o usuário não fechou sozinha; "
                                "processo compartilhado NÃO foi encerrado"
                            )
                        else:
                            self._terminate_owned_paint()
                            deadline = time.perf_counter() + 2.0
                            while time.perf_counter() < deadline and win32gui.IsWindow(self.hwnd):
                                time.sleep(0.05)
                    if win32gui.IsWindow(self.hwnd):
                        paint_ok = False
                # Dedicated Popen process must be gone too.
                if self.proc is not None and not shared:
                    if self.proc.poll() is None:
                        try:
                            self.proc.terminate()
                            self.proc.wait(timeout=1.5)
                        except Exception:
                            try:
                                self.proc.kill()
                                self.proc.wait(timeout=1.5)
                            except Exception:
                                pass
                    report["paint_process_exited"] = self.proc.poll() is not None
                    if not report["paint_process_exited"]:
                        paint_ok = False
                        report["errors"].append("processo do Paint lançado ainda está ativo")
                elif self.proc is not None:
                    report["paint_process_exited"] = self.proc.poll() is not None
                report["leftover_hwnd"] = int(self.hwnd) if (
                    self.hwnd and win32gui.IsWindow(self.hwnd)
                ) else 0
                report["leftover_viewer_hwnd"] = int(self.viewer_hwnd) if (
                    self.viewer_hwnd and win32gui.IsWindow(self.viewer_hwnd)
                ) else 0
            except Exception as exc:
                paint_ok = False
                report["errors"].append(f"paint: {type(exc).__name__}: {exc}")
        report["paint_closed"] = paint_ok
        report["ok"] = bool(report["viewer_closed"] and report["paint_closed"] and not report["errors"])
        self.closed = True
        self.cleanup_report = report
        return report

    def __enter__(self) -> PaintCatSession:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.close()
        return False


# ---------------------------------------------------------------------------
# CLI (reference viewer child mode + offline helpers)
# ---------------------------------------------------------------------------


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(
            "uso:\n"
            "  paint_cat_task.py --reference-viewer <card.png> <x> <y> <w> <h> [state.json]\n"
            "  paint_cat_task.py --grade <imagem.png>\n"
            "  paint_cat_task.py --render-reference <saida.png> [tamanho]\n"
        )
        return 0
    if args[0] == "--reference-viewer":
        if len(args) < 6:
            print("faltam argumentos para --reference-viewer", file=sys.stderr)
            return 2
        state = args[6] if len(args) > 6 else None
        return run_reference_viewer(args[1], int(args[2]), int(args[3]), int(args[4]), int(args[5]), state)
    if args[0] == "--grade":
        if len(args) < 2:
            print("falta o caminho da imagem", file=sys.stderr)
            return 2
        res = grade_cat_image(args[1])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("passed") else 1
    if args[0] == "--render-reference":
        if len(args) < 2:
            print("falta o caminho de saída", file=sys.stderr)
            return 2
        size = int(args[2]) if len(args) > 2 else DEFAULT_REFERENCE_IMAGE_SIZE
        generate_reference_cat(size).save(args[1], format="PNG")
        return 0
    print(f"argumento desconhecido: {args[0]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main())
