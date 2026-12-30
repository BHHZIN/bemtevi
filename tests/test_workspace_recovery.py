"""Synthetic scope transitions with no desktop capture, focus change or physical input."""

import sys
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.core import background, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.touch import TouchInterrupted
from bemtevi.core.types import WindowInfo
from bemtevi.core.workspace import Binding, WorkspaceDesktop

LEFT = (-1600, 0, 0, 900)
MAIN = (0, 0, 1600, 900)
ROOT = WindowInfo(101, "Fixture", "sample.exe", "SampleWindow", (-1500, 100, -700, 700))
POPUP = WindowInfo(102, "Fixture dialog", "sample.exe", "#32770", (-1300, 200, -900, 500))


@pytest.fixture
def scoped(monkeypatch):
    windows = {ROOT.hwnd: ROOT}
    pids = {ROOT.hwnd: 42}
    threads = {ROOT.hwnd: 401}
    enabled = {ROOT.hwnd}
    owners = {}
    popups = {}
    monitors = {ROOT.hwnd: LEFT}
    displays = {ROOT.hwnd: (1, 96)}
    created = [100]
    pointer = SimpleNamespace(hide=lambda: None, show=lambda point: None)
    gui = SimpleNamespace(
        IsWindow=lambda h: h in windows,
        IsWindowVisible=lambda h: h in windows,
        IsWindowEnabled=lambda h: h in enabled,
        IsIconic=lambda h: False,
        GetWindow=lambda h, kind: (owners if kind == 4 else popups).get(h, 0),
        GetWindowRect=lambda h: windows[h].rect,
        GetForegroundWindow=lambda: 201,
        GetCursorPos=lambda: (500, 300),
        WindowFromPoint=lambda point: 201,
        GetAncestor=lambda h, kind: h,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetAsyncKeyState=lambda k: 0))
    monkeypatch.setattr(workspace.windows, "window_info", windows.get)
    monkeypatch.setattr(workspace, "window_pid", lambda h: pids.get(h, 0))
    monkeypatch.setattr(workspace, "_window_thread", lambda h: threads.get(h, 0))
    monkeypatch.setattr(workspace, "_process_created", lambda pid: created[0])
    monkeypatch.setattr(workspace, "_monitor", lambda h: (monitors[h], monitors[h]))
    monkeypatch.setattr(workspace, "_display_stamp", displays.__getitem__)
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target", lambda h, x, y: True)
    desk = object.__new__(WorkspaceDesktop)
    desk.bind = Binding(ROOT.hwnd, 42, ROOT.process, ROOT.class_name, LEFT, LEFT)
    desk._active_binding = desk.bind
    desk._rect = desk._root_rect = ROOT.rect
    desk._root_thread = desk._active_thread = threads[ROOT.hwnd]
    desk._root_created = created[0]
    desk._display_stamp = desk._active_display_stamp = displays[ROOT.hwnd]
    desk._scope_invalid = desk._root_lost = desk._closed = False
    desk._scope_lock = threading.RLock()
    desk.scope_generation = 0
    desk._root_transport = desk.transport = desk.requested_transport = "messages"
    desk._root_drag_limited = desk._native_drag_limited = False
    desk._office = desk._calc = False
    desk._location = None
    desk.pointer = pointer
    desk.pointer_enabled = False
    desk.fence = desk.browser = desk.blender = None
    desk.detached = False
    desk._cursor = ROOT.rect[:2]

    def show_popup(*, owner=ROOT.hwnd, pid=42, monitor=LEFT, rect=POPUP.rect):
        windows[POPUP.hwnd] = replace(POPUP, rect=rect)
        pids[POPUP.hwnd] = pid
        threads[POPUP.hwnd] = 402
        enabled.discard(ROOT.hwnd)
        enabled.add(POPUP.hwnd)
        owners[POPUP.hwnd] = owner
        popups[ROOT.hwnd] = POPUP.hwnd
        monitors[POPUP.hwnd] = monitor
        displays[POPUP.hwnd] = (1 if monitor == LEFT else 2, 96)

    def close_popup():
        windows.pop(POPUP.hwnd, None)
        enabled.add(ROOT.hwnd)
        popups.clear()

    return SimpleNamespace(desk=desk, windows=windows, pids=pids, monitors=monitors,
                           displays=displays, created=created, enabled=enabled, gui=gui,
                           show_popup=show_popup, close_popup=close_popup)


def observation(desk):
    return desk.observe(include_image=False, include_elements=False)


def test_changed_monitor_and_dpi_require_a_new_explicit_scope(scoped):
    desk = scoped.desk
    first = observation(desk)
    scoped.windows[ROOT.hwnd] = replace(ROOT, rect=(20, 30, 820, 630))
    scoped.monitors[ROOT.hwnd] = MAIN
    scoped.displays[ROOT.hwnd] = (2, 125)
    with pytest.raises(TouchInterrupted):
        desk._guard(ROOT.hwnd, (-1000, 200), None)
    with pytest.raises(TargetUnavailable):
        observation(desk)
    assert desk.bind.monitor == LEFT
    invalidated_generation = desk.scope_generation
    assert invalidated_generation > 0
    assert desk.refresh_scope()
    assert desk.scope_generation > invalidated_generation
    current = observation(desk)
    assert desk.bind.selector == "hwnd:101:pid:42"
    assert first.capture != current.capture and current.monitor == (0, 0, 1600, 900)
    assert not desk.refresh_scope()
    scoped.displays[ROOT.hwnd] = (2, 144)
    with pytest.raises(TargetUnavailable):
        observation(desk)
    assert desk.refresh_scope()


def test_disappeared_root_cannot_recover_even_if_numeric_identity_returns(scoped):
    desk = scoped.desk
    scoped.windows.clear()
    with pytest.raises(TargetUnavailable):
        desk.refresh_scope()
    scoped.windows[ROOT.hwnd] = ROOT
    with pytest.raises(TargetUnavailable):
        desk.refresh_scope()


def test_creation_time_change_fails_even_at_same_hwnd_class_and_pid(scoped):
    scoped.created[0] += 1
    with pytest.raises(TargetUnavailable):
        scoped.desk.refresh_scope()
    assert scoped.desk._root_lost


@pytest.mark.parametrize("invalid", ["unowned", "cross_pid", "other_monitor", "spans_monitor"])
def test_unverified_dialog_never_becomes_a_target(scoped, invalid):
    args = {
        "unowned": {"owner": 201},
        "cross_pid": {"pid": 43},
        "other_monitor": {"monitor": MAIN, "rect": (100, 200, 500, 500)},
        "spans_monitor": {"rect": (-300, 100, 100, 400)},
    }
    scoped.show_popup(**args[invalid])
    desk = scoped.desk
    with pytest.raises(TargetUnavailable):
        desk.refresh_scope()
    assert desk.active_binding.hwnd == ROOT.hwnd
    with pytest.raises(TouchInterrupted):
        desk._guard(ROOT.hwnd, None, None)


def test_owned_dialog_is_a_fresh_surface_and_return_to_root_needs_new_observation(scoped, monkeypatch):
    desk = scoped.desk
    delivered = []

    def click(hwnd, x, y, button, count, element, abort_check, **kw):
        abort_check()
        delivered.append(hwnd)
        if hwnd == ROOT.hwnd:
            scoped.show_popup()
        else:
            scoped.close_popup()
        return True, "synthetic"

    monkeypatch.setattr(background, "click_background", click)
    with pytest.raises(TouchInterrupted):
        desk.click_background(ROOT.hwnd, -1200, 250)
    assert delivered == [ROOT.hwnd]
    with pytest.raises(TargetUnavailable):
        observation(desk)
    assert desk.refresh_scope()
    assert desk.bind.hwnd == ROOT.hwnd and desk.active_binding.hwnd == POPUP.hwnd
    assert observation(desk).foreground == POPUP
    with pytest.raises(TouchInterrupted):
        desk.click_background(ROOT.hwnd, -1200, 250)
    assert delivered == [ROOT.hwnd]
    assert desk.refresh_scope()
    with pytest.raises(TouchInterrupted):
        desk.click_background(POPUP.hwnd, -1200, 250)
    assert delivered == [ROOT.hwnd, POPUP.hwnd]
    with pytest.raises(TargetUnavailable):
        observation(desk)
    assert desk.refresh_scope()
    assert observation(desk).foreground == ROOT


def test_agent_link_reserves_root_queue_and_rejects_old_surface_and_generation(scoped, tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = scoped.desk
    scoped.show_popup()
    desk.refresh_scope()
    hub = AgentHub()
    link = AgentLink(hub, pid_lookup=lambda hwnd: scoped.pids.get(hwnd, 0))
    link.connect("Codex")
    try:
        obs = link.observe(desk, desk.observe, private=True, include_image=False, include_elements=False)
        assert link.snapshot[:2] == (ROOT.hwnd, 42)
        with link.reserve(threading.Event(), 1) as batch:
            assert batch.hwnd == ROOT.hwnd and batch.observed_target == (POPUP.hwnd, 42)
            link.check_target(batch, obs)
            with pytest.raises(TargetUnavailable):
                link.check_target(batch, replace(obs, foreground=ROOT))
        link.observe(desk, desk.observe, private=True, include_image=False, include_elements=False)
        scoped.close_popup()
        desk.refresh_scope()
        with pytest.raises(TargetUnavailable):
            with link.reserve(threading.Event(), 1):
                pytest.fail("Old dialog observation must not authorize root input.")
    finally:
        link.close()


def test_nonmodal_browser_bubble_cannot_replace_the_verified_page(scoped):
    desk = scoped.desk
    desk._root_transport = desk.transport = "cdp"
    desk.browser = object()
    scoped.show_popup()
    scoped.windows[POPUP.hwnd] = replace(POPUP, class_name="Chrome_WidgetWin_2")
    scoped.enabled.add(ROOT.hwnd)
    assert not desk.refresh_scope()
    assert desk.active_binding.hwnd == ROOT.hwnd
    scoped.enabled.discard(ROOT.hwnd)
    assert desk.refresh_scope()
    assert desk.active_binding.hwnd == POPUP.hwnd


def test_dialog_opening_still_requires_an_inactive_desktop(scoped, monkeypatch):
    desk = scoped.desk
    monkeypatch.setattr(workspace, "separate_desktop", lambda hwnd: True)
    assert not desk.can_open_owned_dialog()
    desk.detached = True
    assert desk.can_open_owned_dialog()
    monkeypatch.setattr(workspace, "separate_desktop", lambda hwnd: False)
    assert not desk.can_open_owned_dialog()


def test_focus_is_local_revocable_and_never_passes_to_a_dialog(scoped, monkeypatch):
    from bemtevi.core import focus_mode

    desk = scoped.desk
    desk.fence = SimpleNamespace(monitor=SimpleNamespace(hooked=True), exclusive=False,
                                 busy=False, check=lambda: None)
    allowed = [True]
    monkeypatch.setattr(focus_mode, "matches", lambda *args: allowed[0])
    assert desk.refresh_scope() and desk.fence.exclusive
    assert desk.input_in_scope(None, 201)
    assert not desk.input_in_scope((500, 300), 201)
    assert desk.input_capabilities()["focus_mode"] == "exclusive"
    monkeypatch.setattr(scoped.gui, "GetForegroundWindow", lambda: ROOT.hwnd)
    desk._guard(ROOT.hwnd, None, None)
    allowed[0] = False
    with pytest.raises(TouchInterrupted, match="autorização"):
        desk._guard(ROOT.hwnd, None, None)
    assert desk.refresh_scope() and not desk.fence.exclusive
    with pytest.raises(TouchInterrupted):
        desk._guard(ROOT.hwnd, None, None)
    allowed[0] = True
    assert desk.refresh_scope()
    scoped.show_popup()
    assert desk.refresh_scope() and not desk.fence.exclusive


def test_two_exclusive_clicks_in_one_window_with_simulated_focus_handoff(scoped, monkeypatch):
    from bemtevi.core import browser_cdp, focus, focus_mode
    from bemtevi.core.hooks import InputMonitor

    desk = scoped.desk
    monitor = InputMonitor()
    monitor.hooked = True
    monitor.scope_fn = desk.input_in_scope
    current = [201]
    clicks = []
    monkeypatch.setattr(scoped.gui, "GetForegroundWindow", lambda: current[0])
    monkeypatch.setattr(focus, "window_pid", lambda h: 42 if h == ROOT.hwnd else 20)
    monkeypatch.setattr(focus_mode, "matches", lambda *a: True)
    monkeypatch.setattr(background, "_is_chromium_window", lambda h: h == ROOT.hwnd)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(browser_cdp, "_renderer_rect", lambda h: (-1480, 160, -720, 670))
    monkeypatch.setattr(background, "_mouse_target", lambda h, x, y: (h, 123))
    monkeypatch.setattr(background, "_post", lambda *a: pytest.fail("Unexpected retry"))

    def send(hwnd, message, flags, where, *args):
        assert hwnd == ROOT.hwnd
        if message == background.WM_LBUTTONDOWN:
            clicks.append(hwnd)
            current[0] = hwnd
        return True

    monkeypatch.setattr(background, "_sendmsg", send)
    desk.fence = focus.FocusFence(desk.bind, monitor)
    desk.fence.worker = object()
    desk.fence.available = True
    assert desk.refresh_scope() and desk._exclusive()
    for x in [-1200, -1020]:
        assert desk.click_background(ROOT.hwnd, x, 300)[0]
    assert clicks == [ROOT.hwnd, ROOT.hwnd]
    assert current[0] == ROOT.hwnd and not desk.fence.notice
    with pytest.raises(TargetUnavailable, match="conteúdo"):
        desk.click_background(ROOT.hwnd, -1200, 120)
    monitor._on_key(0x41, True, False, False)
    with pytest.raises(TouchInterrupted, match="Teclado"):
        desk.click_background(ROOT.hwnd, -1100, 360)
    assert len(clicks) == 2
