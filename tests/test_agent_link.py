"""Cross-client observations must not authorize stale actions."""

import asyncio

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.mcp_server import build_server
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
