"""Regression checks for the invisible touch anchor and physical-cursor witness."""

import sys
import threading
from types import SimpleNamespace

from bemtevi.core import touch


def indicator():
    pad = object.__new__(touch._Indicator)
    pad.visible = False
    pad.physical_position = None
    pad._last_physical = None
    pad.hwnd = 5
    pad._cursor = 7
    pad.in_use = threading.Event()
    pad._witness_ready = threading.Event()
    pad._cursor_restored = threading.Event()
    pad._cursor_restored.set()
    pad._witness_until = 0.0
    pad.shutdown = threading.Event()
    pad.error = None
    pad._icon_pos = None
    pad._last_icon = None
    pad._hotspot = None
    pad.mirror_count = 0
    return pad


def test_witness_stays_visible_across_cursor_suppression_transitions(monkeypatch):
    pad = indicator()
    pad.in_use.set()
    state = {"clock": 1.0, "flags": 1, "point": (600, 420), "icon": 12}
    shows, hides, paints, metadata = [], [], [], []
    con = SimpleNamespace(SW_HIDE=0, HWND_TOPMOST=-1, SWP_NOACTIVATE=0x10, SWP_SHOWWINDOW=0x40, IDC_ARROW=32512)
    gui = SimpleNamespace(
        GetCursorInfo=lambda: (state["flags"], state["icon"], state["point"]),
        GetCursorPos=lambda: state["point"],
        ShowWindow=lambda *args: hides.append(args),
        SetWindowPos=lambda *args: shows.append(args),
        GetIconInfo=lambda icon: (metadata.append(icon) or (True, 2, 3, 0, 0)),
        LoadCursor=lambda *args: 99,
        InvalidateRect=lambda *args: paints.append(args),
        UpdateWindow=lambda *args: None,
        DeleteObject=lambda *args: None,
    )
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setattr(touch.time, "monotonic", lambda: state["clock"])
    pad._mirror()  # prepare before the first touch, while the real cursor is visible
    assert pad._witness_ready.is_set() and len(shows) == 1 and shows[0][-1] & con.SWP_SHOWWINDOW
    for flags in (2, 1, 2, 1):
        state["flags"] = flags
        state["clock"] += .04
        state["point"] = (state["point"][0] + 1, 420)
        pad._mirror()
        assert not hides
    assert sum(bool(call[-1] & con.SWP_SHOWWINDOW) for call in shows) == 1
    assert len(metadata) == 1 and len(paints) == 1
    pad.in_use.clear()
    state["clock"] += .05
    pad._mirror()
    assert not hides
    state["clock"] += 1
    pad._mirror()
    assert hides == [(7, con.SW_HIDE)] and not pad._witness_ready.is_set()


def test_suppressed_cursor_witness_follows_physical_mouse_not_touch_contact(monkeypatch):
    pad = indicator()
    pad.in_use.set()
    state = {"flags": 1, "cursor_info": (500, 400), "physical": (500, 400), "icon": 12}
    pad.physical_position = lambda: state["physical"]
    pad._last_physical = None
    moves = []
    con = SimpleNamespace(SW_HIDE=0, HWND_TOPMOST=-1, SWP_NOACTIVATE=0x10, SWP_SHOWWINDOW=0x40, IDC_ARROW=32512)
    gui = SimpleNamespace(
        GetCursorInfo=lambda: (state["flags"], state["icon"], state["cursor_info"]),
        GetCursorPos=lambda: state["physical"], ShowWindow=lambda *a: None,
        SetWindowPos=lambda *args: moves.append(args),
        GetIconInfo=lambda icon: (True, 2, 3, 0, 0), LoadCursor=lambda *args: 99,
        InvalidateRect=lambda *args: None, UpdateWindow=lambda *args: None, DeleteObject=lambda *args: None,
    )
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    pad._mirror()
    state.update(flags=2, cursor_info=(-185, 24), physical=(550, 450), icon=99)
    pad._mirror()
    assert moves[-1][2:4] == (548, 447)
    assert pad._icon_pos == (12, (550, 450))
    state.update(flags=2, cursor_info=(-180, 20), physical=(605, 460))
    pad._mirror()
    assert moves[-1][2:4] == (603, 457)


def test_physical_mouse_location_is_independent_of_takeover_and_promoted_pointer_events():
    from bemtevi.core.hooks import WM_MOUSEMOVE, InputMonitor

    monitor = InputMonitor(mouse_takeover=False)
    monitor._on_mouse(WM_MOUSEMOVE, 400, 500, False, now=1.0)
    assert monitor.physical_mouse_position() == (400, 500)
    monitor._on_mouse(WM_MOUSEMOVE, -130, 28, True, now=1.1)
    monitor._on_mouse(WM_MOUSEMOVE, -130, 28, False, now=1.2, tablet=True)
    assert monitor.physical_mouse_position() == (400, 500)
    assert monitor.injected_mouse_since(1.0)
    monitor._on_mouse(WM_MOUSEMOVE, 610, 520, False, now=1.3)
    assert monitor.physical_mouse_position() == (610, 520)
