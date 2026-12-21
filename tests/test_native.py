from __future__ import annotations

import sys
import time

import pytest

from bemtevi.core import native

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason = "bemtevi-core is Windows-only")


@pytest.fixture
def core(monkeypatch):
    monkeypatch.setenv("BEMTEVI_NATIVE", "1")
    monkeypatch.delenv("BEMTEVI_CORE", raising=False)
    monkeypatch.delenv("BEMTEVI_CORE_PATH", raising=False)
    native.reset_native_for_tests()
    c = native.get_native()
    if c is None:
        pytest.skip("bemtevi-core binary not built/found: " + str(native.native_status().get("detail")))
    yield c
    native.reset_native_for_tests(close=True)


def test_disabled_and_missing_binary_fall_back_to_python(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_NATIVE", "auto")
    monkeypatch.setenv("BEMTEVI_CORE", str(tmp_path / "does-not-exist.exe"))
    native.reset_native_for_tests()
    st = native.native_status()
    assert st["mode"] == "auto" and st["available"] is False and st["path"] == ""
    assert native.get_native() is None
    monkeypatch.setenv("BEMTEVI_NATIVE", "0")
    native.reset_native_for_tests()
    st = native.native_status()
    assert st["mode"] == "off" and st["available"] is False
    assert native.get_native() is None


def test_native_info_monitors_and_foreground(core):
    info = core.info()
    assert info["ok"] is True and info["version"] and info["uia_ready"] is True
    mons = core.monitors()
    assert mons and all(k in mons[0] for k in ("left", "top", "width", "height", "is_primary"))
    assert sum(1 for m in mons if m["is_primary"]) == 1
    fg = core.foreground()
    assert fg is None or ("hwnd" in fg and "title" in fg and len(fg["rect"]) == 4)
    wins = core.windows(limit=5)
    assert isinstance(wins, list) and len(wins) <= 5


def test_native_capture_respects_max_width_and_crop(core):
    mon = core.monitors()[0]
    res = core.capture(mon, max_width=640, quality=60, cursor=True)
    img = res["image"]
    assert img[:2] == b"\xff\xd8" and len(img) > 2000
    w = int(mon["width"])
    expected_w = 640 if w > 640 else w
    assert res["image_w"] == expected_w and res["image_h"] > 0
    assert res["capture"] == [mon["left"], mon["top"], mon["width"], mon["height"]]
    # crop is clamped to the monitor in screen coordinates
    crop = (mon["left"] + 10, mon["top"] + 10, 300, 200)
    res2 = core.capture(mon, crop=crop, max_width=1280, quality=70)
    assert res2["capture"] == [mon["left"] + 10, mon["top"] + 10, 300, 200]
    assert (res2["image_w"], res2["image_h"]) == (300, 200)
    # crop extending beyond the monitor is clamped, not wrapped
    res3 = core.capture(mon, crop=(mon["left"] + mon["width"] - 50, mon["top"] + mon["height"] - 40, 500, 500), max_width=1280)
    assert res3["capture"][2] == 50 and res3["capture"][3] == 40
    # diff of the same image is 0; works on arbitrary JPEGs via the daemon too
    assert core.jpeg_diff(img, img) == 0.0


def test_native_uia_returns_element_dicts_and_validates(core):
    fg = core.foreground()
    if not fg or not fg.get("hwnd"):
        pytest.skip("no foreground window in this session")
    els = core.uia(fg["hwnd"], max_elements=25, budget_ms=2000)
    assert isinstance(els, list)
    for e in els[:10]:
        assert set(("id", "role", "name", "rect", "focused", "password", "enabled", "automation_id", "runtime_id")) <= set(e)
        l, t, r, b = e["rect"]
        assert r > l and b > t
    if els:
        assert core.validate(fg["hwnd"], els[0], budget_ms=2000) is True
        assert len({e["id"] for e in els}) == len(els)


def test_native_stream_emits_frames_and_stops(core):
    events: list[tuple[dict, bytes]] = []

    def listener(header: dict, blob: bytes) -> None:
        if str(header.get("event", "")).startswith("stream") or header.get("event") == "frame":
            events.append((header, blob))

    core.add_listener(listener)
    try:
        res = core.stream_start(fps=8.0, max_width=480, quality=60, mode="changes", threshold=0.0005, keepalive_ms=300)
        assert res["ok"] and res["started"]
        t0 = time.time()
        while not any(h.get("event") == "frame" for h, _ in events) and time.time() - t0 < 4.0:
            time.sleep(0.02)
        frames = [(h, b) for h, b in events if h.get("event") == "frame"]
        assert frames, "expected at least one streamed frame"
        h, blob = frames[0]
        assert blob[:2] == b"\xff\xd8" and h["image_w"] <= 480 and "capture_ms" in h and "diff" in h
        assert h["capture"] == [core.monitors()[0]["left"], core.monitors()[0]["top"], core.monitors()[0]["width"], core.monitors()[0]["height"]]
        assert core.stream_stop()["ok"] is True
        t0 = time.time()
        while not any(h.get("event") == "stream_stopped" for h, _ in events) and time.time() - t0 < 2.0:
            time.sleep(0.02)
        assert any(h.get("event") == "stream_stopped" for h, _ in events)
    finally:
        core.remove_listener(listener)


def test_core_modules_use_native_when_enabled(monkeypatch, core):
    from bemtevi.core import screen, uia, windows

    monkeypatch.setenv("BEMTEVI_NATIVE", "1")
    mons = screen.list_monitors()
    assert mons and "unique_id" in mons[0]
    jpeg, size, cap = screen.capture_screen(mons[0], max_width=640, quality=60)
    assert jpeg[:2] == b"\xff\xd8" and size[0] <= 640
    assert screen.image_diff_score(jpeg, jpeg) == 0.0
    fg = windows.foreground_window()
    if fg is not None:
        assert fg.hwnd > 0 and len(fg.rect) == 4
        els = uia.enumerate_window_elements(fg.hwnd, max_elements=15, budget_s=1.5)
        assert isinstance(els, list) and all(hasattr(e, "rect") for e in els)
    wins = windows.list_windows(limit=4)
    assert isinstance(wins, list) and len(wins) <= 4
    # core.bench works and returns percentiles
    bench = core.bench(n=4, max_width=640, quality=60)
    assert bench["ok"] and bench["n"] == 4 and bench["total_ms"]["p50"] > 0 and bench["capture_ms"]["p50"] >= 0
