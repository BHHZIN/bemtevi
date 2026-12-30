"""Synthetic checks for the local secondary focus permit and Hermes recovery."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from bemtevi import integrations
from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core import automatic_workspace, focus_mode
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.touch import TouchInterrupted
from bemtevi.core.types import ActionResult, Mode, WindowInfo
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def test_no_focus_opt_in_from_another_document_or_process(tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    w = WindowInfo(81, "Sample page", "brave.exe", "Chrome_WidgetWin_1", (-1000, 30, -100, 670))
    one = focus_mode.identity(w, 1, 123, [100, 96])
    assert one and "Sample" not in one
    assert one != focus_mode.identity(replace(w, title="Other page"), 1, 123, [100, 96])
    assert one != focus_mode.identity(w, 1, 456, [100, 96])
    assert one != focus_mode.identity(w, 1, 123, [101, 96])
    assert not focus_mode.identity(replace(w, title=""), 1, 123, [100, 96])
    focus_mode._file().write_text(one + "x")
    assert not focus_mode.authorized_identity()
    focus_mode._file().write_text(one)
    assert focus_mode.authorized_identity() == one
    focus_mode.revoke()
    assert not focus_mode.authorized_identity()


@pytest.mark.parametrize("request_text,expected", [
    ("Brave https://example.com/One", ("brave.exe", "https://example.com/One")),
    ("Edge https://example.com/", ("msedge.exe", "https://example.com/")),
    ("chrome", ("chrome.exe", "https://example.com/")),
    ("https://example.com/test", ("", "https://example.com/test")),
    ("My app", None),
])
def test_managed_requests_preserve_url_and_browser(request_text, expected):
    assert automatic_workspace.browser_request(request_text) == expected


@pytest.mark.parametrize("url", ["file:///C:/Users", "https://user:pass@example.com/", "--flag", "javascript:void(0)"])
def test_no_shell_or_embedded_credentials(url):
    with pytest.raises(RuntimeError):
        automatic_workspace.browser_request("Brave " + url)


def test_hermes_sync_only_updates_existing_native_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(integrations, "bundled_launcher", lambda **kwargs: None)
    profiles = tmp_path / "profiles"
    for base in (tmp_path, profiles / "game"):
        dest = base / "plugins/bemtevi"
        dest.mkdir(parents=True)
        (dest / "plugin.yaml").write_text("name: bemtevi\nversion: 0.23.0\n")
        (dest / "local.txt").write_text("custom")
        (base / "config.yaml").write_text("enabled: false\n")
    (profiles / "other").mkdir()
    assert integrations.sync_hermes_plugins(tmp_path)["pending"] == ["default", "game"]
    report = integrations.sync_hermes_plugins(tmp_path, write=True)
    assert report["updated"] == ["default", "game"] and not report["failed"]
    assert not (profiles / "other/plugins").exists()
    assert (profiles / "game/plugins/bemtevi/local.txt").read_text() == "custom"
    assert (profiles / "game/config.yaml").read_text() == "enabled: false\n"
    assert integrations.sync_hermes_plugins(tmp_path, write=True)["current"] == ["default", "game"]


def test_hermes_sync_preserves_foreign_manifest(tmp_path):
    dest = tmp_path / "plugins/bemtevi"
    dest.mkdir(parents=True)
    (dest / "plugin.yaml").write_text("name: unrelated\n")
    assert integrations.sync_hermes_plugins(tmp_path, write=True)["failed"]
    assert (dest / "plugin.yaml").read_text() == "name: unrelated\n"


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    monkeypatch.setenv("BEMTEVI_HERMES_DELTAS", "1")
    desktop = FakeDesktop()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    rt.isolated = desktop.isolated = rt.mcp_session = True
    desktop.transport = "test"
    desktop.fence = SimpleNamespace(focus_interruptions=0)
    desktop.bind = SimpleNamespace(hwnd=101, pid=42)
    desktop._dialog_visible = lambda: False
    desktop.show_cursor = lambda point: None
    desktop.close = lambda: None
    original = desktop.observe

    def observe(**kw):
        return replace(original(**{**kw, "target_hwnd": 101}), pinned=True, private=True)

    desktop.observe = observe
    desktop._elements[2] = replace(desktop._elements[2], name="Options", expanded=False)
    link = AgentLink(AgentHub(), pid_lookup=lambda _: 42)
    server = build_server(rt, client_mode=Mode.REVIEW, agent_link=link)

    async def call(tool, **kwargs):
        result = await server.call_tool("bemtevi_" + tool, {"include_image": False, **kwargs})
        return "\n".join(part.text for part in result.content if part.type == "text")

    try:
        yield rt, desktop, call
    finally:
        server._bemtevi_close_notebook()
        link.close()
        rt.stop()


def test_text_delta_and_forced_full_refresh(session):
    _, _, call = session

    async def run():
        first = await call("observe")
        second = await call("observe")
        assert "Options" in first and "delta from" in second and "Options" not in second
        assert "Options" in await call("observe", since="start")

    asyncio.run(run())


@pytest.mark.parametrize("change", ["expanded", "uncertain", "human"])
def test_focus_loss_stops_suffix_and_observes_once_without_replay(session, monkeypatch, change):
    rt, desktop, call = session
    attempts = []

    def execute(cmd, *args, **kw):
        attempts.append(cmd.kind)
        desktop.fence.focus_interruptions += 1
        if change == "human":
            rt.human_paused.set()
        if change == "expanded":
            desktop._elements[2] = replace(desktop._elements[2], expanded=True)
        return None, ActionResult(False, cmd.kind, str(TouchInterrupted("interrupted")))

    monkeypatch.setattr(rt.executor, "execute", execute)

    async def run():
        await call("observe")
        result = await call("act", commands="click #3\nwait 200\nclick #3")
        assert attempts == ["click"]
        if change == "human":
            assert "Observed expanded" not in result and "OBSERVA" not in result
        else:
            assert "FOCUS INTERRUPTED" in result, result
            assert ("Observed expanded change" if change == "expanded" else "Effect unconfirmed") in result

    asyncio.run(run())


def test_local_approval_can_disambiguate_existing_browser(monkeypatch):
    a = WindowInfo(3, "Page one", "brave.exe", "Chrome_WidgetWin_1", (10, 10, 300, 400))
    b = replace(a, hwnd=4, title="Page two")
    monkeypatch.setattr(automatic_workspace, "windows_catalog", lambda: [("A", a), ("B", b)])
    monkeypatch.setattr(focus_mode, "active_selector", lambda choices: "B")
    assert automatic_workspace.target_selector("brave") == "B"
    assert automatic_workspace.target_selector("Page one") == "A"
    with pytest.raises(RuntimeError):
        automatic_workspace.target_selector("unrelated")
