"""Deterministic screenshot conditions and normal policy-bound MCP execution."""

from __future__ import annotations

import asyncio
import io
import threading
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import ActionResult, Mode
from bemtevi.core.visual_reflex import ReflexRequest, color_match, run_reflex
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def rule(**options):
    return ReflexRequest.model_validate({"region": [0, 0, 100, 100], "condition": "color",
                                         "color": "#6ec6bf", "poll_ms": 50, "timeout_ms": 400, **options})


def png(size, rects):
    with Image.new("RGB", size, "black") as im, io.BytesIO() as out:
        draw = ImageDraw.Draw(im)
        for rect in rects:
            draw.rectangle(rect, fill="#6ec6bf")
        im.save(out, "PNG")
        return out.getvalue()


def test_color_match_one_component_actual_pixel_with_hole():
    with Image.new("RGB", (100, 100), "black") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 40, 40), fill="#6ec6bf")
        draw.rectangle((20, 20, 30, 30), fill="black")
        match = color_match(image, rule())
        assert match.box == (10, 10, 41, 41)
        assert image.getpixel(match.point) == (110, 198, 191)
        draw.rectangle((50, 50, 60, 60), fill="#6ec6bf")
        with pytest.raises(ValueError, match="ambiguous"):
            color_match(image, rule())
        with pytest.raises(ValueError, match="budget"):
            color_match(image, rule(max_pixels=100))


@pytest.mark.parametrize("options", [
    {"action": "press ctrl+s"}, {"action": "click #2"}, {"action": "click 2 3 x2"},
    {"condition": "change", "color": None, "action": "click 2 3", "repeat": 2},
    {"condition": "change", "color": None}, {"color": None}, {"timeout_ms": 31_000},
    {"min_pixels": 100, "max_pixels": 40}, {"action": "observe", "repeat": 2},
])
def test_invalid_reflex_actions_rejected(options):
    with pytest.raises(ValidationError):
        rule(**options)


def synthetic_reader(frames):
    desktop = FakeDesktop(width=100, height=100)
    obs = desktop.observe(include_image=False)

    def read(_with_elements):
        rects = frames.pop(0) if len(frames) > 1 else frames[0]
        return replace(obs, image_size=(100, 100), image=png((100, 100), rects), image_mime="image/png")

    return read


def test_repeat_rearms_only_after_absence_or_move_and_never_repeats_stale_color():
    first, second = [(10, 10, 29, 29)], [(70, 70, 89, 89)]
    read = synthetic_reader([first, first, first, first, [], second, second])
    actions = []

    def execute(command, obs):
        actions.append((command.args["x"], command.args["y"]))
        return ActionResult(True, command.kind)

    result = run_reflex(rule(repeat=2), read=read, guard=lambda obs=None: None,
                        execute=execute, stop=threading.Event())
    assert result.ok and "Reactions: 2/2" in result.detail
    assert actions == [(20, 20), (80, 80)]


def test_same_location_requires_two_absent_frames_and_stop_cancels_remaining_reactions():
    first = [(10, 10, 29, 29)]
    read = synthetic_reader([first, first, [], first, [], [], first, first])
    actions = []
    stop = threading.Event()

    def execute(command, obs):
        actions.append((command.args["x"], command.args["y"]))
        if len(actions) == 2:
            stop.set()
        return ActionResult(True, command.kind)

    def guard(obs=None):
        if stop.is_set():
            raise TargetUnavailable("Operator intervened.")

    result = run_reflex(rule(repeat=3, timeout_ms=1200), read=read, guard=guard, execute=execute, stop=stop)
    assert result.denied and "Reactions: 2/3" in result.detail
    assert actions == [(20, 20), (20, 20)]


def test_change_requires_fresh_confirmation_and_stops_on_cancellation():
    first = [(10, 10, 29, 29)]
    read = synthetic_reader([[], first, [], first, first])
    stop = threading.Event()
    actions = []

    def execute(command, obs):
        actions.append(command.args["keys"])
        stop.set()
        return ActionResult(True, command.kind)

    req = rule(condition="change", color=None, action="press space")
    result = run_reflex(req, read=read, guard=lambda obs=None: None, execute=execute, stop=stop)
    assert result.ok and actions == ["space"]

    def guard(obs=None):
        if stop.is_set():
            raise TargetUnavailable("Operator intervened.")

    result = run_reflex(req, read=read, guard=guard, execute=execute, stop=stop)
    assert result.denied and actions == ["space"]


def mcp_fixture(*, risky=False):
    desktop = FakeDesktop()
    original = desktop.observe
    target = (1105, 620, 1155, 650) if risky else (150, 150, 200, 200)
    state = {"reads": 0, "interrupt_after": None, "resize_after": None, "matches": True}
    cfg = Config()
    runtime = Runtime(cfg, desktop=desktop, fake=True, headless=True, no_hooks=True)
    runtime.isolated = desktop.isolated = True
    desktop.transport = "test"
    desktop.close = lambda: None
    desktop._dialog_visible = lambda: False
    desktop.show_cursor = lambda point: None

    def observe(**kwargs):
        obs = original(**{**kwargs, "target_hwnd": 101})
        if not kwargs.get("include_image", True):
            return replace(obs, pinned=True, private=True)
        state["reads"] += 1
        if state["interrupt_after"] == state["reads"]:
            runtime.human_paused.set()
        size = (1280, 720) if state["resize_after"] != state["reads"] else (1279, 720)
        image = png(size, [target] if state["matches"] else [])
        return replace(obs, image_size=size, image=image, image_mime="image/png", pinned=True, private=True)

    desktop.observe = observe
    bounds = [target[0] - 10, target[1] - 10, target[2] + 10, target[3] + 10]
    return runtime, desktop, state, rule(region=bounds).model_dump()


def text(result):
    return "\n".join(content.text for content in result.content if content.type == "text")


def test_mcp_reflex_uses_bound_fresh_window_policy_and_independent_cursor():
    rt, desktop, state, request = mcp_fixture()
    link = AgentLink(AgentHub(), pid_lookup=lambda _: 42)
    server = build_server(rt, agent_link=link, client_mode=Mode.REVIEW)

    async def flow():
        args = {"commands": "", "reflex": request}
        assert "DENIED" in text(await server.call_tool("bemtevi_act", args))
        await server.call_tool("bemtevi_observe", {"include_image": False})
        assert "DENIED" in text(await server.call_tool("bemtevi_act", args))
        await server.call_tool("bemtevi_observe", {})
        assert "DENIED" in text(await server.call_tool("bemtevi_act", {**args, "mode": "guide"}))
        assert "DENIED" in text(await server.call_tool("bemtevi_act", {**args, "commands": "click 1 1"}))
        result = text(await server.call_tool("bemtevi_act", args))
        assert "Reactions: 1/1" in result and "DENIED" not in result, result
        assert [call for call in desktop.calls if call[0] == "bg_click"] == [("bg_click", 101, 175, 175, "left", 1)]
        assert all(call[0] != "set_cursor" for call in desktop.calls)
        assert state["reads"] >= 4

    try:
        asyncio.run(flow())
    finally:
        link.close()
        rt.stop()


@pytest.mark.parametrize("fault", ["risky", "resize_after", "interrupt_after"])
def test_mcp_reflex_denies_risky_or_changed_target_or_human_interruption(fault):
    rt, desktop, state, request = mcp_fixture(risky=fault == "risky")
    server = build_server(rt, client_mode=Mode.REVIEW)

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        if fault != "risky":
            state[fault] = state["reads"] + 2  # Intervene during the confirmation frame.
        result = text(await server.call_tool("bemtevi_act", {"commands": "", "reflex": request}))
        assert "DENIED" in result and "Reactions: 0/1" in result, result
        assert not any(call[0] == "bg_click" for call in desktop.calls)

    try:
        asyncio.run(flow())
    finally:
        rt.stop()
