"""Synthetic tests only. Replace Win32 entry points before invoking any gesture."""

from types import SimpleNamespace

import pytest

from bemtevi.core import act, background


def test_physical_drag_stops_during_frame_wait_and_releases(monkeypatch):
    buttons, moves, ticks = [], [], []
    monkeypatch.setattr(act, "_begin_1ms", lambda: None)
    monkeypatch.setattr(act, "_end_1ms", lambda: None)
    monkeypatch.setattr(act, "smooth_move", lambda *args: True)
    monkeypatch.setattr(act, "_send", lambda event: buttons.append(event.u.mi.dwFlags))
    monkeypatch.setattr(act, "mouse_move_abs", lambda *args: moves.append(args))
    monkeypatch.setattr(act, "_wait_until", lambda t: ticks.append(t))
    assert not act.drag_at(10, 20, 30, 40, abort_check=lambda: bool(ticks))
    assert buttons == [act.MOUSEEVENTF_LEFTDOWN, act.MOUSEEVENTF_LEFTUP]
    assert not moves


def test_interrupted_shortcut_releases_only_pressed_keys(monkeypatch):
    sent = []
    monkeypatch.setattr(act, "_send", lambda event: sent.append((event.u.ki.wVk, event.u.ki.dwFlags)))
    with pytest.raises(InterruptedError):
        act.press_combo("ctrl+shift+enter", abort_check=lambda: bool(sent))
    assert sent == [(0x11, 0), (0x11, act.KEYEVENTF_KEYUP)]


def test_partial_background_shortcut_releases_modifier_and_is_terminal(monkeypatch):
    sent = []

    def post(hwnd, message, vk, lp):
        sent.append((message, vk))
        return len(sent) != 2

    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: hwnd)
    monkeypatch.setattr(background, "user32", SimpleNamespace(MapVirtualKeyW=lambda *args: 0))
    monkeypatch.setattr(background, "_post", post)
    with pytest.raises(RuntimeError, match="parcial"):
        background.press_background(101, "ctrl+enter")
    assert sent == [(background.WM_KEYDOWN, 0x11), (background.WM_KEYDOWN, 0x0D), (background.WM_KEYUP, 0x11)]


def test_interrupted_scroll_sends_no_more_wheel_steps(monkeypatch):
    events = []
    monkeypatch.setattr(act, "mouse_move_abs", lambda *args: None)
    monkeypatch.setattr(act, "_send", events.append)
    with pytest.raises(InterruptedError):
        act.scroll_at(1, 2, dy=6, abort_check=lambda: bool(events))
    assert len(events) == 1


def test_background_drag_releases_at_last_point_on_abort(monkeypatch):
    calls = []
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_winui_content_window", lambda h: False)
    monkeypatch.setattr(background, "_is_chromium_window", lambda h: False)
    monkeypatch.setattr(background, "_mouse_target", lambda h, x, y: (7, x))
    monkeypatch.setattr(background, "_client_lparam", lambda h, x, y: x)
    monkeypatch.setattr(background, "_sendmsg", lambda *args: calls.append(args) or True)
    ok, _ = background.drag_background(7, 0, 0, 140, 140, abort_check=lambda: len(calls) >= 3)
    assert not ok and calls[-1] == (7, background.WM_LBUTTONUP, 0, 10)


def test_qualified_type_never_redirects_to_unrelated_focus(monkeypatch):
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_uia_find", lambda *args: None)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: pytest.fail("unrelated focus"))
    ok, _ = background.type_background(101, "abc", SimpleNamespace(runtime_id="stale"))
    assert not ok


def test_background_password_check_precedes_value_or_character_access(monkeypatch):
    from bemtevi.core.uia import TypingBlocked

    ctrl = SimpleNamespace(IsPassword=True, GetValuePattern=lambda: pytest.fail("read protected value"))
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_uia_find", lambda *args: ctrl)
    monkeypatch.setattr(background, "_post", lambda *args: pytest.fail("sent to protected field"))
    with pytest.raises(TypingBlocked):
        background.type_background(101, "abc", SimpleNamespace(runtime_id="id"))


def test_uia_focus_is_scoped_and_normalizes_runtime_ids(monkeypatch):
    import sys

    from bemtevi.core import uia

    current = SimpleNamespace(IsPassword=False, GetRuntimeId=lambda: [1, 2], ControlTypeName="EditControl")
    auto = SimpleNamespace(GetFocusedControl=lambda: current)
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "foreground_hwnd", lambda: 101)
    uia.check_typing_focus(101, 0, SimpleNamespace(runtime_id="1.2"))
    with pytest.raises(uia.TypingBlocked):
        uia.check_typing_focus(101, 0, SimpleNamespace(runtime_id="1.3"))
    current.IsPassword = True
    with pytest.raises(uia.TypingBlocked):
        uia.check_typing_focus(101, 0)
    uia.check_typing_focus(202, 0)


def test_unqualified_background_stops_if_field_becomes_protected(monkeypatch):
    from bemtevi.core.uia import TypingBlocked

    events = []

    def check(hwnd, child):
        if events:
            raise TypingBlocked()

    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: 303)
    monkeypatch.setattr(background, "check_typing_focus", check)
    monkeypatch.setattr(background, "_post", lambda hwnd, msg, *args: events.append(msg) or True)
    with pytest.raises(TypingBlocked):
        background.type_background(101, "abc")
    assert events == [background.WM_CHAR]


def test_interruption_during_value_lookup_prevents_setvalue(monkeypatch):
    writes = []
    pattern = SimpleNamespace(IsReadOnly=False, Value="", SetValue=writes.append)
    ctrl = SimpleNamespace(NativeWindowHandle=0, GetValuePattern=lambda: pattern)
    checks = iter([False, True])
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_uia_find", lambda *args: ctrl)
    ok, _ = background.type_background(101, "abc", SimpleNamespace(runtime_id="id"), lambda: next(checks))
    assert not ok and not writes


def test_partial_wm_char_does_not_replay_into_another_field(monkeypatch):
    posted = []
    ctrl = SimpleNamespace(NativeWindowHandle=42)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_uia_find", lambda *args: ctrl)
    monkeypatch.setattr(background, "_belongs_to", lambda *args: True)
    monkeypatch.setattr(background, "_post", lambda *args: posted.append(args) or len(posted) == 1)
    with pytest.raises(RuntimeError, match="parcial"):
        background.type_background(101, "abc", SimpleNamespace(runtime_id="id"))
    assert len(posted) == 2


def test_timeout_after_mouse_down_releases_without_replaying(monkeypatch):
    events = []

    def send(target, message, *args):
        events.append(message)
        return message != background.WM_LBUTTONDOWN

    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_point_on_window", lambda *args: False)
    monkeypatch.setattr(background, "_is_chromium_window", lambda hwnd: False)
    monkeypatch.setattr(background, "_mouse_target", lambda *args: (7, 1))
    monkeypatch.setattr(background, "_sendmsg", send)
    monkeypatch.setattr(background, "_post", lambda *args: pytest.fail("replayed click"))
    with pytest.raises(RuntimeError, match="clique"):
        background.click_background(7, 40, 60)
    assert events == [background.WM_MOUSEMOVE, background.WM_LBUTTONDOWN, background.WM_LBUTTONUP]


@pytest.mark.parametrize("release_ok", [True, False])
def test_calc_waits_for_one_release_without_retry(monkeypatch, release_ok):
    events = []

    def send(target, message, flags, pos, timeout=260):
        events.append((message, timeout))
        return release_ok or message != background.WM_LBUTTONUP

    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_is_chromium_window", lambda hwnd: False)
    monkeypatch.setattr(background, "_mouse_target", lambda *args: (7, 1))
    monkeypatch.setattr(background, "_sendmsg", send)
    monkeypatch.setattr(background, "_post", lambda *args: pytest.fail("replayed click"))
    if release_ok:
        assert background.click_background(7, 40, 60, patterns=False, calc_selection=True)[0]
    else:
        with pytest.raises(RuntimeError, match="soltar"):
            background.click_background(7, 40, 60, patterns=False, calc_selection=True)
    assert events == [(background.WM_MOUSEMOVE, 160), (background.WM_LBUTTONDOWN, 900),
                      (background.WM_LBUTTONUP, 900)]


@pytest.mark.parametrize(("elapsed", "delay"), [(0.0004, 0.0006), (0.002, 0.0)])
def test_wm_char_pacing_counts_live_checks_and_still_yields(monkeypatch, elapsed, delay):
    sleeps, events = [], []
    ticks = iter([0.0, elapsed, 1.0, 1.0 + elapsed, 2.0])
    monkeypatch.setattr(background, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=sleeps.append))
    monkeypatch.setattr(background, "_post", lambda *args: events.append("post") or True)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: events.append("focus") or 42)
    monkeypatch.setattr(background, "check_typing_focus", lambda *args: events.append("password"))
    assert background.type_background(101, "a" * 17, abort_check=lambda: events.append("abort"))[0]
    assert events == ["abort", "focus"] + ["abort", "focus", "password", "abort", "post"] * 17
    assert sleeps == pytest.approx([delay, delay])


@pytest.mark.parametrize("reason", ["takeover", "focus"])
def test_wm_char_rechecks_between_surrogates_across_yield(monkeypatch, reason):
    posted = []
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "time", SimpleNamespace(monotonic=lambda: 0, sleep=lambda _: None))
    monkeypatch.setattr(background, "_post", lambda hwnd, msg, code, lp: posted.append(code) or True)
    monkeypatch.setattr(background, "check_typing_focus", lambda *args: None)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: 43 if reason == "focus" and len(posted) == 8 else 42)
    with pytest.raises(InterruptedError if reason == "takeover" else background.TypingBlocked):
        background.type_background(
            101, "a" * 7 + "\U0001f4c5z", abort_check=lambda: reason == "takeover" and len(posted) == 8
        )
    assert posted == [ord("a")] * 7 + [0xD83D]
