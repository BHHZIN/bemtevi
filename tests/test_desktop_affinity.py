from __future__ import annotations

from bemtevi.core import desktop as desktop_mod
from bemtevi.core.types import WindowInfo

A = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
B = {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}


def _win(hwnd, title, rect, process="app.exe"):
    return WindowInfo(hwnd=hwnd, title=title, process=process, class_name="Cls", rect=rect, foreground=True)


def _setup_desktop(monkeypatch):
    calls = {"capture": [], "elements": []}
    notepad = _win(101, "Notepad", (100, 100, 1100, 800), "notepad.exe")
    brave = _win(202, "Brave", (-1820, 60, -100, 980), "brave.exe")
    monkeypatch.setattr(desktop_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(desktop_mod, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(desktop_mod, "list_monitors", lambda: [A, B])
    monkeypatch.setattr(desktop_mod, "process_elevated", lambda pid: False)
    monkeypatch.setattr(desktop_mod, "self_elevated", lambda: False)
    monkeypatch.setattr(desktop_mod, "window_pid", lambda hwnd: 1)
    monkeypatch.setattr(desktop_mod.windows, "list_windows", lambda limit=12, exclude_pids=None: [notepad, brave])
    monkeypatch.setattr(desktop_mod.windows, "own_ui_pids", lambda: set())

    def capture(mon, crop, **kw):
        calls["capture"].append((dict(mon), crop, kw))
        return b"jpeg", (mon["width"], mon["height"]), (mon["left"], mon["top"], mon["width"], mon["height"])

    monkeypatch.setattr(desktop_mod, "capture_screen", capture)
    monkeypatch.setattr(desktop_mod, "enumerate_window_elements", lambda hwnd, max_elements=120: calls["elements"].append(int(hwnd)) or [])
    return calls, notepad, brave


def test_windows_observe_pins_target_monitor_while_human_is_elsewhere(monkeypatch):
    calls, notepad, brave = _setup_desktop(monkeypatch)
    monkeypatch.setattr(desktop_mod.windows, "app_foreground_window", lambda: brave)
    monkeypatch.setattr(desktop_mod.windows, "window_info", lambda hwnd: notepad if int(hwnd) == 101 else None)
    desk = desktop_mod.WindowsDesktop()
    obs = desk.observe(include_image=True, include_elements=True, max_width=1280, target_hwnd=101)
    assert obs.pinned is True
    assert obs.foreground is notepad and obs.human_foreground is brave
    assert calls["capture"][-1][0]["left"] == 0 and calls["capture"][-1][0]["width"] == 1920
    assert calls["elements"] == [101]
    assert obs.monitor == (0, 0, 1920, 1080)
    assert obs.map_to_screen(100, 50) == (100, 50)  # capture starts at A's top-left
    assert obs.map_to_screen(700, 400) in [(700, 400)]
    summary = obs.text_summary()
    assert "foreground: 'Notepad'" in summary and "(pinned)" in summary
    assert "humano: 'Brave'" in summary and "outro monitor" in summary


def test_windows_observe_missing_target_falls_back_to_real_foreground(monkeypatch):
    calls, notepad, brave = _setup_desktop(monkeypatch)
    monkeypatch.setattr(desktop_mod.windows, "app_foreground_window", lambda: brave)
    monkeypatch.setattr(desktop_mod.windows, "window_info", lambda hwnd: None)
    desk = desktop_mod.WindowsDesktop()
    obs = desk.observe(include_image=True, include_elements=True, target_hwnd=101)
    assert obs.pinned is False
    assert obs.foreground is brave and obs.human_foreground is brave
    assert calls["capture"][-1][0]["left"] == -1920
    assert calls["elements"] == [202]
    assert any("janela fixada indisponível" in n for n in obs.notes)
    assert "(pinned)" not in obs.text_summary()
