from __future__ import annotations

import io
import time

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.core.stream import (
    Frame,
    FrameRing,
    LocalFrameSource,
    compose_strip,
    ease_out_cubic,
    glide_positions,
)
from bemtevi.runtime import Runtime


def _jpeg(color=(30, 60, 90), size=(640, 360), box=None) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, color)
    if box:
        ImageDraw.Draw(img).rectangle(box, fill=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    return buf.getvalue()


def test_frame_ring_evicts_old_frames_and_tracks_motion():
    ring = FrameRing(ring_s=0.5, max_frames=50)
    t0 = 100.0
    ring.push(Frame(1, t0, _jpeg(), diff=1.0), motion_threshold=0.01)
    assert ring.latest().seq == 1
    ring.push(Frame(2, t0 + 0.1, _jpeg(), diff=0.0), motion_threshold=0.01)
    m = ring.motion(now=t0 + 0.2, quiet_s=0.8)
    assert m["active"] is True and m["last_motion_ms_ago"] == 200
    # after quiet_s the motion state decays
    assert ring.motion(now=t0 + 1.0, quiet_s=0.8)["active"] is False
    # frames older than ring_s are evicted on push
    ring.push(Frame(3, t0 + 0.9, _jpeg(), diff=0.2), motion_threshold=0.01)
    seqs = [f.seq for f in ring.snapshot()]
    assert seqs == [3]
    assert ring.motion(now=t0 + 1.0)["active"] is True
    assert ring.motion(now=t0 + 1.0)["score"] == 0.2
    ring.clear()
    assert ring.latest() is None and ring.motion(now=t0 + 1.0)["active"] is False


def test_wait_quiet_returns_when_static_and_times_out_when_moving():
    ring = FrameRing(ring_s=2.0)
    now = time.monotonic()
    ring.push(Frame(1, now, _jpeg(), diff=1.0))
    ok, waited = ring.wait_quiet(0.15, quiet_s=5.0, poll_s=0.02)
    assert ok is False and waited >= 0.12
    ring.clear()
    ok, _ = ring.wait_quiet(0.3, quiet_s=0.5, poll_s=0.02)
    assert ok is True


def test_compose_strip_produces_valid_jpeg_with_two_or_more_tiles():
    a = _jpeg((10, 20, 30), box=(50, 50, 300, 120))
    b = _jpeg((10, 20, 30), box=(50, 50, 500, 120))
    strip = compose_strip([a, b], labels=["antes", "agora"], tile_w=300)
    assert strip[:2] == b"\xff\xd8"
    from PIL import Image

    im = Image.open(io.BytesIO(strip))
    # 2 tiles * 300 + gap 4 ; tile height = 360 * 300/640 = 169 + label 22
    assert im.width == 604 and im.height == 169 + 22
    single = compose_strip([Frame(1, 0.0, a)], labels=["agora"], tile_w=200, gap=0)
    assert Image.open(io.BytesIO(single)).width == 200
    assert compose_strip([], labels=[]) == b""
    assert compose_strip([b"not-a-jpeg"], labels=["x"]) == b""


def test_glide_positions_are_monotonic_and_end_exactly_at_target():
    pts = glide_positions((0, 0), (100, 50), duration_ms=160, fps=60)
    assert len(pts) == 10 and pts[-1] == (100, 50)
    xs = [p[0] for p in pts]
    assert xs == sorted(xs) and xs[0] > 0
    assert ease_out_cubic(0.0) == 0.0 and ease_out_cubic(1.0) == 1.0 and ease_out_cubic(0.5) > 0.5
    assert glide_positions((5, 5), (9, 9), duration_ms=0) == [(9, 9)]


def test_local_frame_source_python_fallback_captures_and_stops():
    cfg = Config()
    rt = Runtime(cfg, desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    src = LocalFrameSource(rt, cfg, max_width=480, fps=8.0)
    got: list[Frame] = []
    src.on_frame = got.append
    assert src.start() == "python"
    t0 = time.time()
    while not got and time.time() - t0 < 3.0:
        time.sleep(0.02)
    src.stop()
    assert got and got[0].image[:2] == b"\xff\xd8"
    assert got[0].diff == 1.0  # first frame always counts as a change
    assert src.mode == "idle" and src.ring.latest() is None
    rt.stop()
















def test_glide_curve_is_eased_curved_and_ends_exactly_at_target():
    from bemtevi.core.stream import ease_in_out_cubic, glide_curve

    assert ease_in_out_cubic(0.0) == 0.0 and ease_in_out_cubic(0.5) == 0.5 and ease_in_out_cubic(1.0) == 1.0
    assert ease_in_out_cubic(0.25) < 0.25 and ease_in_out_cubic(0.75) > 0.75

    start, end = (100.0, 100.0), (500.0, 300.0)
    path = glide_curve(start, end, duration_ms=260, fps=120)
    assert len(path) >= 24 and path[-1] == (500, 300)
    # progress along x is monotonic (no overshoot), but the path bows off the straight line (arc)
    xs = [p[0] for p in path]
    assert xs == sorted(xs) and path[0][0] >= 100
    def straight_y_at(x: float) -> float:
        return start[1] + (end[1] - start[1]) * (x - start[0]) / (end[0] - start[0])

    assert max(abs(y - straight_y_at(x)) for x, y in path) >= 2.0
    # much smoother than the old coarse glide: full 120 Hz sample count
    assert len(path) == round(0.26 * 120)
    assert glide_curve((10, 10), (10, 10), 260) == [(10, 10)]
    assert glide_curve(start, end, duration_ms=0) == [(500, 300)]
