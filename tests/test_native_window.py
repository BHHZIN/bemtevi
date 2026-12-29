"""Exact native window capture protocol without desktop capture or input."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from bemtevi.core import native, privacy
from bemtevi.core.affinity import TargetUnavailable

HWND, PID, RECT = 5001, 4002, (-200, 10, -198, 12)
PIXELS = bytes((0, 0, 255, 255, 0, 255, 0, 255, 255, 0, 0, 255, 33, 44, 55, 0))


@pytest.fixture
def window(monkeypatch):
    state = {"pid": PID, "rect": RECT, "visible": True, "minimized": False, "reads": 0}

    def owner(_hwnd):
        state["reads"] += 1
        return state["pid"]

    monkeypatch.setattr(native, "IS_WINDOWS", True)
    monkeypatch.setattr(privacy, "check_hwnd", owner)
    monkeypatch.setitem(__import__("sys").modules, "win32gui", SimpleNamespace(
        GetWindowRect=lambda _: state["rect"], IsWindowVisible=lambda _: state["visible"],
        IsIconic=lambda _: state["minimized"],
    ))
    return state


def reply(**updates):
    return {"ok": True, "backend": "wgc_window", "format": "bgra8", "hwnd": HWND,
            "pid": PID, "rect": list(RECT), "image_w": 2, "image_h": 2, "blob": len(PIXELS),
            "_blob": PIXELS, **updates}


def test_exact_window_pixels_are_lossless_and_hidden_alpha_is_black(monkeypatch, window):
    core = native.NativeCore(Path("unused.exe"))
    calls = []

    def request(command, **kwargs):
        calls.append((command, kwargs))
        return reply()

    monkeypatch.setattr(core, "request", request)
    with core.capture_window(HWND, PID, RECT) as image:
        assert image.mode == "RGB" and image.size == (2, 2)
        assert [image.getpixel((x, y)) for y in range(2) for x in range(2)] == [
            (255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0),
        ]
    assert window["reads"] == 3
    assert calls == [("capture_window", {"timeout": 2.0, "hwnd": HWND, "pid": PID, "rect": list(RECT)})]


@pytest.mark.parametrize("fields", [
    {"hwnd": HWND + 1}, {"pid": PID + 1}, {"rect": [-200, 10, -197, 12]},
    {"image_w": 3}, {"image_w": 2.0}, {"format": "jpeg"}, {"backend": "gdi"},
    {"_blob": PIXELS[:-1]}, {"blob": 4}, {"ok": False},
])
def test_reject_malformed_native_response_and_cool_down_exact_target(monkeypatch, window, fields):
    core = native.NativeCore(Path("unused.exe"))
    calls = []

    def request(command, **kwargs):
        calls.append(command)
        return reply(**fields)

    monkeypatch.setattr(core, "request", request)
    with pytest.raises(native.NativeCaptureError):
        core.capture_window(HWND, PID, RECT)
    with pytest.raises(native.NativeCaptureError, match="cooling down"):
        core.capture_window(HWND, PID, RECT)
    assert calls == ["capture_window"]


@pytest.mark.parametrize("change", ["pid", "rect", "visible", "minimized"])
def test_changed_target_after_native_capture_is_never_returned(monkeypatch, window, change):
    core = native.NativeCore(Path("unused.exe"))
    calls = []

    def request(command, **kwargs):
        calls.append(command)
        if command == "capture_window":
            window[change] = {"pid": PID + 1, "rect": (0, 0, 2, 2), "visible": False, "minimized": True}[change]
        return reply()

    monkeypatch.setattr(core, "request", request)
    with pytest.raises(TargetUnavailable):
        core.capture_window(HWND, PID, RECT)
    assert calls == ["capture_window", "release_window_capture"]


def test_native_quiet_frame_and_timeout_allow_immediate_fallback(monkeypatch, window):
    core = native.NativeCore(Path("unused.exe"))
    calls = []
    now = [10.0]
    monkeypatch.setattr(native.time, "monotonic", lambda: now[0])

    def request(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise RuntimeError("wgc window: no newly rendered frame")
        raise TimeoutError("native hung")

    monkeypatch.setattr(core, "request", request)
    with pytest.raises(native.NativeCaptureError, match="no newly rendered"):
        core.capture_window(HWND, PID, RECT)
    with pytest.raises(native.NativeCaptureError, match="cooling down"):
        core.capture_window(HWND, PID, RECT)
    now[0] += 0.5
    with pytest.raises(native.NativeCaptureTimeout):
        core.capture_window(HWND, PID, RECT)
    now[0] += 1.0
    with pytest.raises(native.NativeCaptureError, match="cooling down"):
        core.capture_window(HWND, PID, RECT)
    assert calls == ["capture_window", "capture_window"]


def test_missing_sidecar_and_release_never_trigger_monitor_capture(monkeypatch):
    monkeypatch.setattr(native, "get_native", lambda **kw: None)
    monkeypatch.setattr(native, "_INSTANCE", None)
    with pytest.raises(native.NativeUnavailable):
        native.capture_window(HWND, PID, RECT)
    native.release_window_capture(HWND, PID)
