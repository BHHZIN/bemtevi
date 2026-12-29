"""Notebook cells use the existing bound-window MCP execution and safeguards."""
from __future__ import annotations

import asyncio
import io
import json
import time
from contextlib import contextmanager
from dataclasses import replace

import pytest
from PIL import Image

from bemtevi import mcp_server
from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.notebook import Notebook
from bemtevi.core.types import Mode
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def text(result):
    return "\n".join(c.text for c in result.content if c.type == "text")


def status(result):
    line = next(line for line in text(result).splitlines() if line.startswith("NOTEBOOK: "))
    return json.loads(line.removeprefix("NOTEBOOK: "))


def cell(program, **options):
    return {"commands": "", "program": program, **options}


@pytest.fixture
def session():
    pytest.importorskip("quickjs")
    desktop = FakeDesktop()
    cfg = Config()
    rt = Runtime(cfg, desktop=desktop, fake=True, headless=True, no_hooks=True)
    rt.isolated = desktop.isolated = True
    desktop.transport = "test"
    desktop.close = lambda: None
    desktop._dialog_visible = lambda: False
    desktop.show_cursor = lambda point: None
    original = desktop.observe

    def observe(**kwargs):
        return replace(original(**{**kwargs, "target_hwnd": 101}), pinned=True, private=True)

    desktop.observe = observe
    hub = AgentHub()
    link = AgentLink(hub, pid_lookup=lambda _: 42)
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link)
    try:
        yield rt, desktop, hub, server
    finally:
        server._bemtevi_close_notebook()
        link.close()
        rt.stop()


def test_active_batches_pause_only_idle_frames_and_always_resume(session):
    rt, desktop, hub, _ = session
    link = AgentLink(hub, pid_lookup=lambda _: 42)
    calls = []

    class Perception:
        paused = False

        @contextmanager
        def pause_idle(self):
            assert not self.paused
            self.paused = True
            calls.append("pause")
            try:
                yield
            finally:
                self.paused = False
                calls.append("resume")

        def observe(self, read, *, min_captured_at=None, **kwargs):
            calls.append("fresh" if self.paused else "observe")
            return read(**kwargs)

    source = Perception()
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link, perception=source)
    click = desktop.click_background

    def guarded(*args, **kw):
        assert source.paused
        calls.append("click")
        return click(*args, **kw)

    desktop.click_background = guarded

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        assert calls == ["observe"]
        for payload in ({"commands": "click 180 180"}, cell("click(180,180); yield checkpoint();")):
            calls.clear()
            result = await server.call_tool("bemtevi_act", payload)
            assert "DENIED" not in text(result)
            assert calls[0] == "pause" and calls[-1] == "resume"
            assert calls.count("click") == 1 and "fresh" in calls[calls.index("click") + 1:]
            assert not source.paused
        calls.clear()
        invalid = await server.call_tool("bemtevi_act", {"commands": "unexpected_action"})
        assert "INVALIDO" in text(invalid)
        assert calls == ["pause", "resume"]
        assert not source.paused

    try:
        asyncio.run(flow())
    finally:
        server._bemtevi_close_notebook()
        link.close()


def test_notebook_batches_use_one_agent_lease_and_persist_state(session):
    rt, desktop, hub, server = session
    other = hub.register("Notebook witness")
    acquisition = []
    original = desktop.click_background

    def click(*args, **kwargs):
        acquisition.append(other.observe(101, 42))
        return original(*args, **kwargs)

    desktop.click_background = click

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", cell("state.n=2; click(180,180); click(190,180); yield refresh(); click(200,180); return state.n;"))
        report = status(result)
        assert report["status"] == "completed", text(result)
        assert report["actions"] == report["delivered_actions"] == 3 and report["refreshes"] == 1
        assert len([c for c in result.content if c.type == "image"]) == 1
        assert acquisition == [None, None, None]
        assert other.observe(101, 42) is not None  # Cell lease has been released.
        second = await server.call_tool("bemtevi_act", cell("state.n += 3; return state.n;"))
        assert status(second)["value"] == 5
        actions = [call for call in desktop.calls if call[0] == "bg_click"]
        assert actions == [("bg_click", 101, 180, 180, "left", 1), ("bg_click", 101, 190, 180, "left", 1),
                           ("bg_click", 101, 200, 180, "left", 1)]
        assert all(call[0] != "set_cursor" for call in desktop.calls)

    try:
        asyncio.run(flow())
    finally:
        other.close()


@pytest.mark.parametrize("changed", [True, False])
def test_text_only_refresh_requires_identical_previous_image(session, changed):
    rt, desktop, _, _ = session
    rt.agent_session = rt.mcp_session = True
    desktop.bind = type("Binding", (), {"hwnd": 101, "pid": 42})()
    server = build_server(rt, client_mode=Mode.REVIEW)
    read = desktop.observe

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        for index, since in enumerate(("", "start", "")):
            if index == 2 and changed:
                desktop.observe = lambda **kw: replace(read(**kw), image=b"other frame")
            meta = await server.call_tool("bemtevi_observe", {"include_image": False, "since": since})
            assert not any(item.type == "image" for item in meta.content)
            assert ("before running a notebook" in text(meta)) == (changed and index == 2)
        result = await server.call_tool("bemtevi_act", cell("return 42;"))
        if changed:
            assert "DENIED" in text(result)
        else:
            assert status(result)["value"] == 42

    try:
        asyncio.run(flow())
    finally:
        server._bemtevi_close_notebook()


def test_group_receipts_are_compact_and_choose_only_fresh_controls(session):
    _, desktop, _, server = session

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", cell("""
            click(180,180);
            yield checkpoint();
            return yield* runPlan([{actions:[{click:{role:'ButtonControl',name:'Absent'}}]}]);
        """))
        receipt = status(result)
        assert receipt["groups"][0]["delivered"] == 1
        assert receipt["unconfirmed_actions"] == 0
        assert receipt["value"]["status"] == "needs_observation"
        assert "PLAN PAUSED" in text(result) and " -> ok " not in text(result)
        assert sum(part.type == "image" for part in result.content) == 1
        assert len([action for action in desktop.calls if action[0] == "bg_click"]) == 1

    asyncio.run(flow())


def test_bound_tool_discovers_notebook_first_and_accepts_program_only(session):
    _, _, _, server = session

    async def flow():
        tools = {tool.name: tool for tool in await server.list_tools()}
        act = tools["bemtevi_act"]
        assert act.description.startswith("Notebook is the preferred interface")
        schema = act.input_schema
        assert "commands" not in schema.get("required", [])
        observed = await server.call_tool("bemtevi_observe", {})
        assert "for multi-step UI tasks use bemtevi_act(program=" in text(observed)
        result = await server.call_tool("bemtevi_act", {"program": "return 2+3;"})
        assert status(result)["value"] == 5

    asyncio.run(flow())


@pytest.mark.parametrize("change", ["delayed", "immediate", "unchanged", "cancel", "new_target"])
def test_browser_repaint_never_replays_input_or_crosses_scope(session, change):
    rt, desktop, hub, _ = session
    rt.agent_session = rt.mcp_session = True
    desktop.transport = "cdp"
    desktop._window = lambda: desktop.windows[0]
    desktop.capture_pixels = lambda hwnd, box: Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "white")
    desktop.bind = type("Binding", (), {"hwnd": 101, "pid": 42})()
    link = AgentLink(hub, pid_lookup=lambda _: 42)
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link)
    read = desktop.observe
    images = []
    baseline = read().image

    def observe(**kwargs):
        sample = read(**kwargs)
        if not kwargs.get("include_image"):
            return sample
        images.append(len(images))
        if len(images) == 2 and change == "cancel":
            rt.human_paused.set()
        if len(images) == 3 and change == "new_target":
            return replace(sample, foreground=replace(sample.foreground, hwnd=909), image=b"unrelated")
        if (len(images) == 2 and change == "immediate") or (len(images) == 3 and change == "delayed"):
            return replace(sample, image=baseline + b"new")
        return replace(sample, image=baseline)

    desktop.observe = observe

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", {"commands": "click 180 180"})
        assert len([e for e in desktop.calls if e[0] == "bg_click"]) == 1, (text(result), desktop.calls)
        assert len(images) == (2 if change in {"immediate", "cancel"} else 3), text(result)
        if change in {"cancel", "new_target"}:
            assert link.snapshot is None and not any(c.type == "image" for c in result.content)
        elif change == "unchanged":
            assert "Image unchanged" in text(result)
        else:
            assert any(c.type == "image" for c in result.content)

    try:
        asyncio.run(flow())
    finally:
        rt.human_paused.clear()
        server._bemtevi_close_notebook()
        link.close()


def test_private_mcp_stage_trace_is_opt_in_and_contains_no_payload(session, tmp_path, monkeypatch):
    rt, desktop, hub, _ = session
    rt.agent_session = rt.mcp_session = True
    desktop.bind = type("Binding", (), {"hwnd": 101, "pid": 42})()
    monkeypatch.setenv("BEMTEVI_MCP_TIMINGS", "1")
    monkeypatch.setattr(mcp_server, "runs_dir", lambda: tmp_path)
    link = AgentLink(hub, pid_lookup=lambda _: 42)
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link)

    async def flow():
        initial = await server.call_tool("bemtevi_observe", {})
        assert "for multi-step UI tasks use bemtevi_act(program=" not in text(initial)
        result = await server.call_tool("bemtevi_act", {"commands": "click 180 180"})
        assert " -> ok " in text(result)

    try:
        asyncio.run(flow())
        trace = next(tmp_path.glob("mcp-timings-*.jsonl")).read_text(encoding="utf-8")
        records = [json.loads(line) for line in trace.splitlines()]
        assert [record["tool"] for record in records] == ["observe", "act"]
        action_stages = {stage["stage"] for stage in records[1]["stages"]}
        assert {"reserve_lease", "pre_read", "post_read", "render_delta", "encode_content"} <= action_stages
        reads = [stage for record in records for stage in record["stages"] if stage["stage"] == "read"]
        assert reads and all("capture_ms" in stage and "uia_ms" in stage for stage in reads)
        assert "click 180 180" not in trace and "Bloco de Notas" not in trace and "commands" not in trace
    finally:
        server._bemtevi_close_notebook()
        link.close()


def test_notebook_requires_fresh_bound_image_and_exclusive_input_arguments(session):
    _, desktop, _, server = session

    async def flow():
        assert "DENIED" in text(await server.call_tool("bemtevi_act", cell("click(180,180)")))
        await server.call_tool("bemtevi_observe", {"include_image": False})
        assert "DENIED" in text(await server.call_tool("bemtevi_act", cell("click(180,180)")))
        await server.call_tool("bemtevi_observe", {})
        for options in ({"commands": "click 180 180"}, {"rebind": True}, {"background": False}):
            assert "DENIED" in text(await server.call_tool("bemtevi_act", cell("click(180,180)", **options)))
        assert not any(call[0] == "bg_click" for call in desktop.calls)

    asyncio.run(flow())


def test_notebook_policy_denial_stops_remaining_cells_and_counts_partial_effects(session):
    _, desktop, _, server = session

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", cell("click(180,180); yield refresh(); click(900,640); yield refresh(); click(200,180);"))
        report = status(result)
        assert report["status"] == "failed", text(result)
        assert report["state_reset"] is True
        assert report["delivered_actions"] == 1 and report["attempted_actions"] == 2
        assert "DENIED" in text(result)
        assert [call for call in desktop.calls if call[0] == "bg_click"] == [("bg_click", 101, 180, 180, "left", 1)]
        assert not any(call[0] == "set_cursor" for call in desktop.calls)
        assert "DENIED" in text(await server.call_tool("bemtevi_act", cell("click(200,180)")))

    asyncio.run(flow())


def test_notebook_local_action_budget_prevents_dispatch_of_excess_chunk(session):
    rt, desktop, _, server = session
    rt.config.set("safety.max_actions", 2)

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", cell("click(180,180); click(190,180); click(200,180);"))
        report = status(result)
        assert report["status"] == "failed" and report["action_limit"] == 2, text(result)
        assert report["delivered_actions"] == 0
        assert not any(call[0] == "bg_click" for call in desktop.calls)

    asyncio.run(flow())


def test_notebook_guide_cannot_inject_input_and_projects_no_protected_field_name(session):
    _, desktop, _, server = session

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", cell("return ui().elements.find(e=>e.password).name;", mode="guide"))
        report = status(result)
        assert report["status"] == "completed", text(result)
        assert report["value"] == "[protected]" and report["delivered_actions"] == 0
        denied = await server.call_tool("bemtevi_act", cell("click(180,180);", mode="guide"))
        assert status(denied)["status"] == "failed" and "DENIED" in text(denied)
        await server.call_tool("bemtevi_observe", {})
        simulated = status(await server.call_tool("bemtevi_act", cell("click(180,180);", mode="dry-run")))
        assert simulated["status"] == "completed" and simulated["delivered_actions"] == 0 and simulated["simulated_actions"] == 1
        assert not any(call[0] in {"bg_click", "click", "set_cursor"} for call in desktop.calls)

    asyncio.run(flow())


def test_notebook_does_not_bypass_operator_visual_preset_gate(session):
    rt, desktop, _, server = session
    rt.config.set("safety.require_visual_verification", True)

    async def flow():
        req = {"reference": [0, 0, 640, 720], "target": [640, 0, 1280, 720], "verify_on_done": True}
        observed = await server.call_tool("bemtevi_observe", {"comparison": req})
        assert "VISUAL GATE: active" in text(observed)
        result = await server.call_tool("bemtevi_act", cell("click(180,180); return ui().width;"))
        assert status(result)["status"] == "completed", text(result)
        assert "VISUAL GATE: active" in text(result) and "VERIFICATION PENDING" in text(result)
        done = await server.call_tool("bemtevi_act", {"commands": 'done "finished"'})
        assert "VERIFICATION PENDING" in text(done)
        assert len([call for call in desktop.calls if call[0] == "bg_click"]) == 1

    asyncio.run(flow())


def test_notebook_stops_at_checkpoint_if_immutable_reference_changes(session):
    rt, desktop, _, server = session
    rt.config.set("safety.require_visual_verification", True)
    changed = False
    original_observe = desktop.observe
    original_click = desktop.click_background

    def observe(**kwargs):
        obs = original_observe(**kwargs)
        if changed and obs.image:
            with Image.open(io.BytesIO(obs.image)) as frame:
                rgb = frame.convert("RGB")
            rgb.putpixel((10, 10), (255, 1, 3))
            with io.BytesIO() as output:
                rgb.save(output, "PNG")
                return replace(obs, image=output.getvalue(), image_mime="image/png")
        return obs

    def click(*args, **kwargs):
        nonlocal changed
        result = original_click(*args, **kwargs)
        changed = True
        return result

    desktop.observe = observe
    desktop.click_background = click

    async def flow():
        req = {"reference": [0, 0, 640, 720], "target": [640, 0, 1280, 720], "verify_on_done": True}
        assert "VISUAL GATE: active" in text(await server.call_tool("bemtevi_observe", {"comparison": req}))
        result = await server.call_tool("bemtevi_act", cell("click(180,180); yield refresh(); click(190,180);"))
        assert status(result)["status"] == "failed"
        assert status(result)["state_reset"] is True
        assert status(result)["delivered_actions"] == 1
        assert "reference changed" in text(result)
        assert not any(item.type == "image" for item in result.content)
        assert len([call for call in desktop.calls if call[0] == "bg_click"]) == 1

    asyncio.run(flow())


@pytest.mark.parametrize("fault", ["interruption", "observe", "comparison"])
def test_notebook_discards_persistent_state_if_outer_verification_fails(session, monkeypatch, fault):
    rt, desktop, _, server = session
    armed = False
    fail = False
    original_run = Notebook.run
    original_observe = desktop.observe
    original_compare = mcp_server.evaluate_comparison

    def run(notebook, *args, **kwargs):
        nonlocal fail
        result = original_run(notebook, *args, **kwargs)
        if armed and result["status"] == "completed":
            fail = True
            if fault == "interruption":
                rt.human_paused.set()
            elif fault == "observe":
                time.sleep(.30)  # The outer host requires a fresh final frame.
        return result

    def observe(**kwargs):
        if fail and fault == "observe":
            raise TargetUnavailable("Synthetic final observation failure.")
        return original_observe(**kwargs)

    def compare(*args, **kwargs):
        if fail and fault == "comparison":
            raise ValueError("Synthetic final comparison failure.")
        return original_compare(*args, **kwargs)

    monkeypatch.setattr(Notebook, "run", run)
    monkeypatch.setattr(desktop, "observe", observe)
    monkeypatch.setattr(mcp_server, "evaluate_comparison", compare)

    async def flow():
        nonlocal armed, fail
        await server.call_tool("bemtevi_observe", {})
        assert status(await server.call_tool("bemtevi_act", cell("state.keep=7; return state.keep;")))["value"] == 7
        armed = True
        options = ({"comparison": {"reference": [0, 0, 640, 720], "target": [640, 0, 1280, 720]}}
                   if fault == "comparison" else {})
        result = await server.call_tool("bemtevi_act", cell("state.bad=99; return state.bad;", **options))
        report = status(result)
        assert report["status"] in {"failed", "stopped"} and report["state_reset"] is True, text(result)
        assert report["value"] is None
        assert not any(item.type == "image" for item in result.content)
        armed = fail = False
        rt.human_paused.clear()
        await server.call_tool("bemtevi_observe", {})
        next_cell = await server.call_tool("bemtevi_act", cell("return state.keep===undefined && state.bad===undefined;"))
        assert status(next_cell)["status"] == "completed" and status(next_cell)["value"] is True

    asyncio.run(flow())


def test_notebook_ad_hoc_comparison_is_available_at_local_checkpoints(session):
    _, _, _, server = session

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        req = {"reference": [0, 0, 640, 720], "target": [640, 0, 1280, 720]}
        result = await server.call_tool("bemtevi_act", cell("const before=ui().comparison.similarity; click(180,180); const next=yield refresh(); return [before,next.comparison.similarity];", comparison=req))
        report = status(result)
        assert report["status"] == "completed", text(result)
        assert report["value"][0] == report["value"][1]
        assert isinstance(report["value"][0], (int, float))
        assert "VISUAL COMPARISON:" in text(result)

    asyncio.run(flow())


def test_notebook_active_gate_remains_primary_when_ad_hoc_comparison_passes(session):
    _, desktop, _, server = session
    original = desktop.observe

    def observe(**kwargs):
        obs = original(**kwargs)
        if obs.image:
            with Image.new("RGB", (1280, 720), "white") as frame, io.BytesIO() as output:
                frame.paste("black", (0, 0, 640, 720))
                frame.save(output, "PNG")
                return replace(obs, image=output.getvalue(), image_mime="image/png")
        return obs

    desktop.observe = observe

    async def flow():
        gate = {"reference": [0, 0, 640, 720], "target": [640, 0, 1280, 720], "verify_on_done": True}
        ad_hoc = {"reference": [700, 10, 750, 60], "target": [760, 10, 810, 60]}
        await server.call_tool("bemtevi_observe", {"comparison": gate})
        result = await server.call_tool("bemtevi_act", cell("const before=ui().comparison.passed; const next=yield refresh(); return [before,next.comparison.passed];", comparison=ad_hoc))
        report = status(result)
        assert report["status"] == "completed" and report["value"] == [False, False], text(result)
        lines = text(result).splitlines()
        primary = json.loads(next(line.removeprefix("VISUAL COMPARISON: ") for line in lines if line.startswith("VISUAL COMPARISON: ")))
        additional = json.loads(next(line.removeprefix("VISUAL ADDITIONAL COMPARISON: ") for line in lines if line.startswith("VISUAL ADDITIONAL COMPARISON: ")))
        assert primary["passed"] is False and additional["passed"] is True
        assert "VERIFICATION PENDING" in text(result)

    asyncio.run(flow())
