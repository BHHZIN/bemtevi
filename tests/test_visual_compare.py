"""Visual comparison uses only synthetic, already-captured screenshot pixels."""

from __future__ import annotations

import io
import json
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw, ImageFilter

from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import Observation
from bemtevi.core.visual_compare import _dilate_edges, compare_regions
from bemtevi.core.visual_regions import (
    ComparisonRequest,
    VisualGate,
    evaluate_comparison,
    region_images,
    validate_rect,
)


def frame(reference: Image.Image, target: Image.Image) -> tuple[Observation, tuple, tuple]:
    # The offset also covers window captures on a monitor with negative origins.
    pad = 13
    width = reference.width + target.width + pad * 3
    height = max(reference.height, target.height) + pad * 2
    whole = Image.new("RGB", (width, height), "#414141")
    whole.paste(reference, (pad, pad))
    whole.paste(target, (reference.width + pad * 2, pad))
    buf = io.BytesIO()
    whole.save(buf, "PNG")
    obs = Observation(0, (-1920, 0, 1920, 1080), (-1800, 30, width, height),
                      whole.size, image=buf.getvalue(), image_mime="image/png", private=True, pinned=True)
    r = (pad, pad, pad + reference.width, pad + reference.height)
    t = (reference.width + pad * 2, pad, width - pad, pad + target.height)
    return obs, r, t


def drawing(size=(120, 100)):
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((38, 25, 60, 50), fill="#25bfb8")
    draw.rectangle((20, 53, 32, 75), fill="#535c65")
    return image


def test_equal_regions_are_full_match_and_json_serializable():
    ref = drawing()
    obs, r, t = frame(ref, ref)
    result = compare_regions(obs, r, t)
    m = result.metrics
    assert m["passed"] and m["similarity"] == m["pixel_match"] == m["mean_similarity"] == 1
    assert m["foreground_match"] == m["foreground_iou"] == m["foreground_coverage"] == 1
    assert m["foreground_precision"] == m["foreground_color_match"] == 1
    assert m["edge_iou"] == m["edge_coverage"] == m["edge_precision"] == 1
    assert m["mae"] == 0 and m["target_discrepancy_bbox"] is None and m["worst_target_regions"] == []
    assert m["reference"] == list(r) and m["target"] == list(t)
    assert not m["resampled"] and m["analysis_size"] == [120, 100]
    assert result.heatmap_png is None
    assert json.loads(json.dumps(m)) == m


def test_mostly_blank_target_with_missing_detail_does_not_pass():
    ref = Image.new("RGB", (210, 210), "white")
    ImageDraw.Draw(ref).rectangle((90, 91, 104, 105), fill="black")
    obs, r, t = frame(ref, Image.new("RGB", ref.size, "white"))
    m = compare_regions(obs, r, t).metrics
    assert m["pixel_match"] > .99
    assert m["similarity"] == m["foreground_coverage"] == 0
    assert m["foreground_match"] == m["edge_coverage"] == 0
    assert not m["passed"]


def test_unexpected_mark_on_blank_background_is_not_a_match():
    target = Image.new("RGB", (120, 80), "white")
    ImageDraw.Draw(target).rectangle((85, 17, 89, 25), fill="red")
    obs, r, t = frame(Image.new("RGB", target.size, "white"), target)
    m = compare_regions(obs, r, t).metrics
    assert not m["passed"] and m["foreground_match"] == 0
    assert m["foreground_coverage"] is None


def test_local_difference_coordinates_and_heatmap():
    ref = drawing()
    target = ref.copy()
    ImageDraw.Draw(target).rectangle((36, 22, 62, 51), fill="white")
    obs, r, t = frame(ref, target)
    result = compare_regions(obs, r, t, threshold=.97, include_heatmap=True)
    m = result.metrics
    assert m["target_discrepancy_bbox"] == [t[0] + 38, t[1] + 25, t[0] + 61, t[1] + 51]
    assert not m["passed"]
    assert .0 < m["edge_iou"] < 1.0 and 0 < m["foreground_coverage"] < 1
    assert 1 <= len(m["worst_target_regions"]) <= 4
    assert all(t[0] <= sub["rect"][0] < sub["rect"][2] <= t[2] for sub in m["worst_target_regions"])
    assert any(region["missing_foreground_pixels"] > 0 for region in m["worst_target_regions"])
    assert result.heatmap_png is not None
    with Image.open(io.BytesIO(result.heatmap_png)) as heatmap:
        assert heatmap.size == ref.size
        assert heatmap.getpixel((49, 35)) != heatmap.getpixel((0, 0))
        assert heatmap.getpixel((0, 0)) == (16, 24, 39)


def test_regional_feedback_distinguishes_missing_shape_extra_shape_and_wrong_color():
    ref = Image.new("RGB", (160, 160), "white")
    draw = ImageDraw.Draw(ref)
    draw.rectangle((4, 5, 23, 26), fill="#e8a086")
    draw.rectangle((89, 6, 108, 26), fill="#144132")
    target = ref.copy()
    draw = ImageDraw.Draw(target)
    draw.rectangle((4, 5, 23, 26), fill="white")
    draw.rectangle((89, 6, 108, 26), fill="#2fa7a7")
    draw.rectangle((46, 86, 65, 106), fill="black")
    obs, r, t = frame(ref, target)
    metrics = compare_regions(obs, r, t).metrics
    assert metrics["foreground_coverage"] < 1 and metrics["foreground_precision"] < 1
    assert metrics["foreground_color_match"] == 0
    assert metrics["edge_coverage"] < 1 and metrics["edge_precision"] < 1
    areas = metrics["worst_target_regions"]
    missing = next(region for region in areas if region["missing_foreground_pixels"])
    wrong_color = next(region for region in areas if region["color_mismatch_pixels"])
    extra = next(region for region in areas if region["extra_foreground_pixels"])
    assert missing["target_discrepancy_bbox"] == [t[0] + 4, t[1] + 5, t[0] + 24, t[1] + 27]
    assert missing["reference_discrepancy_bbox"] == [r[0] + 4, r[1] + 5, r[0] + 24, r[1] + 27]
    assert missing["missing_foreground_pixels"] == 440 and not missing["color_mismatch_pixels"]
    assert wrong_color["color_mismatch_pixels"] == 420 and not wrong_color["missing_foreground_pixels"]
    assert extra["extra_foreground_pixels"] == 420 and not extra["missing_foreground_pixels"]
    by_issue = {item["issue"]: item for item in metrics["issue_regions"]}
    assert by_issue["missing_foreground"]["target_rect"] == missing["target_discrepancy_bbox"]
    assert by_issue["missing_foreground"]["reference_rect"] == missing["reference_discrepancy_bbox"]
    assert by_issue["missing_foreground"]["reference_rgb"] == [232, 160, 134]
    assert by_issue["missing_foreground"]["target_rgb"] == [255, 255, 255]
    assert by_issue["missing_foreground"]["analysis_pixels"] == 440
    assert by_issue["color_mismatch"]["reference_rgb"] == [20, 65, 50]
    assert by_issue["color_mismatch"]["target_rgb"] == [47, 167, 167]
    assert by_issue["extra_foreground"]["target_rgb"] == [0, 0, 0]
    assert by_issue["missing_edge"]["analysis_pixels"] > 0
    assert len(by_issue) <= 5 and "target_rgb" not in by_issue["missing_edge"]


def test_native_detail_pairs_and_anisotropic_frame_mapping():
    ref = drawing()
    target = ref.copy()
    ImageDraw.Draw(target).rectangle((36, 22, 62, 51), fill="white")
    obs, r, t = frame(ref, target)
    obs = replace(obs, capture=(-1800, -30, obs.image_size[0] * 2, obs.image_size[1] * 3))
    result = compare_regions(obs, r, t, include_details=True)
    geometry = result.metrics["frame_geometry"]
    assert geometry["image_size"] == list(obs.image_size)
    assert geometry["capture_screen_xywh"] == list(obs.capture)
    assert geometry["screen_pixels_per_image_pixel"] == [2, 3]
    assert 2 <= len(result.detail_regions) <= 4 and len(result.detail_regions) % 2 == 0
    with Image.open(io.BytesIO(obs.image)) as original:
        for label, box, png in result.detail_regions:
            parent = r if label.endswith("reference") else t
            assert parent[0] <= box[0] < box[2] <= parent[2]
            assert parent[1] <= box[1] < box[3] <= parent[3]
            with Image.open(io.BytesIO(png)) as detail:
                assert detail.size == (box[2] - box[0], box[3] - box[1])
                assert detail.tobytes() == original.crop(box).convert("RGB").tobytes()
    assert not compare_regions(obs, r, t).detail_regions
    request = ComparisonRequest(reference=r, target=t, include_details=True)
    assert evaluate_comparison(obs, request).detail_regions


def test_detail_budget_can_omit_crops_without_changing_verification(monkeypatch):
    obs, r, t = frame(drawing(), Image.new("RGB", (120, 100), "white"))
    normal = compare_regions(obs, r, t)
    monkeypatch.setattr("bemtevi.core.visual_compare._MAX_DETAIL_PIXELS", 1)
    detail = compare_regions(obs, r, t, include_details=True)
    assert not detail.detail_regions
    assert detail.metrics == normal.metrics


def test_small_missing_detail_is_ranked_alongside_large_uniform_color_errors():
    ref = Image.new("RGB", (160, 160), "white")
    target = ref.copy()
    reference_draw = ImageDraw.Draw(ref)
    target_draw = ImageDraw.Draw(target)
    for x in (4, 44, 84, 124):
        reference_draw.rectangle((x, 4, x + 30, 34), fill="#145080")
        target_draw.rectangle((x, 4, x + 30, 34), fill="#601c50")
    reference_draw.rectangle((142, 142, 148, 150), fill="black")
    obs, r, t = frame(ref, target)
    result = compare_regions(obs, r, t)
    areas = result.metrics["worst_target_regions"]
    assert len(areas) == 4
    assert any(region["target_discrepancy_bbox"] == [t[0] + 142, t[1] + 142, t[0] + 149, t[1] + 151]
               and region["missing_edge_pixels"] > 0 for region in areas)


def test_varied_perimeter_uses_edge_feedback_without_guessing_a_background():
    ref = Image.new("RGB", (100, 100), "black")
    draw = ImageDraw.Draw(ref)
    draw.rectangle((0, 0, 49, 49), fill="red")
    draw.rectangle((50, 0, 99, 49), fill="green")
    draw.rectangle((0, 50, 49, 99), fill="blue")
    draw.rectangle((10, 10, 20, 20), fill="white")
    target = ref.copy()
    ImageDraw.Draw(target).rectangle((10, 10, 20, 20), fill="red")
    obs, r, t = frame(ref, target)
    metrics = compare_regions(obs, r, t).metrics
    assert metrics["foreground_precision"] is None and metrics["foreground_color_match"] is None
    assert metrics["edge_coverage"] < 1
    assert any(region["missing_edge_pixels"] > 0 for region in metrics["worst_target_regions"])
    assert all("missing_foreground_pixels" not in region for region in metrics["worst_target_regions"])


def test_gate_verifies_digest_and_reports_similarity_using_one_frame_decode(monkeypatch):
    ref = drawing()
    obs, r, t = frame(ref, ref)
    obs = replace(obs, foreground=FakeDesktop().observe().foreground)
    gate = VisualGate.register(obs, ComparisonRequest(reference=r, target=t, verify_on_done=True))
    original_open = Image.open
    calls = []

    def counted_open(*args, **kwargs):
        calls.append(1)
        return original_open(*args, **kwargs)

    monkeypatch.setattr(Image, "open", counted_open)
    first = gate.evaluate(obs).metrics
    assert len(calls) == 1 and first["passed"]
    assert first["reference_digest"] == gate.reference_hash.hex()
    changed_target = frame(ref, Image.new("RGB", ref.size, "white"))[0]
    second = gate.evaluate(replace(obs, image=changed_target.image)).metrics
    assert len(calls) == 2 and second["reference_digest"] == first["reference_digest"] and not second["passed"]
    changed_ref = frame(Image.new("RGB", ref.size, "white"), ref)[0]
    with pytest.raises(TargetUnavailable, match="reference changed"):
        gate.evaluate(replace(obs, image=changed_ref.image))
    assert len(calls) == 3
    assert "reference_digest" not in compare_regions(obs, r, t).metrics


def test_gate_detects_visible_alpha_change_and_consistent_detail_crop():
    frame_image = Image.new("RGBA", (40, 20), (0, 0, 0, 0))

    def observation(image):
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return Observation(0, (0, 0, 40, 20), (0, 0, 40, 20), image.size,
                           image=buf.getvalue(), image_mime="image/png", foreground=FakeDesktop().observe().foreground)

    first = observation(frame_image)
    request = ComparisonRequest(reference=(0, 0, 20, 20), target=(20, 0, 40, 20), verify_on_done=True)
    gate = VisualGate.register(first, request)
    assert gate.evaluate(first).metrics["passed"]
    crops = region_images(first, [(0, 0, 20, 20)])
    with Image.open(io.BytesIO(crops[0][1])) as crop:
        assert crop.getpixel((0, 0)) == (255, 255, 255)
    frame_image.putpixel((10, 10), (0, 0, 0, 255))
    with pytest.raises(TargetUnavailable, match="reference changed"):
        gate.evaluate(observation(frame_image))


@pytest.mark.parametrize("size", [(3, 3), (3, 19), (25, 20)])
def test_fast_edge_dilation_matches_maximum_filter(size):
    edges = Image.new("L", size)
    for y in range(1, size[1] - 1):
        for x in range(1, size[0] - 1):
            if (x + y) % 2 == 0:
                edges.putpixel((x, y), 255)
    assert _dilate_edges(edges).tobytes() == edges.filter(ImageFilter.MaxFilter(3)).tobytes()


def test_different_resolution_uses_smaller_grid_and_maps_differences_back():
    ref = drawing()
    large = ref.resize((240, 200), Image.Resampling.NEAREST)
    obs, r, t = frame(ref, large)
    m = compare_regions(obs, r, t).metrics
    assert m["resampled"] and m["analysis_size"] == [120, 100]
    assert m["aspect_ratio_similarity"] == 1 and m["similarity"] == 1
    ImageDraw.Draw(large).rectangle((0, 0, 5, 7), fill="red")
    obs, r, t = frame(ref, large)
    m = compare_regions(obs, r, t, tolerance=0).metrics
    assert m["target_discrepancy_bbox"] == [t[0], t[1], t[0] + 6, t[1] + 8]
    squeezed = ref.resize((60, 100), Image.Resampling.BOX)
    obs, r, t = frame(ref, squeezed)
    m = compare_regions(obs, r, t).metrics
    assert m["aspect_ratio_similarity"] == .5 and m["analysis_size"] == [60, 100]
    assert m["similarity"] <= .5 and not m["passed"]


def test_tolerance_handles_small_color_differences_and_blur_detects_edges():
    a = Image.new("RGB", (60, 40), (64, 100, 120))
    b = Image.new("RGB", (60, 40), (74, 106, 124))
    obs, r, t = frame(a, b)
    m = compare_regions(obs, r, t, tolerance=10).metrics
    assert m["passed"] and m["similarity"] == 1 and m["mae"] > 0
    assert not compare_regions(obs, r, t, tolerance=9).metrics["passed"]
    ref = drawing()
    obs, r, t = frame(ref, ref.filter(ImageFilter.GaussianBlur(4)))
    assert compare_regions(obs, r, t, threshold=.99).metrics["edge_coverage"] < 1


@pytest.mark.parametrize("bad", [(-1, 0, 5, 5), (0, 0, 1_000_000_000, 5), (5, 5, 5, 5), (9, 5, 3, 8),
                                 (0.0, 0, 2, 2), (False, 0, 2, 2), (0, 2), None])
def test_regions_reject_bad_or_out_of_frame_geometry(bad):
    ref = drawing()
    obs, r, t = frame(ref, ref)
    with pytest.raises(ValueError):
        compare_regions(obs, bad, t)
    with pytest.raises(ValueError):
        compare_regions(obs, r, bad)
    with pytest.raises(ValueError):
        validate_rect(bad, obs.image_size)


def test_strict_comparison_request_coordinates_and_animated_frame_rejected():
    with pytest.raises(ValueError):
        ComparisonRequest(reference=(True, 0, 5, 5), target=(6, 6, 10, 10))
    with pytest.raises(ValueError):
        ComparisonRequest(reference=(0.0, 0, 5, 5), target=(6, 6, 10, 10))
    obs, r, t = frame(drawing(), drawing())
    buf = io.BytesIO()
    Image.new("RGB", obs.image_size, "black").save(
        buf, "GIF", save_all=True, append_images=[Image.new("RGB", obs.image_size, "white")], duration=100)
    animated = replace(obs, image=buf.getvalue(), image_mime="image/gif")
    with pytest.raises(ValueError):
        region_images(animated, [r])
    with pytest.raises(ValueError):
        compare_regions(animated, r, t)


def test_reject_invalid_image_and_mismatched_metadata(monkeypatch):
    ref = drawing()
    obs, r, t = frame(ref, ref)
    original_open = Image.open

    def memory_only(source, *args, **kwargs):
        assert isinstance(source, io.BytesIO)
        return original_open(source, *args, **kwargs)

    monkeypatch.setattr(Image, "open", memory_only)
    assert compare_regions(obs, r, t).metrics["passed"]
    for invalid in (replace(obs, image=None), replace(obs, image=b"not an image"),
                    replace(obs, image_size=(obs.image_size[0] + 1, obs.image_size[1]))):
        with pytest.raises(ValueError):
            compare_regions(invalid, r, t)


@pytest.mark.parametrize("kwargs", [{"threshold": float("nan")}, {"threshold": 1.01}, {"threshold": True},
                                    {"threshold": -.1}, {"tolerance": -1}, {"tolerance": 256},
                                    {"tolerance": True}, {"tolerance": 1.5}])
def test_validation_for_metric_threshold_and_tolerance(kwargs):
    obs, r, t = frame(drawing(), drawing())
    with pytest.raises(ValueError):
        compare_regions(obs, r, t, **kwargs)


def test_analysis_pixel_cap_and_one_pixel_areas():
    ref = Image.new("RGB", (1200, 1000), "white")
    obs, r, t = frame(ref, ref)
    m = compare_regions(obs, r, t).metrics
    assert m["analysis_size"][0] * m["analysis_size"][1] <= 1_000_000
    assert m["resampled"] and m["passed"]
    tiny_r, tiny_t = (r[0], r[1], r[0] + 1, r[1] + 1), (t[0], t[1], t[0] + 1, t[1] + 1)
    m = compare_regions(obs, tiny_r, tiny_t, tolerance=255, include_heatmap=True).metrics
    assert m["passed"] and m["edge_iou"] is None
