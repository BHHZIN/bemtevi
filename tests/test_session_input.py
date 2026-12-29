"""No physical host input can be authorized by an unverified session profile."""

import asyncio
from dataclasses import replace

import pytest

from bemtevi.config import Config
from bemtevi.core import act, session_input, windows
from bemtevi.core.desktop import WindowsDesktop
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.types import Mode
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


@pytest.fixture
def profile(monkeypatch):
    saved = Config({"desktop": {"isolated_input_session": 7, "isolated_session_target": "hwnd:101:pid:50"}})
    monkeypatch.setattr(Config, "load", staticmethod(lambda: saved))
    return saved


@pytest.mark.parametrize("ids,rdp,expected", [((7, 1), True, True), ((7, 7), True, False),
                         ((1, 7), True, False), ((7, 1), False, False), ((7, 0xFFFFFFFF), True, False),
                         (None, True, False)])
def test_profile_requires_own_nonconsole_rdp_session(monkeypatch, profile, ids, rdp, expected):
    monkeypatch.setattr(session_input, "_ids", lambda: ids)
    monkeypatch.setattr(session_input, "_rdp_protocol", lambda _: rdp)
    result = session_input.authorized_session(profile)
    assert (result == (7, (101, 50))) == expected
    request = Config({"desktop": {"isolated_input_session": 7, "isolated_session_target": "hwnd:102:pid:50"}})
    assert session_input.authorized_session(request) is None


def test_child_cursor_unlock_is_never_granted_on_console(monkeypatch, profile):
    state = {"ids": (7, 7), "pid": 50, "foreground": True}
    monkeypatch.setattr(session_input, "_ids", lambda: state["ids"])
    monkeypatch.setattr(session_input, "_rdp_protocol", lambda _: True)
    monkeypatch.setattr("bemtevi.core.winapi.window_pid", lambda _: state["pid"])
    monkeypatch.setattr(WindowsDesktop, "has_foreground", staticmethod(lambda _: state["foreground"]))
    monkeypatch.setattr(windows, "set_popup_clickthrough", lambda _: None)

    host = Runtime(profile, desktop=object.__new__(WindowsDesktop), headless=True,
                   monitor=NullMonitor(), mcp_session=True)
    try:
        assert host.desktop.shared_input_locked and host.executor.use_background()
        with pytest.raises(PermissionError):
            host.desktop._with_passthrough(lambda: pytest.fail("host cursor unlocked"))
    finally:
        host.stop()

    state["ids"] = (7, 1)
    remote = Runtime(profile, desktop=object.__new__(WindowsDesktop), headless=True,
                     monitor=NullMonitor(), mcp_session=True)
    try:
        assert not remote.desktop.shared_input_locked and not remote.executor.use_background()
        assert remote.desktop._with_passthrough(lambda: "ok") == "ok"
        for key, unsafe, safe in [("ids", (7, 7), (7, 1)), ("pid", 51, 50), ("foreground", False, True)]:
            state[key] = unsafe
            with pytest.raises(Exception, match="no longer available"):
                remote.desktop._with_passthrough(lambda: pytest.fail("stale session or target unlocked"))
            state[key] = safe
    finally:
        remote.stop()


def test_contiguous_foreground_path_releases_held_button_after_guard_failure(monkeypatch):
    sent, moved = [], []
    monkeypatch.setattr(act, "_send", lambda value: sent.append(value))
    monkeypatch.setattr(act, "_mouse_input", lambda flag: flag)
    monkeypatch.setattr(act, "mouse_move_abs", lambda *point: moved.append(point))
    monkeypatch.setattr(act, "_begin_1ms", lambda: None)
    monkeypatch.setattr(act, "_end_1ms", lambda: None)
    monkeypatch.setattr(act.time, "sleep", lambda _: None)

    def guard(point):
        if sent and point == (20, 20):
            raise InterruptedError("window changed")

    with pytest.raises(InterruptedError):
        act.stroke_path([(10, 10), (20, 20)], check=guard)
    assert sent == [act.MOUSEEVENTF_LEFTDOWN, act.MOUSEEVENTF_LEFTUP]
    assert moved == [(10, 10)]


def test_executor_only_allows_physical_stroke_in_exact_authorized_child():
    desktop = FakeDesktop()
    cfg = Config({"desktop": {"own_cursor": False}})
    rt = Runtime(cfg, desktop=desktop, fake=True, headless=True, background=False)
    obs = replace(desktop.observe(include_image=False), pinned=True)
    command = parse_line("stroke 150 150 180 180 200 200")
    try:
        _, blocked = rt.executor.execute(command, obs, Mode.REVIEW)
        assert not blocked.ok
        desktop.session_input_guard = lambda: None
        desktop.session_input_still_safe = lambda: True
        desktop.session_target = (101, 50)
        path = []
        desktop.stroke = lambda hwnd, points, abort_check: (path.extend(points) or True, "isolated")
        _, passed = rt.executor.execute(command, obs, Mode.REVIEW)
        assert passed.ok and path == [(150, 150), (180, 180), (200, 200)]
        _, denied = rt.executor.execute(command, replace(obs, pinned=False), Mode.REVIEW)
        assert denied.denied
    finally:
        rt.stop()


def test_child_exact_window_supports_automatic_visual_gate(monkeypatch, profile):
    from test_visual_mcp import comparison, desktop_fixture, text

    desktop, state = desktop_fixture()
    original = desktop.observe
    desktop.observe = lambda **kwargs: replace(original(**kwargs), pinned=True, private=True)
    desktop.session_input_guard = lambda: None
    profile.set("safety.require_visual_verification", True)
    profile.set("safety.visual_verification", {"reference": [0, 0, 60, 60], "target": [60, 0, 120, 60]})
    rt = Runtime(profile, desktop=desktop, fake=True, headless=True)
    rt.isolated_input = (7, (101, 50))
    server = build_server(rt)

    async def flow():
        initial = await server.call_tool("bemtevi_observe", {})
        assert not comparison(text(initial))["passed"]
        state["match"] = True
        passed = await server.call_tool("bemtevi_act", {"commands": "wait 1"})
        # The visual gate is active throughout the verified child task.
        assert comparison(text(passed))["passed"]

    try:
        asyncio.run(flow())
    finally:
        rt.stop()
