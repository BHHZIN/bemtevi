"""Own-UI guard: agents ignore the bemtevi popup when observing/acting, and the popup never swallows clicks."""

from __future__ import annotations

from bemtevi.core import windows as win_mod
from bemtevi.core.types import WindowInfo


def test_app_foreground_window_skips_own_popup(monkeypatch):
    popup = WindowInfo(hwnd=700, title="bemtevi", process="pythonw.exe", class_name="TkTopLevel", rect=(0, 0, 400, 300), foreground=True)
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 4242 if hwnd == 700 else 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: popup)
    seen = {}

    def _next(skip):
        seen["skip"] = set(skip)
        return 999

    monkeypatch.setattr(win_mod, "_next_app_hwnd", _next)
    monkeypatch.setattr(win_mod, "_winfo", lambda hwnd: app if hwnd == 999 else popup)
    fg = win_mod.app_foreground_window()
    assert fg is app and seen["skip"] == {4242}


def test_app_foreground_window_returns_real_app_directly(monkeypatch):
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: app)
    monkeypatch.setattr(win_mod, "_app_candidate", lambda hwnd, skip: True)
    assert win_mod.app_foreground_window() is app


def test_app_window_below_popup_prefers_current_foreign_foreground(monkeypatch):
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    popup = WindowInfo(hwnd=700, title="bemtevi", process="pythonw.exe", class_name="TkTopLevel", rect=(0, 0, 400, 300), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 4242 if hwnd == 700 else 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: app)
    assert win_mod.app_window_below_popup() == 999
    # If the popup itself is foreground, hand focus back to the top app window underneath it.
    monkeypatch.setattr(win_mod, "foreground_window", lambda: popup)
    monkeypatch.setattr(win_mod, "_next_app_hwnd", lambda skip: 999)
    assert win_mod.app_window_below_popup() == 999


def test_desktop_actions_run_with_popup_clickthrough(monkeypatch):
    from bemtevi.core import desktop as desktop_mod

    calls: list[object] = []
    monkeypatch.setattr(desktop_mod.windows, "set_popup_clickthrough", lambda on: calls.append(bool(on)) or True)
    monkeypatch.setattr(desktop_mod.act, "click_at", lambda *a, **k: (calls.append("click"), True)[1])
    monkeypatch.setattr(desktop_mod.act, "type_text", lambda *a, **k: calls.append("type"))
    monkeypatch.setattr(desktop_mod.act, "press_combo", lambda keys: calls.append(("press", keys)))
    monkeypatch.setattr(desktop_mod.act, "smooth_move", lambda *a, **k: (calls.append("move"), True)[1])
    monkeypatch.setattr(desktop_mod.act, "scroll_at", lambda *a, **k: calls.append("scroll"))

    d = object.__new__(desktop_mod.WindowsDesktop)
    assert d.click(10, 20) is True
    d.type_text("oi")
    d.press("enter")
    d.move(5, 6)
    d.scroll(5, 6, 0, 3)
    assert calls == [
        True, "click", False,
        True, "type", False,
        True, ("press", "enter"), False,
        True, "move", False,
        True, "scroll", False,
    ]


def test_desktop_action_restores_clickthrough_on_error(monkeypatch):
    from bemtevi.core import desktop as desktop_mod

    calls: list[bool] = []
    monkeypatch.setattr(desktop_mod.windows, "set_popup_clickthrough", lambda on: calls.append(bool(on)) or True)

    def boom(*a, **k):
        raise RuntimeError("falhou")

    monkeypatch.setattr(desktop_mod.act, "press_combo", boom)
    d = object.__new__(desktop_mod.WindowsDesktop)
    try:
        d.press("enter")
    except RuntimeError:
        pass
    assert calls == [True, False]
