"""Linux (X11) backend tests: everything runs on any host with fakes for libX11/libXtst."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bemtevi.core import desktop as desktop_mod
from bemtevi.core import linux as linux_mod
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.linux import LinuxDesktop
from bemtevi.core.types import WindowInfo

MON = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}


class FakeX11:
    """Minimal stand-in for libX11.so.6 recording calls and faking a tiny keyboard layout."""

    def __init__(self):
        self.display = "display"
        self.flushed = 0
        self.focus = 0
        self.calls: list[tuple] = []
        self.syms = {
            "Control_L": 0xFFE3,
            "Shift_L": 0xFFE1,
            "Alt_L": 0xFFE9,
            "Super_L": 0xFFEB,
            "Return": 0xFF0D,
            "Tab": 0xFF09,
            "Escape": 0xFF1B,
            "space": 0x20,
            "minus": ord("-"),
        }
        self.keycodes = {
            0xFFE3: 37,
            0xFFE1: 50,
            0xFFE9: 64,
            0xFFEB: 133,
            0xFF0D: 36,
            0xFF09: 23,
            0xFF1B: 9,
            0x20: 65,
        }
        # keycode -> keysyms per level: level 0 = unshifted, level 1 = shifted
        self.mapping = {
            37: [0xFFE3],
            50: [0xFFE1],
            38: [ord("a"), ord("A")],
            26: [ord("-"), ord("_")],
            65: [0x20],
        }
        self.atoms: dict[str, int] = {}
        self.geometry = (10, 20, 800, 600)

    # display
    def XOpenDisplay(self, name):
        self.calls.append(("open", name))
        return self.display

    def XFlush(self, dpy):
        self.flushed += 1

    def XDefaultRootWindow(self, dpy):
        return 1

    # atoms / properties
    def XInternAtom(self, dpy, name, only_if_exists):
        return self.atoms.get(name.decode(), 0)

    # keyboard
    def XStringToKeysym(self, name):
        text = name.decode()
        if text in self.syms:
            return self.syms[text]
        if len(text) == 1:
            return ord(text)
        return 0

    def XKeysymToKeycode(self, dpy, keysym):
        if keysym in self.keycodes:
            return self.keycodes[keysym]
        for code, syms in self.mapping.items():
            if keysym in syms:
                return code
        return 0

    def XGetKeyboardMapping(self, dpy, keycode, count, per_return):
        syms = self.mapping.get(keycode, [0])
        per_return._obj.value = len(syms)
        return (ctypes.c_ulong * len(syms))(*syms)

    def XFree(self, ptr):
        self.calls.append(("free",))

    # windows
    def XGetInputFocus(self, dpy, focus_ref, revert_ref):
        focus_ref._obj.value = self.focus
        revert_ref._obj.value = 2
        return 1

    def XGetGeometry(self, dpy, win, root_ret, x, y, w, h, border, depth):
        _left, _top, width, height = self.geometry
        root_ret._obj.value = 1
        x._obj.value = 0
        y._obj.value = 0
        w._obj.value = width
        h._obj.value = height
        border._obj.value = 0
        depth._obj.value = 24
        return 1

    def XTranslateCoordinates(self, dpy, src, dst, sx, sy, dx, dy, child):
        left, top, _width, _height = self.geometry
        dx._obj.value = left + sx
        dy._obj.value = top + sy
        child._obj.value = 0
        return 1

    def XRaiseWindow(self, dpy, win):
        self.calls.append(("raise", int(win)))
        return 1

    def XSetInputFocus(self, dpy, win, revert, when):
        self.calls.append(("set_focus", int(win), int(revert), int(when)))
        return 1


class FakeXtst:
    """Minimal stand-in for libXtst.so.6 recording XTEST events."""

    def __init__(self):
        self.motion: list[tuple[int, int, int]] = []
        self.buttons: list[tuple[int, int]] = []
        self.keys: list[tuple[int, int]] = []

    def XTestFakeMotionEvent(self, dpy, screen, x, y, delay):
        self.motion.append((int(screen), int(x), int(y)))
        return 1

    def XTestFakeButtonEvent(self, dpy, button, press, delay):
        self.buttons.append((int(button), int(press)))
        return 1

    def XTestFakeKeyEvent(self, dpy, keycode, press, delay):
        self.keys.append((int(keycode), int(press)))
        return 1


@pytest.fixture
def x_env(monkeypatch):
    x11 = FakeX11()
    xtst = FakeXtst()
    monkeypatch.setattr(linux_mod, "_x11", lambda: x11)
    monkeypatch.setattr(linux_mod, "_xtst", lambda: xtst)
    return x11, xtst


@pytest.fixture
def desk(x_env) -> LinuxDesktop:
    return LinuxDesktop()


# ---------------------------------------------------------------------------
# platform selection / imports
# ---------------------------------------------------------------------------

def test_create_desktop_selects_linux_backend():
    assert isinstance(desktop_mod.create_desktop(platform="linux"), LinuxDesktop)
    assert isinstance(desktop_mod.create_desktop(platform="linux2"), LinuxDesktop)
    assert isinstance(desktop_mod.create_desktop(fake=True, platform="linux"), FakeDesktop)
    desk = desktop_mod.create_desktop(platform="linux", max_width=640)
    assert isinstance(desk, LinuxDesktop)
    assert desk.max_width == 640


def _run_fresh(code: str) -> subprocess.CompletedProcess:
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "src")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)


def test_import_linux_on_windows_does_not_load_x11():
    code = "\n".join(
        [
            "import ctypes",
            "calls = []",
            "orig = ctypes.CDLL",
            "def spy(name, *a, **k):",
            "    calls.append(name)",
            "    return orig(name, *a, **k)",
            "ctypes.CDLL = spy",
            "import bemtevi.core.linux as m",
            "assert m._X11 is None and m._XTST is None",
            "assert not any('X11' in str(c) or 'Xtst' in str(c) for c in calls), calls",
            "assert m.LinuxDesktop",
        ]
    )
    proc = _run_fresh(code)
    assert proc.returncode == 0, proc.stderr


# ---------------------------------------------------------------------------
# display errors
# ---------------------------------------------------------------------------

def test_missing_display_raises_clear_error(monkeypatch):
    x11 = FakeX11()
    x11.display = None
    monkeypatch.setattr(linux_mod, "_x11", lambda: x11)
    monkeypatch.setattr(linux_mod, "_xtst", lambda: FakeXtst())
    desk = LinuxDesktop()
    with pytest.raises(RuntimeError, match="DISPLAY"):
        desk.move(1, 2, duration_ms=0)


# ---------------------------------------------------------------------------
# input construction
# ---------------------------------------------------------------------------

def test_click_constructs_xtest_events(desk, x_env):
    x11, xtst = x_env
    assert desk.click(10, 20, button="right", count=2, duration_ms=0) is True
    assert xtst.motion == [(-1, 10, 20)]
    assert xtst.buttons == [(3, 1), (3, 0), (3, 1), (3, 0)]
    assert x11.flushed >= 1


def test_type_text_uses_keysyms_and_shift(desk, x_env):
    _x11, xtst = x_env
    assert desk.type_text("Aa-", interval_s=0) == 3
    assert xtst.keys == [
        (50, 1), (38, 1), (38, 0), (50, 0),  # 'A': Shift press, key, Shift release
        (38, 1), (38, 0),  # 'a'
        (26, 1), (26, 0),  # '-'
    ]


def test_type_text_newline_taps_enter(desk, x_env):
    _x11, xtst = x_env
    assert desk.type_text("\n", interval_s=0) == 1
    assert xtst.keys == [(36, 1), (36, 0)]


def test_press_combo_orders_modifiers(desk, x_env):
    _x11, xtst = x_env
    desk.press("ctrl+shift+a")
    assert xtst.keys == [(37, 1), (50, 1), (38, 1), (38, 0), (50, 0), (37, 0)]


def test_press_unknown_key_raises(desk):
    with pytest.raises(ValueError):
        desk.press("ctrl+nope")


def test_scroll_uses_xtest_buttons(desk, x_env):
    _x11, xtst = x_env
    desk.scroll(5, 6, dx=1, dy=-2)
    assert xtst.motion == [(-1, 5, 6)]
    assert xtst.buttons == [(4, 1), (4, 0), (4, 1), (4, 0), (7, 1), (7, 0)]


# ---------------------------------------------------------------------------
# observation fallbacks
# ---------------------------------------------------------------------------

def test_observe_capture_failure_degrades(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("sem servidor X")

    monkeypatch.setattr(linux_mod, "list_monitors", lambda: [MON])
    monkeypatch.setattr(linux_mod, "capture_screen", boom)
    obs = LinuxDesktop().observe(include_image=True, include_elements=True)
    assert obs.image is None
    assert obs.foreground is None
    assert obs.monitor == (0, 0, 1920, 1080)
    assert obs.capture == (0, 0, 1920, 1080)
    assert obs.image_size == (1280, 720)
    assert obs.elements == []
    assert any("captura X11" in n for n in obs.notes)


def test_observe_without_at_spi_reports_window_and_note(monkeypatch):
    fg = WindowInfo(
        hwnd=5, title="Firefox", process="firefox", class_name="firefox", rect=(0, 0, 800, 600), foreground=True
    )
    desk = LinuxDesktop()
    monkeypatch.setattr(desk, "foreground", lambda: fg)
    monkeypatch.setattr(desk, "list_windows", lambda limit=20: [fg])
    monkeypatch.setattr(linux_mod, "list_monitors", lambda: [MON])
    monkeypatch.setattr(
        linux_mod, "capture_screen", lambda *a, **k: (b"jpeg", (320, 180), (0, 0, 1920, 1080))
    )
    obs = desk.observe(include_image=True, include_elements=True)
    assert obs.foreground is fg
    assert obs.elements == []
    assert any("AT-SPI" in n for n in obs.notes)


def test_observe_without_image_maps_crop_like_capture(monkeypatch):
    fg = WindowInfo(
        hwnd=9, title="Bench", process="firefox", class_name="firefox", rect=(100, 50, 900, 650), foreground=True
    )
    desk = LinuxDesktop()
    monkeypatch.setattr(desk, "foreground", lambda: fg)
    monkeypatch.setattr(desk, "list_windows", lambda limit=20: [fg])
    monkeypatch.setattr(linux_mod, "list_monitors", lambda: [MON])
    obs = desk.observe(private=True, include_image=False, include_elements=False)
    assert obs.capture == (100, 50, 800, 600)
    assert obs.image_size == (800, 600)
    assert obs.map_to_screen(10, 20) == (110, 70)


# ---------------------------------------------------------------------------
# windows / shell helpers
# ---------------------------------------------------------------------------

def test_foreground_falls_back_to_input_focus(desk, x_env):
    x11, _xtst = x_env
    x11.focus = 77
    fg = desk.foreground()
    assert fg is not None
    assert fg.hwnd == 77
    assert fg.foreground is True
    assert fg.rect == (10, 20, 810, 620)


def test_focus_hwnd_raises_and_focuses(desk, x_env):
    x11, _xtst = x_env
    assert desk.focus_hwnd(42) is True
    assert ("raise", 42) in x11.calls
    assert ("set_focus", 42, 2, 0) in x11.calls


def test_open_uses_xdg_open(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(linux_mod.subprocess, "run", fake_run)
    assert LinuxDesktop().open("https://example.com") == (True, "abrindo https://example.com")
    assert calls == [["xdg-open", "https://example.com"]]
