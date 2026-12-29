"""Scoped visual detail and completion-gate integration without real desktop input."""

import asyncio
import io
import json
from dataclasses import replace

from PIL import Image, ImageDraw

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def desktop_fixture():
    desktop = FakeDesktop()
    original = desktop.observe
    state = {"match": False, "partial": False, "reference_changed": False}

    def observe(**kwargs):
        obs = original(**kwargs)
        frame = Image.new("RGB", (120, 60), "white")
        draw = ImageDraw.Draw(frame)
        draw.rectangle((9, 10, 44, 49), fill="black" if not state["reference_changed"] else "red")
        if state["match"]:
            draw.rectangle((69, 10, 104, 49), fill="black")
        elif state["partial"]:
            draw.rectangle((69, 10, 84, 49), fill="black")
        with io.BytesIO() as b:
            frame.save(b, "PNG")
            image = b.getvalue() if kwargs.get("include_image", True) else None
        return replace(obs, image_size=frame.size, image=image, image_mime="image/png")

    desktop.observe = observe
    return desktop, state


def text(result):
    return "\n".join(c.text for c in result.content if c.type == "text")


def comparison(text):
    line = next(line for line in text.splitlines() if line.startswith("VISUAL COMPARISON: "))
    return json.loads(line.removeprefix("VISUAL COMPARISON: "))


def test_regional_view_and_completion_gate_uses_fresh_image():
    desktop, state = desktop_fixture()
    cfg = Config()
    cfg.set("safety.require_visual_verification", True)
    rt = Runtime(cfg, desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(rt)

    async def flow():
        failed = await server.call_tool("bemtevi_act", {"commands": 'done "test"'})
        assert "Register visual comparison" in text(failed)
        req = {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60], "verify_on_done": True}
        result = await server.call_tool("bemtevi_observe", {"include_image": False, "regions": [[8, 9, 23, 34]], "comparison": req})
        assert "VISUAL GATE: active" in text(result) and not comparison(text(result))["passed"]
        images = [c for c in result.content if c.type == "image"]
        assert len(images) == 1 and "crop origin 8,9" in text(result)
        import base64
        with Image.open(io.BytesIO(base64.b64decode(images[0].data))) as crop:
            assert crop.size == (15, 25)
        failed = await server.call_tool("bemtevi_act", {"commands": 'done "test"'})
        assert "VERIFICATION PENDING" in text(failed) and not comparison(text(failed))["passed"]
        state["match"] = True
        passed = await server.call_tool("bemtevi_act", {"commands": 'done "finished"'})
        assert comparison(text(passed))["passed"] and "VISUAL GATE: active" not in text(passed)

    try:
        asyncio.run(flow())
    finally:
        rt.stop()


def test_visual_gate_rejects_changed_reference_and_threshold_replacement():
    desktop, state = desktop_fixture()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(rt)

    async def flow():
        req = {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60], "verify_on_done": True}
        await server.call_tool("bemtevi_observe", {"comparison": req})
        changed = await server.call_tool("bemtevi_observe", {"comparison": {**req, "threshold": 0.75}})
        assert "cannot be replaced" in text(changed)
        state["match"] = True
        state["reference_changed"] = True
        denied = await server.call_tool("bemtevi_act", {"commands": 'done "finished"'})
        assert "reference changed" in text(denied)

    try:
        asyncio.run(flow())
    finally:
        rt.stop()


def test_visual_completion_checks_fresh_frame_under_agent_lease():
    from bemtevi.agent_hub import AgentHub
    from bemtevi.agent_link import AgentLink

    desktop, state = desktop_fixture()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    link = AgentLink(AgentHub(), pid_lookup=lambda _: 42)
    server = build_server(rt, agent_link=link)

    async def flow():
        req = {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60], "verify_on_done": True}
        await server.call_tool("bemtevi_observe", {"comparison": req})
        failed = await server.call_tool("bemtevi_act", {"commands": 'done "unfinished"'})
        assert not comparison(text(failed))["passed"] and "VERIFICATION PENDING" in text(failed)
        state["match"] = True
        # An explicit fresh observation re-establishes the generation token.
        await server.call_tool("bemtevi_observe", {})
        passed = await server.call_tool("bemtevi_act", {"commands": 'done "finished"'})
        assert comparison(text(passed))["passed"]

    try:
        asyncio.run(flow())
    finally:
        link.close()
        rt.stop()


def test_active_gate_reports_feedback_with_no_extra_comparison_call():
    desktop, state = desktop_fixture()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(rt)

    async def flow():
        req = {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60], "verify_on_done": True}
        await server.call_tool("bemtevi_observe", {"comparison": req})
        state["match"] = True
        result = await server.call_tool("bemtevi_act", {"commands": "wait 1", "include_image": False})
        assert comparison(text(result))["passed"]
        assert all(item.type != "image" for item in result.content)
        state["match"] = False
        result = await server.call_tool("bemtevi_observe", {"include_image": False})
        assert not comparison(text(result))["passed"]
        assert all(item.type != "image" for item in result.content)

    try:
        asyncio.run(flow())
    finally:
        rt.stop()


def test_stalled_visual_gate_returns_a_bounded_same_frame_detail_pair():
    desktop, state = desktop_fixture()
    state["partial"] = True
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(rt)

    async def flow():
        req = {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60], "verify_on_done": True}
        first = await server.call_tool("bemtevi_observe", {"comparison": req})
        score = comparison(text(first))["similarity"]
        assert .15 < score < .85
        assert sum(item.type == "image" for item in first.content) == 1
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_observe", {})
        assert sum(item.type == "image" for item in result.content) == 3
        assert "detail" in text(result).lower()
        metrics_only = await server.call_tool("bemtevi_observe", {"include_image": False})
        assert all(item.type != "image" for item in metrics_only.content)

    try:
        asyncio.run(flow())
    finally:
        rt.stop()



def test_local_visual_preset_registers_automatically_for_bound_window(monkeypatch):
    from types import SimpleNamespace

    desktop, state = desktop_fixture()
    selector = "hwnd:101:pid:42"
    desktop.bind = SimpleNamespace(selector=selector)
    original = desktop.observe
    desktop.observe = lambda **kw: replace(original(**kw), pinned=True, private=True)
    cfg = Config()
    cfg.set("desktop.workspace", selector)
    cfg.set("safety.require_visual_verification", True)
    cfg.set("safety.visual_verification", {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60]})
    rt = Runtime(cfg, desktop=desktop, fake=True, headless=True, no_hooks=True)
    rt.isolated = True
    desktop.close = lambda: None
    monkeypatch.setattr(Config, "load", classmethod(lambda cls: cfg))
    server = build_server(rt)

    async def flow():
        result = await server.call_tool("bemtevi_observe", {})
        assert "VISUAL GATE: active" in text(result) and not comparison(text(result))["passed"]
        state["match"] = True
        result = await server.call_tool("bemtevi_act", {"commands": "wait 1", "include_image": False})
        assert "VISUAL COMPARISON:" in text(result), text(result)
        assert comparison(text(result))["passed"]

    try:
        asyncio.run(flow())
    finally:
        rt.stop()
