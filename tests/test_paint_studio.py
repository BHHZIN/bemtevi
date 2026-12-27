"""The isolated JS Paint runner must not touch a physical desktop."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
try:
    import paint_studio as studio
finally:
    sys.path.pop(0)


def test_curve_keeps_endpoints_and_is_scaled_once():
    points = studio.path_points("M0 0 Q50 100 100 0 C125 70 175 70 200 0 L211 5")
    assert points[0] == (0, 0) and points[-1] == (422, 10)
    assert (200, 0) in points and (100, 100) in points
    assert (400, 0) in points and len(points) > 15
    _, color, size, pts = studio.parse("pen #fffAbC 0.5 M1 2 L342 399", studio.PORTRAIT)
    assert color == "#FFFABC" and size == 3 and pts == [(6, 12), (2052, 2394)]


def test_closed_polygon_avoids_near_double_clicks():
    _, _, _, pts = studio.parse("shape 111111 M4 5 L4.1 5.1 L60 35 L30 44 L20 15 Z")
    assert len(pts) == 5 and pts[0] == pts[-1]
    assert all(studio.math.dist(a, b) > 4.11 for a, b in zip(pts, pts[1:], strict=False))


@pytest.mark.parametrize(
    "bad",
    [
        "pen 112233 1 M3 5 C6 8 Z",
        "pen 112233 1 M3 5 M6 7",
        "fill 0 10 10",
        "pen 112233 0 M2 3",
        "shape 112233 M1200 0 L0 0 L100 100 Z",
        "oval FFFFFF 90 20 1 21",
        "open private.png",
        "erase 4 M2 3 L5 6",
        "dot 000000 3 100 170 5",
        "pen 123456 2 M00 0 Q99999 0 1 2",
        "pen FFFFFF 1 M50 50 Z L51 51",
        "pen EFEFEF 1 M50 50 l20 20",
        "dot 123456 0.2 100 130",
    ],
)
def test_bad_batch_never_reaches_input(bad):
    desk = object.__new__(studio.PaintDesktop)
    desk.surface = studio.LANDSCAPE
    desk.check = lambda: None
    desk.log = lambda **kwargs: None
    desk.snapshot = lambda: b""
    desk.apply = lambda *a: pytest.fail("a partially valid batch dispatched input")
    result = desk.respond("dot FFFFFF 3 15 15\n" + bad)
    assert "0 complete" in result[0].text and "Line 2" in result[0].text


def test_eraser_and_stop_are_scoped_to_one_session(tmp_path):
    _, _, width, pts = studio.parse("erase 1.25 M6 3 L20 20", studio.PORTRAIT)
    assert width == 8 and pts[0] == (36, 18)
    with pytest.raises(ValueError):
        studio.batch("undo\n" * 21)
    desk = object.__new__(studio.PaintDesktop)
    assert desk.real_pointer is False
    desk.out = tmp_path
    (tmp_path / "STOP").touch()
    with pytest.raises(InterruptedError):
        desk.respond("dot FFFFFF 3 15 15")


def test_art_checkpoint_must_match_its_previous_export(tmp_path):
    (tmp_path / "drawing.png").write_bytes(b"not an image")
    (tmp_path / "gestures.jsonl").write_text(json.dumps({"event": "snapshot", "sha256": "abc"}))
    with pytest.raises(ValueError, match="do not match"):
        studio.checkpoint(tmp_path, studio.PORTRAIT)
