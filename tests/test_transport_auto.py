"""Automatic independent transport selection and pre-dispatch routing."""

import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from bemtevi.core import background, browser_cdp, uia, winapi, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.types import ElementInfo, WindowInfo
from bemtevi.core.workspace import Binding, WorkspaceDesktop

WINDOW = WindowInfo(21, "Managed page", "msedge.exe", "Chrome_WidgetWin_1", (100, 100, 800, 700))
MONITOR = (0, 0, 1920, 1080)


@pytest.fixture
def target(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    monkeypatch.setattr(workspace, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(workspace, "workspace_windows", lambda: [WINDOW])
    monkeypatch.setattr(workspace, "window_pid", lambda hwnd: 42)
    monkeypatch.setattr(workspace, "_monitor", lambda hwnd: (MONITOR, MONITOR))
    monkeypatch.setattr(workspace, "_window_thread", lambda hwnd: 401)
    monkeypatch.setattr(workspace, "_process_created", lambda pid: 100)
    monkeypatch.setattr(workspace, "_display_stamp", lambda hwnd: (1, 96))
    monkeypatch.setattr(workspace, "separate_desktop", lambda hwnd: False)
    monkeypatch.setattr(workspace, "FocusFence", lambda *a: Mock())
    monkeypatch.setattr(workspace, "WorkspacePointer", Mock)
    monkeypatch.setattr(workspace, "WindowsTouch", lambda **kw: Mock())
    return Mock()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows bound input")
@pytest.mark.parametrize("requested,managed,expected", [("auto", True, "cdp"), ("auto", False, "messages"),
                                                         ("messages", True, "messages")])
def test_transport_routes_only_registered_browser(monkeypatch, target, requested, managed, expected):
    registry = Mock(return_value=target if managed else None)
    monkeypatch.setattr(browser_cdp, "try_connect", registry)
    desktop = WorkspaceDesktop("hwnd:21:pid:42", transport=requested)
    assert desktop.transport == expected
    if requested == "auto":
        assert registry.call_args.args[1:] == (21, 42)
    else:
        registry.assert_not_called()
    assert desktop.browser is (target if expected == "cdp" else None)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows bound input")
def test_explicit_cdp_rejects_unregistered_window(monkeypatch, target):
    monkeypatch.setattr(browser_cdp, "try_connect", lambda *args: None)
    with pytest.raises(TargetUnavailable):
        WorkspaceDesktop("hwnd:21:pid:42", transport="cdp")


def routed_workspace(browser):
    desktop = object.__new__(WorkspaceDesktop)
    desktop.browser = browser
    desktop.browser_keyboard = None
    desktop._capture_route_lock = threading.Lock()
    desktop.requested_transport = "auto"
    desktop.transport = "cdp" if browser else "messages"
    desktop.bind = Binding(21, 42, WINDOW.process, WINDOW.class_name, MONITOR, MONITOR)
    desktop._rect = WINDOW.rect
    desktop.fence = None
    desktop._calc = False
    desktop._guard = Mock()
    desktop.show_cursor = Mock()
    return desktop


def test_advertised_capabilities_keep_unsupported_native_drag_unavailable():
    desktop = routed_workspace(None)
    desktop._native_drag_limited = True
    assert desktop.input_capabilities() == {
        "transport": "messages", "coordinate_input": "accessibility_or_messages",
        "continuous_path": "unavailable", "physical_pointer_independent": True,
    }
    desktop._native_drag_limited = False
    assert desktop.input_capabilities()["continuous_path"] == "window_messages"
    assert routed_workspace(Mock()).input_capabilities()["continuous_path"] == "page_cdp"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows bound input")
def test_auto_selects_only_a_verified_managed_blender(monkeypatch, target):
    from bemtevi.core import blender_events

    monkeypatch.setattr(browser_cdp, "try_connect", lambda *args: None)
    monkeypatch.setattr(blender_events, "try_connect", lambda *args: target)
    desktop = WorkspaceDesktop("hwnd:21:pid:42", transport="auto")
    assert desktop.transport == "blender" and desktop.blender is target
    assert desktop.input_capabilities()["continuous_path"] == "blender_events"
    monkeypatch.setattr(blender_events, "try_connect", lambda *args: None)
    assert WorkspaceDesktop("hwnd:21:pid:42", transport="auto").transport == "messages"
    with pytest.raises(TargetUnavailable):
        WorkspaceDesktop("hwnd:21:pid:42", transport="blender")


def test_managed_blender_routes_input_and_never_falls_back_on_uncertain_delivery(monkeypatch):
    blender = Mock()
    blender.native_viewport_rect.return_value = (110, 125, 790, 690)
    blender.click.return_value = True, "Blender event receipt"
    blender.press.return_value = True, "Blender event receipt"
    blender.type_text.return_value = True, "Blender event receipt"
    blender.stroke.return_value = True, "Blender path receipt"
    desktop = routed_workspace(None)
    desktop.blender, desktop.transport = blender, "blender"
    messages = Mock(side_effect=AssertionError("Unexpected physical/message fallback"))
    monkeypatch.setattr(background, "click_background", messages)
    monkeypatch.setattr(background, "press_background", messages)
    monkeypatch.setattr(background, "drag_background", messages)
    assert desktop.click_background(21, 200, 220)[0]
    assert desktop.press_background(21, "numpad1")[0]
    assert desktop.type_background(21, "0.5")[0]
    assert desktop.stroke(21, [(200, 220), (250, 240)])[0]
    blender.click.side_effect = TargetUnavailable("cooperative receipt uncertain")
    with pytest.raises(TargetUnavailable):
        desktop.click_background(21, 200, 220)
    with pytest.raises(TargetUnavailable):
        desktop.drag_background(21, 105, 110, 106, 111)
    messages.assert_not_called()


def test_cdp_failure_never_replays_with_messages(monkeypatch):
    browser = Mock()
    browser.native_viewport_rect.return_value = (110, 150, 790, 690)
    browser.click.side_effect = TargetUnavailable("delivery uncertain")
    desktop = routed_workspace(browser)
    fallback = Mock(return_value=(True, "unexpected"))
    monkeypatch.setattr(background, "click_background", fallback)
    with pytest.raises(TargetUnavailable, match="delivery uncertain"):
        desktop.click_background(21, 120, 180)
    fallback.assert_not_called()
    browser.click.assert_called_once()


def test_mixed_browser_chrome_path_is_refused(monkeypatch):
    browser = Mock()
    browser.native_viewport_rect.return_value = (110, 150, 790, 690)
    desktop = routed_workspace(browser)
    fallback = Mock()
    monkeypatch.setattr(background, "drag_background", fallback)
    with pytest.raises(TargetUnavailable, match="limite"):
        desktop.stroke(21, [(120, 120), (120, 200)])
    browser.stroke.assert_not_called()
    fallback.assert_not_called()


def test_same_monitor_operator_scope_is_the_bound_window(monkeypatch):
    desktop = routed_workspace(None)
    hit = {"hwnd": 21}
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(GA_ROOT=2))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(WindowFromPoint=lambda p: hit["hwnd"],
                                                               GetAncestor=lambda h, kind: h))
    assert not desktop.input_in_scope((900, 200), 77)
    assert desktop.input_in_scope((300, 300), 21)
    hit["hwnd"] = 77  # an unrelated window covers this point
    assert not desktop.input_in_scope((300, 300), 77)
    assert desktop.input_in_scope(None, 21)


def test_auto_uses_exact_uia_control_and_never_replays_after_uncertainty(monkeypatch):
    desktop = routed_workspace(None)
    element = SimpleNamespace(runtime_id="3.7", role="ButtonControl")
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target", lambda *a: False)
    pattern = Mock(return_value="Invoke")
    messages = Mock(return_value=(True, "unexpected"))
    monkeypatch.setattr(background, "click_bound_element", pattern)
    monkeypatch.setattr(background, "click_background", messages)
    assert desktop.click_background(21, 200, 220, element=element) == (True, "UIA Invoke")
    messages.assert_not_called()
    pattern.side_effect = TargetUnavailable("UIA delivery uncertain")
    with pytest.raises(TargetUnavailable):
        desktop.click_background(21, 200, 220, element=element)
    messages.assert_not_called()


def test_auto_prefers_visible_message_for_verified_reference(monkeypatch):
    desktop = routed_workspace(None)
    element = SimpleNamespace(runtime_id="3.7", role="ButtonControl")
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target", lambda *a: True)
    pattern = Mock()
    messages = Mock(return_value=(True, "SendMessage mouse"))
    monkeypatch.setattr(background, "click_bound_element", pattern)
    monkeypatch.setattr(background, "click_background", messages)
    assert desktop.click_background(21, 200, 220, element=element) == (True, "SendMessage mouse")
    pattern.assert_not_called()
    messages.assert_called_once()


def test_accessible_pattern_uses_verified_control_not_global_hit_test(monkeypatch):
    element = ElementInfo(1, "ButtonControl", "Example", (200, 210, 260, 250), runtime_id="3.7")
    control = SimpleNamespace(ProcessId=42, IsEnabled=True, IsPassword=False, Name="Example",
                              ControlTypeName="ButtonControl", AutomationId="", GetRuntimeId=lambda: "3.7",
                              BoundingRectangle=SimpleNamespace(left=200, top=210, right=260, bottom=250))
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(winapi, "window_pid", lambda hwnd: 42)
    monkeypatch.setattr(background, "_uia_find", lambda hwnd, rid: control)
    monkeypatch.setattr(background, "_point_on_window", lambda *a: pytest.fail("global hit test"))
    invoke = Mock(return_value="Invoke")
    monkeypatch.setattr(background, "_uia_click", invoke)
    assert uia.validate_scoped_element(21, element)
    assert background.click_bound_element(21, element, *element.center) == "Invoke"
    control.Name = "Changed"
    assert not uia.validate_scoped_element(21, element)
    with pytest.raises(TargetUnavailable):
        background.click_bound_element(21, element, *element.center)
    invoke.assert_called_once()


def test_managed_browser_prefers_window_capture_and_keeps_frame_source(monkeypatch):
    browser = Mock()
    desktop = routed_workspace(browser)
    desktop._window = lambda: WINDOW
    capture = Mock(return_value=Image.new("RGB", (700, 600), "red"))
    monkeypatch.setattr(workspace, "window_pixels", capture)
    with desktop.capture_pixels(21, WINDOW.rect) as image:
        assert image.getpixel((0, 0)) == (255, 0, 0)
    assert desktop.capture_route == "window"
    browser.capture_with_rect.assert_not_called()
    capture.side_effect = TargetUnavailable("capture unavailable")
    with pytest.raises(TargetUnavailable):
        desktop.capture_pixels(21, WINDOW.rect)
    browser.capture_with_rect.assert_not_called()


def test_browser_content_capture_is_a_stable_pre_observation_fallback(monkeypatch):
    browser = Mock()
    browser.capture_with_rect.side_effect = lambda: (Image.new("RGB", (680, 540), "red"), (110, 150, 790, 690))
    desktop = routed_workspace(browser)
    desktop._window = lambda: WINDOW
    native = Mock(side_effect=TargetUnavailable("capture unavailable"))
    monkeypatch.setattr(workspace, "window_pixels", native)
    with desktop.capture_pixels(21, WINDOW.rect) as image:
        assert image.size == (700, 600) and image.getpixel((10, 50)) == (255, 0, 0)
        assert image.getpixel((0, 0)) != (255, 0, 0)
    assert desktop.capture_route == "cdp-page"
    with desktop.capture_pixels(21, WINDOW.rect):
        pass
    native.assert_called_once()
