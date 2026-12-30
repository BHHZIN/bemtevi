import asyncio
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi import codex_warm, mcp_clients
from bemtevi.config import Config
from bemtevi.core import automatic_workspace
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import Mode, WindowInfo
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def test_resumed_connection_requires_fresh_full_observation(monkeypatch):
    monkeypatch.setenv("BEMTEVI_FRESH_TURN", "test-resumed")
    desktop = FakeDesktop()
    runtime = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)

    async def flow():
        server = build_server(runtime, client_mode=Mode.REVIEW)

        async def act(srv):
            return (await srv.call_tool("bemtevi_act", {"commands": "click #3", "include_image": False})).content[0].text

        assert "fresh full window observation" in await act(server)
        await server.call_tool("bemtevi_observe", {"include_image": False})
        assert "fresh full window observation" in await act(server)
        assert not desktop.calls
        await server.call_tool("bemtevi_observe", {})
        assert "fresh full window observation" not in await act(server)
        assert any(call[0] == "saved" for call in desktop.calls), desktop.calls

        # No observation from an earlier connection can unlock this one.
        second = build_server(runtime, client_mode=Mode.REVIEW)
        assert "fresh full window observation" in await act(second)

    asyncio.run(flow())


def test_cold_and_warm_forward_fresh_session_gate():
    command = mcp_clients.codex_command("codex", "test", mcp_clients.desktop_command(Mode.REVIEW, fake=True))
    names = command.settings["mcp_servers.bemtevi.env_vars"]
    assert "BEMTEVI_FRESH_TURN" in names
    config = {
        "web_search": "disabled",
        "features": {feature: False for feature in mcp_clients.DESKTOP_DISABLED_FEATURES},
    }
    warm = codex_warm._thread_config(command, config, ".")
    assert "BEMTEVI_FRESH_TURN" in warm["mcp_servers"]["bemtevi"]["env_vars"]
    # Distinct resume tokens invalidate earlier warmed transports.
    first = {"BEMTEVI_FRESH_TURN": "first"}
    second = {"BEMTEVI_FRESH_TURN": "second"}
    assert codex_warm._key(command, first, ".") != codex_warm._key(command, second, ".")


@pytest.mark.skipif(os.name != "nt", reason="Automatic application selection is Windows-only")
def test_catalog_does_not_unlock_open_or_focus_before_observation(monkeypatch):
    monkeypatch.setenv("BEMTEVI_FRESH_TURN", "test-automatic")
    desktop = FakeDesktop()
    runtime = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    runtime.fake = False
    runtime.mcp_session = True
    target = WindowInfo(100, "Test editor", "editor.exe", "Editor", (0, 0, 100, 100))
    monkeypatch.setattr(automatic_workspace, "windows_catalog", lambda: [("hwnd:100:pid:1", target)])
    launch = Mock(return_value=None)
    monkeypatch.setattr(automatic_workspace, "launch", launch)
    monkeypatch.setattr("bemtevi.core.winapi.process_elevated", lambda _: False)
    monkeypatch.setattr("bemtevi.core.winapi.self_elevated", lambda: False)
    monkeypatch.setattr(runtime.executor, "_keyboard_cursor", lambda *_: None)

    def select(selector, transport="auto"):
        runtime.isolated = bool(selector)
        desktop.bind = SimpleNamespace(selector=selector, pid=1) if selector else None

    def observe(**kwargs):
        obs = desktop.observe(**kwargs)
        obs.foreground = target
        obs.pinned = True
        return obs

    monkeypatch.setattr(runtime, "select_workspace", select)
    monkeypatch.setattr(runtime, "observe", observe)
    server = build_server(runtime, client_mode=Mode.REVIEW)

    async def flow():
        async def call(name, **kwargs):
            return (await server.call_tool(name, kwargs)).content[0].text

        assert "hwnd:100:pid:1" in await call("bemtevi_observe", target="list")
        assert "fresh full window observation" in await call("bemtevi_act", commands='open "Calculator"')
        assert "fresh full window observation" in await call("bemtevi_act", commands='focus "Test editor"')
        launch.assert_not_called()
        assert "DENIED" not in await call("bemtevi_observe", target="hwnd:100:pid:1")
        assert "fresh full window observation" not in await call("bemtevi_act", commands='open "Calculator"')
        launch.assert_called_once()

    asyncio.run(flow())
