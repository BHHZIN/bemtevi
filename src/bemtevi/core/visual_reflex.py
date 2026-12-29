"""Bounded, screenshot-local conditions for window-bound input.

No input or acquisition backend is implemented here. The caller supplies fresh
authorized observations, a cancellation guard, and the normal guarded executor.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .affinity import TargetUnavailable
from .grammar import parse_line
from .types import ActionResult, Command, Observation
from .visual_regions import Rect, _frame, validate_rect


class ReflexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: Rect = Field(description="Search rectangle [L,T,R,B] in latest bound image pixels")
    condition: Literal["color", "change"]
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$", description="RGB target color for condition=color")
    action: str = Field(default="click_match", description="click_match (color only), click X Y, press KEY, or observe")
    tolerance: int = Field(default=24, ge=0, le=64, description="Per-channel RGB tolerance")
    min_pixels: int = Field(default=40, ge=4, le=50_000)
    max_pixels: int = Field(default=100_000, ge=4, le=250_000, description="Maximum color-match pixels before rejecting an overly broad match")
    timeout_ms: int = Field(default=5_000, ge=100, le=30_000, description="Total time budget for the local condition")
    poll_ms: int = Field(default=80, ge=50, le=500)
    repeat: int = Field(default=1, ge=1, le=12, description="Maximum distinct color appearances; change conditions are single-shot")

    @model_validator(mode="after")
    def valid_condition(self):
        if self.condition == "color" and self.color is None:
            raise ValueError("color is required for a color condition")
        if self.condition == "change" and (self.color is not None or self.repeat != 1 or self.action == "click_match"):
            raise ValueError("change requires a single click, press or observe action, without color")
        if self.min_pixels > self.max_pixels:
            raise ValueError("min_pixels cannot exceed max_pixels")
        if self.fixed_command() is None and self.action not in {"click_match", "observe"}:
            raise ValueError("invalid reflex action")
        if self.action == "observe" and self.repeat != 1:
            raise ValueError("observe conditions are single-shot")
        return self

    def fixed_command(self) -> Command | None:
        if self.action in {"click_match", "observe"}:
            return None
        if not re.fullmatch(r"(?:click \d+ \d+|press [A-Za-z0-9]+)", self.action):
            raise ValueError("reflex actions accept only a single left click or unmodified key")
        command = parse_line(self.action)
        if command.kind == "press" and not re.fullmatch(r"(?:[a-z0-9]|up|down|left|right|space|enter|tab|esc|home|end|pageup|pagedown)", command.args["keys"]):
            raise ValueError("unsupported reflex key")
        return command

    def validate_scope(self, size: tuple[int, int]) -> None:
        l, t, r, b = validate_rect(self.region, size)
        if (r - l) * (b - t) > 2_000_000:
            raise ValueError("Reflex search exceeds the 2,000,000-pixel budget.")
        cmd = self.fixed_command()
        if cmd and cmd.kind == "click" and not (l <= cmd.args["x"] < r and t <= cmd.args["y"] < b):
            raise ValueError("A reflex click must be inside its search region.")


@dataclass(frozen=True)
class Match:
    box: Rect
    point: tuple[int, int]


def _max_channel(image: Image.Image) -> Image.Image:
    a, b, c = image.split()
    return ImageChops.lighter(ImageChops.lighter(a, b), c)


def _mask(image: Image.Image, other: Image.Image, tolerance: int, *, changed=True) -> Image.Image:
    difference = _max_channel(ImageChops.difference(image, other))
    return difference.point([255 if (value > tolerance) == changed else 0 for value in range(256)])


def _components(mask: Image.Image, minimum: int, maximum: int) -> list[tuple[Rect, int, tuple[int, int]]]:
    """Find significant 4-connected color regions via row runs, with bounded complexity."""
    width, height = mask.size
    total = mask.histogram()[255]
    if total < minimum:
        return []
    if total > maximum:
        raise ValueError("Color match exceeds its pixel budget; narrow the region or tolerance.")
    raw = mask.tobytes()
    runs = re.compile(b"\xff+")
    parent: list[int] = []
    boxes: list[list[int]] = []
    spans: list[tuple[int, int, int]] = []

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def combine(a: int, b: int) -> None:
        a, b = root(a), root(b)
        if a == b:
            return
        parent[b] = a
        ax, ay, ar, ab, count = boxes[a]
        bx, by, br, bb, other = boxes[b]
        boxes[a] = [min(ax, bx), min(ay, by), max(ar, br), max(ab, bb), count + other]

    previous: list[tuple[int, int, int]] = []
    for y in range(height):
        current = []
        before = 0
        for run in runs.finditer(raw[y * width:(y + 1) * width]):
            left, right = run.span()
            index = len(parent)
            if index >= 8192:
                raise ValueError("Color match is too fragmented; narrow the region or tolerance.")
            parent.append(index)
            boxes.append([left, y, right, y + 1, right - left])
            spans.append((left, right, y))
            current.append((left, right, index))
            while before < len(previous) and previous[before][1] <= left:
                before += 1
            for previous_index in range(before, len(previous)):
                p_left, p_right, p_index = previous[previous_index]
                if p_left >= right:
                    break
                if p_right > left:
                    combine(index, p_index)
        previous = current
    significant = [(i, box) for i, box in enumerate(boxes) if parent[i] == i and box[4] >= minimum]
    if len(significant) > 1:
        raise ValueError("Multiple color matches are ambiguous; narrow the region or tolerance.")
    if not significant:
        return []
    component, box = significant[0]
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    candidates = [(max(left, min(cx, right - 1)), y) for i, (left, right, y) in enumerate(spans) if root(i) == component]
    point = min(candidates, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    return [(tuple(box[:4]), box[4], point)]


def color_match(image: Image.Image, request: ReflexRequest) -> Match | None:
    color = tuple(bytes.fromhex(request.color[1:]))
    with Image.new("RGB", image.size, color) as flat:
        mask = _mask(image, flat, request.tolerance, changed=False)
    with mask:
        components = _components(mask, request.min_pixels, request.max_pixels)
        if not components:
            return None
        box, count, (cx, cy) = components[0]
        l, t, r, b = box
        if count < (r - l) * (b - t) * 0.35:
            raise ValueError("Color match is too sparse to select a reliable point.")
        # The nearest pixel belongs to the selected connected component, even
        # when text or icons interrupt the middle of its colored rectangle.
        ox, oy = request.region[:2]
        return Match((l + ox, t + oy, r + ox, b + oy), (cx + ox, cy + oy))


def _overlaps(a: Rect, b: Rect) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _crop(obs: Observation, request: ReflexRequest) -> Image.Image:
    with _frame(obs) as frame:
        return frame.crop(request.region)


def run_reflex(request: ReflexRequest, *, read, guard, execute, stop: threading.Event) -> ActionResult:
    """Wait for a condition, then verify it on a fresh policy-bearing observation.

    Stop immediately on uncertain execution. A repeated color must disappear or
    move to a nonoverlapping location before the next input is authorized.
    """
    start = time.perf_counter()
    deadline = start + request.timeout_ms / 1000
    samples = fired = 0
    last: Rect | None = None
    absent_frames = 0
    baseline = None
    fixed = request.fixed_command()

    def result(ok: bool, detail: str, *, denied=False) -> ActionResult:
        return ActionResult(ok, "visual_reflex", f"{detail} Reactions: {fired}/{request.repeat}; samples: {samples}.",
                            denied=denied, ms=round(1000 * (time.perf_counter() - start)))

    def condition(obs: Observation) -> Match | bool | None:
        nonlocal baseline
        with _crop(obs, request) as crop:
            if request.condition == "color":
                return color_match(crop, request)
            if baseline is None:
                baseline = crop.copy()
                return False
            with _mask(crop, baseline, request.tolerance) as changed:
                return changed.histogram()[255] >= request.min_pixels

    try:
        while time.perf_counter() < deadline:
            guard()
            obs = read(False)
            samples += 1
            guard(obs)
            match = condition(obs)
            if match is None:
                absent_frames += 1
                if absent_frames >= 2:
                    last = None
            else:
                absent_frames = 0
            armed = match and (not isinstance(match, Match) or last is None or not _overlaps(last, match.box))
            if armed:
                # Recheck both the visual condition and UIA labels right before
                # executing the normal policy path. Never hold a stale point.
                confirmed = read(True)
                samples += 1
                guard(confirmed)
                fresh = condition(confirmed)
                if (not fresh or isinstance(fresh, Match) and
                        (not isinstance(match, Match) or not _overlaps(match.box, fresh.box))):
                    stop.wait(min(request.poll_ms / 1000, max(0.0, deadline - time.perf_counter())))
                    continue
                if time.perf_counter() >= deadline:
                    break
                if request.action == "observe":
                    fired += 1
                else:
                    cmd = fixed
                    if request.action == "click_match":
                        x, y = fresh.point
                        cmd = parse_line(f"click {x} {y}")
                    guard(confirmed)
                    action = execute(cmd, confirmed)
                    if not action.ok or action.denied or action.dry_run:
                        return result(False, f"Input stopped: {action.detail}", denied=action.denied)
                    fired += 1
                if fired >= request.repeat:
                    return result(True, "Visual condition satisfied.")
                last = fresh.box if isinstance(fresh, Match) else None
            stop.wait(min(request.poll_ms / 1000, max(0.0, deadline - time.perf_counter())))
        guard()
        return result(bool(fired), "Time budget elapsed; inspect current state.")
    except (TargetUnavailable, ValueError) as exc:
        return result(False, str(exc), denied=True)
    finally:
        if baseline is not None:
            baseline.close()
