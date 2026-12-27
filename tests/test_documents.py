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
