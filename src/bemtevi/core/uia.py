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


class FramePasswordCheck:
    """Reuse only the UIA property request during one synchronous text dispatch."""

    def __init__(self):
        self._request = None

    def checked(self, hwnd: int, *, foreground: bool) -> bool:
        try:
            from uiautomation.uiautomation import _AutomationClient

            api = _AutomationClient.instance().IUIAutomation
            if self._request is None:
                request = api.CreateCacheRequest()
                request.AddProperty(30019)
                self._request = request
            # Keep foreground semantics: the focused field can be a virtual
            # descendant of the SALFRAME. Never substitute its parent here.
            if foreground:
                field = api.GetFocusedElementBuildCache(self._request)
                if foreground_hwnd() != hwnd:
                    raise TypingBlocked(password=False)
            else:
                field = api.ElementFromHandleBuildCache(hwnd, self._request)
            protected = field.GetCachedPropertyValue(30019)
        except (InterruptedError, TypingBlocked):
            raise
        except Exception:
            return False
        if protected:
            raise TypingBlocked()
        return protected is False


def check_typing_focus(hwnd: int, child: int, expected: ElementInfo | None = None, *,
                       frame_check: FramePasswordCheck | None = None) -> None:
    """Check the target window only, without activating it or reading any value."""
    if not IS_WINDOWS or not hwnd:
        return
    if child:
        try:
            import win32gui

            class_name = win32gui.GetClassName(child).lower()
            edit = class_name.startswith(("edit", "richedit"))
            # GWL_STYLE / ES_PASSWORD on native Win32 edit controls.
            protected = edit and bool(win32gui.GetWindowLong(child, -16) & 0x20)
        except Exception:
            class_name = ""
            protected = False
        if protected:
            raise TypingBlocked()
    try:
        import uiautomation as auto

        foreground = foreground_hwnd() == hwnd
        if child and class_name == "salframe" and expected is None and frame_check is not None:
            if frame_check.checked(child, foreground=foreground):
                return
        if foreground:
            control = auto.GetFocusedControl()
            if foreground_hwnd() != hwnd:
                return
        elif child:
            control = auto.ControlFromHandle(child)
        else:
            return
    except (TypingBlocked, InterruptedError):
        raise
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


class _CachedControls(list[ElementInfo]):
    """Only a fully traversed UIA snapshot can establish selector uniqueness."""

    complete = False


def _cached_states(get, protected: bool) -> dict:
    """Read discrete states only when the provider exposes the corresponding pattern."""
    result = {}
    if protected:
        return result
    # Checking pattern availability prevents unsupported UIA defaults (0, False)
    # being interpreted as evidence of a real control state.
    for available, prop, name in ((30041, 30086, "toggle_state"), (30036, 30079, "selected"), (30028, 30070, "expanded")):
        try:
            if get(available) is not True:
                continue
            state = get(prop)
        except InterruptedError:
            raise
        except Exception:
            continue
        if name == "toggle_state" and type(state) is int and state in (0, 1, 2):
            result[name] = state
        if name == "expanded" and type(state) is int and state in (0, 1):
            result[name] = bool(state)
        if name == "selected" and type(state) is bool:
            result[name] = state
    return result


def _cached_elements(array, role_names, limit, *, location_only=False):
    """Project one UIA snapshot only. Never request Value or Text patterns."""
    out = _CachedControls()
    seen = set()
    length = array.Length
    scan_limit = max(128, limit * 12)
    for i in range(min(length, scan_limit)):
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
        if location_only:
            out.append(ElementInfo(
                # Preserve the source index so a grid can bind the exact COM element.
                id=i + 1, role=role, name=name, password=protected,
                rect=(round(x), round(y), round(x + w), round(y + h)),
            ))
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
                **_cached_states(get, protected),
            )
        )
    else:
        out.complete = length <= scan_limit
    return out


def _calc_elements(snapshot, roles, limit):
    """Keep the address pair even when long toolbars fill the observation budget."""
    from .documents import calc_location

    elements = _cached_elements(snapshot, roles, max(limit, 320))
    if len(elements) <= limit:
        return elements
    head = elements[:limit]
    if calc_location(head) is not None:
        return head
    bars = [e for e in elements if e.role == "ToolBarControl"]
    for box in elements:
        if box.role != "ComboBoxControl":
            continue
        for bar in bars:
            if calc_location([bar, box]) is None:
                continue
            # Never hide a password, focus, or root to accommodate the pair.
            keep = {e.id for e in elements if e.focused or e.password or not e.depth}
            keep.update((bar.id, box.id))
            if len(keep) > limit:
                return head
            for e in head:
                if len(keep) == limit:
                    break
                keep.add(e.id)
            out = [e for e in elements if e.id in keep]
            for i, e in enumerate(out, 1):
                e.id = i
            return out
    return head


def enumerate_bound_elements(hwnd: int, *, max_elements: int = 120, calc_retry=False):
    """Gather the window's properties in a single call instead of a round trip per field."""
    if IS_WINDOWS and hwnd:
        try:
            import uiautomation as auto
            from uiautomation.uiautomation import _AutomationClient

            uia = _AutomationClient.instance().IUIAutomation
            request = uia.CreateCacheRequest()
            for prop in (30000, 30001, 30003, 30005, 30008, 30010, 30011, 30019, 30022,
                         30028, 30036, 30041, 30070, 30079, 30086):
                request.AddProperty(prop)
            element = auto.ControlFromHandle(hwnd).Element
            condition = uia.CreateTrueCondition()
            project = _calc_elements if calc_retry else _cached_elements

            # Observations consume only cached properties; there is no need
            # for a live cross-process automation reference per returned node.
            # Some providers don't support this mode. Preserve the original
            # Full request as the fallback before using the legacy traversal.
            try:
                request.AutomationElementMode = 0  # AutomationElementMode_None
            except InterruptedError:
                raise
            except Exception:
                pass
            else:
                try:
                    elements = project(element.FindAllBuildCache(7, condition, request),
                                       auto.ControlTypeNames, max_elements)
                    if elements:
                        return elements
                except InterruptedError:
                    raise
                except Exception:
                    pass
                request.AutomationElementMode = 1  # AutomationElementMode_Full
            snapshot = element.FindAllBuildCache(7, condition, request)
            elements = project(snapshot, auto.ControlTypeNames, max_elements)
            if elements:
                return elements
        except InterruptedError:
            raise
        except Exception:  # Some COM providers do not implement BuildCache.
            pass
    return enumerate_window_elements(hwnd, max_elements=max_elements)


def _calc_snapshot(hwnd: int, *, grid=False):
    """Query both roles in the same UIA tree traversal, even if the box precedes its toolbar."""
    import uiautomation as auto
    from uiautomation.uiautomation import _AutomationClient

    uia = _AutomationClient.instance().IUIAutomation
    condition = uia.CreateOrCondition(
        uia.CreatePropertyCondition(30003, 50021),  # ControlType = ToolBar
        uia.CreatePropertyCondition(30003, 50003),  # ControlType = ComboBox
    )
    request = uia.CreateCacheRequest()
    for prop in (30001, 30003, 30005, 30019, 30022):
        request.AddProperty(prop)
    if grid:
        request.AddProperty(30008)  # HasKeyboardFocus
    root = auto.ControlFromHandle(hwnd).Element
    matches = root.FindAllBuildCache(4, condition, request)  # TreeScope_Descendants
    return matches, request, auto.ControlTypeNames


def _calc_controls(hwnd: int) -> list[ElementInfo]:
    matches, _, roles = _calc_snapshot(hwnd)
    return _cached_elements(matches, roles, 180, location_only=True)


def calc_grid_reader(hwnd: int):
    """Keep one UIA element for this synchronous batch only, never a cached address."""
    from .documents import calc_location

    def full_read():
        return read_calc_location(hwnd)

    if not IS_WINDOWS or not hwnd:
        return full_read
    try:
        matches, request, roles = _calc_snapshot(hwnd, grid=True)
        controls = _cached_elements(matches, roles, 180, location_only=True)
        bars = [e for e in controls if e.role == "ToolBarControl"]
        for candidate in controls:
            if candidate.role == "ComboBoxControl" and calc_location([*bars, candidate]) is not None:
                box = matches.GetElement(candidate.id - 1)
                rect = tuple(box.GetCachedPropertyValue(30001))
                break
        else:
            return full_read
    except InterruptedError:
        raise
    except Exception:
        return full_read

    def read():
        try:
            get = box.BuildUpdatedCache(request).GetCachedPropertyValue
            if (get(30003) != 50003 or get(30019) or get(30022) or get(30008)
                    or tuple(get(30001) or ()) != rect):
                return None
            return (get(30005) or "").strip()
        except InterruptedError:
            raise
        except Exception:
            return full_read()

    return read


def read_calc_location(hwnd: int) -> str | None:
    """An empty name signals a pending edit. Never retry it as a missing control."""
    from .documents import calc_location

    if IS_WINDOWS and hwnd:
        try:
            location = calc_location(_calc_controls(hwnd))
            if location is not None:
                return location
        except InterruptedError:
            raise
        except Exception:
            pass  # Some providers cannot filter a BuildCache request.
    return calc_location(enumerate_bound_elements(hwnd, max_elements=180))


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


def _cached_control(hwnd: int, el: ElementInfo):
    """Resolve a live control by cached runtime ID in one bounded window search."""
    try:
        import uiautomation as auto
        from uiautomation.uiautomation import _AutomationClient

        uia = _AutomationClient.instance().IUIAutomation
        request = uia.CreateCacheRequest()
        request.AddProperty(30000)
        root = auto.ControlFromHandle(hwnd).Element
        row = root.FindAllBuildCache(7, uia.CreateTrueCondition(), request)
        key = runtime_key(el.runtime_id)
        for i in range(min(600, row.Length)):
            candidate = row.GetElement(i)
            if runtime_key(candidate.GetCachedPropertyValue(30000)) == key:
                return auto.Control.CreateControlFromElement(candidate)
    except InterruptedError:
        raise
    except Exception:
        # Providers without BuildCache support retain the scoped DFS lookup.
        pass
    return None


def scoped_control(hwnd: int, el: ElementInfo, *, allow_provider_child=False):
    """Resolve and verify an exact element from the approved window tree.

    This is intentionally independent of screen hit testing. It permits
    accessibility patterns on a covered control without addressing a covering
    window. Cross-process providers qualify only for verified browser content.
    """
    if not IS_WINDOWS or not hwnd or not el.enabled or not el.runtime_id:
        return None
    try:
        from .background import _is_chromium_window, _uia_find, state_pattern
        from .winapi import window_pid

        owner = window_pid(hwnd)
        # Browser UIA trees frequently include deeply nested groups. Match
        # the runtime ID across the scoped cache before the shallow fallback.
        web = el.role in {"ButtonControl", "HyperlinkControl", "CheckBoxControl",
                          "RadioButtonControl", "ListItemControl"} and _is_chromium_window(hwnd)
        control = _cached_control(hwnd, el) if web or state_pattern(el) else None
        if control is None:
            control = _uia_find(hwnd, el.runtime_id)
        if control is None or not owner or (not allow_provider_child and int(control.ProcessId) != owner):
            return None
        rect = _rect_tuple(control)
        if not rect:
            return None
        live = ElementInfo(
            id=el.id,
            name=(control.Name or "").strip().replace("\r", " ").replace("\n", " ")[:120],
            role=control.ControlTypeName,
            rect=rect,
            enabled=bool(control.IsEnabled),
            password=bool(control.IsPassword),
            runtime_id=runtime_key(control.GetRuntimeId()),
            automation_id=(control.AutomationId or "")[:60],
        )
        return control if same_target(el, live) and window_pid(hwnd) == owner else None
    except InterruptedError:
        raise
    except Exception:
        return None


def chromium_web_control(hwnd: int, el: ElementInfo):
    """Resolve a web control by exact identity, excluding browser chrome."""
    control = scoped_control(hwnd, el)
    if control is None:
        return None
    try:
        if control.IsOffscreen:
            return None
        # A browser toolbar can expose the same UIA role, but invoking it
        # may activate the window or open native UI. Require page ancestry.
        current = control.GetParentControl()
        for _ in range(32):
            if current is None:
                break
            if current.ControlTypeName == "DocumentControl":
                return control
            if current.ControlTypeName == "WindowControl":
                break
            current = current.GetParentControl()
    except InterruptedError:
        raise
    except Exception:
        pass
    return None


def validate_scoped_element(hwnd: int, el: ElementInfo, *, allow_provider_child=False) -> bool:
    return scoped_control(hwnd, el, allow_provider_child=allow_provider_child) is not None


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
