"""Compare two regions of an already authorized screenshot.

The comparison produces feedback about the result, not drawing instructions.
All coordinates are image-space, with exclusive right/bottom edges. No input,
capture, file access, persistent image state or external model is involved.
"""

from __future__ import annotations

import hashlib
import io
import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

from .affinity import TargetUnavailable
from .types import Observation

Rect = tuple[int, int, int, int]
_MAX_FRAME_PIXELS = 24_000_000
_MAX_ANALYSIS_PIXELS = 1_000_000
_MAX_IMAGE_BYTES = 128 * 1024 * 1024
_MAX_DETAIL_PIXELS = 1_000_000


@dataclass(frozen=True)
class VisualComparison:
    metrics: dict[str, Any]
    heatmap_png: bytes | None = None
    detail_regions: tuple[tuple[str, Rect, bytes], ...] = ()
    # Used only to bind a local notebook routine to its visual reference.
    reference_id: str = ""


def _rectangle(rect: Rect, size: tuple[int, int], label: str) -> Rect:
    if not isinstance(rect, (tuple, list)) or len(rect) != 4 or any(type(v) is not int for v in rect):
        raise ValueError(f"{label}: expected four integer image coordinates")
    left, top, right, bottom = rect
    width, height = size
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError(f"{label}: region must be inside the current image ({width}x{height})")
    return left, top, right, bottom


def _analysis_size(reference: Rect, target: Rect) -> tuple[int, int]:
    width = min(reference[2] - reference[0], target[2] - target[0])
    height = min(reference[3] - reference[1], target[3] - target[1])
    if width * height > _MAX_ANALYSIS_PIXELS:
        scale = math.sqrt(_MAX_ANALYSIS_PIXELS / (width * height))
        width = max(1, int(width * scale))
        height = max(1, int(height * scale))
        # A very narrow image can hit the one-pixel floor above.
        if width * height > _MAX_ANALYSIS_PIXELS:
            if width >= height:
                width = max(1, _MAX_ANALYSIS_PIXELS // height)
            else:
                height = max(1, _MAX_ANALYSIS_PIXELS // width)
    return width, height


def _rgb_crop(crop: Image.Image, size: tuple[int, int]) -> Image.Image:
    if "A" in crop.getbands() or "transparency" in crop.info:
        rgba = crop.convert("RGBA")
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
    else:
        rgb = crop.convert("RGB")
    return rgb if rgb.size == size else rgb.resize(size, Image.Resampling.BOX)


def _max_channel(rgb: Image.Image) -> Image.Image:
    red, green, blue = rgb.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def _count(mask: Image.Image) -> int:
    return mask.histogram()[255]


def _foreground_background(reference: Image.Image, tolerance: int) -> tuple[int, int, int] | None:
    """Estimate a flat background only when most of the reference perimeter agrees.

    This is a guarded heuristic, useful for drawings and individual UI controls.
    Photographs and complex screens with varied borders use global metrics instead.
    """
    width, height = reference.size
    if width < 3 or height < 3:
        return None
    # Sample at most 512 pixels per side. Avoid a Python loop over the frame.
    pixels: list[tuple[int, int, int]] = []
    for bounds in ((0, 0, width, 1), (0, height - 1, width, height),
                   (0, 0, 1, height), (width - 1, 0, width, height)):
        edge = reference.crop(bounds)
        edge.thumbnail((512, 512), Image.Resampling.NEAREST)
        raw = edge.tobytes()
        pixels.extend(zip(raw[::3], raw[1::3], raw[2::3], strict=True))
    bins = Counter((r // 16, g // 16, b // 16) for r, g, b in pixels)
    winner, _ = bins.most_common(1)[0]
    members = [pixel for pixel in pixels if tuple(v // 16 for v in pixel) == winner]
    background = tuple(round(sum(p[channel] for p in members) / len(members)) for channel in range(3))
    consistency = min(32, max(12, tolerance))
    close = sum(max(abs(a - b) for a, b in zip(pixel, background, strict=True)) <= consistency for pixel in pixels)
    return background if close / len(pixels) >= 0.65 else None


def _foreground_metrics(reference: Image.Image, target: Image.Image, mismatch: Image.Image,
                        tolerance: int, identical: bool) -> tuple[dict, dict[str, Image.Image]]:
    metrics = dict.fromkeys(("foreground_match", "foreground_coverage", "foreground_iou",
                             "foreground_precision", "foreground_color_match"))
    background = _foreground_background(reference, tolerance)
    if background is None:
        return metrics, {}
    significance = min(255, max(24, tolerance + 6))
    base = Image.new("RGB", reference.size, background)
    lut = [255 if v > significance else 0 for v in range(256)]
    ref_mask = _max_channel(ImageChops.difference(reference, base)).point(lut)
    target_mask = ref_mask if identical else _max_channel(ImageChops.difference(target, base)).point(lut)
    union = ImageChops.lighter(ref_mask, target_mask)
    total = _count(union)
    if not total:
        return metrics, {}
    overlap = ImageChops.darker(ref_mask, target_mask)
    both = _count(overlap)
    ref_total = _count(ref_mask)
    target_total = _count(target_mask)
    # Only above-tolerance discrepancies are classified. This avoids treating small
    # background deviations or an antialiased occupancy boundary as a wrong color.
    masks = {
        "missing_foreground_pixels": ImageChops.darker(ImageChops.subtract(ref_mask, target_mask), mismatch),
        "extra_foreground_pixels": ImageChops.darker(ImageChops.subtract(target_mask, ref_mask), mismatch),
        "color_mismatch_pixels": ImageChops.darker(overlap, mismatch),
    }
    metrics.update(
        foreground_match=(total - _count(ImageChops.darker(union, mismatch))) / total,
        foreground_coverage=both / ref_total if ref_total else None,
        foreground_iou=both / total,
        foreground_precision=both / target_total if target_total else None,
        foreground_color_match=(both - _count(masks["color_mismatch_pixels"])) / both if both else None,
    )
    return metrics, masks


def _edges(rgb: Image.Image, threshold: int) -> Image.Image:
    edge = _max_channel(rgb.filter(ImageFilter.FIND_EDGES))
    # FIND_EDGES copies the source perimeter. Exclude it from the edge metric
    # so a constant background or crop boundary cannot inflate similarity.
    ImageDraw.Draw(edge).rectangle((0, 0, edge.width - 1, edge.height - 1), outline=0)
    return edge.point([255 if v >= threshold else 0 for v in range(256)])


def _dilate_edges(mask: Image.Image) -> Image.Image:
    """One-pixel dilation using C-backed Pillow ops.

    The edge mask has a zero perimeter, so offsets cannot wrap nonzero pixels
    around the image. Two separable passes are equivalent to a 3x3 max filter.
    """
    horizontal = ImageChops.lighter(mask, ImageChops.lighter(ImageChops.offset(mask, -1, 0),
                                                            ImageChops.offset(mask, 1, 0)))
    return ImageChops.lighter(horizontal, ImageChops.lighter(ImageChops.offset(horizontal, 0, -1),
                                                             ImageChops.offset(horizontal, 0, 1)))


def _edge_metrics(reference: Image.Image, target: Image.Image, tolerance: int,
                  identical: bool) -> tuple[dict, dict[str, Image.Image]]:
    metrics = dict.fromkeys(("edge_iou", "edge_coverage", "edge_precision"))
    if min(reference.size) < 3:
        return metrics, {}
    threshold = min(255, max(32, tolerance * 2))
    ref_edges = _edges(reference, threshold)
    target_edges = ref_edges if identical else _edges(target, threshold)
    union = _count(ImageChops.lighter(ref_edges, target_edges))
    if not union:
        return metrics, {}
    intersection = _count(ImageChops.darker(ref_edges, target_edges))
    ref_total = _count(ref_edges)
    target_total = _count(target_edges)
    # One analysis pixel of tolerance for antialiasing or small edge shifts.
    if identical:
        return dict(edge_iou=1.0, edge_coverage=1.0, edge_precision=1.0), {}
    missing = ImageChops.subtract(ref_edges, _dilate_edges(target_edges))
    extra = ImageChops.subtract(target_edges, _dilate_edges(ref_edges))
    metrics.update(
        edge_iou=intersection / union,
        edge_coverage=(ref_total - _count(missing)) / ref_total if ref_total else None,
        edge_precision=(target_total - _count(extra)) / target_total if target_total else None,
    )
    return metrics, {"missing_edge_pixels": missing, "extra_edge_pixels": extra}


def _map_to_target(box: Rect, analysis_size: tuple[int, int], target: Rect) -> list[int]:
    left, top, right, bottom = box
    tx, ty, tr, tb = target
    width, height = analysis_size
    return [tx + left * (tr - tx) // width, ty + top * (tb - ty) // height,
            tx + (right * (tr - tx) + width - 1) // width, ty + (bottom * (tb - ty) + height - 1) // height]


_ISSUES = (
    ("missing_foreground_pixels", "missing_foreground"),
    ("extra_foreground_pixels", "extra_foreground"),
    ("color_mismatch_pixels", "color_mismatch"),
    ("missing_edge_pixels", "missing_edge"),
    ("extra_edge_pixels", "extra_edge"),
)


def _uniform_rgb(image: Image.Image, mask: Image.Image) -> list[int] | None:
    """Describe only a coherent observed color, avoiding averages of dissimilar colors."""
    stats = ImageStat.Stat(image, mask)
    if max(stats.stddev) > 20:
        return None
    return [round(value) for value in stats.mean]


def _frame_geometry(obs: Observation) -> dict[str, Any]:
    width, height = obs.image_size
    return {
        "image_size": [width, height],
        "capture_screen_xywh": list(obs.capture),
        "screen_pixels_per_image_pixel": [obs.capture[2] / width, obs.capture[3] / height],
        "rect_convention": "full-image pixels, right and bottom exclusive",
    }


def _worst_regions(mismatch: Image.Image, reference: Rect, target: Rect, masks: dict[str, Image.Image],
                   ref: Image.Image, actual: Image.Image) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    width, height = mismatch.size
    columns, rows = min(4, width), min(4, height)
    scored = []
    for y in range(rows):
        for x in range(columns):
            box = (x * width // columns, y * height // rows,
                   (x + 1) * width // columns, (y + 1) * height // rows)
            region = mismatch.crop(box)
            count = _count(region)
            if count:
                fraction = count / ((box[2] - box[0]) * (box[3] - box[1]))
                issue_counts = {key: _count(mask.crop(box)) for key, mask in masks.items()}
                detail = issue_counts.get("missing_edge_pixels", 0) + issue_counts.get("extra_edge_pixels", 0)
                # Report the bounding box of actual discrepancies in this grid cell,
                # along with the corresponding source crop for direct comparison.
                l, t, r, b = region.getbbox()
                bounds = l + box[0], t + box[1], r + box[0], b + box[1]
                scored.append((count, fraction, detail, box, bounds, issue_counts))
    ranked = sorted(scored, key=lambda item: (item[0], item[1]), reverse=True)
    selected = ranked[:2]
    # Keep two slots for shape/detail errors. A small missing feature can have
    # more structural significance than a large uniformly miscolored area.
    by_detail = sorted(scored, key=lambda item: (item[2], item[0]), reverse=True)
    for item in by_detail:
        if item[2] and item not in selected and len(selected) < 4:
            selected.append(item)
    for item in ranked:
        if item not in selected and len(selected) < 4:
            selected.append(item)
    worst = [{"rect": _map_to_target(box, mismatch.size, target),
              "reference_rect": _map_to_target(box, mismatch.size, reference),
              "changed_fraction": round(fraction, 6),
              "target_discrepancy_bbox": _map_to_target(bounds, mismatch.size, target),
              "reference_discrepancy_bbox": _map_to_target(bounds, mismatch.size, reference),
              **issues}
             for _, fraction, _, box, bounds, issues in selected]
    # A bounding box of every error in a grid cell can obscure a small missing
    # contour or a wrong-colored control. Report one tight, observed region per
    # error type. Reuse the counts collected above rather than scanning the full
    # frame for each category. No path, inferred shape, or action is produced.
    issue_regions = []
    for key, kind in _ISSUES:
        if key not in masks or not scored:
            continue
        _, _, _, box, _, counts = max(scored, key=lambda item: item[5][key])
        if not counts[key]:
            continue
        mask = masks[key].crop(box)
        l, t, r, b = mask.getbbox()
        bounds = l + box[0], t + box[1], r + box[0], b + box[1]
        detail = {"issue": kind,
                  "target_rect": _map_to_target(bounds, mismatch.size, target),
                  "reference_rect": _map_to_target(bounds, mismatch.size, reference),
                  "analysis_pixels": counts[key]}
        if key in ("missing_foreground_pixels", "extra_foreground_pixels", "color_mismatch_pixels"):
            for label, image in (("reference_rgb", ref), ("target_rgb", actual)):
                sample = _uniform_rgb(image.crop(box), mask)
                if sample is not None:
                    detail[label] = sample
        issue_regions.append(detail)
    # Complex UI scenes without a flat background need useful location feedback
    # even when no edge category can be established reliably.
    if not issue_regions and ranked:
        count, _, _, _, bounds, _ = ranked[0]
        issue_regions.append({"issue": "pixel_mismatch", "analysis_pixels": count,
                              "target_rect": _map_to_target(bounds, mismatch.size, target),
                              "reference_rect": _map_to_target(bounds, mismatch.size, reference)})
    return worst, issue_regions


def _detail_regions(ref_crop: Image.Image, target_crop: Image.Image, reference: Rect, target: Rect,
                    issues: list[dict[str, Any]]) -> tuple[tuple[str, Rect, bytes], ...]:
    """Return at most two pairs of native-resolution diagnostic crops.

    Bounds remain in full observation pixels. Add the same proportional context
    around each counterpart and avoid sending near-duplicate detail images for
    overlapping occupancy and edge errors. Do not resize or synthesize pixels.
    """
    def padded(box: list[int], whole: Rect) -> Rect:
        l, t, r, b = box
        margin_x = max(4, (r - l) // 8)
        margin_y = max(4, (b - t) // 8)
        return max(whole[0], l - margin_x), max(whole[1], t - margin_y), min(whole[2], r + margin_x), min(whole[3], b + margin_y)

    def area(box: Rect) -> int:
        return max(0, box[2] - box[0]) * max(0, box[3] - box[1])

    result = []
    seen = []
    pixels = 0
    for issue in issues:
        ref_box = padded(issue["reference_rect"], reference)
        dest_box = padded(issue["target_rect"], target)
        overlaps = any(area((max(l, dest_box[0]), max(t, dest_box[1]), min(r, dest_box[2]), min(b, dest_box[3])))
                       >= 0.5 * min(area((l, t, r, b)), area(dest_box)) for l, t, r, b in seen)
        size = area(ref_box) + area(dest_box)
        if overlaps or pixels + size > _MAX_DETAIL_PIXELS:
            continue
        seen.append(dest_box)
        pixels += size
        for label, box, whole, image in (("reference", ref_box, reference, ref_crop),
                                         ("target", dest_box, target, target_crop)):
            with image.crop((box[0] - whole[0], box[1] - whole[1], box[2] - whole[0], box[3] - whole[1])) as crop:
                with io.BytesIO() as output:
                    _rgb_crop(crop, crop.size).save(output, format="PNG", compress_level=1)
                    result.append((f"{issue['issue']} {label}", box, output.getvalue()))
        if len(seen) == 2:
            break
    return tuple(result)


def compare_regions(
    obs: Observation,
    reference: Rect,
    target: Rect,
    *,
    threshold: float = 0.9,
    tolerance: int = 18,
    include_heatmap: bool = False,
    include_details: bool = False,
    expected_reference_digest: bytes | None = None,
) -> VisualComparison:
    """Compare two rectangular regions in one screenshot (no extra acquisition).

    Different-sized crops are proportionally downsampled to the smaller common
    resolution, with no registration, shifting or upscaling. Similarity is the
    fraction of matching pixels under the maximum-channel error tolerance,
    conservatively reduced by aspect ratio disagreement and foreground match when the reference has a flat
    perimeter background. This avoids passing a mostly blank image merely due
    to matching background pixels. It is quantitative visual feedback, not a
    semantic claim of task completion. Supplemental metrics describe absolute
    RGB error, foreground coverage, foreground color agreement and edge similarity.
    Regions describe discrepancies and their reference counterparts, highlighting
    the largest pixel errors and missing or extraneous detail. A gate can verify
    its immutable RGB reference digest on the same decoded frame before comparing.
    A heatmap, if requested,
    shows only above-tolerance differences (bright means larger error).
    Optional detail pairs preserve the original screenshot pixels and location.
    """
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be a finite number in [0, 1]")
    if type(tolerance) is not int or not 0 <= tolerance <= 255:
        raise ValueError("tolerance must be an integer in [0, 255]")
    if not obs.image or len(obs.image) > _MAX_IMAGE_BYTES:
        raise ValueError("comparison requires a current, bounded screenshot")
    reference = _rectangle(reference, obs.image_size, "reference")
    target = _rectangle(target, obs.image_size, "target")
    size = _analysis_size(reference, target)
    try:
        with Image.open(io.BytesIO(obs.image)) as image:
            if image.size != obs.image_size or image.width * image.height > _MAX_FRAME_PIXELS or getattr(image, "n_frames", 1) != 1:
                raise ValueError("screenshot dimensions or frame count are invalid")
            reference_crop = image.crop(reference)
            if (expected_reference_digest is not None
                    and hashlib.sha256(_rgb_crop(reference_crop, reference_crop.size).tobytes()).digest() != expected_reference_digest):
                raise TargetUnavailable("The registered visual reference changed. Restore the original reference before completing.")
            target_crop = image.crop(target)
            ref = _rgb_crop(reference_crop, size)
            actual = _rgb_crop(target_crop, size)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("could not decode current screenshot") from exc

    difference = ImageChops.difference(ref, actual)
    max_error = _max_channel(difference)
    histogram = max_error.histogram()
    pixel_match = sum(histogram[:tolerance + 1]) / (size[0] * size[1])
    mismatch = max_error.point([255 if v > tolerance else 0 for v in range(256)])
    identical = histogram[0] == size[0] * size[1]
    mae = sum(ImageStat.Stat(difference).mean) / 3
    foreground, foreground_masks = _foreground_metrics(ref, actual, mismatch, tolerance, identical)
    edges, edge_masks = _edge_metrics(ref, actual, tolerance, identical)
    fg_match = foreground["foreground_match"]
    bbox = mismatch.getbbox()
    reference_size = reference[2] - reference[0], reference[3] - reference[1]
    target_size = target[2] - target[0], target[3] - target[1]
    aspect_similarity = min(reference_size[0] * target_size[1], target_size[0] * reference_size[1]) / max(
        reference_size[0] * target_size[1], target_size[0] * reference_size[1]
    )
    # Resampling to a common grid must not let a stretched reproduction pass.
    similarity = min(pixel_match, fg_match if fg_match is not None else pixel_match, aspect_similarity)
    worst, issues = _worst_regions(mismatch, reference, target, {**foreground_masks, **edge_masks}, ref, actual) if bbox else ([], [])

    def rounded(value: float | None) -> float | None:
        return round(value, 6) if value is not None else None

    metrics = {
        "reference": list(reference),
        "target": list(target),
        "reference_size": list(reference_size),
        "target_size": list(target_size),
        "analysis_size": list(size),
        "resampled": reference_size != size or target_size != size,
        "normalization": "downsample to common grid, no alignment or upscaling; aspect ratio penalized",
        "aspect_ratio_similarity": rounded(aspect_similarity),
        "similarity": similarity,
        "pixel_match": rounded(pixel_match),
        "mean_similarity": rounded(1.0 - mae / 255.0),
        "mae": round(mae, 4),
        **{name: rounded(value) for name, value in foreground.items()},
        **{name: rounded(value) for name, value in edges.items()},
        "threshold": float(threshold),
        "tolerance": tolerance,
        "passed": similarity >= threshold,
        "target_discrepancy_bbox": _map_to_target(bbox, size, target) if bbox else None,
        "worst_target_regions": worst,
        "issue_regions": issues,
        "frame_geometry": _frame_geometry(obs),
    }
    heatmap_png = None
    if include_heatmap:
        heatmap = max_error.point([0 if v <= tolerance else round(64 + (v - tolerance) * 191 / (255 - tolerance))
                                   for v in range(256)])
        buf = io.BytesIO()
        ImageOps.colorize(heatmap, black="#101827", mid="#f59e0b", white="#ef4444").save(buf, format="PNG", compress_level=1)
        heatmap_png = buf.getvalue()
    details = _detail_regions(reference_crop, target_crop, reference, target, issues) if include_details else ()
    return VisualComparison(metrics, heatmap_png, details, hashlib.sha256(ref.tobytes()).hexdigest())
