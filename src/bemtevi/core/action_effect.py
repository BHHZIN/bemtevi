"""Local evidence for a single message-based wheel dispatch."""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import replace

from PIL import Image

from .affinity import TargetUnavailable

# PrintWindow can hang. Leave at most one capture pending after a stop or timeout.
_slot = threading.Lock()
_CAPTURE_TIMEOUT = 1.5


def _strip(image, x, y, horizontal):
    """Orient the wheel axis vertically and preserve every pixel along it."""
    width, height = image.size
    rx, ry = (512, 96) if horizontal else (96, 512)
    box = max(0, x - rx), max(0, y - ry), min(width, x + rx), min(height, y + ry)
    with image.crop(box) as patch:
        oriented = patch.transpose(Image.Transpose.TRANSPOSE) if horizontal else patch
        with oriented, oriented.convert("L") as gray:
            with gray.resize((24, gray.height), Image.Resampling.BOX) as small:
                data = small.tobytes()
                return [data[i:i + 24] for i in range(0, len(data), 24)]


def _anchors(rows):
    # A repeated line of text or table rule cannot identify a displacement.
    unique = {}
    for i in range(1, len(rows) - 1):
        if rows[i - 1] == rows[i] == rows[i + 1]:
            continue
        key = rows[i - 1] + rows[i] + rows[i + 1]
        unique[key] = None if key in unique else i
    return unique


def displacement(before, after, steps, center, column):
    """Return signed content motion in pixels only for a dominant, local translation."""
    if len(before) != len(after) or before == after:
        return None
    old, new = _anchors(before), _anchors(after)
    matches = [(i, new[k] - i) for k, i in old.items() if i is not None and new.get(k) is not None]
    if not matches:
        return None
    delta, count = Counter(d for _, d in matches).most_common(1)[0]
    if delta * steps >= 0 or abs(delta) < 3 or count < max(12, 0.65 * len(matches)):
        return None
    support = [i for i, d in matches if d == delta]
    # Require distributed evidence including the vicinity of the requested point.
    # A small animation, scrollbar thumb or a different pane is insufficient.
    if max(support) - min(support) < len(before) // 6:
        return None
    if not any(abs(i - center) <= 64 or abs(i + delta - center) <= 64 for i in support):
        return None
    # A regular text column can look identical after scrolling by whole lines.
    # Require texture in the matching rows directly under the pointer.
    band = slice(max(0, column - 1), column + 2)
    if len({before[i][band] for i in support}) < 4:
        return None
    changed = sum(a != b for a, b in zip(before, after, strict=True))
    return delta if count >= changed * 0.20 else None


def _capture(window, x, y, horizontal, check):
    from .workspace import window_pixels

    result = []
    ready = threading.Event()

    def read():
        try:
            with window_pixels(window.hwnd, window.rect) as image:
                l, t, r, b = window.rect
                if image.size == (r - l, b - t):
                    result.append(_strip(image, x, y, horizontal))
        except Exception:
            # No native error text or window contents in the action report.
            pass
        finally:
            _slot.release()
            ready.set()

    check()
    if not _slot.acquire(blocking=False):
        raise TargetUnavailable("Captura anterior de rolagem ainda ocupada.")
    try:
        threading.Thread(target=read, daemon=True, name="bemtevi-scroll").start()
    except Exception:
        _slot.release()
        raise
    deadline = time.monotonic() + _CAPTURE_TIMEOUT
    while not ready.wait(0.025):
        check()
        if time.monotonic() >= deadline:
            raise TargetUnavailable("Tempo de captura da rolagem esgotado.")
    check()
    if not result:
        raise TargetUnavailable("Captura da janela indisponível para verificar a rolagem.")
    return result[0]


def verified_scroll(desktop, target, x, y, dx, dy, check_input, dispatch):
    """Run one guarded dispatch, or none if the baseline cannot be obtained."""
    if not target or not target.hwnd or bool(dx) == bool(dy):
        raise TargetUnavailable("A rolagem requer uma janela e um único eixo por vez.")
    window = replace(target)
    l, t, r, b = window.rect
    if not (l <= x < r and t <= y < b):
        raise TargetUnavailable("Ponto de rolagem fora da janela.")
    x, y = x - l, y - t

    def check():
        check_input()
        dialog = getattr(desktop, "_dialog_visible", None)
        if not desktop.matches_target(window) or (dialog and dialog()):
            raise TargetUnavailable("A janela de rolagem mudou ou abriu um diálogo.")
        check_input()

    before = _capture(window, x, y, bool(dx), check)
    ok, detail = dispatch()
    check()
    if not ok:
        return False, detail
    # Allow asynchronous painting. Only the observation is repeated.
    for _ in range(4):
        time.sleep(0.025)
        check_input()
    after = _capture(window, x, y, bool(dx), check)
    cross, extent = (y, b - t) if dx else (x, r - l)
    left = max(0, cross - 96)
    column = (cross - left) * 24 // (min(extent, cross + 96) - left)
    delta = displacement(before, after, dx or dy, min(x if dx else y, 512), column)
    check()
    if delta is None:
        return False, "Rolagem enviada, mas sem deslocamento claro no sentido pedido. Observe novamente."
    return True, f"{detail} — deslocamento visual do conteúdo em {'X' if dx else 'Y'}: {delta:+d} px"
