from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.core import background, uia, winapi, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.types import ElementInfo

HWND = 42
RECT = (10, 10, 110, 110)
CONTROL = ElementInfo(1, "ButtonControl", "Sample button", (30, 30, 60, 50), runtime_id="3.7")


@pytest.fixture
def shared(monkeypatch):
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_is_chromium_window", lambda hwnd: hwnd == HWND)
    monkeypatch.setattr(workspace, "separate_desktop", lambda hwnd: False)
    for name in ("_sendmsg", "_post", "_mouse_target", "_uia_click_or_ancestor"):
        monkeypatch.setattr(background, name, Mock(side_effect=AssertionError("Unsafe dispatch")))
    monkeypatch.setattr(winapi, "window_pid", lambda hwnd: 100)
    # Never ask the real desktop about the synthetic handle.
    monkeypatch.setattr(uia, "_cached_control", lambda hwnd, el: None)
    return monkeypatch


def web_control(monkeypatch, *, label=CONTROL.name, role=CONTROL.role, document=True, enabled=True,
                offscreen=False, pid=100):
    action = Mock(return_value=True)
    parent = SimpleNamespace(ControlTypeName="DocumentControl" if document else "WindowControl")
    live = SimpleNamespace(
        ProcessId=pid, IsEnabled=enabled, IsPassword=False, IsOffscreen=offscreen, Name=label,
        ControlTypeName=role, AutomationId="", GetRuntimeId=lambda: [3, 7],
        BoundingRectangle=SimpleNamespace(left=30, top=30, right=60, bottom=50),
        GetParentControl=lambda: parent,
        GetInvokePattern=lambda: SimpleNamespace(Invoke=action),
    )
    monkeypatch.setattr(background, "_uia_find", lambda *args: live)
    return action


def desktop():
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk.fence = None
    desk.bind = SimpleNamespace(hwnd=HWND, monitor=RECT)
    desk._rect = RECT
    desk._guard = Mock()
    desk._guard.return_value = False
    desk.transport = "messages"
    desk.requested_transport = "auto"
    desk.browser = None
    return desk


@pytest.mark.parametrize("button,count", [("left", 1), ("right", 1), ("left", 2), ("middle", 1)])
def test_shared_chromium_coordinate_never_sends_pointer(shared, button, count):
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        background.click_background(HWND, 40, 40, button=button, count=count)


def test_shared_chromium_drag_and_workspace_touch_refused_before_dispatch(shared):
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        background.drag_background(HWND, 30, 30, 50, 50)
    desk = desktop()
    desk.transport = "touch"
    desk._stroke = Mock(side_effect=AssertionError("Unsafe touch"))
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desk.stroke(HWND, [(30, 30), (50, 50)])
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desk.drag_background(HWND, 30, 30, 50, 50)
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desk.click_background(HWND, 40, 40)


def test_exact_web_button_dispatched_once_without_pointer(shared):
    action = web_control(shared)
    desk = desktop()
    assert desk.click_background(HWND, 40, 40, element=CONTROL) == (True, "UIA Invoke")
    action.assert_called_once_with(waitTime=0)
    assert desk.input_capabilities()["continuous_path"] == "unavailable"
    assert desk.input_capabilities()["coordinate_input"] == "accessible_control_only"


@pytest.mark.parametrize("changes", [
    {"label": "Changed"}, {"document": False}, {"enabled": False}, {"offscreen": True}, {"pid": 101},
])
def test_stale_or_nonweb_reference_is_refused(shared, changes):
    action = web_control(shared, **changes)
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desktop().click_background(HWND, 40, 40, element=CONTROL)
    action.assert_not_called()


def test_ui_action_uncertainty_is_terminal(shared):
    action = web_control(shared)
    action.return_value = False
    with pytest.raises(RuntimeError, match="uncertain"):
        desktop().click_background(HWND, 40, 40, element=CONTROL)
    action.assert_called_once_with(waitTime=0)


def test_interruption_before_a_pattern_dispatch(shared):
    action = web_control(shared)
    with pytest.raises(InterruptedError):
        background.click_chromium_control(HWND, CONTROL, 40, 40, lambda: True)
    action.assert_not_called()


def test_registered_browser_cdp_still_routes_click_and_stroke(shared):
    desk = desktop()
    browser = Mock()
    browser.native_viewport_rect.return_value = RECT
    browser.click.return_value = True, "CDP click"
    browser.stroke.return_value = True, "CDP stroke"
    desk.browser = browser
    desk.transport = "cdp"
    desk.show_cursor = Mock()
    assert desk.click_background(HWND, 40, 40) == (True, "CDP click")
    assert desk.stroke(HWND, [(30, 30), (50, 50)]) == (True, "CDP stroke")
    browser.click.assert_called_once()
    browser.stroke.assert_called_once()
    assert desk.input_capabilities()["continuous_path"] == "page_cdp"


def test_verified_detached_chromium_keeps_existing_messages(shared):
    shared.setattr(workspace, "separate_desktop", lambda hwnd: True)
    shared.setattr(background, "_mouse_target", lambda *args: (HWND, 1))
    shared.setattr(background, "_sendmsg", Mock(return_value=True))
    assert background.click_background(HWND, 40, 40, patterns=False)[0]
    assert [call.args[1] for call in background._sendmsg.call_args_list] == [
        background.WM_MOUSEMOVE, background.WM_LBUTTONDOWN, background.WM_LBUTTONUP,
    ]


def disclosure(shared, state=0):
    web_control(shared)
    control = background._uia_find(HWND, CONTROL.runtime_id)
    provider = SimpleNamespace(ExpandCollapseState=state, Expand=Mock(return_value=True),
                               Collapse=Mock(return_value=True))
    control.GetInvokePattern = Mock(return_value=None)
    control.GetExpandCollapsePattern = Mock(return_value=provider)
    # Only the window-scoped UIA cache can reach this deeply nested control.
    shared.setattr(uia, "_cached_control", Mock(return_value=control))
    shared.setattr(background, "_uia_find", Mock(side_effect=AssertionError("unexpected shallow search")))
    return control, provider


@pytest.mark.parametrize("state,expected", [(0, "Expand"), (1, "Collapse")])
def test_nested_web_disclosure_uses_exact_pattern_and_current_state(shared, state, expected):
    control, provider = disclosure(shared, state)
    assert desktop().click_background(HWND, 40, 40, element=CONTROL) == (True, "UIA " + expected)
    uia._cached_control.assert_called_once_with(HWND, CONTROL)
    control.GetInvokePattern.assert_called_once()
    getattr(provider, expected).assert_called_once_with(waitTime=0)
    (provider.Expand if state else provider.Collapse).assert_not_called()


@pytest.mark.parametrize("state", [None, True, 2, 3])
def test_ambiguous_or_leaf_disclosure_never_guesses(shared, state):
    _, provider = disclosure(shared, state)
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desktop().click_background(HWND, 40, 40, element=CONTROL)
    provider.Expand.assert_not_called()
    provider.Collapse.assert_not_called()


@pytest.mark.parametrize("mutation", ["name", "process", "offscreen", "document"])
def test_cached_web_lookup_requires_live_identity_and_web_ancestry(shared, mutation):
    control, provider = disclosure(shared)
    if mutation == "name":
        control.Name = "Other"
    elif mutation == "process":
        control.ProcessId = 400
    elif mutation == "offscreen":
        control.IsOffscreen = True
    else:
        control.GetParentControl = lambda: SimpleNamespace(ControlTypeName="WindowControl")
    with pytest.raises(TargetUnavailable, match="gerenciada"):
        desktop().click_background(HWND, 40, 40, element=CONTROL)
    provider.Expand.assert_not_called()
    provider.Collapse.assert_not_called()


def test_changed_menu_during_preflight_is_not_toggled_again(shared):
    _, provider = disclosure(shared)
    def changed():
        provider.ExpandCollapseState = 1
        return False

    with pytest.raises(TargetUnavailable, match="mudou"):
        background.click_chromium_control(HWND, CONTROL, 40, 40, changed)
    provider.Expand.assert_not_called()
    provider.Collapse.assert_not_called()


@pytest.mark.parametrize("result", [False, TimeoutError()])
def test_disclosure_uncertainty_does_not_retry(shared, result):
    _, provider = disclosure(shared)
    provider.Expand.side_effect = [result]
    with pytest.raises((RuntimeError, TimeoutError)):
        desktop().click_background(HWND, 40, 40, element=CONTROL)
    provider.Expand.assert_called_once_with(waitTime=0)
    provider.Collapse.assert_not_called()
