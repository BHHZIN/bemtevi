"""Screen capture: monitor selection, crop (private mode), downscale, cursor marker, JPEG."""

from __future__ import annotations

import io
import time

from .native import get_native
from .winapi import get_cursor_pos

DEFAULT_MAX_WIDTH = 1280
DEFAULT_JPEG_QUALITY = 72


def _native_core():
    """Native Rust core when available (auto mode); None on Python-only installs/tests."""
    try:
        return get_native()
    except Exception:
        return None


def _mss_ctor():
    import mss

    return getattr(mss, "MSS", None) or mss.mss


def image_diff_score(jpeg_a: bytes | None, jpeg_b: bytes | None, size: tuple[int, int] = (96, 54)) -> float:
    """Fraction of pixels that changed noticeably between two screenshots (0..1).

    Small localized changes (blinking caret, the cursor marker, a single typed character) stay below the
    default reactive threshold (~0.03); opening a window/menu, switching apps or completing a dialog
    changes a much larger fraction.
    """
    if not jpeg_a or not jpeg_b:
        return 1.0
    core = _native_core()
    if core is not None:
        try:
            return float(core.jpeg_diff(jpeg_a, jpeg_b))
        except Exception:
            pass
    try:
        from PIL import Image, ImageChops

        ia = Image.open(io.BytesIO(jpeg_a)).convert("L").resize(size)
        ib = Image.open(io.BytesIO(jpeg_b)).convert("L").resize(size)
        diff = ImageChops.difference(ia, ib)
        hist = diff.histogram()
        total = sum(hist) or 1
        changed = sum(hist[30:]) / total  # pixel delta >= 30/255 (~12%)
        return float(round(changed, 4))
    except Exception:
        return 1.0


def list_monitors() -> list[dict]:
    """All physical monitors as dicts with left/top/width/height/primary (primary first)."""
    core = _native_core()
    if core is not None:
        try:
            mons = core.monitors()
            if mons:
                for m in mons:
                    m.setdefault("unique_id", "")
                primaries = [m for m in mons if m.get("is_primary")]
                rest = [m for m in mons if not m.get("is_primary")]
                return primaries + rest
        except Exception:
            pass
    ctor = _mss_ctor()
    with ctor() as sct:
        mons = [dict(m) for m in sct.monitors[1:]]
    primaries = [m for m in mons if m.get("is_primary")]
    rest = [m for m in mons if not m.get("is_primary")]
    return primaries + rest


def monitor_for_rect(rect: tuple[int, int, int, int], monitors: list[dict] | None = None) -> dict:
    """Pick the monitor containing the center of rect (falls back to the primary monitor)."""
    monitors = monitors or list_monitors()
    if not monitors:
        return {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
    l, t, r, b = rect
    cx, cy = (l + r) // 2, (t + b) // 2
    for m in monitors:
        ml, mt, mw, mh = m["left"], m["top"], m["width"], m["height"]
        if ml <= cx < ml + mw and mt <= cy < mt + mh:
            return m
    return monitors[0]


def _encode_jpeg(img, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def capture_screen(
    monitor: dict,
    crop: tuple[int, int, int, int] | None = None,
    *,
    max_width: int = DEFAULT_MAX_WIDTH,
    cursor: bool = True,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> tuple[bytes, tuple[int, int], tuple[int, int, int, int]]:
    """Capture a monitor (optionally cropped to screen-space rect `crop`: l,t,w,h).

    Returns (jpeg_bytes, (image_w, image_h), capture_rect) where capture_rect is the
    physical screen rectangle (l,t,w,h) represented by the image.
    """
    core = _native_core()
    if core is not None:
        try:
            res = core.capture(
                monitor, crop, max_width=int(max_width), cursor=bool(cursor), quality=int(quality)
            )
            cap = res.get("capture") or [monitor["left"], monitor["top"], monitor["width"], monitor["height"]]
            return (
                res.get("image") or res.get("_blob") or b"",
                (int(res["image_w"]), int(res["image_h"])),
                (int(cap[0]), int(cap[1]), int(cap[2]), int(cap[3])),
            )
        except Exception:
            pass
    from PIL import Image, ImageDraw

    ctor = _mss_ctor()
    ml, mt, mw, mh = monitor["left"], monitor["top"], monitor["width"], monitor["height"]
    t0 = time.perf_counter()
    with ctor() as sct:
        shot = sct.grab({"left": ml, "top": mt, "width": mw, "height": mh})
        img = Image.frombytes("RGB", shot.size, shot.rgb)
    # Crop box relative to the monitor.
    if crop is not None:
        cl, ct, cw, ch = crop
        x0 = max(0, min(mw - 1, cl - ml))
        y0 = max(0, min(mh - 1, ct - mt))
        x1 = max(x0 + 1, min(mw, cl + cw - ml))
        y1 = max(y0 + 1, min(mh, ct + ch - mt))
        capture_rect = (ml + x0, mt + y0, x1 - x0, y1 - y0)
        if (x0, y0, x1, y1) != (0, 0, mw, mh):
            img = img.crop((x0, y0, x1, y1))
    else:
        capture_rect = (ml, mt, mw, mh)
        x0 = y0 = 0

    cw, ch = capture_rect[2], capture_rect[3]
    scale = 1.0
    if max_width and cw > max_width:
        scale = max_width / cw
        img = img.resize((max_width, max(1, round(ch * scale))), Image.Resampling.LANCZOS)

    if cursor:
        try:
            cx, cy = get_cursor_pos()
            cl, ct = capture_rect[0], capture_rect[1]
            ix = (cx - cl) * scale
            iy = (cy - ct) * scale
            if -12 <= ix <= img.width + 12 and -12 <= iy <= img.height + 12:
                draw = ImageDraw.Draw(img)
                r = 11
                draw.ellipse((ix - r, iy - r, ix + r, iy + r), outline=(255, 214, 10), width=3)
                draw.line((ix - r - 5, iy, ix - r + 3, iy), fill=(255, 214, 10), width=3)
                draw.line((ix + r - 3, iy, ix + r + 5, iy), fill=(255, 214, 10), width=3)
                draw.line((ix, iy - r - 5, ix, iy - r + 3), fill=(255, 214, 10), width=3)
                draw.line((ix, iy + r - 3, ix, iy + r + 5), fill=(255, 214, 10), width=3)
        except Exception:
            pass

    jpeg = _encode_jpeg(img, quality)
    _ = t0
    return jpeg, (img.width, img.height), capture_rect
