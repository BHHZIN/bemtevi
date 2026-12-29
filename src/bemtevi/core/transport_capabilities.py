"""Independent input routes selected before dispatch, from verified bindings.

These values describe what the selected route can deliver, rather than
whether the receiving application has applied a particular input. A caller
must validate a cooperative endpoint against its approved window and session
before setting its verification flag. Window/application names alone confer
no authority to attach.
"""

from __future__ import annotations

from collections.abc import Iterable

from .affinity import TargetUnavailable

ROUTES = frozenset({"messages", "cdp", "blender", "touch"})


def select_transport(requested: str, *, cdp_verified: bool = False,
                     blender_verified: bool = False, allow_global_touch: bool = False) -> str:
    """Resolve a locally authorized route before performing any input.

    Automatic mode can choose exactly one verified cooperative transport or
    the ordinary window route. An explicitly requested route needs its own
    proof. Delivery failures after selection must be surfaced by the caller;
    this selector is not a retry or physical-input fallback mechanism.
    """
    if requested not in ROUTES and requested != "auto":
        raise ValueError("Unknown workspace transport.")
    if requested == "touch":
        if allow_global_touch is not True:
            raise ValueError("Global touch requires an explicit legacy local session; protected input uses messages.")
        return "touch"
    if requested == "messages":
        return "messages"

    verified = [name for name, proof in (("cdp", cdp_verified), ("blender", blender_verified)) if proof is True]
    if len(verified) > 1:
        raise TargetUnavailable("Multiple cooperative endpoints claimed the same window; observe or bind it again.")
    if requested != "auto":
        if requested not in verified:
            raise TargetUnavailable(f"The locally managed {requested} endpoint could not be verified for this window.")
        return requested
    return verified[0] if verified else "messages"


def winui_drag_limited(root_class: str, child_classes: Iterable[str] = ()) -> bool:
    """Recognize known message-drag limitations, not cooperative endpoints.

    Paint/WinUI content rejects or silently drops message-based canvas drags.
    The compositor site can also be embedded by a differently named native
    application. Classification does not disable its accessible controls.
    """
    root = root_class.casefold()
    return (root.startswith("mspaint") or root == "winuidesktopwin32windowclass"
            or any(name.casefold().startswith("microsoft.ui.content.desktopchildsitebridge")
                   for name in child_classes))


def input_capabilities(transport: str, *, native_drag_limited: bool = False) -> dict[str, str | bool]:
    """Stable agent metadata for an already selected independent route."""
    if transport not in ROUTES:
        raise ValueError("Capabilities require a resolved workspace transport.")
    if transport == "cdp":
        coordinates, path = "page_cdp_or_window", "page_cdp"
    elif transport == "blender":
        coordinates = path = "blender_events"
    elif transport == "touch":
        coordinates = path = "legacy_touch"
    else:
        coordinates = "accessibility_or_messages"
        path = "unavailable" if native_drag_limited else "window_messages"
    return {"transport": transport, "coordinate_input": coordinates, "continuous_path": path,
            "physical_pointer_independent": transport != "touch"}
