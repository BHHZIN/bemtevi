import asyncio
import os
from types import SimpleNamespace

import pytest

from bemtevi.config import Config
from bemtevi.core import automatic_workspace as automatic
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode, WindowInfo
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def test_application_resolution_is_exact_and_restricted():
    apps = [automatic.App("Calculator", "Calculator!App"), automatic.App("Windows Terminal", "Terminal!App")]
    assert automatic.resolve_app("calc", apps) == apps[0]
    for target in ("Calculator /abc", "Windows Terminal", "shell:AppsFolder\\Calculator!App"):
        with pytest.raises(TargetUnavailable):
            automatic.resolve_app(target, apps)
    with pytest.raises(TargetUnavailable):
        automatic.resolve_app("Calculator", apps + [apps[0]])


def test_launch_uses_the_existing_open_policy():
    policy = PolicyEngine(Config())
    automatic.authorize_open(policy, "Calculator", Mode.REVIEW)
    for target, mode in (("powershell", Mode.AUTO), ("Calculator", Mode.GUIDE), ("Calculator", Mode.DRY_RUN)):
        with pytest.raises(TargetUnavailable):
            automatic.authorize_open(policy, target, mode)


def test_window_selection_never_guesses_between_matching_apps(monkeypatch):
    a = WindowInfo(100, "A", "editor.exe", "Editor", (0, 0, 100, 100))
    b = WindowInfo(200, "B", "editor.exe", "Editor", (0, 0, 100, 100))
    monkeypatch.setattr(automatic, "windows_catalog", lambda: [("hwnd:100:pid:1", a), ("hwnd:200:pid:2", b)])
    assert automatic.target_selector("B") == "hwnd:200:pid:2"
    assert automatic.target_selector("hwnd:100:pid:1") == "hwnd:100:pid:1"
    for target in ("editor", "hwnd:100:pid:3", "missing"):
        with pytest.raises(TargetUnavailable):
            automatic.target_selector(target)


@pytest.mark.skipif(os.name != "nt", reason="Windows automatic MCP route")
def test_automatic_mcp_switches_only_at_observation_boundaries(monkeypatch):
    desktop = FakeDesktop()
    rt = Runtime(Config(), desktop=desktop, headless=True, no_hooks=True, fake=True)
    rt.fake = False
    rt.mcp_session = True
    a = WindowInfo(100, "A", "editor.exe", "Editor", (0, 0, 100, 100))
    b = WindowInfo(200, "B", "modeler.exe", "Modeler", (0, 0, 100, 100))
    targets = {"hwnd:100:pid:1": a, "hwnd:200:pid:2": b}
    monkeypatch.setattr(automatic, "windows_catalog", lambda: list(targets.items()))
    switches = []

    def select(selector, transport="auto"):
        switches.append((selector, transport))
        rt.isolated = bool(selector)
        desktop.bind = SimpleNamespace(selector=selector, pid=int(selector.rsplit(":", 1)[-1])) if selector else None

    def observe(**kwargs):
        obs = desktop.observe(**kwargs)
        if desktop.bind:
            obs.foreground = targets[desktop.bind.selector]
            obs.pinned = True
        return obs

    monkeypatch.setattr(rt, "select_workspace", select)
    monkeypatch.setattr("bemtevi.core.winapi.process_elevated", lambda pid: pid == 2)
    monkeypatch.setattr("bemtevi.core.winapi.self_elevated", lambda: False)
    monkeypatch.setattr(rt, "observe", observe)
    monkeypatch.setattr(rt.executor, "_keyboard_cursor", lambda *_: None)
    srv = build_server(rt, client_mode=Mode.REVIEW)

    async def flow():
        async def call(name, args):
            return (await srv.call_tool(name, args)).content[0].text

        assert "hwnd:200:pid:2" in await call("bemtevi_observe", {"target": "list"})
        assert "DENIED" in await call("bemtevi_act", {"commands": "click #2"})
        assert "DENIED" in await call("bemtevi_act", {"commands": 'open "Calculator"\nclick #2'})
        assert "DENIED" not in await call("bemtevi_observe", {"target": "A", "include_image": False})
        assert "Window selected" in await call("bemtevi_act", {"commands": 'focus "B"'})
        assert desktop.read_only_elevated
        assert "DENIED" in await call("bemtevi_act", {"commands": "click #2"})
        assert "DENIED" not in await call("bemtevi_observe", {"include_image": False})
        assert switches == [("hwnd:100:pid:1", "auto"), ("hwnd:200:pid:2", "auto")]

    asyncio.run(flow())
