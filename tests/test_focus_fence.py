"""Second-screen focus and targeting regressions. No physical actions."""

import asyncio
import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.config import Config
from bemtevi.core import background, focus, uia
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.touch import TouchInterrupted
from bemtevi.core.types import ElementInfo
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


@pytest.fixture()
def fence(monkeypatch):
    state = SimpleNamespace(fg=10, moved=False, live=True, modal=31, restores=[], restore_ok=True)
    gui = SimpleNamespace(
        GetForegroundWindow=lambda: state.fg,
        GetAncestor=lambda h, k: 30 if h == state.modal else h,
        IsWindow=lambda h: state.live,
        IsIconic=lambda h: False,
        IsWindowVisible=lambda h: True,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setattr(focus, "window_pid", lambda h: 300 if h in (30, 31) else h * 10)

    def restore(h, wait_s):
        state.restores.append(h)
        if state.restore_ok:
            state.fg = h
        return state.restore_ok

    monkeypatch.setattr(focus.windows, "restore_foreground", restore)
    guard = focus.FocusFence(
        SimpleNamespace(hwnd=30, pid=300),
        SimpleNamespace(hooked=True, global_input_since=lambda start: state.moved),
    )
    guard.worker = Mock()
    guard.available = True
    return guard, state


@pytest.mark.parametrize("new", [30, 31])
def test_late_focus_handoff_is_restored_once_and_not_replayed(fence, new):
    guard, s = fence
    guard.arm()
    guard.finish()
    s.fg = new
    with pytest.raises(TouchInterrupted, match="devolvido"):
        guard.check()
    with pytest.raises(TouchInterrupted):
        guard.arm()
    assert s.restores == [10] and s.fg == 10
    assert guard.consume() and not guard.consume()
    guard.arm()
    with pytest.raises(TouchInterrupted):
        guard.arm()
    guard.finish()
    guard.close()


@pytest.mark.parametrize("reason", ["human", "lost", "disabled", "expired", "another", "nohook", "refused"])
def test_never_override_a_human_or_retarget_a_prior_window(fence, reason):
    guard, s = fence
    guard.arm()
    guard.finish()
    s.fg = 31
    if reason == "human":
        s.moved = True
    if reason == "lost":
        s.live = False
    if reason == "disabled":
        guard.restore = False
    if reason == "expired":
        guard.until = time.perf_counter() - 2
    if reason == "another":
        s.fg = 21
    if reason == "nohook":
        guard.monitor.hooked = False
    if reason == "refused":
        s.restore_ok = False
    if reason in ("another", "expired"):
        guard.check()
        s.fg = 31
        guard.check()
    else:
        with pytest.raises(TouchInterrupted, match="interrompido"):
            guard.check()
    assert s.restores == ([10] if reason == "refused" else [])
    assert s.fg == 31


def test_preexisting_focus_is_not_borrowed_or_restored(fence):
    guard, s = fence
    s.fg = 30
    with pytest.raises(TouchInterrupted):
        guard.arm()
    assert s.restores == []


@pytest.mark.skipif(sys.platform != "win32", reason="WinEvent hook")
def test_live_read_only_foreground_listener_stops():
    guard = focus.FocusFence(SimpleNamespace(hwnd=0, pid=0), None, restore=False)
    # No lease is armed, so this only checks hook setup and teardown.
    import threading

    guard.worker = threading.Thread(target=guard._watch, daemon=True)
    guard.worker.start()
    try:
        assert guard.ready.wait(2) and guard.available
    finally:
        guard.close()
    assert not guard.worker.is_alive() and not guard.available


def test_captions_buttons_hotkeys_and_stale_ids(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = FakeDesktop()
    rt = Runtime(Config(), desktop=desk, headless=True, fake=True)
    rt.isolated = desk.isolated = True
    desk.show_cursor = Mock()
    server = build_server(rt)

    def call(tool, **kw):
        return asyncio.run(server.call_tool(tool, {"include_image": False, **kw})).content[0].text

    call("bemtevi_observe")
    desk._elements[2] = replace(desk._elements[2], name="Editar cores")
    assert "mudou" in call("bemtevi_act", commands="click #3")
    call("bemtevi_observe")
    for command in ("click #3", "click 1040 630", "press ctrl+o", "press ctrl+shift+s", "press ctrl+p"):
        text = call("bemtevi_act", commands=command + "\nclick #2")
        assert "DENIED" in text and "cancelado" in text
    assert not desk.calls and not desk.show_cursor.called


def test_caption_under_icon_is_also_checked():
    obs = FakeDesktop().observe(include_image=False)
    obs.elements.append(ElementInfo(20, "ButtonControl", "Save as…", (100, 50, 140, 70)))
    obs.elements.append(ElementInfo(21, "ImageControl", "Icon", (112, 54, 125, 64)))
    assert focus.dialog_trigger("click", {"ref": 21}, obs)
    assert not focus.dialog_trigger("click", {"ref": 3}, obs)
    assert not focus.dialog_trigger("press", {"keys": "ctrl+s"}, obs)


def test_reused_runtime_id_requires_same_geometry_name_and_state():
    control = ElementInfo(1, "ButtonControl", "Apply", (-900, 160, -860, 180), runtime_id="[42, 55]")
    assert uia.same_target(control, replace(control, runtime_id="42.55"))
    for delta in [
        dict(rect=(-890, 160, -850, 180)),
        dict(enabled=False),
        dict(password=True),
        dict(role="TextControl"),
        dict(name="Send"),
        dict(runtime_id="42.54"),
    ]:
        assert not uia.same_target(control, replace(control, **delta))


def test_snapshot_does_not_read_password_text_and_deduplicates():
    values = {
        30000: (42, 11),
        30001: (-880.0, 10.0, 90.0, 25.0),
        30003: 50004,
        30019: True,
        30008: True,
        30010: True,
        30011: "pwd",
        30022: False,
    }
    item = SimpleNamespace(GetCachedPropertyValue=values.__getitem__)
    rows = uia._cached_elements(
        SimpleNamespace(Length=2, GetElement=lambda _: item), {50004: "EditControl"}, 10
    )
    assert len(rows) == 1 and rows[0].name == "" and rows[0].password and rows[0].focused
    assert rows[0].rect == (-880, 10, -790, 35) and rows[0].runtime_id == "42.11"
    assert rows.complete
    clipped = uia._cached_elements(SimpleNamespace(Length=3, GetElement=lambda _: item), {50004: "EditControl"}, 1)
    assert not clipped.complete
    hidden = SimpleNamespace(GetCachedPropertyValue=lambda key: key == 30022)
    limited = uia._cached_elements(SimpleNamespace(Length=140, GetElement=lambda _: hidden), {}, 1)
    assert not limited.complete and not limited


def test_background_unicode_and_crlf_do_not_duplicate_newlines(monkeypatch):
    units = []
    monkeypatch.setattr(background, "_post", lambda h, msg, code, l: units.append(code) or True)
    assert background._post_chars(99, "ação\r\n📅")
    assert b"".join(c.to_bytes(2, "little") for c in units).decode("utf-16le") == "ação\r📅"


def test_protection_change_interrupts_qualified_text(monkeypatch):
    ctrl = SimpleNamespace(IsPassword=False, NativeWindowHandle=42)
    sent = []

    def post(h, msg, code, l):
        sent.append(code)
        ctrl.IsPassword = True
        return True

    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_post", post)
    monkeypatch.setattr(background, "_belongs_to", lambda *a: True)
    monkeypatch.setattr(background, "_uia_find", lambda *a: ctrl)
    with pytest.raises(uia.TypingBlocked):
        background.type_background(30, "abc", SimpleNamespace(runtime_id="x"))
    assert sent == [ord("a")]


@pytest.mark.parametrize("frozen", [True, False])
def test_office_waits_for_settled_change_without_retyping(monkeypatch, frozen):
    from PIL import Image

    from bemtevi.core import workspace

    desk = object.__new__(workspace.WorkspaceDesktop)
    desk.fence = None
    desk.bind = SimpleNamespace(hwnd=50, class_name="SALFRAME")
    desk._rect = (0, 0, 16, 16)
    desk._guard = Mock()
    first = Image.new("RGB", (16, 16), "white")
    partial = Image.new("RGB", (16, 16), "black")
    complete = Image.new("RGB", (16, 16), "navy")
    frames = iter([first, partial, complete, complete])
    clock = [0.0]

    def advance(seconds):
        clock[0] += seconds

    get = Mock(side_effect=lambda *a: first if frozen else next(frames))
    monkeypatch.setattr(workspace, "window_pixels", get)
    monkeypatch.setattr(workspace, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=advance))
    post = Mock(return_value=(True, "posted"))
    monkeypatch.setattr(background, "type_background", post)
    if frozen:
        with pytest.raises(TouchInterrupted, match="Edição não confirmada no LibreOffice") as error:
            desk.type_background(50, "=A2*B2")
        assert "Não repita a digitação" in str(error.value)
    else:
        ok, _ = desk.type_background(50, "=A2*B2")
        assert ok
    assert post.call_count == 1 and get.call_count >= 4
    if frozen:
        assert clock[0] >= 0.8


def test_first_formula_character_must_open_editor_before_continuing(monkeypatch):
    events = []
    monkeypatch.setattr(background, "_post", lambda h, msg, code, l: events.append(chr(code)) or True)
    background._post_chars(42, "=A2*B2", after_first=lambda: events.append("ready"))
    assert events == ["=", "ready", "A", "2", "*", "B", "2"]
    events.clear()

    def busy():
        raise TouchInterrupted("busy")

    with pytest.raises(TouchInterrupted):
        background._post_chars(42, "=1+2", after_first=busy)
    assert events == ["="]


def test_winui_icon_detected_even_when_missing_from_snapshot(monkeypatch):
    button = SimpleNamespace(ProcessId=99, ControlTypeName="ButtonControl", Name="Editar cores")
    icon = SimpleNamespace(
        ProcessId=99, ControlTypeName="ImageControl", Name="", GetParentControl=lambda: button
    )
    monkeypatch.setitem(sys.modules, "uiautomation", SimpleNamespace(ControlFromPoint=lambda *p: icon))
    assert focus.live_dialog_button((-500, 72), 99)
    assert not focus.live_dialog_button((-500, 72), 30)


def test_exclusive_window_can_keep_focus_but_dialog_cannot(fence):
    guard, state = fence
    guard.exclusive = True
    guard.monitor.last_keyboard_ts = 0
    guard.arm()
    state.fg = 30
    guard.finish()
    assert state.fg == 30 and not state.restores and guard.focus_interruptions == 0
    guard.arm()
    guard.finish()
    state.fg = 10
    guard.arm()
    state.fg = state.modal
    with pytest.raises(TouchInterrupted):
        guard.finish()
    assert state.restores == [10] and guard.focus_interruptions == 1


def test_exclusive_window_yields_to_typing_even_on_the_other_monitor(fence):
    guard, state = fence
    guard.exclusive = True
    guard.monitor.last_keyboard_ts = time.perf_counter()
    with pytest.raises(TouchInterrupted, match="Teclado"):
        guard.arm()
    assert not guard.busy
    guard.monitor.last_keyboard_ts -= 1.1
    guard.arm()
    state.fg = 30
    guard.monitor.last_keyboard_ts = time.perf_counter()
    state.moved = True
    with pytest.raises(TouchInterrupted):
        guard.finish()
    assert not state.restores
    guard.consume()
    guard.monitor.hooked = False
    with pytest.raises(TouchInterrupted, match="Teclado"):
        guard.arm()
