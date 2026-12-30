"""A workflow chooses one execution surface and cannot bypass the normal guard."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import CommandParseError, ElementInfo, Mode
from bemtevi.core.workflow import choose
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime

BOX = {"create": {"kind": "box", "dimensions": [1, 2, 3]}}
CONTROL = ElementInfo(1, "ButtonControl", "Test", (0, 0, 20, 20))
SEL = {"role": CONTROL.role, "name": CONTROL.name}


def test_chooser_resolves_exact_control_or_runs_bounded_script():
    assert choose([{"click": SEL}], [CONTROL]).payload == "click #1"
    assert choose([{"command": "press down"}], []).kind == "ui"
    assert choose([{"click": SEL}, {"double": SEL}], [CONTROL]).kind == "notebook"
    assert choose([BOX], [], scene_enabled=True).kind == "scene"
    assert choose([{"click": SEL, "verify": SEL}], [CONTROL]).kind == "notebook"
    for hits in ([], [CONTROL, CONTROL], [replace(CONTROL, password=True)], [replace(CONTROL, enabled=False)]):
        with pytest.raises(TargetUnavailable):
            choose([{"click": SEL}], hits)


@pytest.mark.parametrize("invalid", [
    [], [BOX, {"click": SEL}], [BOX, {"create": {"kind": "box", "script": "ignored"}}],
    [{"command": "click 1 1\nclick 2 2"}], [{"command": "open cmd.exe"}],
    [{"command": "done pretend"}], [{"command": "press down"}, {"click": SEL}],
    [{"click": {"role": "Button", "name": "Button", "extra": True}}],
])
def test_no_mixed_or_unbounded_route(invalid):
    with pytest.raises((ValueError, CommandParseError, TargetUnavailable)):
        choose(invalid, [CONTROL], scene_enabled=True)


@pytest.fixture
def bench(tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = FakeDesktop()
    rt = Runtime(Config(), desktop=desk, fake=True, headless=True, no_hooks=True)
    rt.isolated = desk.isolated = True
    desk.fence = None
    desk.transport = "blender"
    desk.blender = SimpleNamespace(scene_enabled=True)
    desk.bind = SimpleNamespace(hwnd=101, pid=42)
    desk.close = Mock()
    desk.show_cursor = Mock()
    desk._dialog_visible = lambda: False
    desk.add_scene = Mock(return_value={"status": "completed", "created": 1, "request_id": "x"})
    desk._elements[2] = replace(desk._elements[2], name="Options")
    original = desk.observe

    def observe(**kw):
        o = original(**{**kw, "target_hwnd": 101})
        return replace(o, pinned=True, private=True, elements_complete=True,
                       foreground=replace(o.foreground, process="blender.exe", title="Sample"))

    desk.observe = observe
    link = AgentLink(AgentHub(), pid_lookup=lambda _: 42)
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link)

    async def call(name="act", **kw):
        result = await server.call_tool("bemtevi_" + name, kw)
        return "\n".join(x.text for x in result.content if x.type == "text")

    try:
        yield rt, desk, call
    finally:
        server._bemtevi_close_notebook()
        link.close()
        rt.stop()


def test_verified_scene_has_no_arbitrary_command_channel(bench):
    rt, desk, call = bench

    async def flow():
        assert "DENIED" in await call(workflow=[BOX])
        await call("observe")
        for args in ({"mode": "guide"}, {"mode": "dry-run"}, {"background": False},
                     {"commands": "click #1"}, {"program": "return 1;"}):
            assert "DENIED" in await call(workflow=[BOX], **args)
        desk.add_scene.assert_not_called()
        out = await call(workflow=[BOX])
        assert out.startswith("SCENE: Blender confirmed 1"), out
        assert desk.add_scene.call_count == 1
        assert rt.executor.batch_stop is None

    asyncio.run(flow())


@pytest.mark.parametrize("fault", ["denied", "busy", "timeout", "short", "elevated", "human"])
def test_scene_never_replays_or_uses_physical_fallback(bench, fault):
    rt, desk, call = bench

    async def flow():
        await call("observe")
        if fault == "denied":
            desk.blender.scene_enabled = False
        elif fault == "busy":
            desk.transport = "messages"
        elif fault == "elevated":
            desk.target_elevated = lambda obs: True
        elif fault == "timeout":
            desk.add_scene.side_effect = TimeoutError()
        elif fault == "short":
            desk.add_scene.return_value = {"status": "completed", "created": 0}
        else:
            rt.human_paused.set()
        reply = await call(workflow=[BOX])
        assert "DENIED" in reply or "INTERRUPTED" in reply, reply
        assert desk.add_scene.call_count == (1 if fault in ("timeout", "short") else 0)
        assert not desk.calls

    asyncio.run(flow())


def test_script_uses_an_exact_selector_and_cannot_interpret_a_label_as_code(bench):
    _, desk, call = bench
    desk.transport = "test"
    desk.blender = None
    name = "Help');click(1,1);//"
    desk._elements[2] = replace(desk._elements[2], name=name)
    selector = {"role": "ButtonControl", "name": name}

    async def flow():
        await call("observe")
        response = await call(workflow=[{"click": selector, "verify": selector}])
        receipt = json.loads(response.splitlines()[0].removeprefix("NOTEBOOK: "))
        assert receipt["delivered_actions"] == 1, receipt
        assert any(c[0] == "bg_click" and c[2:4] == (1040, 637) for c in desk.calls)
        assert all(c[0] != "click" for c in desk.calls)

    asyncio.run(flow())
