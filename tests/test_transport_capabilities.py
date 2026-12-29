from __future__ import annotations

import pytest

from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.transport_capabilities import input_capabilities, select_transport, winui_drag_limited


@pytest.mark.parametrize(("cdp", "blender", "expected"), [
    (False, False, "messages"),
    (True, False, "cdp"),
    (False, True, "blender"),
])
def test_auto_selects_only_verified_window_endpoint(cdp, blender, expected):
    assert select_transport("auto", cdp_verified=cdp, blender_verified=blender,
                            allow_global_touch=True) == expected


@pytest.mark.parametrize("requested", ["cdp", "blender"])
def test_explicit_cooperative_route_needs_its_own_proof(requested):
    kwargs = {"cdp_verified": requested != "cdp", "blender_verified": requested != "blender"}
    with pytest.raises(TargetUnavailable):
        select_transport(requested, **kwargs)
    kwargs = {"cdp_verified": requested == "cdp", "blender_verified": requested == "blender"}
    assert select_transport(requested, **kwargs) == requested


def test_ambiguous_endpoints_and_truthy_unverified_values_fail_closed():
    with pytest.raises(TargetUnavailable, match="Multiple"):
        select_transport("auto", cdp_verified=True, blender_verified=True)
    assert select_transport("auto", cdp_verified="registered", blender_verified=1) == "messages"


def test_explicit_messages_and_touch_preserve_local_authorization():
    assert select_transport("messages", cdp_verified=True, blender_verified=True) == "messages"
    assert select_transport("auto", allow_global_touch=True) == "messages"
    with pytest.raises(ValueError, match="explicit legacy local session"):
        select_transport("touch", allow_global_touch=False)
    with pytest.raises(ValueError):
        select_transport("touch", allow_global_touch="true")
    assert select_transport("touch", allow_global_touch=True) == "touch"
    with pytest.raises(ValueError):
        select_transport("pen")


@pytest.mark.parametrize(("root", "children", "limited"), [
    ("MSPaintApp", (), True),
    ("WinUIDesktopWin32WindowClass", (), True),
    ("MyGenericHost", ("Microsoft.UI.Content.DesktopChildSiteBridge",), True),
    ("MyGenericHost", ("microsoft.ui.content.desktopchildsitebridge.123",), True),
    ("GHOST_WindowClass", (), False),
    ("Chrome_WidgetWin_1", (), False),
    ("MSPaintFrame", (), True),
    ("HwndWrapper[Example]", (), False),
])
def test_winui_content_classification_does_not_assert_cooperative_route(root, children, limited):
    assert winui_drag_limited(root, children) is limited
    assert select_transport("auto") == "messages"
    caps = input_capabilities("messages", native_drag_limited=limited)
    assert caps["coordinate_input"] == "accessibility_or_messages"
    assert caps["continuous_path"] == ("unavailable" if limited else "window_messages")


@pytest.mark.parametrize(("route", "coordinate", "path", "independent"), [
    ("messages", "accessibility_or_messages", "window_messages", True),
    ("cdp", "page_cdp_or_window", "page_cdp", True),
    ("blender", "blender_events", "blender_events", True),
    ("touch", "legacy_touch", "legacy_touch", False),
])
def test_metadata_preserves_legacy_and_cooperative_routes(route, coordinate, path, independent):
    assert input_capabilities(route) == {"transport": route, "coordinate_input": coordinate,
                                        "continuous_path": path, "physical_pointer_independent": independent}
    with pytest.raises(ValueError):
        input_capabilities("auto")
