"""Local cubic Bézier flattening for guarded continuous pointer paths."""

from __future__ import annotations

import math

MAX_CURVE_SEGMENTS = 64
MAX_PATH_POINTS = 4096


def _distance_squared(point, start, end) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    if length == 0:
        return (point[0] - start[0]) ** 2 + (point[1] - start[1]) ** 2
    t = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length))
    return (point[0] - start[0] - t * dx) ** 2 + (point[1] - start[1] - t * dy) ** 2


def _midpoint(a, b):
    return (a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5


def cubic_path(start, controls, *, tolerance=0.5, limit=MAX_PATH_POINTS):
    """Approximate chained cubic Béziers in screen coordinates, retaining endpoints.

    Each consecutive triple of control points is (control 1, control 2, end).
    Subdivide only where the control polygon deviates from the *segment*. This
    also preserves loops and collinear overshoots, unlike distance to a line.
    The transport subsequently spaces samples along the resulting polyline.
    """
    if (not controls or len(controls) % 3 or len(controls) > MAX_CURVE_SEGMENTS * 3
            or not math.isfinite(tolerance) or tolerance <= 0 or not 2 <= limit <= MAX_PATH_POINTS):
        raise ValueError("Curva inválida")
    for point in (start, *controls):
        if len(point) != 2 or not all(math.isfinite(value) and abs(value) <= 1_000_000 for value in point):
            raise ValueError("Coordenada da curva inválida")
    out = [(round(start[0]), round(start[1]))]
    threshold = tolerance * tolerance
    p0 = start
    for pos in range(0, len(controls), 3):
        p1, p2, p3 = controls[pos:pos + 3]
        stack = [(p0, p1, p2, p3)]
        while stack:
            a, b, c, d = stack.pop()
            if max(_distance_squared(b, a, d), _distance_squared(c, a, d)) <= threshold:
                rounded = (round(d[0]), round(d[1]))
                if rounded != out[-1]:
                    if len(out) >= limit:
                        raise ValueError("Divida a curva em segmentos menores")
                    out.append(rounded)
                continue
            # De Casteljau subdivision at t=0.5. Traverse in stroke order.
            ab, bc, cd = _midpoint(a, b), _midpoint(b, c), _midpoint(c, d)
            abc, bcd = _midpoint(ab, bc), _midpoint(bc, cd)
            m = _midpoint(abc, bcd)
            if len(out) + len(stack) >= limit:
                raise ValueError("Divida a curva em segmentos menores")
            stack.extend(((m, bcd, cd, d), (a, ab, abc, m)))
        p0 = p3
    return out


def path_crosses_rect(path, rect) -> bool:
    """Return whether any segment enters a screen-space rectangle."""
    left, top, right, bottom = rect
    for start, end in zip(path, path[1:], strict=False):
        # Liang-Barsky clipping, including zero-length and axis-aligned edges.
        lo, hi = 0.0, 1.0
        for origin, delta, a, b in (
            (start[0], end[0] - start[0], left, right),
            (start[1], end[1] - start[1], top, bottom),
        ):
            if not delta:
                if not a <= origin <= b:
                    break
                continue
            enter, leave = sorted(((a - origin) / delta, (b - origin) / delta))
            lo, hi = max(lo, enter), min(hi, leave)
            if lo > hi:
                break
        else:
            return True
    return False
