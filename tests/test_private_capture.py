"""Synthetic capture only, including native frame metadata and Retina pixel density."""

from __future__ import annotations

import io
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from PIL import Image

from bemtevi.core import desktop, linux, macos, screen
from bemtevi.core.types import WindowInfo

MON = {"left": -1200, "top": -100, "width": 1200, "height": 900}


def window(rect):
    return WindowInfo(101, "Demo", "demo.exe", "Demo", rect)


@pytest.fixture(params=[desktop, linux, macos], ids=["windows", "linux", "macos"])
def backend(request, monkeypatch):
    module = request.param
    state = SimpleNamespace(fg=None, monitors=[MON])
    monkeypatch.setattr(module, "list_monitors", lambda: state.monitors)
    if module is desktop:
        monkeypatch.setattr(module, "IS_WINDOWS", True)
        monkeypatch.setattr(module, "enable_dpi_awareness", lambda: None)
        monkeypatch.setattr(module, "window_pid", lambda hwnd: 11)
        monkeypatch.setattr(module, "process_elevated", lambda pid: False)
        monkeypatch.setattr(module.windows, "app_foreground_window", lambda: state.fg)
        monkeypatch.setattr(module.windows, "foreground_window", lambda: pytest.fail("unexpected fallback"))
        monkeypatch.setattr(module.windows, "window_info", lambda hwnd: None)
        monkeypatch.setattr(module.windows, "list_windows", lambda **kwargs: [])
        monkeypatch.setattr(module.windows, "own_ui_pids", set)
        state.desk = module.WindowsDesktop(cursor=False)
    else:
        monkeypatch.setattr(macos, "_quartz", lambda: None)
        cls = linux.LinuxDesktop if module is linux else macos.DarwinDesktop
        state.desk = cls(cursor=False)
        monkeypatch.setattr(state.desk, "foreground", lambda: state.fg)
        monkeypatch.setattr(state.desk, "list_windows", lambda limit: [])
    return state


@pytest.fixture
def grabs(monkeypatch):
    monkeypatch.setattr(screen.privacy, "protected_rects", set)
    requests = []

    def grab(region):
        requests.append(region)
        scale = 2 if screen.sys.platform == "darwin" else 1
        size = region["width"] * scale, region["height"] * scale
        return SimpleNamespace(size=size, rgb=bytes(3 * size[0] * size[1]))

    monkeypatch.setattr(screen, "_native_capture_enabled", lambda: False)
    monkeypatch.setattr(screen, "_mss_ctor", lambda: lambda: nullcontext(SimpleNamespace(grab=grab)))
    return requests


@pytest.mark.parametrize("include_image", [True, False])
@pytest.mark.parametrize("case", ["missing", "invalid", "small", "outside", "missing_pin", "no_monitor"])
def test_bad_private_target_refuses_before_capture(backend, case, include_image, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("capture attempted")

    monkeypatch.setattr(screen, "_native_core", unexpected)
    monkeypatch.setattr(screen, "_native_capture_enabled", lambda: True)
    monkeypatch.setattr(screen, "_mss_ctor", unexpected)
    if case != "missing":
        rect = {
            "invalid": (-400, 0, -500, 100),
            "small": (-400, 0, -390, 10),
            "outside": (0, 0, 400, 200),
        }.get(case, (-400, 0, -100, 300))
        backend.fg = window(rect)
    if case == "no_monitor":
        backend.monitors = []
    with pytest.raises(RuntimeError, match="captura privada recusada"):
        backend.desk.observe(
            private=True, include_image=include_image, include_elements=False,
            target_hwnd=999 if case == "missing_pin" else None,
        )


@pytest.mark.parametrize("max_width", [150, 1280])
def test_private_mapping_is_identical_without_pixels(backend, grabs, monkeypatch, max_width):
    backend.fg = window((-1300, -200, -900, 100))
    monkeypatch.setattr(screen, "sys", SimpleNamespace(platform="darwin"))
    options = dict(private=True, include_elements=False, max_width=max_width)
    light = backend.desk.observe(include_image=False, **options)
    assert not grabs and light.image is None
    full = backend.desk.observe(include_image=True, **options)
    assert grabs == [{"left": -1200, "top": -100, "width": 300, "height": 200}]
    assert light.private and full.private
    assert light.capture == full.capture == (-1200, -100, 300, 200)
    assert light.image_size == full.image_size == ((150, 100) if max_width == 150 else (300, 200))
    assert light.map_to_screen(*light.image_size) == full.map_to_screen(*full.image_size) == (-900, 100)
    assert Image.open(io.BytesIO(full.image)).size == light.image_size


@pytest.mark.parametrize("mismatch", ["rect", "size", "jpeg"])
def test_native_frame_exceeding_private_region_is_discarded(monkeypatch, grabs, mismatch):
    crop = (-400, 10, 300, 200)
    wide = (1200, 900)
    frame = SimpleNamespace(
        capture=(-1200, -100, *wide) if mismatch == "rect" else crop,
        size=wide if mismatch == "size" else crop[2:],
        jpeg=screen._encode_jpeg(Image.new("RGB", wide if mismatch == "jpeg" else crop[2:], "red"), 72),
    )
    monkeypatch.setattr(screen, "_native_capture_enabled", lambda: True)
    monkeypatch.setattr(screen, "_native_core", lambda: SimpleNamespace(capture_frame=lambda *a, **kw: frame))
    jpeg, size, cap = screen.capture_screen(MON, crop, cursor=False)
    assert jpeg != frame.jpeg and size == crop[2:] and cap == crop
    assert grabs == [{"left": -400, "top": 10, "width": 300, "height": 200}]
