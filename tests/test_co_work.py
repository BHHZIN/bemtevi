from __future__ import annotations

import pytest

from bemtevi.config import Config
from bemtevi.core import affinity as aff_mod
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import WindowInfo
from bemtevi.runtime import Runtime

A = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
B = {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}
_PIDS = {101: 1111, 202: 2222}
_RECTS = {101: (100, 100, 1100, 800), 202: (-1820, 60, -100, 980)}


@pytest.fixture(autouse=True)
def _fake_affinity_io(monkeypatch):
    monkeypatch.setattr(aff_mod, "_list_monitors", lambda: [A, B])
    monkeypatch.setattr(aff_mod, "_pid_of_hwnd", lambda h: _PIDS.get(int(h), 0))
    monkeypatch.setattr(aff_mod, "_rect_of_hwnd", lambda h: _RECTS.get(int(h), (0, 0, 0, 0)))


def _two_monitor_desktop() -> FakeDesktop:
    desk = FakeDesktop(monitors=[A, B])
    desk.windows = [
        WindowInfo(
            hwnd=101,
            title="Demo — Bloco de Notas",
            process="fakeapp.exe",
            class_name="FakeWindow",
            rect=(100, 100, 1100, 800),
            foreground=False,
        ),
        WindowInfo(
            hwnd=202,
            title="Brave",
            process="brave.exe",
            class_name="Chrome_WidgetWin_1",
            rect=(-1820, 60, -100, 980),
            foreground=True,
        ),
    ]
    desk.foreground_hwnd = 202  # human is using the other monitor
    return desk


def _runtime(desk, **overrides) -> Runtime:
    cfg = Config()
    for k, v in overrides.items():
        cfg.set(k, v)
    return Runtime(cfg, desktop=desk, hud=None, headless=True, no_hooks=True, fake=True)


def test_runtime_wires_monitor_affinity_scope_and_observes_pinned_window():
    desk = _two_monitor_desktop()
    rt = _runtime(desk)
    assert rt.monitor.scope_fn is not None

    # Pin the agent to Notepad on monitor A; human foreground stays Brave on B.
    notepad = desk.windows[0]
    rt.affinity.pin_window(101, notepad, [A, B])
    obs = rt.observe(include_image=False)
    assert obs.pinned is True
    assert obs.foreground is not None and obs.foreground.hwnd == 101
    assert obs.human_foreground is not None and obs.human_foreground.hwnd == 202
    assert obs.monitor == (0, 0, 1920, 1080)
    assert rt.affinity.pin is not None and rt.affinity.pin.hwnd == 101
    assert "humano: 'Brave'" in obs.text_summary() and "outro monitor" in obs.text_summary()

    # Input scoping: keys in the human's window on B are out of scope; agent window is in scope.
    assert rt.monitor.scope_fn(None, 202) is False
    assert rt.monitor.scope_fn((-500, 500), 202) is False
    assert rt.monitor.scope_fn(None, 101) is True
    assert rt.monitor.scope_fn((500, 500), 202) is True  # mouse on the agent's monitor

    # rebind forgets the pin; next observe binds to the human's foreground (B).
    rt.rebind_affinity("test")
    obs2 = rt.observe(include_image=False)
    assert obs2.pinned is False
    assert rt.affinity.pin is not None and rt.affinity.pin.hwnd == 202
    assert rt.affinity.pin.monitor == (-1920, 0, 1920, 1080)


def test_input_scope_global_disables_scoped_hooks_but_keeps_pinning():
    desk = _two_monitor_desktop()
    rt = _runtime(desk, **{"safety.input_scope": "global"})
    assert rt.affinity.enabled is True
    assert getattr(rt.monitor, "scope_fn", None) is None


def test_monitor_isolation_false_keeps_legacy_follow_foreground():
    desk = _two_monitor_desktop()
    rt = _runtime(desk, **{"desktop.monitor_isolation": False})
    rt.affinity.pin_window(101, desk.windows[0], [A, B])
    obs = rt.observe(include_image=False)
    assert rt.affinity.enabled is False
    assert obs.pinned is False
    assert obs.foreground is not None and obs.foreground.hwnd == 202
    assert obs.monitor == (-1920, 0, 1920, 1080)
