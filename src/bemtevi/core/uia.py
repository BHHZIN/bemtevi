"""UI Automation element tree (compact, budgeted) for the foreground window."""

from __future__ import annotations

import time

from .native import get_native
from .types import ElementInfo
from .winapi import IS_WINDOWS, foreground_hwnd


class TypingBlocked(Exception):
    """Terminal refusal. No field data may be included in this exception."""

    def __init__(self, *, password: bool = True):
        super().__init__()
        self.password = password


def runtime_key(value) -> str:
    """The native backend serializes IDs as dotted integers, Python as a list."""
    return str(value).strip("[]() ").replace(" ", "").replace(",", ".")


def check_typing_control(control, expected: ElementInfo | None = None) -> None:
    """Read metadata only. UIA providers may omit individual properties."""
    try:
        password = bool(control.IsPassword)
    except Exception:
        password = False
    if password:
        raise TypingBlocked()
    if expected is not None and expected.runtime_id:
        try:
            rid = runtime_key(control.GetRuntimeId())
            role = control.ControlTypeName
        except Exception:
            return
        if rid and role in ("EditControl", "DocumentControl") and rid != runtime_key(expected.runtime_id):
            raise TypingBlocked(password=False)


def check_typing_focus(hwnd: int, child: int, expected: ElementInfo | None = None) -> None:
    """Check the target window only, without activating it or reading any value."""
    if not IS_WINDOWS or not hwnd:
        return
    if child:
        try:
            import win32gui

            edit = win32gui.GetClassName(child).lower().startswith(("edit", "richedit"))
            # GWL_STYLE / ES_PASSWORD on native Win32 edit controls.
            protected = edit and bool(win32gui.GetWindowLong(child, -16) & 0x20)
        except Exception:
            protected = False
        if protected:
            raise TypingBlocked()
    try:
        import uiautomation as auto

        if foreground_hwnd() == hwnd:
            control = auto.GetFocusedControl()
            if foreground_hwnd() != hwnd:
                return
        elif child:
            control = auto.ControlFromHandle(child)
        else:
            return
    except Exception:
        return
    if control is not None:
        check_typing_control(control, expected)


def _native_core():
    try:
        return get_native()
    except Exception:
        return None


def _elements_from_native(raw: list[dict]) -> list[ElementInfo]:
    out: list[ElementInfo] = []
    for e in raw:
        try:
            r = e.get("rect") or (0, 0, 0, 0)
            out.append(
                ElementInfo(
                    id=int(e.get("id", len(out) + 1)),
                    role=str(e.get("role", "")),
                    name=str(e.get("name", "")),
                    rect=(int(r[0]), int(r[1]), int(r[2]), int(r[3])),
                    focused=bool(e.get("focused", False)),
                    password=bool(e.get("password", False)),
                    enabled=bool(e.get("enabled", True)),
                    automation_id=str(e.get("automation_id", "")),
                    runtime_id=str(e.get("runtime_id", "")),
                    depth=int(e.get("depth", 0)),
                )
            )
        except Exception:
            continue
    return out


UIA_BUDGET_S = 1.1
MAX_DEPTH = 8

_CTRL_TYPES_WITHOUT_NAME_OK = {
    "EditControl",
    "ButtonControl",
    "CheckBoxControl",
    "ComboBoxControl",
    "RadioButtonControl",
    "ListItemControl",
    "MenuItemControl",
    "TabItemControl",
    "HyperlinkControl",
    "DocumentControl",
    "TextControl",
    "SpinnerControl",
    "SliderControl",
    "TreeItemControl",
    "DataItemControl",
    "SplitButtonControl",
    "ImageControl",
}


def _rect_tuple(ctrl) -> tuple[int, int, int, int] | None:
    try:
        r = ctrl.BoundingRectangle
        l, t, rr, b = int(r.left), int(r.top), int(r.right), int(r.bottom)
        if rr - l < 2 or b - t < 2:
            return None
        return (l, t, rr, b)
    except Exception:
        return None


def enumerate_window_elements(
    hwnd: int,
    *,
    max_elements: int = 140,
    budget_s: float = UIA_BUDGET_S,
    max_depth: int = MAX_DEPTH,
) -> list[ElementInfo]:
    """Breadth-ish DFS over the UIA tree of a top-level window, with a time budget."""
    if not IS_WINDOWS or not hwnd:
        return []
    core = _native_core()
    if core is not None:
        try:
            raw = core.uia(
                int(hwnd),
                max_elements=int(max_elements),
                budget_ms=int(budget_s * 1000),
                max_depth=int(max_depth),
            )
            return _elements_from_native(raw)
        except Exception:
            pass
    try:
        import uiautomation as auto
    except Exception:
        return []
    auto.SetGlobalSearchTimeout(0.5)

    t0 = time.perf_counter()
    deadline = t0 + budget_s
    out: list[ElementInfo] = []
    try:
        root = auto.ControlFromHandle(hwnd)
        if root is None:
            return []
    except Exception:
        return []

    focus_rid: str | None = None
    try:
        fc = auto.GetFocusedControl()
        if fc is not None:
            focus_rid = str(fc.GetRuntimeId())
    except Exception:
        focus_rid = None

    seen_rids: set[str] = set()
    next_id = 1
    stack: list[tuple[object, int]] = [(root, 0)]
    while stack and len(out) < max_elements and time.perf_counter() < deadline:
        ctrl, depth = stack.pop()
        rid = ""
        try:
            rid = str(ctrl.GetRuntimeId())
        except Exception:
            rid = ""
        # Expand children first (pre-order: push reversed).
        if depth < max_depth and time.perf_counter() < deadline and len(out) + len(stack) < max_elements * 3:
            try:
                kids = ctrl.GetChildren()
            except Exception:
                kids = []
            for kid in reversed(kids):
                stack.append((kid, depth + 1))
        if rid and rid in seen_rids:
            continue
        rect = _rect_tuple(ctrl)
        if rect is None:
            continue
        try:
            if ctrl.IsOffscreen:
                continue
        except Exception:
            pass
        role = ""
        name = ""
        try:
            role = ctrl.ControlTypeName or ""
            name = (ctrl.Name or "").strip().replace("\r", " ").replace("\n", " ")[:120]
        except Exception:
            pass
        if not name and role and role not in _CTRL_TYPES_WITHOUT_NAME_OK and depth > 0:
            # keep unnamed structural containers only near the top? Skip unnamed leaves except edits.
            if role not in ("EditControl", "DocumentControl"):
                continue
        try:
            password = bool(ctrl.IsPassword)
        except Exception:
            password = False
        try:
            enabled = bool(ctrl.IsEnabled)
        except Exception:
            enabled = True
        try:
            aid = (ctrl.AutomationId or "")[:60]
        except Exception:
            aid = ""
        if rid:
            seen_rids.add(rid)
        out.append(
            ElementInfo(
                id=next_id,
                role=role,
                name=name,
                rect=rect,
                focused=bool(focus_rid and rid == focus_rid),
                password=password,
                enabled=enabled,
                automation_id=aid,
                runtime_id=rid,
                depth=depth,
            )
        )
        next_id += 1
    return out


def _cached_elements(array, role_names, limit):
    """Project one UIA snapshot only. Never request Value or Text patterns."""
    out = []
    seen = set()
    for i in range(min(array.Length, max(128, limit * 12))):
        if len(out) >= limit:
            break
        get = array.GetElement(i).GetCachedPropertyValue
        if get(30022):  # IsOffscreen
            continue
        rect = get(30001)
        if not rect or len(rect) != 4:
            continue
        x, y, w, h = rect
        if w < 2 or h < 2:
            continue
        role = role_names.get(get(30003), "")
        protected = bool(get(30019))
        name = "" if protected else (get(30005) or "").strip().replace("\n", " ").replace("\r", " ")[:120]
        if not name and role not in _CTRL_TYPES_WITHOUT_NAME_OK:
            continue
        rid = runtime_key(get(30000) or "")
        if rid and rid in seen:
            continue
        seen.add(rid)
        out.append(
            ElementInfo(
                id=len(out) + 1,
                role=role,
                name=name,
                rect=(round(x), round(y), round(x + w), round(y + h)),
                password=protected,
                focused=bool(get(30008)),
                enabled=bool(get(30010)),
                runtime_id=rid,
                automation_id=(get(30011) or "")[:60],
                depth=0 if i == 0 else 1,
            )
        )
    return out


def enumerate_bound_elements(hwnd: int, *, max_elements: int = 120):
    """Gather the window's properties in a single call instead of a round trip per field."""
    if IS_WINDOWS and hwnd:
        try:
            import uiautomation as auto
            from uiautomation.uiautomation import _AutomationClient

            uia = _AutomationClient.instance().IUIAutomation
            request = uia.CreateCacheRequest()
            for prop in (30000, 30001, 30003, 30005, 30008, 30010, 30011, 30019, 30022):
                request.AddProperty(prop)
            element = auto.ControlFromHandle(hwnd).Element
            snapshot = element.FindAllBuildCache(7, uia.CreateTrueCondition(), request)
            elements = _cached_elements(snapshot, auto.ControlTypeNames, max_elements)
            if elements:
                return elements
        except Exception:  # Some COM providers do not implement BuildCache.
            pass
    return enumerate_window_elements(hwnd, max_elements=max_elements)


def same_target(previous: ElementInfo, live: ElementInfo) -> bool:
    """A stable UIA identifier alone is insufficient after scrolling or relayout."""
    if previous.role != live.role or previous.name != live.name or not live.enabled:
        return False
    if (
        previous.password != live.password
        or previous.automation_id != live.automation_id
        or runtime_key(previous.runtime_id) != runtime_key(live.runtime_id)
    ):
        return False
    x, y = previous.center
    l, t, r, b = live.rect
    return (
        l <= x < r
        and t <= y < b
        and max(abs(a - b) for a, b in zip(previous.rect, live.rect, strict=True)) <= 2
    )


def validate_bound_element(hwnd: int, el: ElementInfo) -> bool:
    """Verify the control hit at the original point, including small text children."""
    if not IS_WINDOWS or not hwnd or not el.enabled:
        return False
    try:
        import uiautomation as auto

        from .background import _point_on_window
        from .winapi import window_pid

        if not _point_on_window(hwnd, *el.center):
            return False
        expected_pid = window_pid(hwnd)
        c = auto.ControlFromPoint(*el.center)
        for _ in range(5):
            if not c or not expected_pid or int(c.ProcessId) != expected_pid:
                break
            if runtime_key(c.GetRuntimeId()) == runtime_key(el.runtime_id):
                rect = _rect_tuple(c)
                if not rect:
                    return False
                live = ElementInfo(
                    id=el.id,
                    name=(c.Name or "").strip().replace("\n", " ").replace("\r", " ")[:120],
                    role=c.ControlTypeName,
                    rect=rect,
                    runtime_id=el.runtime_id,
                    enabled=bool(c.IsEnabled),
                    password=bool(c.IsPassword),
                    automation_id=(c.AutomationId or "")[:60],
                )
                return same_target(el, live) and _point_on_window(hwnd, *el.center)
            c = c.GetParentControl()
    except Exception:
        return False
    return False


def validate_element(hwnd: int, el: ElementInfo, *, budget_s: float = 0.7) -> bool:
    """True when an element with the same role/name and ~same rect still exists in hwnd."""
    if not IS_WINDOWS or not hwnd:
        return False
    core = _native_core()
    if core is not None:
        try:
            return bool(
                core.validate(
                    int(hwnd),
                    {
                        "role": el.role,
                        "name": el.name,
                        "runtime_id": el.runtime_id,
                        "rect": list(el.rect),
                    },
                    budget_ms=int(budget_s * 1000),
                )
            )
        except Exception:
            pass
    try:
        current = enumerate_window_elements(hwnd, max_elements=220, budget_s=budget_s)
    except Exception:
        return False
    rl, rt, rr, rb = el.rect
    rw, rh = max(1, rr - rl), max(1, rb - rt)
    for cur in current:
        if cur.runtime_id and el.runtime_id and cur.runtime_id == el.runtime_id:
            return True
        if cur.role == el.role and cur.name == el.name:
            l, t, r, b = cur.rect
            # Centers close (within 25% of size) → same element moved a bit.
            if (
                abs((l + r) / 2 - (rl + rr) / 2) <= rw * 0.35
                and abs((t + b) / 2 - (rt + rb) / 2) <= rh * 0.35
            ):
                return True
    return False
