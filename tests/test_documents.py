"""Document boundaries and visible background feedback. No physical input."""

import asyncio
import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.config import Config
from bemtevi.core import background, uia, workspace
from bemtevi.core.desktop import WindowsDesktop
from bemtevi.core.documents import calc_location, check_location, document_context, is_calc
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import ElementInfo, WindowInfo
from bemtevi.core.workspace_pointer import pointer_sprite
from bemtevi.mcp_server import _attach_pointer, build_server
from bemtevi.runtime import Runtime

CALC = WindowInfo(700, "Orçamento — LibreOffice Calc", "soffice.bin", "SALFRAME", (-1730, 10, -510, 900))
BAR = ElementInfo(1, "ToolBarControl", "Formula Tool Bar", (-1700, 128, -590, 163))
BOX = ElementInfo(2, "ComboBoxControl", "C2", (-1690, 134, -1500, 158), depth=1)


def test_managed_blender_dirty_marker_preserves_only_the_same_project():
    from bemtevi.core.documents import document_title

    window = WindowInfo(700, "Chair.blend - Blender", "blender.exe", "GHOST_WindowClass", (0, 0, 800, 600))
    dirty = replace(window, title="* Chair.blend - Blender")
    other = replace(window, title="* Other.blend - Blender")
    assert document_title(window, managed_blender=True) == document_title(dirty, managed_blender=True)
    assert document_title(window, managed_blender=True) != document_title(other, managed_blender=True)
    assert document_title(window) != document_title(dirty)


def test_only_address_inside_formula_toolbar_is_used():
    outside = replace(BOX, rect=(-92, 1, 0, 20), name="A1")
    assert calc_location([outside, BAR, BOX]) == "C2"
    assert calc_location([replace(BAR, name="Barra de fórmulas"), BOX]) == "C2"
    assert calc_location([BAR, outside]) is None
    assert calc_location([BAR, replace(BOX, password=True)]) is None
    assert calc_location([BAR, replace(BOX, name="")]) == ""
    assert is_calc(CALC)
    assert not is_calc(replace(CALC, class_name="Chrome_WidgetWin_1"))
    assert not is_calc(replace(CALC, title="LibreOffice Writer"))


@pytest.mark.parametrize("now", ["", "A1", None])
def test_stale_or_empty_address_blocks_before_post(monkeypatch, now):
    desk = object.__new__(workspace.WorkspaceDesktop)
    monkeypatch.setattr(uia, "IS_WINDOWS", False)
    desk.bind = SimpleNamespace(hwnd=CALC.hwnd)
    desk._calc, desk._location, desk.fence = True, "C2", None
    desk._window = lambda: CALC
    monkeypatch.setattr(uia, "enumerate_bound_elements", lambda *a, **kw: [BAR, replace(BOX, name=now)] if now is not None else [])
    send = Mock()
    monkeypatch.setattr(background, "press_background", send)
    with pytest.raises(RuntimeError, match="Calc"):
        desk.press_background(CALC.hwnd, "enter")
    send.assert_not_called()


def test_completed_click_can_change_cell_for_next_command(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    monkeypatch.setattr(uia, "IS_WINDOWS", False)
    desk.bind = SimpleNamespace(hwnd=CALC.hwnd)
    desk._calc, desk._location, desk.fence = True, "A1", None
    desk._window = lambda: CALC
    desk._guard = Mock()
    desk._uses_touch = lambda: False
    snapshots = iter(["A1", "C2", "C2", "C3"])
    monkeypatch.setattr(uia, "enumerate_bound_elements", lambda *a, **kw: [BAR, replace(BOX, name=next(snapshots))])
    monkeypatch.setattr(background, "click_background", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr(background, "press_background", lambda *a: (True, "ok"))
    assert desk.click_background(CALC.hwnd, -1200, 300)[0]
    assert desk._location == "C2"
    assert desk.press_background(CALC.hwnd, "enter")[0]
    assert desk._location == "C3"
    check_location("C3", "C3")


def test_keys_cannot_use_parent_fallback_in_another_office_document(monkeypatch):
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda h: 0)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetClassName=lambda h: "SALFRAME"))
    post = Mock()
    monkeypatch.setattr(background, "_post", post)
    assert not background.press_background(42, "enter")[0]
    post.assert_not_called()


@pytest.mark.parametrize("change", ["cell", "title", "window", "rect"])
def test_mcp_rejects_old_document_even_without_a_numbered_reference(tmp_path, monkeypatch, change):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    old = replace(rt.observe(include_image=False), foreground=CALC, pinned=True, elements=[BAR, BOX])
    new = {
        "cell": replace(old, elements=[BAR, replace(BOX, name="D2")]),
        "title": replace(old, foreground=replace(CALC, title="Custos — LibreOffice Calc")),
        "window": replace(old, foreground=replace(CALC, hwnd=701)),
        "rect": replace(old, foreground=replace(CALC, rect=(-1550, 40, -300, 540))),
    }[change]
    assert document_context(old) != document_context(new)
    rt.observe = Mock(side_effect=[old, new])
    rt.executor.execute = Mock()
    srv = build_server(rt)
    asyncio.run(srv.call_tool("bemtevi_observe", {"include_image": False}))
    result = asyncio.run(srv.call_tool("bemtevi_act", {"commands": 'type "hello"\npress enter', "include_image": False}))
    assert "DENIED" in result.content[0].text and "observe" in result.content[0].text.lower()
    rt.executor.execute.assert_not_called()


def test_mcp_marker_uses_field_or_window_not_human_mouse(monkeypatch):
    desk = object.__new__(WindowsDesktop)
    rt = Runtime(Config(), desktop=desk, fake=True, headless=True, no_hooks=True)
    _attach_pointer(rt)
    assert desk.mcp_pointer is None
    rt.headless = False
    rt.config.set("overlay.cursor", "off")
    _attach_pointer(rt)
    assert desk.mcp_pointer is None
    rt.config.set("overlay.cursor", "auto")
    _attach_pointer(rt)
    assert desk.mcp_pointer is not None
    monkeypatch.setattr(desk, "cursor_pos", lambda: (833, 50))
    pointer = desk.mcp_pointer
    pointer.show = Mock()
    obs = SimpleNamespace(foreground=CALC, elements=[])
    rt.executor._keyboard_cursor(obs)
    pointer.show.assert_called_with((-1706, 30))
    obs.elements = [replace(BOX, focused=True)]
    rt.executor._keyboard_cursor(obs)
    pointer.show.assert_called_with(BOX.center)
    rt.executor._emit_cursor(-980, 120)
    pointer.show.assert_called_with((-980, 120))
    rt.stop()
    assert desk.mcp_pointer is None and pointer._stop.is_set()


def test_branded_pointer_has_transparent_margin_and_label():
    image = pointer_sprite()
    assert image.mode == "RGBA" and image.getpixel((0, 0))[3] == 0
    assert image.crop((50, 40, image.width, 60)).getbbox()


def test_calc_filter_reads_fresh_properties_and_never_retries_empty_name(monkeypatch):
    addresses = iter(["C2", "D2", ""])
    requests = []

    def snapshot(scope, condition, request):
        requests.append((scope, condition, request.props))
        rows = [
            {30001: (10, 10, 130, 25), 30003: 50021, 30005: "Formula Tool Bar"},
            {30001: (12, 12, 40, 20), 30003: 50003, 30005: next(addresses)},
        ]
        return SimpleNamespace(
            Length=len(rows),
            GetElement=lambda i: SimpleNamespace(GetCachedPropertyValue=rows[i].get),
        )

    def cache():
        props = []
        return SimpleNamespace(props=props, AddProperty=props.append)

    api = SimpleNamespace(
        CreateOrCondition=lambda *args: args,
        CreatePropertyCondition=lambda *args: args,
        CreateCacheRequest=cache,
    )
    auto = SimpleNamespace(
        ControlTypeNames={50003: BOX.role, 50021: BAR.role},
        ControlFromHandle=Mock(return_value=SimpleNamespace(Element=SimpleNamespace(FindAllBuildCache=snapshot))),
        _AutomationClient=SimpleNamespace(instance=lambda: SimpleNamespace(IUIAutomation=api)),
    )
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", auto)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "enumerate_bound_elements", Mock(side_effect=AssertionError))
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._window = lambda: CALC
    desk._location = "C2"
    desk._check_sheet()
    with pytest.raises(RuntimeError, match="seleção"):
        desk._check_sheet()
    desktop = object.__new__(WindowsDesktop)
    desktop.matches_target = lambda target: True
    with pytest.raises(RuntimeError, match="sem endereço ativo"):
        desktop.check_document(CALC)
    assert requests == [(4, ((30003, 50021), (30003, 50003)), [30001, 30003, 30005, 30019, 30022])] * 3
    assert [c.args for c in auto.ControlFromHandle.call_args_list] == [(CALC.hwnd,)] * 3


def test_calc_filter_falls_back_on_provider_failure_but_propagates_interrupt(monkeypatch):
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "_calc_controls", Mock(side_effect=[[BAR], OSError(), InterruptedError()]))
    fallback = Mock(return_value=[BAR, replace(BOX, name="")])
    monkeypatch.setattr(uia, "enumerate_bound_elements", fallback)
    assert uia.read_calc_location(CALC.hwnd) == ""
    assert uia.read_calc_location(CALC.hwnd) == ""
    with pytest.raises(InterruptedError):
        uia.read_calc_location(CALC.hwnd)
    assert fallback.call_count == 2


def test_calc_rechecks_window_during_query(monkeypatch):
    monkeypatch.setattr(uia, "read_calc_location", lambda hwnd: "C2")
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._window = Mock(side_effect=[CALC, replace(CALC, title="Outra — LibreOffice Calc")])
    desk._location = "C2"
    with pytest.raises(RuntimeError, match="documento vinculado mudou"):
        desk._check_sheet()
    desktop = object.__new__(WindowsDesktop)
    desktop.matches_target = Mock(side_effect=[True, False])
    with pytest.raises(RuntimeError, match="documento mudou"):
        desktop.check_document(CALC)


@pytest.fixture
def opening_sheet(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._window = Mock(return_value=CALC)
    desk._location = None
    desk._dialog_visible = lambda: False
    desk.bind = SimpleNamespace(hwnd=CALC.hwnd, pid=20, monitor=CALC.rect)
    desk.max_elements = 120
    monkeypatch.setattr(workspace, "window_pid", lambda hwnd: 20)
    monkeypatch.setattr(workspace.time, "sleep", Mock())
    monkeypatch.setattr(uia, "enumerate_bound_elements", Mock())
    return desk


@pytest.mark.parametrize("fresh", [[BAR, BOX], [BAR]])
def test_calc_missing_initial_name_box_rechecks_once(opening_sheet, fresh):
    uia.enumerate_bound_elements.side_effect = [[BAR], fresh]
    obs = opening_sheet.observe(include_image=False)
    assert obs.elements == fresh
    assert opening_sheet._location == calc_location(fresh)
    assert uia.enumerate_bound_elements.call_count == 2
    assert [c.kwargs["calc_retry"] for c in uia.enumerate_bound_elements.call_args_list] == [False, True]


@pytest.mark.parametrize("prior, controls", [
    ("C2", [BAR]),
    (None, [BAR, replace(BOX, name="")]),
    (None, [BAR, replace(BOX, password=True)]),
    (None, [BAR, replace(BOX, role="EditControl", focused=True)]),
])
def test_calc_no_retry_during_edit_or_lost_selection(opening_sheet, prior, controls):
    opening_sheet._location = prior
    uia.enumerate_bound_elements.side_effect = [controls]
    assert opening_sheet.observe(include_image=False).elements == controls
    uia.enumerate_bound_elements.assert_called_once()


def test_calc_observation_stops_if_window_changes_before_retry(opening_sheet):
    uia.enumerate_bound_elements.return_value = [BAR]
    opening_sheet._window.side_effect = [CALC, CALC, replace(CALC, hwnd=901)]
    with pytest.raises(workspace.TargetUnavailable):
        opening_sheet.observe(include_image=False)
    uia.enumerate_bound_elements.assert_called_once()


@pytest.fixture
def writer(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._window = lambda: replace(CALC, title="Texto — LibreOffice Writer")
    desk._rect = CALC.rect
    desk.bind = SimpleNamespace(hwnd=CALC.hwnd, class_name="SALFRAME")
    desk.fence = Mock()
    desk._guard = Mock()
    desk._office, desk._calc = True, False
    monkeypatch.setattr(background, "_belongs_to", lambda hwnd, child: hwnd == child)
    monkeypatch.setattr(background, "press_background", Mock(return_value=(True, "ok")))
    monkeypatch.setattr(workspace, "time", SimpleNamespace(monotonic=Mock(return_value=0), sleep=Mock()))
    return desk


@pytest.mark.parametrize("reason", ["foreign", "absent", "changed", "interrupt"])
def test_writer_rejects_unavailable_or_changed_editor_before_enter(writer, monkeypatch, reason):
    focuses = {"foreign": [701], "absent": [0], "changed": [700, 701], "interrupt": [0]}
    monkeypatch.setattr(background, "_thread_focus", Mock(side_effect=focuses[reason]))
    if reason == "absent":
        workspace.time.monotonic.side_effect = [0, 0.46]
    if reason == "interrupt":
        writer._guard.side_effect = [None, None, InterruptedError()]
    with pytest.raises((workspace.TargetUnavailable, workspace.TouchInterrupted, InterruptedError)):
        writer.press_background(700, "enter")
    background.press_background.assert_not_called()
    writer.fence.finish.assert_called_once()


def test_writer_ui_automation_refreshes_password_each_unit(monkeypatch):
    states = iter([False, True])
    request = SimpleNamespace(AddProperty=Mock())
    api = SimpleNamespace(
        CreateCacheRequest=lambda: request,
        ElementFromHandleBuildCache=Mock(side_effect=lambda *args: SimpleNamespace(
            GetCachedPropertyValue=lambda prop: next(states)
        )),
    )
    auto = SimpleNamespace(
        _AutomationClient=SimpleNamespace(instance=lambda: SimpleNamespace(IUIAutomation=api)),
        ControlFromHandle=Mock(side_effect=AssertionError),
    )
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetClassName=lambda hwnd: "SALFRAME"))
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", auto)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "foreground_hwnd", lambda: 901)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: hwnd)
    monkeypatch.setattr(background, "_post", Mock(return_value=True))
    with pytest.raises(uia.TypingBlocked):
        background.type_background(700, "ab")
    assert [c.args for c in api.ElementFromHandleBuildCache.call_args_list] == [(700, request)] * 2
    request.AddProperty.assert_called_once_with(30019)
    background._post.assert_called_once_with(700, background.WM_CHAR, ord("a"), 1)


def test_calc_retry_keeps_address_and_protected_controls_within_budget(monkeypatch):
    fields = [
        replace(BAR, name="Root"), replace(BOX, role="EditControl", password=True, name=""),
        replace(BOX, role="DocumentControl", focused=True), replace(BOX, role="ButtonControl"),
        replace(BOX, role="ButtonControl"), replace(BAR, depth=1), BOX,
    ]
    rows = [replace(el, id=i) for i, el in enumerate(fields, 1)]
    monkeypatch.setattr(uia, "_cached_elements", Mock(return_value=rows))
    result = uia._calc_elements(None, {}, 5)
    assert calc_location(result) == "C2"
    assert result[1].password and result[2].focused
    assert [el.id for el in result] == list(range(1, 6))


def test_foreground_frame_stops_if_window_changes_during_password_read(monkeypatch):
    api = SimpleNamespace(
        CreateCacheRequest=Mock(),
        GetFocusedElementBuildCache=Mock(),
        ElementFromHandleBuildCache=Mock(side_effect=AssertionError),
    )
    auto = SimpleNamespace(_AutomationClient=SimpleNamespace(instance=lambda: SimpleNamespace(IUIAutomation=api)))
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", auto)
    monkeypatch.setattr(uia, "foreground_hwnd", lambda: 701)
    with pytest.raises(uia.TypingBlocked):
        uia.FramePasswordCheck().checked(700, foreground=True)
    api.GetFocusedElementBuildCache.assert_called_once()


def test_writer_slow_repaint_still_needs_two_changed_frames(writer, monkeypatch):
    from PIL import Image

    blank = Image.new("RGB", (16, 16), "white")
    edited = Image.new("RGB", (16, 16), "navy")
    clock = [0.0]

    def capture(*args):
        clock[0] += 0.32
        return blank if clock[0] < 0.9 else edited

    monkeypatch.setattr(workspace.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(workspace, "window_pixels", Mock(side_effect=capture))
    assert writer._settled_frame(700, blank, None) is edited
    assert workspace.window_pixels.call_count == 4
