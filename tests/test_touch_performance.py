"""Guard and pointer performance regressions without touching the desktop."""

from __future__ import annotations

import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from bemtevi.core import annotations, focus, uia, winapi, workspace, workspace_pointer
from bemtevi.core.touch import TouchInterrupted


@pytest.fixture
def stroke_desk(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    left = (-1920, 0, 0, 1080)
    work = (-1920, 0, 0, 1032)
    desk.bind = workspace.Binding(501, 50, "mspaint.exe", "MSPaintApp", left, work)
    desk._rect = (-1880, 20, -600, 980)
    desk._closed = False
    desk.pointer_enabled = False
    desk.transport = "touch"
    desk.detached = False
    desk.fence = SimpleNamespace(monitor=SimpleNamespace(hooked=True, _mouse_hook=True,
                                                       injected_mouse_since=lambda t: False), check=lambda: None)
    state = {"covered": set(), "owner": 50, "checks": 0}

    def owner(hwnd):
        state["checks"] += 1
        return state["owner"] if hwnd == 501 else 70

    monkeypatch.setattr(workspace, "window_pid", owner)
    monkeypatch.setattr(workspace, "_monitor", lambda hwnd: (left, work))
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target",
                        lambda h, x, y: (x, y) not in state["covered"])
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        IsWindow=lambda h: True, IsIconic=lambda h: False, GetWindowRect=lambda h: desk._rect,
        IsWindowVisible=lambda h: True, IsWindowEnabled=lambda h: True, GetForegroundWindow=lambda: 77,
        GetCursorPos=lambda: (300, 500), GetWindow=lambda h, cmd: 0,
    ))
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetAsyncKeyState=lambda key: 0))
    monkeypatch.setattr(desk, "_window", lambda: None)
    monkeypatch.setattr(desk, "_nonactivating_paint", nullcontext)
    return desk, state


def test_preflight_checks_every_point_and_stops_before_contact(stroke_desk):
    desk, state = stroke_desk
    points = [(-1000, 150), (-995, 150), (-990, 150)]
    state["covered"].add(points[-1])
    contacts = []

    def perform(path, *, check, preflight, **kwargs):
        check(path[0])
        for point in path:
            preflight(point)
        check(path[0])
        contacts.extend(path)

    desk.touch = SimpleNamespace(allow_global_touch=True, perform=perform)
    with pytest.raises(TouchInterrupted, match="encoberta"):
        desk._stroke(501, points, None)
    assert contacts == []


@pytest.mark.parametrize("change", ["owner", "covered"])
def test_contact_rechecks_live_identity_and_hit_after_preflight(stroke_desk, change):
    desk, state = stroke_desk
    points = [(-1000, 150), (-995, 150), (-990, 150)]
    contacts = []

    def perform(path, *, check, preflight, **kwargs):
        check(path[0])
        for point in path:
            preflight(point)
        check(path[0])
        contacts.append(path[0])
        if change == "owner":
            state["owner"] = 100
        else:
            state["covered"].add(path[1])
        check(path[1])
        contacts.append(path[1])

    desk.touch = SimpleNamespace(allow_global_touch=True, perform=perform)
    with pytest.raises(TouchInterrupted):
        desk._stroke(501, points, None)
    assert contacts == [points[0]]


def test_preflight_does_not_repeat_all_window_queries(stroke_desk):
    desk, state = stroke_desk
    points = [(-1000 + i * 5, 150) for i in range(20)]

    def perform(path, *, check, preflight, on_sample, **kwargs):
        # All actual contact checks still run; only the no-input preflight is
        # cheaper. No physical-input or WM_POINTER events are generated here.
        check(path[0])
        before = state["checks"]
        for point in path:
            preflight(point)
        assert state["checks"] == before
        check(path[0])
        for point in path:
            check(point)
            on_sample(point)
        assert state["checks"] > before

    desk.touch = SimpleNamespace(allow_global_touch=True, perform=perform)
    assert desk._stroke(501, points, None)[0]
    assert desk.cursor_pos() == points[-1]


@pytest.mark.parametrize("authorization", [{}, {"allow_global_touch": False}])
def test_independent_stroke_never_reaches_legacy_touch_preflight(stroke_desk, authorization):
    desk, state = stroke_desk
    desk.touch = SimpleNamespace(**authorization, perform=lambda *a, **kw: pytest.fail("unexpected touch"))
    with pytest.raises(TouchInterrupted, match="disabled in independent"):
        desk._stroke(501, [(-1000, 150), (-990, 150)], None)
    assert state["checks"] == 0


def test_pointer_coalesces_fast_samples_but_renders_final_position(monkeypatch):
    pointer = workspace_pointer.WorkspacePointer()
    points = [(-1000 + i, 400) for i in range(101)]
    uploads = []
    position = 0
    now = 0.0

    # Run the real pointer pump on a deterministic clock with a mock layered
    # window. These calls never reach the user's display.
    def update(sprite, x, y):
        uploads.append((now, (x + annotations.CURSOR_HX, y + annotations.CURSOR_HY)))
        return True

    surface = SimpleNamespace(update=update, destroy=lambda: None)
    monkeypatch.setattr(annotations, "_LayeredSurface", lambda *a: surface)
    monkeypatch.setattr(annotations, "_win32_layered_api", lambda: {"mock": True})
    monkeypatch.setattr(annotations, "cursor_premultiplied_bgra", lambda image: b"sprite")
    monkeypatch.setattr(workspace_pointer, "pointer_sprite", lambda *a: SimpleNamespace(width=30, height=30))
    monkeypatch.setattr(winapi, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(workspace_pointer, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetModuleHandle=lambda h: 1))
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(**dict.fromkeys((
        "WS_EX_NOACTIVATE", "WS_EX_TOPMOST", "WS_EX_TOOLWINDOW", "WS_EX_LAYERED", "WS_EX_TRANSPARENT",
        "WS_POPUP", "SW_HIDE", "SW_SHOWNOACTIVATE", "HWND_TOPMOST", "SWP_NOACTIVATE", "SWP_NOSIZE", "SWP_NOMOVE",
    ), 1)))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        WNDCLASS=SimpleNamespace, RegisterClass=lambda cl: None, CreateWindowEx=lambda *a: 42,
        PumpWaitingMessages=lambda: None, ShowWindow=lambda *a: None, SetWindowPos=lambda *a: None,
        IsWindowVisible=lambda h: True, IsWindow=lambda h: True, DestroyWindow=lambda h: None,
        UnregisterClass=lambda *a: None,
    ))

    def wait(delay):
        nonlocal now, position
        if position < len(points) - 1:
            now += min(delay, 0.001)
            position += 1
            pointer._target = (points[position], now + pointer.ttl)
        elif pointer.rendered != points[-1]:
            now += delay
        else:
            pointer._stop.set()

    monkeypatch.setattr(pointer._wake, "wait", wait)
    pointer._target = (points[0], pointer.ttl)
    pointer._pump()

    assert pointer.error is None
    assert uploads[0] == (0, points[0])
    assert uploads[-1][1] == points[-1]
    assert 2 <= len(uploads) <= 8
    assert pointer.frames == len(uploads)


def test_dialog_hit_test_reads_fresh_metadata_once_per_ancestor(monkeypatch):
    calls = []
    props = []
    button = SimpleNamespace(
        GetCachedPropertyValue={30002: 99, 30003: 50000}.__getitem__, CurrentName="Editar cores",
    )
    icon = SimpleNamespace(GetCachedPropertyValue={30002: 99, 30003: 50006}.__getitem__)
    # Neither the icon nor an edit control should need a Name request.
    request = SimpleNamespace(AddProperty=props.append)

    def from_point(point, cache):
        assert (point.x, point.y) == (-500, 72) and cache is request
        calls.append("point")
        return icon

    def parent(element, cache):
        assert element is icon and cache is request
        calls.append("parent")
        return button

    client = SimpleNamespace(
        IUIAutomation=SimpleNamespace(CreateCacheRequest=lambda: request, ElementFromPointBuildCache=from_point),
        ViewWalker=SimpleNamespace(GetParentElementBuildCache=parent),
    )
    monkeypatch.setitem(sys.modules, "uiautomation", SimpleNamespace(
        ControlTypeNames={50000: "ButtonControl", 50006: "ImageControl"},
    ))
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation",
                        SimpleNamespace(_AutomationClient=SimpleNamespace(instance=lambda: client)))
    assert focus.live_dialog_button((-500, 72), 99)
    assert props == [30002, 30003] and calls == ["point", "parent"]
    calls.clear()
    assert not focus.live_dialog_button((-500, 72), 90)
    assert calls == ["point"]


@pytest.mark.parametrize("failure", [False, True])
def test_bound_observation_uses_cached_properties_without_live_elements(monkeypatch, failure):
    calls = []
    props = []
    request = SimpleNamespace(AddProperty=props.append)
    row = SimpleNamespace(GetCachedPropertyValue={
        30000: (42, 10), 30001: (-1000, 130, 50, 20), 30003: 50000,
        30005: "Test button", 30008: False, 30010: True, 30011: "test", 30019: False, 30022: False,
    }.__getitem__)

    def snapshot(scope, condition, cache):
        assert scope == 7 and cache is request
        calls.append(cache.AutomationElementMode)
        if failure and cache.AutomationElementMode == 0:
            raise OSError("Unsupported element mode")
        return SimpleNamespace(Length=1, GetElement=lambda i: row)

    api = SimpleNamespace(CreateCacheRequest=lambda: request, CreateTrueCondition=lambda: True)
    monkeypatch.setitem(sys.modules, "uiautomation", SimpleNamespace(
        ControlTypeNames={50000: "ButtonControl"},
        ControlFromHandle=lambda hwnd: SimpleNamespace(Element=SimpleNamespace(FindAllBuildCache=snapshot)),
    ))
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", SimpleNamespace(
        _AutomationClient=SimpleNamespace(instance=lambda: SimpleNamespace(IUIAutomation=api)),
    ))
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    elements = uia.enumerate_bound_elements(501)
    assert calls == ([0, 1] if failure else [0])
    assert len(elements) == 1 and elements[0].name == "Test button"
    assert elements[0].runtime_id == "42.10" and elements[0].rect == (-1000, 130, -950, 150)
