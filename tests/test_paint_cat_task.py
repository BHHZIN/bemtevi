"""Offline tests for the real-MS-Paint draw_cat task (no desktop/Paint/Tk launched)."""

from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def _mod():
    evals_dir = str(ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import paint_cat_task

    return paint_cat_task


pct = _mod()

COLOR_BLACK = pct.COLOR_BLACK
COLOR_ORANGE = pct.COLOR_ORANGE
COLOR_ROSE = pct.COLOR_ROSE
COLOR_RED = pct.COLOR_RED
COLOR_INDIGO = pct.COLOR_INDIGO
COLOR_WHITE = pct.COLOR_WHITE


# ---------------------------------------------------------------------------
# Synthetic cat images (PIL only) modeled on the reference layout
# ---------------------------------------------------------------------------

_HEAD = (160.0, 176.0, 96.0, 86.0)
_EAR_L = [(84.0, 122.0), (100.0, 40.0), (146.0, 106.0)]
_EAR_R = [(236.0, 122.0), (220.0, 40.0), (174.0, 106.0)]
_INNER_L = [(100.0, 98.0), (105.0, 64.0), (126.0, 95.0)]
_INNER_R = [(220.0, 98.0), (215.0, 64.0), (194.0, 95.0)]
_EYES = [(125.0, 160.0), (195.0, 160.0)]
_NOSE = [(149.0, 189.0), (171.0, 189.0), (160.0, 204.0)]
_WHISKERS_L = [((128.0, 196.0), (52.0, 184.0)), ((128.0, 208.0), (52.0, 212.0))]
_WHISKERS_R = [((192.0, 196.0), (268.0, 184.0)), ((192.0, 208.0), (268.0, 212.0))]


def _hatch_mask(img: Image.Image, draw_mask_fn, bbox, color, *, spacing=10, width=5) -> None:
    mask = Image.new("L", img.size, 0)
    draw_mask_fn(ImageDraw.Draw(mask))
    hatch = Image.new("L", img.size, 0)
    hd = ImageDraw.Draw(hatch)
    x0, y0, x1, y1 = bbox
    height = int(y1 - y0) + 2
    x = x0 - height
    while x < x1 + height:
        hd.line([(x, y1), (x + height, y0)], fill=255, width=width)
        x += spacing
    combined = ImageChops.multiply(mask, hatch)
    img.paste(Image.new("RGB", img.size, color), mask=combined)


def _synth_cat(
    size=(1000, 700),
    *,
    cx=0.5,
    cy=0.52,
    scale=1.0,
    body=COLOR_ORANGE,
    accent=COLOR_ROSE,
    inner_color=None,
    line=COLOR_BLACK,
    missing=(),
    fill=True,
    hatch=False,
    sketchy=False,
    ring_eyes=False,
    seed=7,
    whiskers=2,
    whisker_sides=("left", "right"),
    whisker_color=None,
    eye_color=None,
    inner=True,
    mouth=True,
    extra_dot=None,
    jitter_px=1.8,
    head_color=None,
    thin=False,
):
    """Draw a synthetic cat with the reference layout.

    missing: subset of {"ears", "eyes", "nose", "whiskers", "head"}.
    """
    missing = set(missing)
    w, h = int(size[0]), int(size[1])
    img = Image.new("RGB", (w, h), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)
    box = 0.44 * min(w, h) * scale
    k = box / 320.0
    ox = cx * w - 160.0 * k
    oy = cy * h - 176.0 * k

    def P(pt):
        return (ox + pt[0] * k, oy + pt[1] * k)

    def J(pt, amp=3.2):
        if not sketchy:
            return pt
        return (pt[0] + rng.uniform(-amp, amp), pt[1] + rng.uniform(-amp, amp))

    def wpx(v):
        return max(1, int(round(v * k)))

    inner_color = accent if inner_color is None else inner_color
    eye_color = line if eye_color is None else eye_color
    whisker_color = line if whisker_color is None else whisker_color
    head_color = body if head_color is None else head_color
    if thin:
        w_main = 2
        w_small = 2
    else:
        w_main = wpx(6.5)
        w_small = wpx(4.6)
    cxv, cyv, rxv, ryv = _HEAD
    head_bbox = [P((cxv - rxv, cyv - ryv))[0], P((cxv - rxv, cyv - ryv))[1],
                 P((cxv + rxv, cyv + ryv))[0], P((cxv + rxv, cyv + ryv))[1]]

    # --- Ears -------------------------------------------------------------
    if "ears" not in missing:
        for tri, inner_tri in ((_EAR_L, _INNER_L), (_EAR_R, _INNER_R)):
            pts = [P(J(v)) for v in tri]
            if fill and hatch:
                _hatch_mask(img, lambda md, pts=pts: md.polygon(pts, fill=255), head_bbox, body)
            elif fill:
                d.polygon(pts, fill=body)
            d.line(pts + [pts[0]], fill=line, width=w_main, joint="curve")
            if inner:
                ipts = [P(v) for v in inner_tri]
                d.polygon(ipts, fill=inner_color)

    # --- Head -------------------------------------------------------------
    if "head" not in missing:
        if sketchy:
            poly = []
            for i in range(56):
                ang = 2 * 3.141592653589793 * i / 56
                rr = 1.0 + rng.uniform(-0.035, 0.035)
                poly.append(P((cxv + rxv * rr * __import__("math").cos(ang),
                               cyv + ryv * rr * __import__("math").sin(ang))))
            if fill and hatch:
                _hatch_mask(img, lambda md, poly=poly: md.polygon(poly, fill=255), head_bbox, head_color)
            elif fill:
                d.polygon(poly, fill=head_color)
            d.line(poly + [poly[0]], fill=line, width=w_main, joint="curve")
        else:
            if fill and hatch:
                _hatch_mask(
                    img,
                    lambda md: md.ellipse(head_bbox, fill=255),
                    head_bbox,
                    head_color,
                )
                d.ellipse(head_bbox, outline=line, width=w_main)
            else:
                d.ellipse(head_bbox, fill=head_color if fill else None, outline=line, width=w_main)

    # --- Eyes -------------------------------------------------------------
    if "eyes" not in missing:
        for ex, ey in _EYES:
            if ring_eyes:
                r = 14.0
                bb = [P((ex - r, ey - r))[0], P((ex - r, ey - r))[1],
                      P((ex + r, ey + r))[0], P((ex + r, ey + r))[1]]
                d.ellipse(bb, outline=eye_color, width=wpx(5.5))
            else:
                r = 11.0 if thin else (14.0 if sketchy else 13.0)
                if sketchy:
                    dxj = rng.uniform(-2.0, 2.0)
                    dyj = rng.uniform(-1.5, 1.5)
                    ept = (ex + dxj, ey + dyj)
                else:
                    ept = (ex, ey)
                bb = [P((ept[0] - r, ept[1] - r))[0], P((ept[0] - r, ept[1] - r))[1],
                      P((ept[0] + r, ept[1] + r))[0], P((ept[0] + r, ept[1] + r))[1]]
                d.ellipse(bb, fill=eye_color)

    # --- Nose + mouth -----------------------------------------------------
    if "nose" not in missing:
        npts = [P(v) for v in _NOSE]
        d.polygon(npts, fill=accent)
        d.line(npts + [npts[0]], fill=line, width=2 if thin else wpx(3.0), joint="curve")
        if mouth:
            d.line([P((160.0, 204.0)), P((160.0, 216.0))], fill=line, width=w_small)
            for ctrl, end in (((150.0, 226.0), (139.0, 218.0)), ((170.0, 226.0), (181.0, 218.0))):
                pts = []
                for i in range(13):
                    t = i / 12.0
                    a = (1 - t) ** 2
                    b = 2 * (1 - t) * t
                    c = t * t
                    pts.append(P((a * 160 + b * ctrl[0] + c * end[0], a * 216 + b * ctrl[1] + c * end[1])))
                d.line(pts, fill=line, width=w_small, joint="curve")

    # --- Whiskers ---------------------------------------------------------
    if "whiskers" not in missing:
        for side, ref_lines in (("left", _WHISKERS_L), ("right", _WHISKERS_R)):
            if side not in whisker_sides:
                continue
            for idx in range(int(whiskers)):
                if idx < len(ref_lines):
                    a, b = ref_lines[idx]
                else:
                    # Extra intermediate whisker between the two reference ones.
                    a = (128.0 if side == "left" else 192.0, 202.0)
                    outer_x = 52.0 if side == "left" else 268.0
                    b = (outer_x, 198.0 + (idx - 2) * 10.0)
                dy = 0.0
                if sketchy:
                    a = (a[0], a[1] + rng.uniform(-1.5, 1.5))
                    b = (b[0] + rng.uniform(-2.0, 2.0), b[1] + rng.uniform(-3.0, 3.0))
                d.line([P(a), P(b)], fill=whisker_color, width=w_small)

    if extra_dot is not None:
        dx, dy, radius, color = extra_dot
        px = ox + dx * k
        py = oy + dy * k
        d.ellipse([px - radius, py - radius, px + radius, py + radius], fill=color)
    return img


def _assert_passes(img: Image.Image, label: str = ""):
    res = pct.grade_cat_image(img)
    assert res["passed"], f"{label} deveria passar: {res['criteria']} missing={res['missing']}"
    assert res["score"] == res["total"] == 8
    assert res["missing"] == []
    return res


def _assert_fails(img: Image.Image, label: str = "", expect_missing: str | None = None):
    res = pct.grade_cat_image(img)
    assert not res["passed"], f"{label} NÃO deveria passar: {res['criteria']}"
    assert res["score"] < res["total"]
    if expect_missing is not None:
        label_pt = pct.CRITERIA_LABELS_PT[expect_missing]
        assert label_pt in res["missing"], f"{label}: faltou {expect_missing} em {res['missing']}"
    return res


# ---------------------------------------------------------------------------
# Good variants
# ---------------------------------------------------------------------------


def test_good_clean_cat_passes():
    res = _assert_passes(_synth_cat(), "clean")
    m = res["metrics"]
    assert m["meaningful_colors"][:2] == ["black", "orange"] or set(m["meaningful_colors"]) >= {"black", "orange"}
    assert m["eyes"]["ok"] and m["nose"]["ok"] and m["head"]["ok"]
    assert m["whiskers"]["left"]["valid_count"] >= 2
    assert m["whiskers"]["right"]["valid_count"] >= 2
    assert 0.006 <= m["coverage"] <= 0.45
    assert res["grader"] == pct.GRADER_NAME
    assert res["rubric_version"] == pct.RUBRIC_VERSION


def test_good_sketchy_offcenter_hatched_cat_passes():
    img = _synth_cat(
        cx=0.565, cy=0.565, scale=1.15, sketchy=True, hatch=True, seed=11, jitter_px=2.2
    )
    _assert_passes(img, "sketchy off-center hatch")


def test_good_small_offcenter_scale08_cat_passes():
    img = _synth_cat(cx=0.44, cy=0.48, scale=0.8, seed=3)
    _assert_passes(img, "small 0.8")


def test_good_blue_cat_with_ring_eyes_passes():
    img = _synth_cat(
        body=COLOR_INDIGO, accent=(255, 174, 201), inner_color=COLOR_RED,
        line=COLOR_BLACK, ring_eyes=True, seed=5,
    )
    res = _assert_passes(img, "blue cat")
    assert "blue" in res["metrics"]["meaningful_colors"]
    assert "black" in res["metrics"]["meaningful_colors"]


def test_good_outline_only_cat_with_colored_inner_ears_passes():
    img = _synth_cat(fill=False, hatch=False, inner=True, seed=9)
    _assert_passes(img, "outline-only")


def test_good_cat_on_640_canvas_passes():
    img = _synth_cat(size=(640, 640), cx=0.5, cy=0.5, seed=2)
    _assert_passes(img, "640 canvas")


def test_good_cat_with_three_whiskers_per_side_and_sketchy_eyes_passes():
    img = _synth_cat(sketchy=True, whiskers=3, hatch=True, seed=21)
    _assert_passes(img, "three whiskers")


def test_good_thin_pencil_outline_cat_passes():
    """Default Paint brush is ~2px; an outline-only hand cat with 2px strokes must still pass."""
    img = _synth_cat(fill=False, hatch=False, inner=True, thin=True, seed=8)
    _assert_passes(img, "thin 2px outline-only")


def test_good_thin_pencil_with_orange_hatch_fill_passes():
    """2px black strokes on top of an orange hatched fill (both thin) must still pass."""
    img = _synth_cat(fill=True, hatch=True, inner=True, thin=True, seed=8)
    _assert_passes(img, "thin 2px outline + orange hatch")


def test_good_far_offcenter_cats_pass():
    _assert_passes(_synth_cat(cx=0.30, cy=0.36, scale=0.9, seed=2), "off-center left/top")
    _assert_passes(_synth_cat(cx=0.70, cy=0.60, scale=0.85, seed=2), "off-center right")


# ---------------------------------------------------------------------------
# Bad variants
# ---------------------------------------------------------------------------


def test_bad_blank_canvas_fails():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    res = _assert_fails(img, "blank", "ink")
    assert res["metrics"]["ink_pixels"] == 0
    assert res["score"] == 0
    assert "branco" in res["error"]


def test_bad_single_horizontal_line_fails():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    ImageDraw.Draw(img).line([(340, 350), (660, 350)], fill=COLOR_BLACK, width=6)
    res = _assert_fails(img, "single line")
    assert res["criteria"]["head"] is False
    assert res["criteria"]["whiskers"] is False
    assert res["criteria"]["eyes"] is False


def test_bad_cross_lines_fail():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    d.line([(300, 350), (700, 350)], fill=COLOR_BLACK, width=6)
    d.line([(500, 150), (500, 550)], fill=COLOR_ORANGE, width=6)
    _assert_fails(img, "cross lines")


def test_bad_random_dots_fail():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    rng = random.Random(123)
    for _ in range(60):
        x = rng.randint(260, 740)
        y = rng.randint(180, 540)
        r = rng.randint(4, 9)
        color = rng.choice([COLOR_BLACK, COLOR_ORANGE, COLOR_ROSE])
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)
    res = _assert_fails(img, "random dots")
    assert res["criteria"]["whiskers"] is False
    assert res["criteria"]["eyes"] is False


def test_bad_zone_spam_dots_fail():
    """Dots placed on every reference landmark (ears, eyes, nose, whisker tips) must fail."""
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    box = 0.44 * 700.0
    k = box / 320.0
    ox, oy = 500.0 - 160.0 * k, 364.0 - 176.0 * k

    def P(pt):
        return (ox + pt[0] * k, oy + pt[1] * k)

    landmarks = []
    landmarks += _EAR_L + _EAR_R
    landmarks += [(110.0, 85.0), (210.0, 85.0)]
    landmarks += _EYES
    landmarks += [(160.0, 194.0), (160.0, 220.0)]
    for a, b in _WHISKERS_L + _WHISKERS_R:
        landmarks += [(a[0], a[1]), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b]
    for i, pt in enumerate(landmarks):
        x, y = P(pt)
        r = 6 if i % 3 else 8
        color = [COLOR_BLACK, COLOR_ORANGE, COLOR_ROSE][i % 3]
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)
    res = _assert_fails(img, "zone spam")
    assert res["criteria"]["head"] is False
    assert res["criteria"]["whiskers"] is False


def test_bad_random_scribble_segments_fail():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    rng = random.Random(77)
    palette = [COLOR_BLACK, COLOR_ORANGE, COLOR_ROSE, COLOR_INDIGO, COLOR_RED]
    for _ in range(26):
        x0 = rng.randint(300, 700)
        y0 = rng.randint(200, 520)
        x1 = x0 + rng.randint(-140, 140)
        y1 = y0 + rng.randint(-110, 110)
        d.line([(x0, y0), (x1, y1)], fill=rng.choice(palette), width=rng.choice([4, 6, 8]))
    _assert_fails(img, "random segments")


def test_bad_huge_chaotic_full_canvas_scribble_fails():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    rng = random.Random(5)
    pts = [(20, 20)]
    for i in range(1, 34):
        pts.append((980 if i % 2 else 20, 20 + i * 20 + rng.randint(-6, 6)))
    d.line(pts, fill=COLOR_ORANGE, width=22, joint="curve")
    for _ in range(16):
        a = (rng.randint(10, 990), rng.randint(10, 690))
        b = (rng.randint(10, 990), rng.randint(10, 690))
        d.line([a, b], fill=COLOR_BLACK, width=8)
    res = _assert_fails(img, "full-canvas scribble")
    assert res["criteria"]["ink"] is False
    assert res["metrics"]["coverage"] > 0.45 or res["metrics"]["bbox_ok"] is False


def test_bad_head_only_fails():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    box = 0.44 * 700.0
    k = box / 320.0
    ox, oy = 500.0 - 160.0 * k, 364.0 - 176.0 * k
    cx, cy, rx, ry = 160.0, 176.0, 96.0, 86.0
    bb = [ox + (cx - rx) * k, oy + (cy - ry) * k, ox + (cx + rx) * k, oy + (cy + ry) * k]
    d.ellipse(bb, fill=COLOR_ORANGE, outline=COLOR_BLACK, width=int(round(6.5 * k)))
    res = _assert_fails(img, "head only")
    for name in ("ears", "eyes", "nose", "whiskers"):
        assert res["criteria"][name] is False, f"{name} não deveria passar sem features"


def test_bad_missing_ears_fails():
    res = _assert_fails(_synth_cat(missing={"ears"}), "missing ears", "ears")
    assert res["criteria"]["ears"] is False


def test_bad_missing_eyes_fails():
    res = _assert_fails(_synth_cat(missing={"eyes"}), "missing eyes", "eyes")
    assert res["criteria"]["eyes"] is False


def test_bad_missing_nose_fails():
    res = _assert_fails(_synth_cat(missing={"nose"}), "missing nose", "nose")
    assert res["criteria"]["nose"] is False


def test_bad_missing_whiskers_fails():
    res = _assert_fails(_synth_cat(missing={"whiskers"}), "missing whiskers", "whiskers")
    assert res["criteria"]["whiskers"] is False


def test_bad_only_one_whisker_each_side_fails():
    res = _assert_fails(_synth_cat(whiskers=1), "one whisker per side", "whiskers")
    assert res["criteria"]["whiskers"] is False


def test_bad_whiskers_only_one_side_fails():
    res = _assert_fails(
        _synth_cat(whisker_sides=("left",)), "one side whiskers", "whiskers"
    )
    assert res["criteria"]["whiskers"] is False


def test_bad_single_color_line_art_fails_colors():
    img = _synth_cat(
        fill=False, hatch=False, inner=False, body=COLOR_BLACK, accent=COLOR_BLACK,
        line=COLOR_BLACK, seed=4,
    )
    res = _assert_fails(img, "single color black", "colors")
    assert res["criteria"]["colors"] is False
    assert res["metrics"]["meaningful_colors"] == ["black"]
    # The rest of the cat should still be structurally recognized.
    for name in ("ink", "head", "ears", "eyes", "nose", "whiskers"):
        assert res["criteria"][name] is True, f"{name} deveria passar no gato só preto: {res}"


def test_bad_tiny_second_color_dot_fails_colors():
    img = _synth_cat(
        fill=False, hatch=False, inner=False, body=COLOR_BLACK, accent=COLOR_BLACK,
        line=COLOR_BLACK, seed=4, extra_dot=(-112.0, 40.0, 2.0, COLOR_ORANGE),
    )
    res = _assert_fails(img, "tiny second color dot")
    assert res["criteria"]["colors"] is False
    assert "orange" not in res["metrics"]["meaningful_colors"]


def test_bad_distant_stray_dot_breaks_cat():
    # A stray dot far from the cat expands the ink bbox and breaks the normalized layout.
    # (extra_dot is in legacy viewbox units around origin: (-225, -132) -> canvas ~(129, 85).)
    img = _synth_cat(extra_dot=(-225.0, -132.0, 4.0, COLOR_BLACK))
    res = _assert_fails(img, "stray distant dot")
    assert res["metrics"]["bbox_ok"] is True  # bbox is still within canvas margins...
    assert not all(res["criteria"][k] for k in ("head", "ears", "eyes", "whiskers"))  # ...but layout breaks


def test_bad_too_small_drawing_fails_ink():
    img = _synth_cat(scale=0.16)
    res = _assert_fails(img, "tiny drawing", "ink")
    assert res["criteria"]["ink"] is False


def test_bad_only_colored_blobs_no_structure_fails():
    img = Image.new("RGB", (1000, 700), COLOR_WHITE)
    d = ImageDraw.Draw(img)
    d.ellipse([380, 250, 620, 480], fill=COLOR_ORANGE, outline=COLOR_BLACK, width=7)
    d.ellipse([420, 330, 470, 380], fill=COLOR_BLACK)
    d.ellipse([530, 330, 580, 380], fill=COLOR_BLACK)
    res = _assert_fails(img, "blobs")
    assert res["criteria"]["ears"] is False
    assert res["criteria"]["whiskers"] is False


# ---------------------------------------------------------------------------
# Grader input formats / determinism / errors
# ---------------------------------------------------------------------------


def test_grade_accepts_path_bytes_and_image_deterministically(tmp_path):
    img = _synth_cat(seed=13)
    path = tmp_path / "cat.png"
    img.save(path, format="PNG")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()

    r_path = pct.grade_cat_image(path)
    r_str = pct.grade_cat_image(str(path))
    r_bytes = pct.grade_cat_image(raw)
    r_img = pct.grade_cat_image(img)
    r_again = pct.grade_cat_image(path)
    assert r_path["passed"] is True
    assert r_path == r_str == r_bytes == r_img == r_again
    assert json.dumps(r_path)  # JSON serializable metrics


def test_grade_invalid_bytes_and_missing_file_return_failed_result(tmp_path):
    r1 = pct.grade_cat_image(b"not an image at all")
    assert r1["passed"] is False
    assert r1["score"] == 0
    assert "inválida" in r1["error"]
    assert r1["grader"] == pct.GRADER_NAME
    assert len(r1["missing"]) == r1["total"] == 8

    r2 = pct.grade_cat_image(tmp_path / "does_not_exist.png")
    assert r2["passed"] is False
    assert "inválida" in r2["error"]


def test_grade_white_png_with_alpha_channel_is_treated_as_blank():
    img = Image.new("RGBA", (300, 200), (255, 255, 255, 255))
    res = pct.grade_cat_image(img)
    assert res["passed"] is False
    assert res["metrics"]["ink_pixels"] == 0


# ---------------------------------------------------------------------------
# Reference / blank generation and goal text
# ---------------------------------------------------------------------------


def test_blank_png_generation(tmp_path):
    out = pct.write_blank_png(tmp_path / "sub" / "drawing.png", (1000, 700))
    assert out.exists()
    with Image.open(out) as im:
        assert im.size == (1000, 700)
        assert im.mode == "RGB"
        extrema = im.getextrema()
        assert extrema == ((255, 255), (255, 255), (255, 255))
    assert pct.file_sha256(out) == pct.bytes_sha256(out.read_bytes())
    assert len(pct.file_sha256(out)) == 64


def test_reference_cat_generation_is_deterministic_and_uses_paint_palette():
    a = pct.generate_reference_cat(300)
    b = pct.generate_reference_cat(300)
    assert a.size == (300, 300) and a.mode == "RGB"
    assert a.tobytes() == b.tobytes()
    pixels = list(a.getdata()) if not hasattr(a, "get_flattened_data") else list(a.get_flattened_data())
    n = len(pixels)
    white = sum(1 for p in pixels if p == (255, 255, 255))
    orange_like = sum(1 for (r, g, b) in pixels if r > 200 and 80 < g < 175 and b < 90)
    rose_like = sum(1 for (r, g, b) in pixels if r > 220 and 130 < g < 205 and 160 < b < 225)
    dark = sum(1 for (r, g, b) in pixels if max(r, g, b) < 70)
    assert white / n > 0.35
    assert orange_like / n > 0.12
    assert dark / n > 0.03
    assert rose_like / n > 0.008
    # Reference colors are exactly the selectable Paint palette colors.
    assert COLOR_ORANGE == (255, 127, 39) and COLOR_ROSE == (255, 174, 201)


def test_reference_card_generation():
    card = pct.generate_reference_card(size=(330, 400))
    assert card.size == (330, 400)
    assert card.mode == "RGB"
    px = card.getpixel((3, 3))
    assert px == (15, 23, 42)  # slate card background
    center = card.getpixel((165, 200))
    assert center != (15, 23, 42)
    assert pct.generate_reference_card(size=(330, 400)).tobytes() == card.tobytes()


def test_goal_text_is_ptbr_actionable_and_mentions_save_and_colors():
    goal = pct.DRAW_CAT_GOAL
    low = goal.lower()
    assert isinstance(goal, str) and len(goal) > 250
    for needle in (
        "microsoft paint", "drawing.png", "arrastos do mouse", "referência", "cabeça",
        "orelhas", "olhos", "nariz", "bigodes", "duas cores", "preto", "laranja", "rosa",
        "ctrl+s", "salvar", "png", "sem código", "não feche",
    ):
        assert needle in low, f"goal deveria mencionar {needle!r}"
    assert "à direita" in low
    assert "concluir" not in low  # Paint task has no "CONCLUIR" button
    assert "canvas" not in low and "navegador" not in low


# ---------------------------------------------------------------------------
# Pure helpers: layout, geometry, titles, size parsing
# ---------------------------------------------------------------------------


def test_compute_layout_secondary_monitor_default():
    lay = pct.compute_layout({"left": -1920, "top": 0, "width": 1920, "height": 1080})
    p, ref = lay["paint"], lay["reference"]
    assert (p["x"], p["y"], p["width"], p["height"]) == (-1920, 0, 1180, 1032)
    assert ref["x"] >= p["x"] + p["width"] + 12
    assert ref["x"] + ref["width"] <= 0
    assert ref["y"] >= 0 and ref["y"] + ref["height"] <= 1032
    assert lay["overlap"] is False
    assert lay["gap_px"] >= 100
    assert lay["canvas_size"] == [1000, 700]


def test_compute_layout_primary_and_small_monitor():
    prim = pct.compute_layout({"left": 0, "top": 0, "width": 1920, "height": 1080})
    assert prim["paint"]["x"] == 0 and prim["paint"]["width"] == 1180
    assert prim["overlap"] is False

    small = pct.compute_layout({"left": 0, "top": 0, "width": 1366, "height": 768})
    p, ref = small["paint"], small["reference"]
    assert p["x"] >= 0 and p["x"] + p["width"] <= 1366
    assert ref["x"] >= p["x"] + p["width"]
    assert ref["x"] + ref["width"] <= 1366
    assert p["y"] + p["height"] <= 768
    assert small["overlap"] is False
    assert ref["width"] == 330 and ref["height"] == 400

    ultra = pct.compute_layout(
        {"left": 100, "top": 50, "width": 1024, "height": 768},
        paint_window_size=(1180, 1032),
    )
    assert ultra["paint"]["x"] == 100 and ultra["paint"]["y"] == 50
    assert ultra["paint"]["width"] < 1024


def test_rect_xywh_to_xyxy():
    assert pct.rect_xywh_to_xyxy({"x": -535, "y": 316, "width": 330, "height": 400}) == (
        -535, 316, -205, 716,
    )


def test_estimated_canvas_rect_matches_observed_default_window():
    assert pct.estimated_canvas_rect((0, 0, 1180, 1032), (1000, 700)) == (90, 233, 1090, 933)
    assert pct.estimated_canvas_rect((-1920, 0, -740, 1032), (1000, 700)) == (
        -1830, 233, -830, 933,
    )
    # Different canvas size keeps the same origin and scales the rect.
    assert pct.estimated_canvas_rect((0, 0, 1180, 1032), (640, 640)) == (270, 233, 910, 873)


def test_parse_canvas_size_text():
    assert pct.parse_canvas_size_text("1000 × 700px") == (1000, 700)
    assert pct.parse_canvas_size_text("1000 x 700 px") == (1000, 700)
    assert pct.parse_canvas_size_text("640 × 640px") == (640, 640)
    assert pct.parse_canvas_size_text("1000×700") == (1000, 700)
    assert pct.parse_canvas_size_text("") is None
    assert pct.parse_canvas_size_text("Size: 3.6KB") is None
    assert pct.parse_canvas_size_text("0 × 10px") is None


def test_is_paint_window_filter():
    assert pct._is_paint_window({"class_name": "MSPaintApp", "title": "drawing.png - Paint"})
    assert pct._is_paint_window({"class_name": "ApplicationFramePaintApp", "title": "Paint"})
    assert not pct._is_paint_window({"class_name": "TkTopLevel", "title": "Referencia gato Paint"})
    assert not pct._is_paint_window({"class_name": "Chrome_WidgetWin_1", "title": "Paint - Google"})
    assert pct._is_paint_window({"class_name": "MSPaintApp", "title": "Paint"})


def test_window_matches_document_titles():
    assert pct.window_matches_document("drawing.png - Paint", "drawing.png")
    assert pct.window_matches_document("*drawing.png - Paint", "drawing.png")
    assert pct.window_matches_document("• drawing.png - Paint", "drawing.png")
    assert pct.window_matches_document("DRAWING.PNG - Paint", r"D:\tmp\x\drawing.png")
    assert pct.window_matches_document("Paint — drawing.png", "/tmp/drawing.png")
    assert not pct.window_matches_document("copy-drawing.png - Paint", "drawing.png")
    assert not pct.window_matches_document("drawing.png.bak - Paint", "drawing.png")
    assert not pct.window_matches_document("other.png - Paint", "drawing.png")
    assert not pct.window_matches_document("drawing.png - Bloco de Notas", "drawing.png")
    assert not pct.window_matches_document("Paint", "drawing.png")
    assert not pct.window_matches_document("", "drawing.png")
    assert not pct.window_matches_document("drawing.png - Paint", "")


# ---------------------------------------------------------------------------
# Artifact harvest: copy + sha256 + changed/saved detection
# ---------------------------------------------------------------------------


def test_harvest_unchanged_blank_returns_artifact_with_clear_error(tmp_path):
    work = tmp_path / "work"
    blank = pct.write_blank_png(work / "drawing.png")
    sha0 = pct.file_sha256(blank)
    art = tmp_path / "artifacts"
    meta = pct.harvest_paint_artifact(blank, art, initial_sha256=sha0, screenshot_png=b"fakepng")
    assert meta["ok"] is True
    assert meta["saved"] is False
    assert meta["blank_unchanged"] is True
    assert meta["passed"] is False
    assert meta["sha256"] == sha0
    assert Path(meta["artifact_path"]).exists()
    assert Path(meta["artifact_path"]).read_bytes() == blank.read_bytes()
    assert pct.file_sha256(meta["artifact_path"]) == sha0
    assert meta["width"] == 1000 and meta["height"] == 700
    assert Path(meta["screenshot_path"]).read_bytes() == b"fakepng"
    assert "idêntico" in meta["error"] or "branco" in meta["error"]
    assert meta["grade"]["passed"] is False
    assert meta["missing"]


def test_harvest_good_saved_cat_copies_grades_and_hashes(tmp_path):
    work = tmp_path / "work"
    blank = pct.write_blank_png(work / "drawing.png")
    sha0 = pct.file_sha256(blank)
    _synth_cat(seed=17).save(blank, format="PNG")
    sha1 = pct.file_sha256(blank)
    assert sha1 != sha0
    art = tmp_path / "artifacts"
    meta = pct.harvest_paint_artifact(
        blank, art, name="draw_cat-t1", initial_sha256=sha0, screenshot_png=b"\x89PNG-shot"
    )
    assert meta["ok"] is True
    assert meta["saved"] is True and meta["blank_unchanged"] is False
    assert meta["passed"] is True
    assert meta["sha256"] == sha1
    assert meta["bytes"] == blank.stat().st_size
    assert (meta["width"], meta["height"]) == (1000, 700)
    assert Path(meta["artifact_path"]) == art / "draw_cat-t1.png"
    assert Path(meta["artifact_path"]).read_bytes() == blank.read_bytes()
    assert Path(meta["screenshot_path"]) == art / "draw_cat-t1_paint_window.png"
    assert meta["error"] == ""
    assert meta["grade"]["passed"] is True and meta["missing"] == []


def test_harvest_missing_or_corrupt_file(tmp_path):
    missing = pct.harvest_paint_artifact(tmp_path / "nope.png", tmp_path / "art")
    assert missing["ok"] is False and missing["artifact_path"] is None
    assert "ausente" in missing["error"]
    assert missing["grade"]["passed"] is False

    bad = tmp_path / "bad.png"
    bad.write_bytes(b"this is not a png")
    res = pct.harvest_paint_artifact(bad, tmp_path / "art2")
    assert res["ok"] is False
    assert "inválido" in res["error"]
    assert res["grade"]["passed"] is False


# ---------------------------------------------------------------------------
# PaintInputGuard: strict foreground + window-at-point checks (fake backend)
# ---------------------------------------------------------------------------


class _FakeBackend:
    def __init__(self, hwnd: int = 111) -> None:
        self.hwnd = hwnd
        self.fg = hwnd
        self.root = hwnd
        self.events: list[tuple] = []
        self.fg_after_move_to: int | None = None
        self.fg_after_combo: int | None = None

    def foreground_hwnd(self) -> int:
        return self.fg

    def root_at(self, x: int, y: int) -> int:
        return self.root

    def mouse_down(self, x: int, y: int) -> None:
        self.events.append(("down", x, y))

    def mouse_move(self, x: int, y: int) -> None:
        self.events.append(("move", x, y))
        if self.fg_after_move_to is not None:
            self.fg = self.fg_after_move_to

    def mouse_up(self, x: int, y: int) -> None:
        self.events.append(("up", x, y))

    def send_combo(self, tokens: list[str]) -> None:
        self.events.append(("combo", tuple(tokens)))
        if self.fg_after_combo is not None:
            self.fg = self.fg_after_combo


def test_guard_drag_success_sends_events_in_order():
    be = _FakeBackend()
    g = pct.PaintInputGuard(111, backend=be)
    res = g.drag([(10, 10), (20, 10), (30, 15)], step_delay_s=0, pause_s=0)
    assert res["ok"] is True and res["sent"] == 3 and res["aborted_at"] is None
    assert be.events == [("down", 10, 10), ("move", 20, 10), ("move", 30, 15), ("up", 30, 15)]


def test_guard_drag_aborts_and_releases_if_foreground_changes_midway():
    be = _FakeBackend()
    be.fg_after_move_to = 999  # foreground lost after the first move
    g = pct.PaintInputGuard(111, backend=be)
    res = g.drag([(10, 10), (20, 10), (30, 10), (40, 10)], step_delay_s=0, pause_s=0)
    assert res["ok"] is False
    assert res["aborted_at"] == 2
    assert "foreground" in res["reason"]
    assert res["sent"] == 2  # down + first move only
    assert be.events == [("down", 10, 10), ("move", 20, 10), ("up", 20, 10)]
    assert be.events[-1][0] == "up"  # mouse button always released
    assert all(e[1] != 30 for e in be.events if e[0] == "move")


def test_guard_blocks_click_drag_and_save_when_not_foreground():
    be = _FakeBackend()
    be.fg = 222
    g = pct.PaintInputGuard(111, backend=be)
    assert g.foreground_ok() is False
    c = g.click(10, 10)
    assert c["ok"] is False and c["sent"] == 0 and "foreground" in c["reason"]
    d = g.drag([(10, 10), (20, 10)], step_delay_s=0, pause_s=0)
    assert d["ok"] is False and d["sent"] == 0 and d["aborted_at"] == 0
    s = g.press_save()
    assert s["ok"] is False and s["sent"] is False
    assert be.events == []  # nothing injected at all


def test_guard_blocks_when_point_belongs_to_another_window():
    be = _FakeBackend()
    be.root = 333
    g = pct.PaintInputGuard(111, backend=be)
    assert g.foreground_ok() is True
    assert g.point_ok(50, 60) is False
    c = g.click(50, 60)
    assert c["ok"] is False and "ponto" in c["reason"]
    d = g.drag([(50, 60), (70, 60)], step_delay_s=0, pause_s=0)
    assert d["ok"] is False and d["sent"] == 0
    assert be.events == []
    # Foreground-only shortcut still allowed (no point requirement) when fg is ours.
    s = g.press_combo(["ctrl", "s"])
    assert s["ok"] is True and s["sent"] is True
    assert be.events == [("combo", ("ctrl", "s"))]


def test_guard_save_verifies_foreground_before_and_after_combo():
    be = _FakeBackend()
    g = pct.PaintInputGuard(111, backend=be)
    ok = g.press_save()
    assert ok["ok"] is True and ok["method"] == "ctrl+s"
    assert be.events == [("combo", ("ctrl", "s"))]

    be2 = _FakeBackend()
    be2.fg_after_combo = 888
    g2 = pct.PaintInputGuard(111, backend=be2)
    lost = g2.press_save()
    assert lost["sent"] is True and lost["ok"] is False
    assert "foreground" in lost["reason"]
    assert be2.events == [("combo", ("ctrl", "s"))]


def test_guard_empty_drag_is_rejected():
    g = pct.PaintInputGuard(111, backend=_FakeBackend())
    res = g.drag([])
    assert res["ok"] is False and "vazia" in res["reason"]


# ---------------------------------------------------------------------------
# PaintCatSession: offline construction, layout, safe no-op cleanup/collect
# ---------------------------------------------------------------------------


def test_session_constructor_and_offline_safety(tmp_path):
    mon = {"left": -1920, "top": 0, "width": 1920, "height": 1080}
    s = pct.PaintCatSession(workdir=tmp_path / "work", artifacts_dir=tmp_path / "art", monitor=mon)
    assert s.blank_path == tmp_path / "work" / "drawing.png"
    assert s.reference_path.name == "reference_cat.png"
    assert s.reference_card_path.name == "reference_card.png"
    assert s.layout["paint"]["x"] == -1920 and s.layout["paint"]["width"] == 1180
    assert s.layout["reference"]["width"] == 330
    assert s.layout["overlap"] is False
    assert s.started is False and s.closed is False
    assert s.hwnd == 0
    assert s.alive() is False  # no win32 import / no window when hwnd == 0
    assert s.ensure_foreground(timeout_s=0.1) is False
    assert not s.blank_path.exists()  # constructor does not touch disk

    desc = s.describe()
    assert desc["canvas_size"] == [1000, 700]
    assert desc["monitor"]["left"] == -1920
    assert desc["reference_ok"] is False

    assert s.canvas_screen_rect() is None
    with pytest.raises(RuntimeError):
        s.canvas_to_screen(0.5, 0.5)
    s.canvas_rect = [-1830, 233, -830, 933]  # UIA canvas rect on the secondary monitor
    assert s.canvas_screen_rect() == [-1830, 233, -830, 933]
    assert s.canvas_to_screen(0.0, 0.0) == (-1830, 233)
    assert s.canvas_to_screen(0.5, 0.5) == (-1330, 583)
    assert s.canvas_to_screen(1.0, 1.0) == (-830, 933)
    s.canvas_rect = None

    # Guarded input is refused when the session is not active.
    with pytest.raises(RuntimeError):
        s.click_at(10, 10)
    with pytest.raises(RuntimeError):
        s.drag_path([(10, 10), (20, 10)])
    sv = s.save_via_ctrl_s()
    assert sv["ok"] is False and "ausente" in sv["reason"]

    # collect() on a never-started session: no PNG exists -> artifact error, no desktop calls.
    meta = s.collect()
    assert meta["ok"] is False
    assert "ausente" in meta["error"]
    assert meta["grade"]["passed"] is False
    assert meta["session"]["hwnd"] == 0

    # close() is a pure no-op without any spawned window/process (no win32 imports).
    rep = s.close()
    assert rep["ok"] is True and rep["noop"] is True
    assert rep["viewer_closed"] is True and rep["paint_closed"] is True
    assert s.closed is True
    # Idempotent second close.
    rep2 = s.close()
    assert rep2["ok"] is True


def test_session_guarded_wrappers_and_collect_with_fake_backend(tmp_path, monkeypatch):
    work = tmp_path / "work"
    blank = pct.write_blank_png(work / "drawing.png")
    sha0 = pct.file_sha256(blank)
    s = pct.PaintCatSession(workdir=work, artifacts_dir=tmp_path / "art", monitor={"left": 0, "top": 0, "width": 1920, "height": 1080})
    s.hwnd, s.pid, s.initial_sha256 = 111, 222, sha0
    be = _FakeBackend(111)
    s.guard = pct.PaintInputGuard(111, backend=be)
    monkeypatch.setattr(s, "alive", lambda: True)
    monkeypatch.setattr(pct, "capture_rect_png", lambda *a, **k: b"\x89PNG-fake-shot")

    assert s.click_at(10, 10)["ok"] is True
    d = s.drag_path([(10, 10), (20, 10)], step_delay_s=0, pause_s=0)
    assert d["ok"] is True
    assert ("down", 10, 10) in be.events and ("up", 20, 10) in be.events

    sv = s.save_via_ctrl_s(settle_s=0.0)
    assert sv["ok"] is True and sv["sent"] is True and sv["saved_changed"] is False
    assert ("combo", ("ctrl", "s")) in be.events

    # Foreground lost -> every guarded action aborts without injecting events.
    be.fg = 999
    n_before = len(be.events)
    assert s.click_at(10, 10)["ok"] is False
    assert s.drag_path([(10, 10), (20, 10)], step_delay_s=0, pause_s=0)["ok"] is False
    sv2 = s.save_via_ctrl_s(settle_s=0.0)
    assert sv2["ok"] is False and "foreground" in sv2["reason"]
    assert len(be.events) == n_before

    # collect(): unchanged blank -> artifact copied, saved False, clear error, failed grade.
    meta = s.collect(screenshot=True)
    assert meta["ok"] is True and meta["saved"] is False and meta["passed"] is False
    assert "idêntico" in meta["error"] or "branco" in meta["error"]
    assert Path(meta["artifact_path"]).exists()
    assert Path(meta["screenshot_path"]).read_bytes() == b"\x89PNG-fake-shot"
    assert meta["session"]["hwnd"] == 111 and meta["session"]["pid"] == 222
    # Guard is still blocked for harness-triggered save; fallback save_attempt reports abort.
    meta2 = s.collect(press_save=True, screenshot=False)
    assert meta2["save_attempt"]["ok"] is False
    assert meta2["saved"] is False

    # Simulate the agent having drawn + saved: collect() grades the new file and passes.
    be.fg = 111
    _synth_cat(seed=31).save(blank, format="PNG")
    meta3 = s.collect(screenshot=False)
    assert meta3["saved"] is True and meta3["passed"] is True
    assert meta3["grade"]["passed"] is True
    assert meta3["sha256"] == pct.file_sha256(blank) != sha0
    # reset state so this offline test never exposes a fake hwnd to close()
    s.hwnd = 0
    s.proc = None


def test_session_defaults_pick_secondary_monitor_when_monitor_missing(tmp_path, monkeypatch):
    mon = {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}
    monkeypatch.setattr(pct, "pick_monitor", lambda: dict(mon))
    s = pct.PaintCatSession(workdir=tmp_path / "w")
    assert s.monitor["left"] == -1920
    assert s.layout["paint"]["x"] == -1920


def test_pick_monitor_prefers_secondary():
    mons = [
        {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True},
        {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False},
    ]
    assert pct.pick_monitor(mons)["left"] == -1920
    primary_only = [mons[0]]
    assert pct.pick_monitor(primary_only)["left"] == 0
    assert pct.pick_monitor([])["left"] == 0


def test_cli_grade_exit_codes(tmp_path, capsys):
    img = _synth_cat()
    good = tmp_path / "good.png"
    img.save(good, format="PNG")
    img2 = _synth_cat(missing={"ears"})
    bad = tmp_path / "bad.png"
    img2.save(bad, format="PNG")
    assert pct._main(["--grade", str(good)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is True
    assert pct._main(["--grade", str(bad)]) == 1
    out2 = json.loads(capsys.readouterr().out)
    assert out2["passed"] is False
    assert pct._main(["--render-reference", str(tmp_path / "ref.png"), "120"]) == 0
    with Image.open(tmp_path / "ref.png") as ref:
        assert ref.size == (120, 120)
    assert pct._main(["--help"]) == 0
    assert pct._main(["--bogus"]) == 2
