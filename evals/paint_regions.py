"""Geometry and bounded connected-color analysis for the Paint test adapter.

All input images are observations of the drawing canvas. This module proposes
safe pointer targets and verifies results; it never mutates the editor.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import groupby, islice

from PIL import Image, ImageChops, ImageDraw, ImageFilter


def bounds(points):
    xs, ys = zip(*points, strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def inside_spans(points):
    """Strict interior scanlines of a closed polygon."""
    _, y0, _, y1 = bounds(points)
    spans = {}
    for y in range(y0 + 1, y1):
        cuts = []
        for (a, b), (c, d) in zip(points, points[1:], strict=False):
            if min(b, d) <= y < max(b, d):
                cuts.append(a + (y - b) * (c - a) / (d - b))
        cuts.sort()
        for left, right in zip(cuts[::2], cuts[1::2], strict=True):
            lo, hi = math.floor(left) + 1, math.ceil(right) - 1
            if lo <= hi:
                spans.setdefault(y, []).append((lo, hi))
    return spans


def _expanded_spans(spans, y):
    intervals = sorted((lo - 2, hi + 2) for row in range(y - 2, y + 3) for lo, hi in spans.get(row, ()))
    merged = []
    for lo, hi in intervals:
        if merged and lo <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return merged


@dataclass(eq=False, slots=True)
class _Component:
    size: int
    escaped: bool
    seed: tuple[int, int] | None
    score: tuple[int, ...] | None
    parent: _Component | None = None

    def root(self):
        node = self
        while node.parent is not None:
            node = node.parent
        current = self
        while current.parent is not None:
            parent = current.parent
            current.parent = node
            current = parent
        return node

    def merge(self, other):
        a, b = self.root(), other.root()
        if a is b:
            return
        if a.size < b.size:
            a, b = b, a
        b.parent = a
        a.size += b.size
        a.escaped |= b.escaped
        if b.score is not None and (a.score is None or b.score > a.score):
            a.seed, a.score = b.seed, b.score


@dataclass(slots=True)
class _Run:
    left: int
    right: int
    color: tuple[int, ...]
    component: _Component


def _row_runs(pixels, left, right, y, paint, spans, allowed, roi, center):
    runs = []
    x = left
    x1, top, x2, bottom = roi
    for color, group in groupby(pixels):
        count = sum(1 for _ in group)
        a, b = x, x + count - 1
        x += count
        if color == paint:
            continue
        # A component on the edge of our bounded analysis cannot be certified.
        escaped = a == x1 or b == x2 or y in (top, bottom) or not any(lo <= a <= b <= hi for lo, hi in allowed)
        seed, score = None, None
        for lo, hi in spans:
            low, high = max(lo, a), min(hi, b)
            if low > high:
                continue
            candidate = max(low, min(high, (a + b) // 2))
            rank = (min(candidate - a, b - candidate), -abs(center[1] - y), -abs(center[0] - candidate), -y)
            if score is None or rank > score:
                seed, score = (candidate, y), rank
        runs.append(_Run(a, b, color, _Component(count, escaped, seed, score)))
    assert x == right + 1
    return runs


def bucket_targets(image, points, paint):
    """Return safe four-connected exact-color fill targets from observed ink.

    Compress equal-color rows into runs and merge only overlapping runs with
    the same color. A component escaping the polygon's narrow tolerance band
    or reaching the cropped analysis boundary is rejected in its entirety.
    Only live scanlines and their component summaries are retained.
    """
    spans = inside_spans(points)
    if not spans:
        return []
    x0, y0, x1, y1 = bounds(points)
    left, top = max(0, x0 - 3), max(0, y0 - 3)
    right, bottom = min(image.width - 1, x1 + 3), min(image.height - 1, y1 + 3)
    if left > right or top > bottom:
        return []
    roi = (left, top, right, bottom)
    center = ((x0 + x1) // 2, (y0 + y1) // 2)
    crop = image.crop((left, top, right + 1, bottom + 1)).convert("RGB")
    pixels = iter(getattr(crop, "get_flattened_data", crop.getdata)())
    previous = []
    targets = []

    def finish(components):
        for component in components:
            if not component.escaped and component.size >= 3 and component.seed is not None:
                targets.append((component.size, component.seed))

    for y in range(top, bottom + 1):
        current = _row_runs(
            islice(pixels, crop.width), left, right, y, paint, spans.get(y, ()), _expanded_spans(spans, y), roi, center,
        )
        first = 0
        for run in current:
            while first < len(previous) and previous[first].right < run.left:
                first += 1
            i = first
            while i < len(previous) and previous[i].left <= run.right:
                other = previous[i]
                if run.color == other.color:
                    run.component.merge(other.component)
                i += 1
        active = {run.component.root() for run in current}
        finish({run.component.root() for run in previous} - active)
        previous = current
    finish({run.component.root() for run in previous})
    return sorted(targets, reverse=True)


@dataclass(frozen=True)
class Coverage:
    expected: int
    matched: int

    @property
    def complete(self):
        # Small details should not disappear into a whole-canvas average.
        return self.expected > 0 and self.matched * 100 >= self.expected * 98

    @property
    def ratio(self):
        return self.matched / self.expected if self.expected else 0.0


def shape_coverage(image, points, paint, tolerance=3):
    """Measure each strict polygon interior against the verified brush RGB."""
    spans = inside_spans(points)
    x0, y0, x1, y1 = bounds(points)
    expected = sum(hi - lo + 1 for row in spans.values() for lo, hi in row)
    if not expected:
        return Coverage(0, 0)
    area = image.crop((x0, y0, x1 + 1, y1 + 1)).convert("RGB")
    mask = Image.new("1", area.size)
    draw = ImageDraw.Draw(mask)
    for y, row in spans.items():
        for lo, hi in row:
            draw.line((lo - x0, y - y0, hi - x0, y - y0), fill=255)
    diff = ImageChops.difference(area, Image.new("RGB", area.size, paint))
    r, g, b = diff.split()
    maximum = ImageChops.lighter(ImageChops.lighter(r, g), b)
    correct = maximum.point(lambda value: 255 if value <= tolerance else 0).convert("1")
    matched = ImageChops.logical_and(mask, correct).histogram()[255]
    return Coverage(expected, matched)


def _separate(a, b):
    ax, ay, ar, ab = bounds(a)
    bx, by, br, bb = bounds(b)
    return ar + 6 < bx or br + 6 < ax or ab + 6 < by or bb + 6 < ay


def group_gestures(gestures):
    """Group adjacent disjoint shapes sharing color and pencil width.

    Even disjoint later shapes never cross a command boundary or an explicit
    save. Overlapping layers retain the caller's original order.
    """
    group = []
    for gesture in gestures:
        compatible = (
            group and group[0][1] == gesture[1] == "shape" and group[0][2:4] == gesture[2:4]
            and all(_separate(old[4], gesture[4]) for old in group)
        )
        if group and not compatible:
            yield group
            group = []
        group.append(gesture)
    if group:
        yield group


def changes_within_shapes(before, after, shapes):
    """Check ink changed only within a narrow band of each planned polygon."""
    diff = ImageChops.difference(before, after).convert("RGB")
    box = diff.getbbox()
    if box is None:
        return True
    x0, y0, x1, y1 = box
    # Keep just enough surrounding context for the three-pixel tolerance filter.
    left, top = max(0, x0 - 3), max(0, y0 - 3)
    right, bottom = min(before.width, x1 + 3), min(before.height, y1 + 3)
    diff = diff.crop(box)
    r, g, b = diff.split()
    changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v else 0).convert("1")
    allowed = Image.new("L", (right - left, bottom - top))
    draw = ImageDraw.Draw(allowed)
    for shape in shapes:
        draw.polygon([(x - left, y - top) for x, y in shape], fill=255)
    allowed = allowed.filter(ImageFilter.MaxFilter(7)).crop((x0 - left, y0 - top, x1 - left, y1 - top)).convert("1")
    return not ImageChops.logical_and(changed, ImageChops.invert(allowed)).getbbox()
