"""Offline checks for assisted Paint batching and per-shape verification."""

import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
try:
    from paint_native import PaintOutcome, PaintSession
    from paint_regions import bucket_targets, changes_within_shapes, group_gestures, shape_coverage
    from paint_workflow_bench import SyntheticPaint, fixture, trial
finally:
    sys.path.pop(0)

SKIN = (250, 208, 178)
WHITE = (255, 255, 255)
BOX = [(8, 8), (30, 8), (30, 30), (8, 30), (8, 8)]


def test_split_color_regions_are_bounded_and_filled_separately():
    frame = Image.new("RGB", (42, 42), WHITE)
    draw = ImageDraw.Draw(frame)
    draw.rectangle((8, 8, 30, 30), outline=SKIN)
    draw.line((19, 9, 19, 29), fill=SKIN)
    targets = bucket_targets(frame, BOX, SKIN)
    assert len(targets) == 2
    assert [size for size, _ in targets] == [210, 210]
    before = frame.copy()
    for _, seed in targets:
        ImageDraw.floodfill(frame, seed, SKIN)
    assert shape_coverage(frame, BOX, SKIN).complete
    assert changes_within_shapes(before, frame, [BOX])


def test_open_pencil_edges_never_authorize_an_escaping_bucket():
    frame = Image.new("RGB", (42, 42), WHITE)
    draw = ImageDraw.Draw(frame)
    draw.rectangle((8, 8, 30, 30), outline=SKIN)
    draw.point((8, 20), fill=WHITE)
    assert bucket_targets(frame, BOX, SKIN) == []
    assert not shape_coverage(frame, BOX, SKIN).complete


def test_concave_shape_does_not_accept_connected_color_in_exterior_notch():
    vertices = [(8, 8), (30, 8), (30, 14), (14, 14), (14, 30), (8, 30), (8, 8)]
    frame = Image.new("RGB", (42, 42), WHITE)
    ImageDraw.Draw(frame).line(vertices, fill=SKIN)
    frame.putpixel((18, 14), WHITE)
    assert bucket_targets(frame, vertices, SKIN) == []
    before = frame.copy()
    frame.putpixel((22, 22), SKIN)
    assert not changes_within_shapes(before, frame, [vertices])


def test_small_skin_region_failure_cannot_hide_in_background_pixels():
    points = [(10, 10), (14, 10), (14, 14), (10, 14), (10, 10)]
    frame = Image.new("RGB", (100, 100), WHITE)
    ImageDraw.Draw(frame).polygon(points, fill=SKIN)
    frame.putpixel((12, 12), WHITE)
    report = shape_coverage(frame, points, SKIN)
    assert report.expected == 9 and report.matched == 8
    assert not report.complete


def test_grouping_preserves_overlapping_layers_and_save_barrier():
    def shape(name, x, color=SKIN):
        return (name, "shape", color, 2, [(x, 8), (x + 5, 8), (x + 5, 15), (x, 8)])

    gestures = [shape("a", 5), shape("b", 25), shape("c", 27), ("save", "save", None, 0, []), shape("d", 60)]
    groups = list(group_gestures(gestures))
    assert [len(group) for group in groups] == [2, 1, 1, 1]
    assert [g for group in groups for g in group] == gestures


def test_grouped_synthetic_workflow_keeps_identical_pixels_and_checks_all_regions():
    regions = fixture()
    serial, grouped = trial(regions, grouped=False), trial(regions, grouped=True)
    assert serial["all_regions_pass"] and grouped["all_regions_pass"]
    assert serial["pixel_sha256"] == grouped["pixel_sha256"]
    assert grouped["observations"] < serial["observations"]
    assert grouped["tool_selects"] < serial["tool_selects"]
    assert grouped["palette_checks"] < serial["palette_checks"]
    assert grouped["completed"] == serial["completed"] == len(regions)
    # Both differently sized hands and knees have to pass their own check.
    for name in ("left hand", "right hand", "left knee", "right knee", "face"):
        assert grouped["coverage"][name]["pass"]


def test_dropped_bucket_marks_shape_incomplete_even_when_outline_is_visible():
    face = next(region for region in fixture() if region.name == "face")
    painter = SyntheticPaint(drop_fill=True)
    outcome = painter.paint_group([face.gesture()])[0]
    assert outcome.box is not None
    assert not outcome.complete
    assert painter.count == 1 and painter.completed == 0


def test_mcp_batch_saves_verified_partial_result_and_stops_after_incomplete_shape(tmp_path):
    session = object.__new__(PaintSession)
    session.folder = tmp_path
    session.crop = (0, 0, 16, 16)
    session.count = session.completed = 0
    session.audit = {}
    session.desktop = SimpleNamespace(touch=SimpleNamespace(contacts=0, points=0), pointer=SimpleNamespace(frames=0))
    session.check = session.start_batch = session.end_batch = session.verify_canvas = lambda: None
    session.log = lambda *args, **kwargs: None
    session.frame = lambda: Image.new("RGB", (16, 16), WHITE)
    saves, executed = [], []
    session.save = lambda: saves.append(True) or "verified"

    def paint_group(gestures):
        executed.extend(gestures)
        return [PaintOutcome((2, 2, 5, 6), 1.0), PaintOutcome((2, 2, 5, 6), 0.73, False)]

    session.paint_group = paint_group
    reply = session.respond(
        "shape FAD0B2 M10 10 L20 10 L20 20 L10 20 Z\n"
        "shape FAD0B2 M40 40 L50 40 L50 50 L40 50 Z\n"
        "pen FAD0B2 1 M60 60 L70 70"
    )
    assert len(executed) == 2 and saves == [True]
    assert "Stopped after 1 verified commands" in reply[0].text
    assert "line 2 (73.0% coverage)" in reply[0].text
    assert "Review this canvas" in reply[0].text
