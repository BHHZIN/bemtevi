from __future__ import annotations

import asyncio
import time

from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import WM_LBUTTONDOWN, InputMonitor, NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode
from bemtevi.runtime import Runtime


class BusyMonitor(NullMonitor):
    """Simulates human input: when busy, last_activity_ts keeps advancing."""

    def __init__(self, *, busy=True, recent_at=0.0):
        super().__init__()
        self.busy = busy
        self.recent_at = recent_at

    @property
    def last_activity_ts(self) -> float:
        return time.perf_counter() if self.busy else self.recent_at


def _executor(monitor=None, desk=None, **cfg_overrides):
    cfg = Config()
    for k, v in cfg_overrides.items():
        cfg.set(k, v)
    desk = desk or FakeDesktop()
    ex = Executor(desk, PolicyEngine(cfg), cfg, NullHUD(), monitor or NullMonitor())
    obs = desk.observe(include_image=False)
    return cfg, desk, ex, obs


def test_recent_human_activity_delays_action_until_quiet():
    mon = BusyMonitor(busy=False)
    cfg, desk, ex, obs = _executor(
        mon,
        **{"safety.human_quiet_ms": 30, "safety.human_guard_max_wait_ms": 200},
    )
    # Setup and observation can themselves take longer than the quiet window.
    # Simulate the last physical event immediately before dispatch.
    command = parse_line("click #3")
    t0 = mon.recent_at = time.perf_counter()
    _d, res = ex.execute(command, obs, Mode.AUTO, background=True)
    elapsed = time.perf_counter() - t0
    assert res.ok
    assert ("bg_click", 101, 1040, 637, "left", 1) in desk.calls
    assert elapsed >= 0.015  # waited for the quiet window before acting


def test_continuous_human_input_defers_action_without_clicking():
    mon = BusyMonitor(busy=True)
    cfg, desk, ex, obs = _executor(
        mon,
        **{"safety.human_quiet_ms": 30, "safety.human_guard_max_wait_ms": 70},
    )
    t0 = time.perf_counter()
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO, background=True)
    elapsed = time.perf_counter() - t0
    assert not res.ok and "adiada" in res.detail and "conflitar" in res.detail
    assert not any(c[0] in ("bg_click", "click") for c in desk.calls)
    assert elapsed >= 0.04
    # When the human stops, the next action goes through.
    mon.busy = False
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO, background=True)
    assert res.ok and ("bg_click", 101, 1040, 637, "left", 1) in desk.calls


class GuardMonitor(NullMonitor):
    def __init__(self):
        super().__init__()
        self.moved = False

    def mouse_moved_since(self, ts: float) -> bool:
        return self.moved


class NoBgMovingDesktop(FakeDesktop):
    def __init__(self, mon: GuardMonitor):
        super().__init__()
        self.mon = mon

    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        self.calls.append(("bg_attempt", int(hwnd), int(x), int(y)))
        return False, "sem background"

    def click(self, x, y, button="left", count=1, duration_ms=140, abort_check=None) -> bool:
        self.calls.append(("click_attempt", int(x), int(y)))
        self.mon.moved = True  # human moves the physical mouse while the pointer is borrowed
        if abort_check is not None and abort_check():
            return False
        return super().click(x, y, button, count, duration_ms, abort_check)


def test_borrowed_pointer_aborts_when_human_moves_mouse():
    mon = GuardMonitor()
    desk = NoBgMovingDesktop(mon)
    cfg, desk, ex, obs = _executor(mon, desk)
    cfg.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not res.ok
    assert ("bg_attempt", 101, 1040, 637) in desk.calls
    assert ("click_attempt", 1040, 637) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)  # aborted before the physical click
    assert ("set_cursor", 640, 360) in desk.calls  # pointer restored
    assert ex._physical_actions == 0


def test_abort_check_uses_mouse_movement_only_during_physical_actions():
    mon = GuardMonitor()
    cfg, desk, ex, obs = _executor(mon)
    started = time.perf_counter()
    abort = ex._abort_check(started)
    mon.moved = True
    assert abort() is False  # background actions don't care about free mouse movement
    ex._physical_actions = 1
    assert abort() is True
    ex._physical_actions = 0


def test_mcp_batch_stops_remaining_commands_after_human_click():
    from bemtevi.mcp_server import build_server

    class TriggerMonitor(NullMonitor):
        def __init__(self):
            super().__init__()
            self.trigger = False

        def physical_activity_since(self, ts: float) -> bool:
            return self.trigger

    class TriggerDesktop(FakeDesktop):
        def __init__(self, mon: TriggerMonitor):
            super().__init__()
            self.mon = mon

        def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
            ok, detail = super().click_background(hwnd, x, y, button, count, element, abort_check)
            self.mon.trigger = True  # human clicks right after the first command acts
            return ok, detail

    cfg = Config()
    cfg.set("safety.mode", "auto")
    mon = TriggerMonitor()
    desk = TriggerDesktop(mon)
    rt = Runtime(cfg, desktop=desk, hud=None, headless=True, no_hooks=True, fake=True, monitor=mon)
    srv = build_server(rt)

    async def flow():
        r = await srv.call_tool(
            "bemtevi_act",
            {"commands": "click #3\nclick #4", "include_image": False},
        )
        text = r.content[0].text
        assert "interrompido: entrada física do usuário" in text
        assert "1 comando(s) restante(s) cancelado(s)" in text
        bg = [c for c in desk.calls if c[0] == "bg_click"]
        assert len(bg) == 1 and bg[0][2] == 1040  # only click #3 ran; click #4 was cancelled

    asyncio.run(flow())


def test_real_input_monitor_button_marks_activity_in_own_cursor_mode(monkeypatch):
    from bemtevi.core import hooks as hooks_mod

    monkeypatch.setattr(hooks_mod, "foreground_hwnd", lambda: 202)
    m = InputMonitor(mouse_takeover=False)
    m.scope_fn = lambda point, fg: point is not None and point[0] >= 0
    m._on_mouse(WM_LBUTTONDOWN, 500, 500, False, 5.0)
    assert m.physical_activity_since(4.0) is True
    m2 = InputMonitor(mouse_takeover=False)
    m2.scope_fn = lambda point, fg: False
    m2._on_mouse(WM_LBUTTONDOWN, -500, 500, False, 5.0)
    assert m2.physical_activity_since(4.0) is False
