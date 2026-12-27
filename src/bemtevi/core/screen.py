"""Screen capture: monitor selection, crop (private mode), downscale, cursor marker, JPEG."""

from __future__ import annotations

import io
import os
import sys
from functools import lru_cache

from . import privacy
from .affinity import TargetUnavailable
from .native import get_native
from .types import WindowInfo
from .winapi import get_cursor_pos

DEFAULT_MAX_WIDTH = 1280
DEFAULT_JPEG_QUALITY = 72

_NATIVE_CAPTURE_TRUTHY = ("1", "true", "yes", "on")


@lru_cache(maxsize=1)
def _native_capture_config() -> bool:
    """`desktop.native_capture` from the user config (cached; False on any error)."""
    try:
        from ..config import Config

        return bool(Config.load().get("desktop.native_capture", False))
    except Exception:
        return False


def _native_capture_enabled() -> bool:
    """Opt-in native capture: BEMTEVI_NATIVE_CAPTURE overrides `desktop.native_capture` (default off)."""
    env = os.environ.get("BEMTEVI_NATIVE_CAPTURE")
    if env is not None:
        return str(env).strip().lower() in _NATIVE_CAPTURE_TRUTHY
    return _native_capture_config()


def _native_core():
    """Native Rust core when available (auto mode); None on Python-only installs/tests."""
    try:
        return get_native()
    except Exception:
        return None


def _mss_ctor():
    import mss

    return getattr(mss, "MSS", None) or mss.mss


def cursor_position() -> tuple[int, int]:
    """Physical pointer position: Win32 on Windows, Quartz on macOS, (0, 0) elsewhere.

    The macOS framework import is lazy so this module keeps importing on Windows.
    """
    if sys.platform == "darwin":
        try:
            import Quartz  # type: ignore[import-not-found]

            loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
            return (int(round(float(loc.x))), int(round(float(loc.y))))
        except Exception:
            return (0, 0)
    return get_cursor_pos()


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


Rect = tuple[int, int, int, int]


def _intersection(monitor: dict, crop: Rect) -> Rect | None:
    x, y, w, h = crop
    ml, mt = monitor["left"], monitor["top"]
    left, top = max(x, ml), max(y, mt)
    right = min(x + w, ml + monitor["width"])
    bottom = min(y + h, mt + monitor["height"])
    if left >= right or top >= bottom:
        return None
    return left, top, right - left, bottom - top


def observation_region(
    window: WindowInfo | None, monitors: list[dict], *, private: bool, target_hwnd: int | None
) -> tuple[dict, Rect | None]:
    """Never substitute the human's foreground or an invented display for a private target."""
    rect = window.rect if window else (0, 0, 0, 0)
    if private and (
        not isinstance(rect, (tuple, list)) or len(rect) != 4 or not all(isinstance(v, int) for v in rect)
    ):
        raise RuntimeError("captura privada recusada: retângulo inválido")
    l, t, r, b = rect
    valid = r - l >= 80 and b - t >= 60
    if not private:
        return monitor_for_rect(rect if valid else (0, 0, 1, 1), monitors), None
    if not window or not window.hwnd or (target_hwnd and window.hwnd != target_hwnd) or not valid:
        raise RuntimeError("captura privada recusada: janela alvo ausente ou inválida")
    visible = []
    for monitor in monitors:
        crop = _intersection(monitor, (l, t, r - l, b - t))
        if crop:
            visible.append((monitor, crop))
    if not visible:
        raise RuntimeError("captura privada recusada: janela fora dos monitores disponíveis")
    return max(visible, key=lambda item: item[1][2] * item[1][3])


def capture_geometry(monitor: dict, crop: Rect | None, max_width: int) -> tuple[tuple[int, int], Rect]:
    """Use the same clipped coordinates and output dimensions with or without pixels."""
    if crop is None:
        region = (monitor["left"], monitor["top"], monitor["width"], monitor["height"])
    else:
        region = _intersection(monitor, crop)
        if region is None:
            raise RuntimeError("captura privada recusada: recorte vazio")
    w, h = region[2:]
    if 0 < max_width < w:
        return (max_width, max(1, round(h * (max_width / w)))), region
    return (w, h), region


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
    size, capture_rect = capture_geometry(monitor, crop, max_width)
    masks = privacy.protected_rects()
    if not masks and _native_capture_enabled():
        core = _native_core()
        if core is not None:
            try:
                frame = core.capture_frame(
                    monitor, capture_rect if crop is not None else None,
                    max_width=int(max_width), cursor=bool(cursor), quality=int(quality)
                )
                if privacy.protected_rects():
                    raise TargetUnavailable("A tela mudou durante a captura.")
                if crop is None:
                    return frame.jpeg, frame.size, frame.capture
                if frame.capture == capture_rect and frame.size == size:
                    from PIL import Image

                    with Image.open(io.BytesIO(frame.jpeg)) as image:
                        if image.format == "JPEG" and image.size == size:
                            return frame.jpeg, size, capture_rect
            except TargetUnavailable:
                raise
            except Exception:
                masks = privacy.protected_rects()
    from PIL import Image, ImageDraw

    ctor = _mss_ctor()
    cl, ct, cw, ch = capture_rect
    with ctor() as sct:
        shot = sct.grab({"left": cl, "top": ct, "width": cw, "height": ch})
        if masks != privacy.protected_rects():
            raise TargetUnavailable("A tela mudou durante a captura.")
        if (crop is not None or masks) and tuple(shot.size) != (cw, ch):
            if sys.platform != "darwin" or tuple(shot.size) != (2 * cw, 2 * ch):
                raise RuntimeError("captura privada recusada: escala inesperada")
        img = Image.frombytes("RGB", shot.size, shot.rgb)
    # Cover the full physical area before resampling or JPEG compression.
    for left, top, right, bottom in masks:
        box = max(0, left - cl), max(0, top - ct), min(cw, right - cl), min(ch, bottom - ct)
        if box[0] < box[2] and box[1] < box[3]:
            img.paste((0, 0, 0), box)
    # Retina returns backing pixels for a region requested in points. Normalize
    # private frames even when the logical window is smaller than max_width.
    if img.size != size and (crop is not None or (max_width and cw > max_width)):
        img = img.resize(size, Image.Resampling.LANCZOS)

    if cursor:
        try:
            cx, cy = cursor_position()
            cl, ct = capture_rect[0], capture_rect[1]
            # image pixels per capture unit: 1.0 on Windows, backing scale on Retina (mss is in points).
            ratio_x = img.width / cw if cw else 1.0
            ratio_y = img.height / ch if ch else ratio_x
            ix = (cx - cl) * ratio_x
            iy = (cy - ct) * ratio_y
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
    return jpeg, (img.width, img.height), capture_rect
