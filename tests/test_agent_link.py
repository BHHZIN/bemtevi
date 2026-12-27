"""Cross-client observations must not authorize stale actions."""

import asyncio
from types import SimpleNamespace

import pytest

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.mcp_server import build_server
from bemtevi.realtime.session import RealtimeError, RealtimeSession
from bemtevi.runtime import Runtime


def runtime():
    return Runtime(Config(), desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)


def test_server_rejects_changed_generation_then_accepts_fresh_observation():
    rt = runtime()
    hub = AgentHub()
    other = hub.register("Hermes")
    link = AgentLink(hub, pid_lookup=lambda _: 42)
    server = build_server(rt, agent_link=link)

    def invoke(name, **kw):
        result = asyncio.run(server.call_tool("bemtevi_" + name, dict(include_image=False, **kw)))
        return result.content[0].text

    try:
        assert "DENIED" in invoke("act", commands="click #3")
        invoke("observe")
        hwnd, pid, gen = link.snapshot
        with other.batch(hwnd, pid, gen) as lease:
            assert lease.mark_started()
        assert "DENIED" in invoke("act", commands="click #3")
        assert not rt.desktop.calls
        invoke("observe")
        assert "-> ok" in invoke("act", commands="click #3")
        assert rt.desktop.calls
    finally:
        link.close()
        other.close()
        rt.stop()


def test_live_does_not_send_frames_if_window_changes_during_boot():
    rt = runtime()
    rt.desktop.isolated = True
    rt.desktop.bind = SimpleNamespace(hwnd=101, pid=42)
    live = RealtimeSession(rt, "fake:demo", share_bound_video=True)
    try:
        rt.desktop.bind = SimpleNamespace(hwnd=102, pid=42)
        with pytest.raises(RealtimeError, match="autorizada"):
            live.start()
        assert not live.frames_sent
    finally:
        live.stop()
        rt.stop()


def test_live_honours_other_clients_writes():
    rt = runtime()
    hub = AgentHub()
    other = hub.register("Codex")
    rt.desktop.isolated = True
    hwnd = rt.desktop.foreground().hwnd
    rt.desktop.bind = SimpleNamespace(hwnd=hwnd, pid=42)
    live = RealtimeSession(rt, "fake:demo", enable_video=False)
    try:
        live.start()
        live._agent = hub.register("Live")
        assert live._run_tool("observe_screen", {})["status"] == "ok"
        with other.batch(hwnd, 42, other.observe(hwnd, 42)) as lease:
            assert lease.mark_started()
        result = live._run_act({"commands": "click #3"})
        assert result["status"] == "error" and "observe_screen" in result["message"]
        assert not rt.desktop.calls
        assert live._run_tool("observe_screen", {})["status"] == "ok"
        assert live._run_act({"commands": "wait 1"})["status"] == "ok"
    finally:
        live.stop()
        other.close()
        rt.stop()
