"""Verify the dispatch boundary without touching desktop state."""

from unittest.mock import Mock

import pytest

from bemtevi.core import background, uia, workspace
from bemtevi.core.types import ElementInfo


def item(**changes):
    return ElementInfo(**dict(dict(id=1, role="ListItemControl", name="Item", rect=(10, 10, 110, 35),
                                  runtime_id="3.7", selected=False), **changes))


def test_cached_control_state_is_discrete_and_never_reads_passwords():
    props = {30041: True, 30086: 2, 30036: True, 30079: False}
    assert uia._cached_states(props.get, False) == {"toggle_state": 2, "selected": False}
    assert uia._cached_states(Mock(side_effect=AssertionError), True) == {}
    assert uia._cached_states(lambda key: False, False) == {}
    props.update({30086: 42, 30079: 0})
    assert uia._cached_states(props.get, False) == {}


@pytest.mark.parametrize("attrs", [
    {"enabled": False}, {"password": True}, {"role": "ButtonControl"}, {"runtime_id": ""}, {"selected": None},
])
def test_uncertain_state_does_not_opt_into_selection(attrs):
    assert background.state_pattern(item(**attrs)) is None


@pytest.fixture
def route(monkeypatch):
    control = Mock()
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "scoped_control", lambda hwnd, element: control)
    monkeypatch.setattr(workspace.WindowsDesktop, "point_on_target", lambda *args: True)
    messages = Mock(return_value=(True, "message"))
    monkeypatch.setattr(background, "click_background", messages)
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk.bind = Mock(hwnd=42, pid=11)
    desk._rect, desk._guard = (0, 0, 200, 200), Mock(return_value=None)
    desk.requested_transport, desk.transport = "auto", "messages"
    desk.fence = desk.blender = desk.browser = None
    desk._office = desk._calc = False
    return desk, control, messages


def test_selection_does_not_open_a_file(route):
    desk, control, messages = route
    assert desk.click_background(42, 20, 25, element=item()) == (True, "UIA SelectionItem")
    control.GetSelectionItemPattern().Select.assert_called_once_with(waitTime=0)
    control.GetInvokePattern.assert_not_called()
    messages.assert_not_called()


@pytest.mark.parametrize("result", [False, TimeoutError()])
def test_selection_uncertainty_is_terminal(route, result):
    desk, control, messages = route
    control.GetSelectionItemPattern().Select.side_effect = [result]
    with pytest.raises((RuntimeError, TimeoutError)):
        desk.click_background(42, 20, 25, element=item())
    messages.assert_not_called()
    control.GetInvokePattern.assert_not_called()


def test_unsupported_selection_falls_back_only_before_input(route):
    desk, control, messages = route
    control.GetSelectionItemPattern.return_value = None
    assert desk.click_background(42, 20, 25, element=item()) == (True, "message")
    messages.assert_called_once()
    control.GetInvokePattern.assert_not_called()


def test_visible_checkbox_does_not_require_slow_accessibility_invoke(route):
    desk, control, messages = route
    box = item(role="CheckBoxControl", selected=None, toggle_state=1)
    assert desk.click_background(42, 20, 25, element=box) == (True, "message")
    messages.assert_called_once()
    control.GetTogglePattern.assert_not_called()
