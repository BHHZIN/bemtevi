"""macOS backend tests: everything runs on any host with fakes for the pyobjc frameworks."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from bemtevi.core import desktop as desktop_mod
from bemtevi.core import macos as macos_mod
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.macos import DarwinDesktop

MON = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}


def _cg_info(number=7, title="Notes", owner="Notes", pid=99, bounds=None):
    return {
        "kCGWindowNumber": number,
        "kCGWindowName": title,
        "kCGWindowOwnerName": owner,
        "kCGWindowOwnerPID": pid,
        "kCGWindowLayer": 0,
        "kCGWindowBounds": bounds or {"X": 10, "Y": 20, "Width": 800, "Height": 600},
    }


class FakeQuartz:
    """Minimal stand-in for pyobjc's Quartz module recording posted events."""

    kCGWindowListOptionOnScreenOnly = 1
    kCGWindowListExcludeDesktopElements = 16
    kCGNullWindowID = 0
    kCGHIDEventTap = "hid"
    kCGEventMouseMoved = "mouse_moved"
    kCGEventLeftMouseDown = "left_down"
    kCGEventLeftMouseUp = "left_up"
    kCGEventLeftMouseDragged = "left_dragged"
    kCGEventRightMouseDown = "right_down"
    kCGEventRightMouseUp = "right_up"
    kCGEventRightMouseDragged = "right_dragged"
    kCGEventOtherMouseDown = "other_down"
    kCGEventOtherMouseUp = "other_up"
    kCGEventOtherMouseDragged = "other_dragged"
    kCGMouseButtonLeft = "btn_left"
    kCGMouseButtonRight = "btn_right"
    kCGMouseButtonCenter = "btn_center"
    kCGMouseEventClickState = "click_state"
    kCGScrollEventUnitLine = "line"
    kCGEventFlagMaskControl = 1 << 18
    kCGEventFlagMaskAlternate = 1 << 19
    kCGEventFlagMaskCommand = 1 << 20
    kCGEventFlagMaskShift = 1 << 17

    def __init__(self, windows=None, location=(5.0, 6.0)):
        self.windows = list(windows or [])
        self.location = location
        self.posted = []
        self.warped = []

    # windows
    def CGWindowListCopyWindowInfo(self, option, relative):
        return list(self.windows)

    # cursor
    def CGEventCreate(self, source):
        return object()

    def CGEventGetLocation(self, event):
        return SimpleNamespace(x=self.location[0], y=self.location[1])

    def CGWarpMouseCursorPosition(self, point):
        self.warped.append(point)

    # mouse
    def CGEventCreateMouseEvent(self, source, etype, pos, button):
        return {"kind": "mouse", "type": etype, "pos": pos, "button": button, "fields": {}}

    def CGEventSetIntegerValueField(self, event, field, value):
        event["fields"][field] = value

    def CGEventPost(self, tap, event):
        self.posted.append(event)

    # keyboard
    def CGEventCreateKeyboardEvent(self, source, code, down):
        return {"kind": "key", "code": code, "down": down, "flags": 0}

    def CGEventSetFlags(self, event, flags):
        event["flags"] = flags

    def CGEventKeyboardSetUnicodeString(self, event, length, text):
        event["text"] = text
        event["length"] = length

    # scroll
    def CGEventCreateScrollWheelEvent(self, source, units, count, *wheels):
        return {"kind": "wheel", "units": units, "count": count, "wheels": wheels}


class FakeAXUntrusted:
    def AXIsProcessTrusted(self):
        return False


class FakeAX:
    """Tiny AX tree: system -> app -> window -> button."""

    kAXValueCGPointType = "point"
    kAXValueCGSizeType = "size"

    def __init__(self):
        self.values = {
            "p_win": SimpleNamespace(x=0.0, y=0.0),
            "s_win": SimpleNamespace(width=800.0, height=600.0),
            "p_btn": SimpleNamespace(x=10.0, y=10.0),
            "s_btn": SimpleNamespace(width=80.0, height=30.0),
        }

    def AXIsProcessTrusted(self):
        return True

    def AXUIElementCreateSystemWide(self):
        return "system"

    def AXUIElementCopyAttributeValue(self, element, attribute, _out):
        table = {
            ("system", "AXFocusedApplication"): "app",
            ("app", "AXFocusedWindow"): "win",
            ("win", "AXRole"): "AXWindow",
            ("win", "AXTitle"): "Demo",
            ("win", "AXChildren"): ["btn"],
            ("win", "AXPosition"): "p_win",
            ("win", "AXSize"): "s_win",
            ("btn", "AXRole"): "AXButton",
            ("btn", "AXTitle"): "Salvar",
            ("btn", "AXChildren"): [],
            ("btn", "AXPosition"): "p_btn",
            ("btn", "AXSize"): "s_btn",
        }
        value = table.get((element, attribute))
        return (0, value) if value is not None else (1, None)

    def AXValueGetValue(self, value, kind, _out):
        obj = self.values.get(value)
        if obj is None:
            return (False, None)
        return (True, obj)


# ---------------------------------------------------------------------------
# platform selection / imports
# ---------------------------------------------------------------------------

def test_create_desktop_selects_platform_backend(monkeypatch):
    class StubWindows:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(desktop_mod, "WindowsDesktop", StubWindows)
    win = desktop_mod.create_desktop(platform="win32", max_width=640)
    assert isinstance(win, StubWindows)
    assert win.kwargs["max_width"] == 640
    assert isinstance(desktop_mod.create_desktop(platform="darwin"), DarwinDesktop)
    from bemtevi.core.linux import LinuxDesktop

    assert isinstance(desktop_mod.create_desktop(platform="linux"), LinuxDesktop)
    assert isinstance(desktop_mod.create_desktop(platform="linux2"), LinuxDesktop)
    assert isinstance(desktop_mod.create_desktop(fake=True, platform="darwin"), FakeDesktop)


def _run_fresh(code: str) -> subprocess.CompletedProcess:
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "src")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)


def test_import_macos_on_windows_does_not_require_pyobjc():
    proc = _run_fresh(
        "import sys, bemtevi.core.macos as m; "
        "assert 'Quartz' not in sys.modules; "
        "assert 'ApplicationServices' not in sys.modules; "
        "assert 'AppKit' not in sys.modules; "
        "assert m.DarwinDesktop"
    )
    assert proc.returncode == 0, proc.stderr


def test_core_modules_import_with_darwin_platform_and_no_wintypes():
    """Regression: ctypes.wintypes raises ValueError on darwin, so it must stay behind IS_WINDOWS."""
    code = "\n".join(
        [
            "import sys",
            "sys.platform = 'darwin'",
            "class BlockWintypes:",
            "    def find_spec(self, name, path=None, target=None):",
            "        if name == 'ctypes.wintypes':",
            "            raise ImportError('ctypes.wintypes blocked for darwin simulation')",
            "        return None",
            "sys.meta_path.insert(0, BlockWintypes())",
            "sys.modules.pop('ctypes.wintypes', None)",
            "mods = (",
            "    'bemtevi.core.winapi',",
            "    'bemtevi.core.act',",
            "    'bemtevi.core.background',",
            "    'bemtevi.core.hooks',",
            "    'bemtevi.core.screen',",
            "    'bemtevi.core.desktop',",
            "    'bemtevi.core.macos',",
            ")",
            "for mod in mods:",
            "    __import__(mod)",
        ]
    )
    proc = _run_fresh(code)
    assert proc.returncode == 0, proc.stderr


def test_screen_cursor_position_uses_quartz_on_macos(monkeypatch):
    from bemtevi.core import screen as screen_mod

    fake = FakeQuartz(location=(12.4, 34.6))
    monkeypatch.setitem(sys.modules, "Quartz", fake)
    monkeypatch.setattr(screen_mod.sys, "platform", "darwin")
    assert screen_mod.cursor_position() == (12, 35)


# ---------------------------------------------------------------------------
# observation fallbacks
# ---------------------------------------------------------------------------

def test_observe_capture_failure_degrades(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("sem permissão de gravação de tela")

    desk = DarwinDesktop()
    monkeypatch.setattr(macos_mod, "_quartz", boom)
    monkeypatch.setattr(macos_mod, "list_monitors", lambda: [MON])
    monkeypatch.setattr(macos_mod, "capture_screen", boom)
    obs = desk.observe(include_image=True, include_elements=True)
    assert obs.image is None
    assert obs.foreground is None
    assert obs.monitor == (0, 0, 1920, 1080)
    assert obs.capture == (0, 0, 1920, 1080)
    assert obs.image_size == (1280, 720)
    assert obs.elements == []
    assert any("Gravação de Tela" in n for n in obs.notes)


def test_missing_accessibility_permission_adds_hint(monkeypatch):
    fake = FakeQuartz(windows=[_cg_info()])
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    monkeypatch.setattr(macos_mod, "_ax", lambda: FakeAXUntrusted())
    monkeypatch.setattr(macos_mod, "list_monitors", lambda: [MON])
    monkeypatch.setattr(
        macos_mod, "capture_screen", lambda *a, **k: (b"jpeg", (320, 180), (0, 0, 1920, 1080))
    )
    obs = DarwinDesktop().observe(include_image=True, include_elements=True)
    assert obs.foreground is not None and obs.foreground.hwnd == 7
    assert obs.elements == []
    assert any("Conceda Acessibilidade" in n for n in obs.notes)


def test_ax_tree_enumerates_elements(monkeypatch):
    fake = FakeQuartz(windows=[_cg_info()])
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    monkeypatch.setattr(macos_mod, "_ax", lambda: FakeAX())
    monkeypatch.setattr(macos_mod, "list_monitors", lambda: [MON])
    obs = DarwinDesktop().observe(include_image=False, include_elements=True)
    assert [e.role for e in obs.elements] == ["AXWindow", "AXButton"]
    assert [e.depth for e in obs.elements] == [0, 1]
    btn = obs.elements[1]
    assert btn.id == 2 and btn.name == "Salvar" and btn.rect == (10, 10, 90, 40)


# ---------------------------------------------------------------------------
# input construction
# ---------------------------------------------------------------------------

def test_click_constructs_quartz_mouse_events(monkeypatch):
    fake = FakeQuartz()
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    desk = DarwinDesktop()
    assert desk.click(10, 20, button="right", count=2, duration_ms=0) is True
    assert [e["type"] for e in fake.posted] == [
        "mouse_moved",
        "right_down",
        "right_up",
        "right_down",
        "right_up",
    ]
    assert fake.posted[0]["pos"] == (10.0, 20.0)
    assert fake.posted[-1]["fields"][fake.kCGMouseEventClickState] == 2
    assert desk.cursor_pos() == (5, 6)
    assert desk.set_cursor_pos(3, 4) is True
    assert fake.warped == [(3.0, 4.0)]


def test_type_text_posts_unicode_and_enter(monkeypatch):
    fake = FakeQuartz()
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    desk = DarwinDesktop()
    assert desk.type_text("aé\n", interval_s=0) == 3
    texts = [e["text"] for e in fake.posted if e["kind"] == "key" and "text" in e]
    assert texts == ["a", "a", "é", "é"]
    codes = [e["code"] for e in fake.posted if e["kind"] == "key" and "text" not in e]
    assert codes == [36, 36]


def test_press_combo_sets_modifier_flags(monkeypatch):
    fake = FakeQuartz()
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    desk = DarwinDesktop()
    desk.press("cmd+shift+c")
    keys = [e for e in fake.posted if e["kind"] == "key"]
    assert [e["code"] for e in keys] == [8, 8]
    assert [e["down"] for e in keys] == [True, False]
    assert keys[0]["flags"] == (fake.kCGEventFlagMaskCommand | fake.kCGEventFlagMaskShift)


def test_scroll_posts_wheel_event(monkeypatch):
    fake = FakeQuartz()
    monkeypatch.setattr(macos_mod, "_quartz", lambda: fake)
    DarwinDesktop().scroll(10, 20, dx=1, dy=3)
    wheel = fake.posted[-1]
    assert wheel["kind"] == "wheel"
    assert wheel["wheels"] == (-3, 1)


# ---------------------------------------------------------------------------
# shell helpers
# ---------------------------------------------------------------------------

def test_open_and_clipboard_use_macos_commands(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((list(cmd), kwargs.get("input")))
        return SimpleNamespace(returncode=0, stdout="clip", stderr="")

    monkeypatch.setattr(macos_mod.subprocess, "run", fake_run)
    desk = DarwinDesktop()
    assert desk.open("https://example.com") == (True, "abrindo https://example.com")
    assert desk.clipboard_get() == "clip"
    assert desk.clipboard_set("hello") is True
    assert calls == [
        (["open", "https://example.com"], None),
        (["pbpaste"], None),
        (["pbcopy"], "hello"),
    ]
