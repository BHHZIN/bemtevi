"""Bounded, local color search on a paused player's linear timeline."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageColor, ImageStat

from . import workspace
from .types import Command, Mode, Observation

if TYPE_CHECKING:
    from ..runtime import Runtime

_MAX_SAMPLES = 48
_NAMES = {
    "vermelho": "red", "verde": "green", "azul": "blue", "amarelo": "yellow",
    "laranja": "orange", "roxo": "purple", "rosa": "pink", "branco": "white",
    "preto": "black", "cinza": "gray", "ciano": "cyan", "magenta": "magenta",
}


def _matcher(color: str) -> Callable[[Image.Image], bool]:
    name = color.strip().casefold() if isinstance(color, str) else ""
    name = _NAMES.get(name, name)
    if name not in ImageColor.colormap and not re.fullmatch(r"#[0-9a-f]{6}", name):
        raise ValueError("Use uma cor conhecida ou #RRGGBB.")
    rgb = ImageColor.getrgb(name)
    hue, saturation, _ = ImageColor.getcolor(name, "HSV")

    # Apply the same three thresholds in Pillow, even on highly textured frames.
    hsv_mask = bytes(
        [255 if min(abs(h - hue), 256 - abs(h - hue)) <= 11 else 0 for h in range(256)]
        + [255 if s >= 90 else 0 for s in range(256)]
        + [255 if v >= 65 else 0 for v in range(256)]
    )

    def matches(pic: Image.Image) -> bool:
        # Named colors tolerate lighting differences. Hex values request a specific shade.
        if name.startswith("#") or saturation < 60:
            mask = Image.new("RGB", pic.size, rgb)
            delta = ImageChops.difference(pic, mask)
            r, g, b = delta.split()
            hits = sum(ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()[:41])
        else:
            h, s, v = pic.convert("HSV").point(hsv_mask).split()
            hits = ImageChops.darker(h, ImageChops.darker(s, v)).histogram()[255]
        return hits >= pic.width * pic.height * 0.10

    return matches


def _positions(size, bar, region, duration_s, step_s):
    if not all(isinstance(v, (list, tuple)) and len(v) == n and all(type(i) is int for i in v)
               for v, n in ((bar, 3), (region, 4))):
        raise ValueError("Informe três coordenadas inteiras na barra e quatro na região.")
    w, h = size
    x0, x1, y = bar
    l, t, r, b = region
    if not (0 <= x0 < x1 < w and 0 <= y < h and 0 <= l < r <= w and 0 <= t < b <= h):
        raise ValueError("Barra ou região fora dos limites da imagem.")
    if type(duration_s) not in (int, float) or not 0.1 <= duration_s <= 3600:
        raise ValueError("A duração deve estar entre 0,1 e 3600 segundos.")
    if step_s == "auto":
        # Split one grid into two passes so rounding never repeats a click.
        # Leave both endpoints out to avoid replay and EOF.
        width = x1 - x0
        count = min(_MAX_SAMPLES, width - 1)
        if not count:
            raise ValueError("A barra precisa de pelo menos um pixel entre os extremos.")
        grid = [x0 + i * width // (count + 1) for i in range(1, count + 1)]
        return grid[::2] + grid[1::2]
    if type(step_s) not in (int, float) or not 0.1 <= step_s <= 3600:
        raise ValueError("Use auto ou um passo entre 0,1 e 3600 segundos.")
    count = math.ceil(duration_s / step_s)
    if count > _MAX_SAMPLES or count > x1 - x0:
        raise ValueError("Use até 48 amostras e pelo menos um pixel por intervalo.")
    # Centers of equal bins cover both edges without seeking to EOF or replay.
    return [x0 + int((i + 0.5) * (x1 - x0) / count) for i in range(count)]


def _sample(frame: Image.Image, region: tuple, size: tuple | None) -> Image.Image:
    # Learn Pillow's aspect rounding on the first frame. With BOX and a
    # reduction factor >= 2, Pillow reduces this exact box before resizing.
    # Keep crop for small regions where absolute offsets affect rounding.
    l, t, r, b = region
    if size is not None and max(r - l, b - t) >= 256:
        return frame.resize(size, Image.Resampling.BOX, box=region, reducing_gap=2)
    patch = frame.crop(region)
    patch.thumbnail((64, 64), Image.Resampling.BOX)
    return patch


def _stable(a: Image.Image, b: Image.Image) -> bool:
    if a == b:
        return True
    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean) <= 4


def find_frame(
    runtime: Runtime,
    obs: Observation,
    *,
    color: str,
    bar: tuple[int, int, int],
    region: tuple[int, int, int, int],
    duration_s: float,
    step_s: float | Literal["auto"],
    abort: Callable[[], bool],
) -> dict:
    """Seek to the first stable sampled match. Caller owns the MCP desktop lock."""
    matches = _matcher(color)
    positions = _positions(obs.image_size, bar, region, duration_s, step_s)
    x0, x1, y = bar
    desktop, target = runtime.desktop, obs.foreground
    started = time.perf_counter()
    samples = 0

    def report(status, detail, seconds=None):
        return dict(status=status, detail=detail, found=status == "found", samples=samples, time_s=seconds)

    if not (runtime.isolated and getattr(desktop, "isolated", False) and obs.pinned and target):
        return report("denied", "É necessária uma janela vinculada.")
    l, t, r, b = target.rect
    if obs.capture != (l, t, r - l, b - t) or obs.image_size != (r - l, b - t):
        return report("denied", "Observe novamente a janela em pixels nativos.")

    def check():
        stop = runtime.executor.batch_stop
        if (abort() or (stop is not None and stop.is_set()) or runtime.human_paused.is_set()
                or runtime.monitor.physical_activity_since(started)
                or time.perf_counter() - started >= 30):
            raise InterruptedError
        mode = getattr(runtime, "mode_override", None) or runtime.config.get("safety.mode", "review")
        if (mode not in (Mode.REVIEW, Mode.AUTO) or runtime.desktop is not desktop
                or runtime.executor.desktop is not desktop or desktop.transport != "messages"
                or not desktop.matches_target(target)):
            raise PermissionError

    def refresh():
        fresh = desktop.observe(target_hwnd=target.hwnd, include_image=False, include_elements=True)
        if (not fresh.pinned or fresh.foreground != target or fresh.capture != obs.capture
                or fresh.image_size != obs.image_size):
            raise PermissionError
        check()
        return fresh

    try:
        sample_size = None
        last_sample = None
        first_delay = 0.012
        head_start = 0.0
        can_advance = True
        for x in positions:
            check()
            command = Command("click", {"x": x, "y": y})
            _, result = runtime.executor.execute(command, obs, Mode.REVIEW, background=True, allow_confirm=False)
            clicked = time.perf_counter()
            check()
            if result.denied or result.dry_run or result.simulated:
                return report("denied", "Clique bloqueado ou sem execução real.")
            if not result.ok:
                return report("failed", "Falha no clique da barra.")
            samples += 1
            previous = None
            previous_hit = False
            first_due = clicked + first_delay
            due = first_due - head_start
            repeated = False
            for attempt in range(5):
                # Count capture and UIA latency toward the next reading.
                remaining = due - time.perf_counter()
                if remaining > 0:
                    time.sleep(remaining)
                check()
                if not desktop.point_on_target(target.hwnd, l + x, t + y):
                    raise PermissionError
                reading = time.perf_counter()
                capture = getattr(desktop, "capture_pixels", None) or workspace.window_pixels
                with capture(target.hwnd, target.rect) as frame:
                    if frame.size != obs.image_size:
                        raise PermissionError
                    patch = _sample(frame, region, sample_size)
                    sample_size = patch.size
                check()
                hit = matches(patch)
                if previous is not None and hit == previous_hit and _stable(previous, patch):
                    if hit:
                        check()
                        detail = "Cor confirmada."
                        if step_s == "auto":
                            detail = "Cor confirmada em posição aproximada, possivelmente após a primeira ocorrência."
                        return report("found", detail, duration_s * (x - x0) / (x1 - x0))
                    if attempt == 1 and repeated:
                        # Extra waiting did not reveal a new scene.
                        first_delay = 0.012
                        head_start = 0.0
                    last_sample = patch
                    break
                if attempt == 1 and repeated and not hit:
                    # The first read was still the preceding scene. Give the
                    # decoder one more display interval on subsequent seeks.
                    if head_start:
                        # An early capture saw the old scene. Return to the
                        # normal schedule and stop speculating for this search.
                        head_start = 0.0
                        can_advance = False
                    else:
                        first_delay = min(first_delay + 0.017, 0.063)
                previous, previous_hit = patch, hit
                if attempt == 4:
                    continue

                # A repeated scene could still be the preceding frame. Allow
                # extra decode time, especially before confirming a match.
                if hit:
                    due = max(clicked + 0.100, reading + 0.050)
                elif attempt:
                    due = reading + 0.050
                elif last_sample is None or _stable(last_sample, patch):
                    repeated = last_sample is not None
                    due = max(clicked + 0.065, reading + 0.017)
                else:
                    due = max(first_due, reading) + 0.017

                # Read controls between the two candidate frames. Discard
                # this observation if the scene changes before confirmation.
                if not hit and samples < len(positions):
                    check()
                    obs = refresh()
                    if not attempt and not repeated and can_advance and first_delay == 0.012:
                        # Start the next capture earlier only to absorb work
                        # exceeding one display interval. Never advance the
                        # confirmation deadline, even for a newly seen scene.
                        head_start = min(0.008, max(0.0, time.perf_counter() - reading - 0.017))
            else:
                return report("unstable", "A região não estabilizou. Pause o vídeo.")
        return report("not_found", "Cor ausente nas amostras estáveis. Pode ocorrer entre elas.")
    except InterruptedError:
        return report("interrupted", "Busca interrompida ou limite de tempo atingido.")
    except PermissionError:
        return report("denied", "Confira modo, janela vinculada e transporte messages.")
    except Exception:
        return report("failed", "Não foi possível validar a janela, clicar ou ler o quadro.")
