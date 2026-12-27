"""Synthetic window frames only. Never read the desktop."""

import random
import threading

import pytest
from PIL import Image, ImageChops

from bemtevi.config import Config
from bemtevi.core import action_effect, workspace
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode


@pytest.fixture
def scene(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = FakeDesktop()
    desk.transport = "messages"
    desk.isolated = True
    desk.show_cursor = lambda point: None
    desk.matches_target = lambda w: w == desk.windows[0]
    cfg = Config()
    cfg.set("desktop.own_cursor_fallback", "always")
    cfg.set("desktop.background_fallback", True)
    executor = Executor(desk, PolicyEngine(cfg), cfg)
    executor.batch_stop = threading.Event()
    obs = desk.observe(include_image=False, target_hwnd=101)
    frame = Image.frombytes("L", (1160, 640), random.Random(1).randbytes(1160 * 640))
    frames = [frame]
    captures = []

    def capture(hwnd, rect):
        captures.append((hwnd, rect))
        return frames.pop(0).copy()

    monkeypatch.setattr(workspace, "window_pixels", capture)

    def run(dx=0, dy=1, mode=Mode.AUTO):
        return executor.execute(parse_line(f"scroll 640 360 {dx} {dy}"), obs, mode)[1]

    return executor, frames, captures, run


@pytest.mark.parametrize(("dx", "dy"), [(0, 1), (0, -1), (1, 0), (-1, 0)])
@pytest.mark.parametrize("bound", [False, True])
def test_direction_and_exact_window(scene, dx, dy, bound):
    executor, frames, captures, run = scene
    desk = executor.desktop
    desk.isolated = bound
    desk.shared_input_locked = not bound
    frames.append(ImageChops.offset(frames[0], -dx * 45, -dy * 45))
    result = run(dx, dy)
    assert result.ok and "45 px" in result.detail, result.detail
    assert captures == [(101, (60, 40, 1220, 680))] * 2
    assert desk.calls == [("bg_scroll", 101, 640, 360, dx, dy)]


@pytest.mark.parametrize("case", ["still", "opposite", "other_panel", "redraw", "periodic", "ambiguous"])
def test_no_replay_or_fallback_on_uncertain_motion(scene, case):
    executor, frames, captures, run = scene
    first = frames[0]
    second = first.copy()
    if case == "opposite":
        second = ImageChops.offset(first, 0, 16)
    if case == "other_panel":
        second.paste(ImageChops.offset(first, 0, -40).crop((0, 0, 568, 640)), (0, 0))
    if case == "redraw":
        second = ImageChops.invert(first)
    if case == "periodic":
        for y in range(8, 640, 8):
            first.paste(first.crop((0, 0, first.width, 8)), (0, y))
        second = ImageChops.offset(first, 0, -5)
    if case == "ambiguous":
        second = ImageChops.offset(first, 0, -35)
        second.paste(ImageChops.offset(first, 0, 35).crop((0, 0, 1160, 320)), (0, 0))
    frames.append(second)
    result = run()
    assert not result.ok and "Observe novamente" in result.detail
    assert len(captures) == 2
    assert executor.desktop.calls == [("bg_scroll", 101, 640, 360, 0, 1)]


@pytest.mark.parametrize("when", ["before", "after", "stop", "changed", "dialog"])
def test_capture_and_interruption(scene, monkeypatch, when):
    executor, frames, captures, run = scene
    desk = executor.desktop

    def read(hwnd, rect):
        captures.append(hwnd)
        if when == "before" or (when == "after" and desk.calls):
            raise RuntimeError("private content")
        if when == "changed":
            desk.windows[0].title = "another window"
        if when == "dialog":
            desk._dialog_visible = lambda: True
        if when == "stop" and desk.calls:
            executor.batch_stop.set()
        return frames[0].copy()

    monkeypatch.setattr(workspace, "window_pixels", read)
    result = run()
    assert not result.ok and "private content" not in result.detail
    assert len(desk.calls) == int(when in ("after", "stop"))


def test_no_capture_or_input_for_guide_simulation_and_ambiguous_axes(scene):
    executor, _, captures, run = scene
    for mode in (Mode.GUIDE, Mode.DRY_RUN):
        run(mode=mode)
    assert not run(1, 1).ok and not run(0, 0).ok
    assert not executor.desktop.calls and not captures


def test_busy_capture_stops_without_more_workers(scene, monkeypatch):
    executor, _, captures, run = scene
    busy = threading.Lock()
    busy.acquire()
    monkeypatch.setattr(action_effect, "_slot", busy)
    assert not run().ok and not captures and not executor.desktop.calls


def test_numbered_lines_with_sticky_header(scene):
    from PIL import ImageDraw

    _, frames, _, run = scene
    page = Image.new("RGB", (1160, 800), "white")
    draw = ImageDraw.Draw(page)
    for i in range(38):
        draw.text((518, i * 20), f"Linha {i:03d} com texto de exemplo", fill="black")
    frames[:] = [page.crop((0, top, 1160, top + 640)) for top in (0, 60)]
    for frame in frames:
        frame.paste("gray", (0, 0, 1160, 75))
    result = run()
    assert result.ok and "-60 px" in result.detail
