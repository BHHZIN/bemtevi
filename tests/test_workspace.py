"""Isolation, cancellation and routing without requiring a real desktop."""

import asyncio
import sys
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest

from bemtevi.cli import _workspace_args, build_parser
from bemtevi.config import Config
from bemtevi.core import hooks, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.touch import CANCELED, DOWN, UP, UPDATE, TouchInterrupted, anchor_rect, send_gesture
from bemtevi.core.types import CommandParseError, Mode, WindowInfo, format_command
from bemtevi.core.workspace import Binding, WorkspaceDesktop, contains, select_window, stroke_points
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime

MAIN = (0, 0, 1920, 1080)
LEFT = (-1920, 0, 0, 1080)
WORK = (-1920, 0, 0, 1032)
APP = WindowInfo(501, "Tela de teste", "mspaint.exe", "MSPaintApp", (-1880, 20, -600, 980))


def test_selecting_window_is_exact_and_ambiguous_names_fail():
    second = replace(APP, hwnd=502, title="Outra tela")
    for selector in ("Tela de teste", "mspaint", "mspaint.EXE", "hwnd:501"):
        assert select_window(selector, [APP]) == APP
    with pytest.raises(TargetUnavailable, match="mais de uma"):
        select_window("mspaint", [APP, second])
    for invalid in ("", "paint", "hwnd:500", "hwnd:502 ", "Tela"):
        with pytest.raises(TargetUnavailable):
            select_window(invalid, [APP])
    bound = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    assert bound.owns(APP, 50)
    for other, pid in [
        (second, 50),
        (APP, 42),
        (None, 50),
        (replace(APP, process="x.exe"), 50),
        (replace(APP, class_name="Another"), 50),
    ]:
        assert not bound.owns(other, pid)


def test_first_contact_cannot_overlap_the_gesture_or_the_main_screen():
    rect = anchor_rect(WORK, APP.rect, [(-90, 28), (-1600, 911)])
    assert rect[2] <= 0 and rect[1] >= 0 and not contains(rect, (-90, 28))
    assert not contains(LEFT, (0, 10)) and not contains(LEFT, (-100, 1080))
    assert contains(LEFT, (-1920, 0))
    with pytest.raises(TouchInterrupted):
        anchor_rect((0, 0, 50, 20), APP.rect, [])


def test_densification_preserves_vertices_and_negative_origins():
    pts = [(-1800, 5), (-1800, 5), (-1723, 81), (-1760, 500), (-801, 620)]
    path = stroke_points(pts)
    assert all(v in path for v in pts) and path[0] == pts[0] and path[-1] == pts[-1]
    assert all(max(abs(x - a), abs(y - b)) <= 5 for (x, y), (a, b) in zip(path, path[1:], strict=False))
    assert stroke_points([(0, 0), (0, 0)]) == [(0, 0)]
    for bad in [[], [(0, 0)] * 4097, [(0, 0), (50000, 50000)]]:
        with pytest.raises(ValueError):
            stroke_points(bad)


def test_stroke_has_no_new_policy_bypass():
    cmd = parse_line("stroke 32 32 53 100 66 124 111 15")
    assert cmd.kind == "drag" and cmd.args["via"] == [(53, 100), (66, 124)]
    assert parse_line(format_command(cmd)).args == cmd.args
    for line in ("stroke 3 4", "stroke 1 2 3 4 5", "stroke 0 0 1.2 4", "stroke" + " 0 0" * 1025):
        with pytest.raises(CommandParseError):
            parse_line(line)
    rt = Runtime(Config(), fake=True, headless=True)
    _, reply = rt.executor.execute(cmd, rt.observe(include_image=False), Mode.AUTO)
    assert not reply.ok and not rt.desktop.calls


def test_touch_tracks_only_the_secondary_contact_with_exact_up_point():
    frames = []
    ready = threading.Event()
    points = [(-570, 20), (-568, 21), (-564, 25)]

    def emit(*frame):
        frames.append(frame)
        if frame[0].flags == DOWN:
            ready.set()

    send_gesture(points, (-1770, 25), emit=emit, acquired=ready, check=lambda p: None, pause=lambda _: None)
    assert all(f[0].id == 0 and f[0].point == (-1770, 25) for f in frames)
    secondary = [f[1] for f in frames if len(f) > 1]
    assert [p.flags for p in secondary] == [DOWN, UPDATE, UPDATE, UPDATE, UP]
    assert [p.point for p in secondary] == points + [points[-1]] * 2
    assert frames[-1][0].flags == UP


def test_paint_contact_temporarily_protects_focus_and_restores_style(monkeypatch):
    desk = object.__new__(WorkspaceDesktop)
    desk.bind = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    monkeypatch.setattr(desk, "_window", lambda: APP)
    monkeypatch.setattr(workspace, "window_pid", lambda h: 50)
    flag = 0x08000000
    appwindow = 0x40000
    original = 0x100
    state = {"style": original}
    gui = SimpleNamespace(
        GetWindowLong=lambda h, kind: state["style"],
        SetWindowLong=lambda h, kind, value: state.update(style=value),
        IsWindow=lambda h: True,
        GetClassName=lambda h: "MSPaintApp",
        GetWindow=lambda *args: 0,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(WS_EX_NOACTIVATE=flag, WS_EX_APPWINDOW=appwindow,
                                                               WS_EX_TOOLWINDOW=0x80, GW_OWNER=4, GWL_EXSTYLE=-20))
    with pytest.raises(TouchInterrupted):
        with desk._nonactivating_paint():
            assert state["style"] == original | flag | appwindow
            state["style"] |= 0x20
            raise TouchInterrupted("cancelled")
    assert state["style"] == original | 0x20


def test_injected_mouse_event_is_detected_without_counting_as_human_input():
    monitor = hooks.InputMonitor()
    monitor._on_mouse(hooks.WM_MOUSEMOVE, 10, 20, injected=True, now=5.0)
    assert monitor.injected_mouse_since(4.9)
    assert not monitor.injected_mouse_since(5.0)
    assert not monitor.physical_activity_since(0.0)
    assert not monitor.mouse_moved_since(0.0)


def test_no_contact_until_the_entire_path_passes_preflight():
    frames = []

    def check(pt):
        if pt[0] >= 0:
            raise TouchInterrupted("primary")

    with pytest.raises(TouchInterrupted):
        send_gesture(
            [(-360, 30), (1, 12), (-355, 12)],
            (-1200, 30),
            emit=lambda *p: frames.append(p),
            acquired=threading.Event(),
            check=check,
        )
    assert frames == []


def test_missing_anchor_ack_never_contacts_another_app():
    frames = []
    with pytest.raises(TouchInterrupted, match="não confirmou"):
        send_gesture(
            [(-450, 200)],
            (-1678, 23),
            emit=lambda *p: frames.append(p),
            acquired=threading.Event(),
            check=lambda point: None,
            pause=lambda _: None,
        )
    assert all(len(f) == 1 for f in frames) and frames[-1][0].flags == UP


@pytest.mark.parametrize("cause", ["human", "lost", "raised"])
def test_cancel_mid_stroke_releases_both_contacts_at_last_position(cause):
    acquired = threading.Event()
    phase = []
    frames = []

    def emit(*f):
        frames.append(f)
        if len(f) == 1 and f[0].flags == DOWN:
            acquired.set()
        if len(f) == 2 and f[1].flags == DOWN:
            phase.append(1)
            if cause == "lost":
                acquired.clear()

    def check(p):
        if phase and cause != "lost":
            if cause == "human":
                raise InterruptedError
            raise TouchInterrupted("closed")

    with pytest.raises((TouchInterrupted, InterruptedError)):
        send_gesture(
            [(-568, 90), (-420, 190)],
            (-1600, 16),
            emit=emit,
            acquired=acquired,
            check=check,
            pause=lambda _: None,
        )
    assert len(frames[-2]) == 2 and frames[-2][1].flags == UP | CANCELED
    assert frames[-2][1].point == (-568, 90) and frames[-1][0].flags == UP
    assert len(frames[-1]) == 1 and all(c.point != (-420, 190) for f in frames for c in f)


class IsolatedFake(FakeDesktop):
    isolated = True

    def __init__(self):
        super().__init__()
        self.seen = []
        self.foo_closed = False
        self.break_now = None

    def input_in_scope(self, point, foreground):
        return contains(LEFT, point) if point else foreground == 501

    def _uses_touch(self):
        return True

    def show_message_path(self, points):
        pass

    def show_cursor(self, point):
        self.seen.append(point)

    def stroke(self, hwnd, path, abort_check):
        self.calls.append(("stroke", list(path)))
        if self.break_now:
            self.break_now()
        if abort_check():
            raise InterruptedError
        return True, "ok"

    def close(self):
        self.foo_closed = True


@pytest.fixture
def bound(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = IsolatedFake()
    cfg = Config()
    cfg.set("desktop.own_cursor_fallback", "always")
    cfg.set("desktop.background_fallback", True)
    cfg.set("desktop.own_cursor", False)
    rt = Runtime(cfg, desktop=desk, headless=True, no_hooks=True, background=False)
    try:
        yield rt
    finally:
        rt.stop()


def test_workspace_never_falls_back_or_changes_focus_even_with_legacy_settings(bound, monkeypatch):
    rt = bound
    desk = rt.desktop
    obs = rt.observe(include_image=False)
    for method in (
        "click_background",
        "drag_background",
        "type_background",
        "press_background",
        "scroll_background",
    ):
        monkeypatch.setattr(desk, method, lambda *a, **kw: (False, "unsupported"))
    for line in (
        'focus "Demo"',
        "open notepad",
        "click #3",
        'type "abc"',
        "press ctrl+s",
        "drag 10 20 300 400",
        "scroll 100 100 0 2",
    ):
        for override in (None, True, False):
            _, r = rt.executor.execute(parse_line(line), obs, Mode.REVIEW, background=override)
            assert not r.ok
    assert not desk.calls
    for mode in (Mode.GUIDE, Mode.DRY_RUN):
        _, result = rt.executor.execute(parse_line("stroke 10 20 300 400"), obs, mode)
        assert result.denied or result.dry_run
    assert not desk.calls


def call(rt, name, **args):
    return asyncio.run(build_server(rt).call_tool(name, args)).content[0].text


def test_bound_mcp_rejects_rebind_foreground_and_cross_window_commands(bound):
    rt = bound
    assert "DENIED" in call(rt, "bemtevi_observe", rebind=True)
    for opts in (dict(rebind=True), dict(background=False)):
        assert "DENIED" in call(rt, "bemtevi_act", commands="click #3", **opts)
    text = call(rt, "bemtevi_act", commands="open notepad\nclick #3", include_image=False)
    assert "cancelado" in text and not rt.desktop.calls


def test_emergency_stop_during_stroke_aborts_mcp_batch(bound):
    bound.desktop.break_now = bound._on_kill
    text = call(bound, "bemtevi_act", commands="stroke 10 20 14 15 50 60\nclick #3", include_image=False)
    assert "cancelado" in text and bound.desktop.calls == [("stroke", [(10, 20), (14, 15), (50, 60)])]
    assert bound.executor.batch_stop is None


def test_other_monitor_stays_active_during_bound_stroke(monkeypatch, bound):
    mon = hooks.InputMonitor(mouse_takeover=True)
    mon.scope_fn = bound.desktop.input_in_scope
    monkeypatch.setattr(hooks, "foreground_hwnd", lambda: 600)
    bound.monitor = bound.executor.monitor = mon
    bound.desktop.break_now = lambda: mon._on_mouse(hooks.WM_LBUTTONDOWN, 80, 80, False)
    text = call(bound, "bemtevi_act", commands="stroke 10 20 14 15 50 60\nclick #3", include_image=False)
    assert "cancelado" not in text and any(c[0] == "bg_click" for c in bound.desktop.calls)
    assert mon.global_input_since(0) and not mon.physical_activity_since(0)
    bound.desktop.calls.clear()
    bound.desktop.break_now = lambda: mon._on_mouse(hooks.WM_LBUTTONDOWN, -90, 80, False)
    text = call(bound, "bemtevi_act", commands="stroke 10 20 14 15 50 60\nclick #3", include_image=False)
    assert "cancelado" in text and not any(c[0] == "bg_click" for c in bound.desktop.calls)


def test_workspace_guard_does_not_confuse_negative_coordinates_or_a_reused_hwnd(monkeypatch):
    binding = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    assert binding.selector == "hwnd:501:pid:50"
    owner = [50]
    monkeypatch.setattr(workspace, "window_pid", lambda h: owner[0] if h == 501 else 22)
    assert select_window(binding.selector, [APP]) is APP
    desk = object.__new__(WorkspaceDesktop)
    desk.bind = binding
    desk._closed = False
    desk._rect = APP.rect
    pos = [(482, 220)]
    fg = [77]
    modules = {
        "win32gui": SimpleNamespace(
            IsWindow=lambda h: True,
            IsIconic=lambda h: False,
            GetWindowRect=lambda h: APP.rect,
            IsWindowVisible=lambda h: True,
            IsWindowEnabled=lambda h: True,
            GetForegroundWindow=lambda: fg[0],
            GetCursorPos=lambda: pos[0],
        ),
        "win32api": SimpleNamespace(GetAsyncKeyState=lambda key: 0),
    }
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(workspace, "_monitor", lambda hwnd: (LEFT, WORK))
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target", lambda h, x, y: x != -640)
    desk._guard(501, (-1160, 78), lambda: False)
    for point in [(0, 78), (-1, 84), (-640, 90)]:
        with pytest.raises(TouchInterrupted):
            desk._guard(501, point, None)
    pos[0] = (-1500, 150)
    with pytest.raises(TouchInterrupted):
        desk._guard(501, (-770, 400), None)
    pos[0] = (177, 150)
    fg[0] = 501
    with pytest.raises(TouchInterrupted):
        desk._guard(501, (-770, 400), None)
    fg[0] = 77
    owner[0] = 90
    with pytest.raises(TouchInterrupted):
        desk._guard(501, (-770, 400), None)
    with pytest.raises(TargetUnavailable):
        select_window(binding.selector, [APP])
    with pytest.raises(InterruptedError):
        desk._guard(501, (-770, 400), lambda: True)


def test_session_binding_changes_desktop_only_when_idle(monkeypatch):
    rt = Runtime(Config(), desktop=FakeDesktop(), headless=True, no_hooks=True)
    original = rt.desktop
    fake = IsolatedFake()
    fake.bind = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    monkeypatch.setattr(workspace, "WorkspaceDesktop", lambda *a, **kw: fake)
    rt.select_workspace("hwnd:501:pid:50")
    assert rt.desktop is fake and rt.executor.desktop is fake and rt.isolated
    assert rt.monitor.scope_fn((-440, 320), 77) and not rt.monitor.scope_fn((90, 300), 77)
    assert rt.config.get("desktop.workspace") == ""
    rt.executor.batch_stop = threading.Event()
    with pytest.raises(RuntimeError, match="tarefa"):
        rt.select_workspace()
    assert rt.desktop is fake and not fake.foo_closed
    rt.executor.batch_stop = None
    rt.select_workspace()
    assert rt.desktop is rt.executor.desktop is original
    assert fake.foo_closed and not rt.isolated


def test_cli_scope_is_pinned_for_one_local_server(monkeypatch):
    parser = build_parser()
    for command in ("mcp", "observe", "run", "act", "voice"):
        cfg = Config()
        args = parser.parse_args([command, "--workspace", "hwnd:123", "--workspace-input", "touch"])
        _workspace_args(cfg, args)
        assert cfg.get("desktop.workspace") == "hwnd:123"
        assert cfg.get("desktop.workspace_input") == "touch" and cfg.get("safety.private")
    for extra in (
        ["--workspace-input", "touch"],
        ["--workspace", "app", "--foreground"],
        ["--workspace", "app", "--fake"],
    ):
        with pytest.raises(ValueError):
            _workspace_args(Config(), parser.parse_args(["mcp", *extra]))
    monkeypatch.setenv("BEMTEVI_WORKSPACE", "hwnd:501:pid:50")
    monkeypatch.setenv("BEMTEVI_WORKSPACE_INPUT", "touch")
    cfg = Config()
    _workspace_args(cfg, parser.parse_args(["mcp"]))
    assert cfg.get("desktop.workspace_input") == "touch" and cfg.get("desktop.workspace") == "hwnd:501:pid:50"
    with pytest.raises(ValueError):
        _workspace_args(Config(), parser.parse_args(["mcp", "--workspace", "other"]))


def test_pointer_rendering_stays_within_window_and_respects_local_preference():
    desk = object.__new__(WorkspaceDesktop)
    desk.bind = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    desk._rect = APP.rect
    points = []
    desk.pointer = SimpleNamespace(show=points.append)
    desk.pointer_enabled = True
    desk.show_cursor((-1777, 37))
    assert points == [(-1777, 37)] and desk.cursor_pos() == (-1777, 37)
    with pytest.raises(TouchInterrupted):
        desk.show_cursor((105, 60))
    desk.pointer_enabled = False
    desk.show_cursor((-1400, 360))
    assert points == [(-1777, 37)] and desk.cursor_pos() == (-1400, 360)


def test_observation_rechecks_app_identity_does_not_read_the_primary(monkeypatch):
    desk = object.__new__(WorkspaceDesktop)
    desk._closed = False
    desk.bind = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
    monkeypatch.setattr(workspace.windows, "window_info", lambda h: APP)
    monkeypatch.setattr(workspace, "window_pid", lambda h: 50)
    monkeypatch.setattr(workspace, "_monitor", lambda h: (LEFT, WORK))
    obs = desk.observe(include_image=False, include_elements=False)
    assert obs.pinned and obs.private and obs.human_foreground is None and obs.windows == [APP]
    assert obs.capture == (-1880, 20, 1280, 960)
    assert obs.map_to_screen(123, 342) == (-1757, 362)
    with pytest.raises(TargetUnavailable):
        desk.observe(target_hwnd=900, include_elements=False)
    with pytest.raises(TargetUnavailable):
        monkeypatch.setattr(workspace, "window_pid", lambda h: 75)
        desk.observe(include_elements=False, include_image=False)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows secondary-window picker")
@pytest.mark.parametrize(("theme", "scale"), [("midnight", 1.0), ("aurora", 1.25), ("daylight", 1.5)])
def test_picker_theme_keyboard_and_busy_states(monkeypatch, tmp_path, tk_display, theme, scale):
    import tkinter as tk

    from bemtevi import popup
    from bemtevi.core import winapi

    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    base_tk = tk.Tk

    class HiddenRoot(base_tk):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.withdraw()
            self.tk.call("tk", "scaling", scale * 96 / 72)

    monkeypatch.setattr(tk, "Tk", HiddenRoot)
    cfg = Config()
    cfg.set("ui.theme", theme)
    panel = popup.PopupChat(cfg, engine="codex", no_hooks=True, no_listen=True, expanded=True)
    bound = []

    def select(selector, transport):
        bound.append((selector, transport))

    panel.rt = SimpleNamespace(select_workspace=select, isolated=False, desktop=SimpleNamespace())
    monkeypatch.setattr(workspace, "workspace_windows", lambda: [APP])
    monkeypatch.setattr(winapi, "window_pid", lambda h: 50)
    try:
        panel._setup_tk()
        panel.root.withdraw()
        panel.root.update_idletasks()
        assert panel.root.bind("<Alt-Key-2>")
        assert panel._main_menu_obj.type(6) == "cascade"
        panel._apply_language_live()
        assert panel._main_menu_obj.entrycget(7, "label") == popup.T("Decalque…", "Trace…", "Calco…")
        assert panel._orb_menu_obj.entrycget(6, "label") == panel._main_menu_obj.entrycget(7, "label")
        assert panel._orb_menu_obj.entrycget(9, "label") == popup.tr("tray.stop")
        assert panel._main_menu_obj.entrycget("end", "label") == popup.tr("tray.quit")
        assert panel._main_menu_obj.entrycget(8, "label") == popup.T(
            "Central de agentes…", "Agent center…", "Central de agentes…")
        panel._load_workspace_choices()
        menu = panel._workspace_menu
        assert menu.entrycget(0, "state") == "disabled" and "mspaint.exe" in menu.entrycget(2, "label")
        menu.invoke(2)
        assert bound == [("hwnd:501:pid:50", "auto")]
        panel.busy = True
        panel._load_workspace_choices()
        assert menu.index("end") == 0 and menu.entrycget(0, "state") == "disabled"
        panel.busy = False
        panel._confirm_fut = object()
        panel._load_workspace_choices()
        assert menu.index("end") == 0 and menu.entrycget(0, "state") == "disabled"
        panel._confirm_fut = None
        panel.rt.isolated = True
        panel.rt.desktop.bind = Binding(501, 50, "mspaint.exe", "MSPaintApp", LEFT, WORK)
        panel._load_workspace_choices()
        assert menu.entrycget(2, "label").startswith("✓")
        assert "mspaint.exe" in panel._idle_hint()
        menu.invoke(0)
        assert bound[-1] == ("", "auto")
        errors = []

        def unavailable(*a):
            raise TargetUnavailable("indisponível")

        panel.rt.select_workspace = unavailable
        panel._set_status = lambda msg, kind: errors.append((msg, kind))
        panel._choose_workspace("hwnd:501:pid:50")
        assert errors == [("indisponível", "error")]
        monkeypatch.setattr(workspace, "workspace_windows", lambda: [])
        panel._load_workspace_choices()
        assert menu.entrycget(2, "state") == "disabled"
        assert panel._ensure_confirm_win().state() == "withdrawn"
    finally:
        panel._closed = True
        for job in panel.root.tk.call("after", "info"):
            panel.root.after_cancel(job)
        panel.root.destroy()


def test_no_primary_pointer_on_missing_anchor_and_idle_shutdown(monkeypatch):
    from bemtevi.core import touch

    sent = []
    handles = []

    class Lease:
        def Close(self):
            handles.append("close")

    def acquire(*args):
        handles.append("acquire")
        return Lease()

    event = SimpleNamespace(
        CreateMutex=acquire,
        WaitForSingleObject=lambda *a: 0,
        WAIT_OBJECT_0=0,
        WAIT_ABANDONED=128,
        ReleaseMutex=lambda l: handles.append("release"),
    )
    monkeypatch.setitem(sys.modules, "win32event", event)
    state = dict(visible=True, covered=False)
    gui = SimpleNamespace(
        IsWindowVisible=lambda h: state["visible"], WindowFromPoint=lambda point: 9 if state["covered"] else 7,
        GetCursorPos=lambda: (500, 400)
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    made = []

    class Pad:
        def __init__(self, rect, api, *, visible=True, physical_position=None, initial_position=None):
            self.rect = rect
            self.visible = visible
            self.center = (-120, 22)
            self.hwnd = 7
            self.acquired = threading.Event()
            self.in_use = threading.Event()
            self.released = threading.Event()
            self.released.set()
            self.error = None
            self.unexpected_mouse = False
            self.closed = False
            made.append(self)

        def activate(self):
            self.in_use.set()

        def deactivate(self):
            self.in_use.clear()

        def close(self):
            self.closed = True

    def emit(*frame):
        sent.append(frame)
        if frame[0].flags == DOWN:
            made[-1].acquired.set()
        if frame[0].flags == UP:
            made[-1].acquired.clear()

    monkeypatch.setattr(touch, "_Indicator", Pad)
    monkeypatch.setattr(touch, "_device", SimpleNamespace(api=None, emit=emit))
    route = touch.WindowsTouch(allow_global_touch=True)
    samples = []

    def gesture():
        route.perform(
            [(-1000, 200), (-1003, 200)],
            work=WORK,
            target=APP.rect,
            check=lambda p: None,
            on_sample=samples.append,
            delay=0.001,
        )

    gesture()
    assert len(made) == 1 and not made[0].in_use.is_set() and samples[-1] == (-1003, 200)
    assert route.contacts == 1 and route.points == 2
    state["visible"] = False
    gesture()
    assert len(made) == 2 and made[0].closed
    state.update(visible=True, covered=True)
    sent.clear()
    with pytest.raises(TouchInterrupted):
        gesture()
    assert not sent and handles == ["acquire", "release", "close"] * 3
    assert made[1].closed
    route.close()
    with pytest.raises(TouchInterrupted):
        gesture()
    assert not sent


def test_touch_transport_requires_explicit_legacy_authorization(monkeypatch):
    from bemtevi.core import touch

    monkeypatch.setattr(touch, "_Device", lambda: pytest.fail("global injection must not initialize"))
    route = touch.WindowsTouch()
    with pytest.raises(TouchInterrupted, match="disabled in independent"):
        route.perform([(-1000, 200)], work=WORK, target=APP.rect, check=lambda point: None)
    monkeypatch.setattr(workspace.os, "name", "nt")
    monkeypatch.setattr(workspace, "workspace_windows", lambda: pytest.fail("must deny before querying desktop"))
    with pytest.raises(ValueError, match="legacy local session"):
        WorkspaceDesktop("hwnd:501:pid:50", transport="touch")


def test_promoted_tablet_event_is_detected_without_injected_flag():
    monitor = hooks.InputMonitor(mouse_takeover=False)
    monitor._on_mouse(hooks.WM_MOUSEMOVE, 500, 400, injected=False, now=1.0)
    monitor._on_mouse(hooks.WM_MOUSEMOVE, -120, 40, injected=False, tablet=True, now=2.0)
    assert monitor.injected_mouse_since(1.5)
    assert monitor.physical_mouse_position() == (500, 400)


def test_window_message_drag_updates_visible_pointer_and_always_releases(monkeypatch):
    from bemtevi.core import background

    sent = []
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_winui_content_window", lambda h: False)
    monkeypatch.setattr(background, "_mouse_target", lambda h, x, y: (h, 100))
    monkeypatch.setattr(background, "_client_lparam", lambda h, x, y: 100)
    monkeypatch.setattr(background, "_is_chromium_window", lambda h: False)
    monkeypatch.setattr(background, "_sendmsg", lambda h, msg, *args: sent.append(msg) or True)
    points = []

    def update(point):
        if len(points) == 3:
            raise TouchInterrupted("covered")
        points.append(point)

    with pytest.raises(TouchInterrupted):
        background.drag_background(123, -1020, 70, -800, 71, on_sample=update)
    assert len(points) == 3 and points[0] == (-1020, 70)
    assert sent[-1] == background.WM_LBUTTONUP


def test_workspace_does_not_open_popup_from_remote_tool(bound, monkeypatch):
    from bemtevi import mcp_server

    monkeypatch.setattr(mcp_server, "popup_tool_action", lambda *args: pytest.fail("unexpected focus change"))
    assert '"ok": false' in call(bound, "bemtevi_popup", action="show")
