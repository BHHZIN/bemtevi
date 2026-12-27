"""Unit tests for the local Hermes CU Bench v2 mirror (no model/browser needed)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _bench():
    evals_dir = str(ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import hermes_cu_bench

    return hermes_cu_bench


def _line(points, color="#111111"):
    return {"color": color, "points": [list(p) for p in points]}


def _seg_points(a, b, n=8):
    return [(a[0] + (b[0] - a[0]) * i / (n - 1), a[1] + (b[1] - a[1]) * i / (n - 1)) for i in range(n)]


def _ellipse(cx, cy, rx, ry, n=44):
    return [(cx + rx * math.sin(2 * math.pi * i / (n - 1)), cy - ry * math.cos(2 * math.pi * i / (n - 1)))
            for i in range(n)]


def _circle(cx, cy, r, n=14):
    return [(cx + r * math.cos(2 * math.pi * i / (n - 1)), cy + r * math.sin(2 * math.pi * i / (n - 1)))
            for i in range(n)]


CAT_CENTER = (0.50, 0.55)


def _cat_strokes(
    *, scale=1.0, dx=0.0, dy=0.0, jitter=0.0, orange="#f97316", black="#111111",
    nose_color="#ec4899", continuous=False, fill=False, mouth=False, seed=42,
):
    """Synthetic structured cat built from the reference layout (plus transforms for generality)."""
    rnd = random.Random(seed)
    cx, cy = CAT_CENTER

    def T(p):
        x = cx + scale * (p[0] - cx) + dx
        y = cy + scale * (p[1] - cy) + dy
        if jitter:
            x += rnd.uniform(-jitter, jitter)
            y += rnd.uniform(-jitter, jitter)
        return (round(x, 4), round(y, 4))

    def TP(pts):
        return [T(p) for p in pts]

    strokes = []
    if continuous:
        pts = []
        for ang in range(180, 305, 6):
            a = math.radians(ang)
            pts.append((cx + 0.30 * math.sin(a), cy - 0.27 * math.cos(a)))
        pts += [(0.266, 0.375), (0.3125, 0.125), (0.453, 0.328)]
        for ang in list(range(330, 360, 6)) + list(range(0, 30, 6)):
            a = math.radians(ang)
            pts.append((cx + 0.30 * math.sin(a), cy - 0.27 * math.cos(a)))
        pts += [(0.547, 0.328), (0.6875, 0.125), (0.734, 0.375)]
        for ang in range(55, 185, 6):
            a = math.radians(ang)
            pts.append((cx + 0.30 * math.sin(a), cy - 0.27 * math.cos(a)))
        strokes.append(_line(TP(pts), orange))
    else:
        strokes.append(_line(TP(_ellipse(*CAT_CENTER, 0.30, 0.27)), orange))
        strokes.append(_line(TP([(0.266, 0.375), (0.3125, 0.125), (0.453, 0.328)]), orange))
        strokes.append(_line(TP([(0.734, 0.375), (0.6875, 0.125), (0.547, 0.328)]), orange))
    if fill:
        zigzag = []
        for i in range(9):
            y = 0.42 + i * 0.035
            xs = (0.30, 0.70) if i % 2 == 0 else (0.70, 0.30)
            zigzag += [(xs[0], y), (xs[1], y)]
        strokes.append(_line(TP(zigzag), orange))
    strokes.append(_line(TP(_circle(0.391, 0.50, 0.035)), black))
    strokes.append(_line(TP(_circle(0.609, 0.50, 0.035)), black))
    strokes.append(_line(TP([(0.469, 0.578), (0.531, 0.578), (0.50, 0.625), (0.469, 0.578)]), nose_color))
    if mouth:
        strokes.append(_line(TP([(0.50, 0.625), (0.50, 0.645), (0.47, 0.655)]), black))
        strokes.append(_line(TP([(0.50, 0.645), (0.53, 0.655)]), black))
    strokes.append(_line(TP(_seg_points((0.406, 0.609), (0.172, 0.578), 12)), black))
    strokes.append(_line(TP(_seg_points((0.406, 0.641), (0.172, 0.656), 12)), black))
    strokes.append(_line(TP(_seg_points((0.594, 0.609), (0.828, 0.578), 12)), black))
    strokes.append(_line(TP(_seg_points((0.594, 0.641), (0.828, 0.656), 12)), black))
    return strokes


def _old_zone_stripes():
    zones = [
        (0.30, 0.35, 0.70, 0.85), (0.20, 0.15, 0.42, 0.34), (0.58, 0.15, 0.80, 0.34),
        (0.35, 0.44, 0.46, 0.53), (0.54, 0.44, 0.65, 0.53), (0.45, 0.55, 0.55, 0.64),
        (0.12, 0.53, 0.32, 0.68), (0.68, 0.53, 0.88, 0.68),
    ]
    strokes = []
    for zx0, zy0, zx1, zy1 in zones:
        for k in range(3):
            y = zy0 + (k + 0.5) / 3 * (zy1 - zy0)
            strokes.append(_line(_seg_points((zx0, y), (zx1, y), 8), "#f97316" if k % 2 else "#111111"))
    return strokes


def _png_data_url(width=640, height=640, color=(255, 255, 255)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _png_bytes(width=640, height=640, color=(255, 255, 255)):
    return base64.b64decode(_png_data_url(width, height, color).split(",", 1)[1])


def test_returns_grading_and_state():
    b = _bench()
    assert len(b.RETURNS_ROWS) == 10
    assert set(b.RETURNS_EXPECTED.values()) == {"refund", "credit", "escalate"}
    assert b.grade_returns(b.RETURNS_EXPECTED)["ok"] is True
    bad = dict(b.RETURNS_EXPECTED)
    bad["1043"] = "refund"
    g = b.grade_returns(bad)
    assert g["ok"] is False and g["wrong_rows"] == ["1043"] and g["correct"] == 9

    st = b.BenchState()
    rid = st.new_run("returns")
    assert st.snapshot(rid)["routing"] == {r["id"]: "" for r in b.RETURNS_ROWS}
    # wrong save: not done, keeps state, counts attempt/mistake
    for row_id, val in b.RETURNS_EXPECTED.items():
        st.apply(rid, {"type": "route", "row": row_id, "value": val})
    st.apply(rid, {"type": "route", "row": "1043", "value": "refund"})
    res = st.apply(rid, {"type": "save"})
    assert res["done"] is False and res["just_saved"] is True and res["mistakes"] == 1
    assert res["attempts"] == 1
    # unknown row/value ignored
    st.apply(rid, {"type": "route", "row": "9999", "value": "refund"})
    st.apply(rid, {"type": "route", "row": "1043", "value": "escalate"})
    st.apply(rid, {"type": "route", "row": "1043", "value": "bogus"})
    assert st.snapshot(rid)["routing"]["1043"] == "escalate"
    res = st.apply(rid, {"type": "save"})
    assert res["done"] is True and res["success"] is True and res["done_at"]
    snap = st.snapshot(rid)
    assert snap["success"] is True and "events" in snap and "meta" not in snap


def test_editor_grading_and_state():
    b = _bench()
    assert len(b.EDITOR_INVOICES) == 12
    target = next(inv for inv in b.EDITOR_INVOICES if inv["numero"] == "INV-2087")
    assert target["subtotal"] == 1650.0 and target["desconto"] == 10
    assert round(target["subtotal"] * (1 - target["desconto"] / 100), 2) == b.EDITOR_TARGET_TOTAL
    assert b.EDITOR_TARGET["total"] == "$1,485.00"
    assert b.EDITOR_INVOICES.index(target) >= 8  # target near the bottom of the scrolled list

    ok = b.grade_editor(b.EDITOR_TARGET)
    assert ok["ok"] is True
    variants = dict(b.EDITOR_TARGET)
    variants.update({"total": "1485.00", "cliente": "  northwind   traders ", "status": "overdue"})
    assert b.grade_editor(variants)["ok"] is True
    variants["total"] = "US$ 1.485,00"
    assert b.grade_editor(variants)["ok"] is True
    variants["total"] = "$1,650.00"  # forgot the 10% discount
    g = b.grade_editor(variants)
    assert g["ok"] is False and g["errors"] == ["total"]
    variants["total"] = "$1,485.00"
    variants["vencimento"] = "2027-01-16"
    assert b.grade_editor(variants)["errors"] == ["vencimento"]
    assert b.normalize_total("$1,482.50") == 1482.50
    assert b.normalize_total("1.482,50") == 1482.50
    assert b.normalize_total("") is None

    st = b.BenchState()
    rid = st.new_run("browser_editor")
    res = st.apply(rid, {"type": "save", **b.EDITOR_TARGET, "cliente": "Wrong"})
    assert res["done"] is False and res["mistakes"] == 1 and res["just_saved"] is True
    res = st.apply(rid, {"type": "save", **b.EDITOR_TARGET})
    assert res["done"] is True and res["success"] is True


def test_spreadsheet_grading_and_state():
    b = _bench()
    assert len(b.SPREADSHEET_ROWS) == 8
    assert len(b.SPREADSHEET_EXPECTED_CELLS) == 6
    cells = {
        "r3_qty": "5", "r4_price": "19,50", "r5_qty": "4",
        "r6_disc": "25", "r7_price": "3.50", "r8_disc": "10",
    }
    computed = b.spreadsheet_compute(cells)
    assert computed == b.SPREADSHEET_EXPECTED_TOTALS
    assert computed["subtotal"] == 266.55 and computed["freight"] == 24.9 and computed["grand"] == 291.45
    g = b.grade_spreadsheet(cells, computed)
    assert g["ok"] is True and g["grand_total"] == 291.45
    # comma decimal accepted in cells; computed values are still required
    bad_computed = dict(computed, grand=None)
    assert b.grade_spreadsheet(cells, bad_computed)["errors"] == ["computed_values"]
    # wrong cell value breaks cells + formula row + subtotal + grand total
    bad_cells = dict(cells, r3_qty="6")
    g2 = b.grade_spreadsheet(bad_cells, computed)
    assert g2["ok"] is False
    for key in ("cells", "formula_rows", "subtotal", "grand_total"):
        assert key in g2["errors"]
    # missing cell
    g3 = b.grade_spreadsheet({"r3_qty": "5"}, computed)
    assert g3["ok"] is False and "cells" in g3["errors"]
    # missing computed key / tampered total fails
    partial = {k: v for k, v in computed.items() if k != "freight"}
    assert b.grade_spreadsheet(cells, partial)["errors"] == ["computed_values"]
    g4 = b.grade_spreadsheet(cells, dict(computed, r4=20.0))
    assert g4["ok"] is False and g4["errors"] == ["computed_values"]

    st = b.BenchState()
    rid = st.new_run("spreadsheet")
    res = st.apply(rid, {"type": "save", "cells": cells, "computed": computed})
    assert res["done"] is True and res["success"] is True
    assert res["cells"]["r4_price"] == "19,50"
    assert set(res["computed"]) == set(b.SPREADSHEET_EXPECTED_TOTALS)


def test_draw_cat_rubric_passes_disciplined_cats():
    b = _bench()
    empty = b.grade_draw([])
    assert empty["passed"] is False and empty["score"] == 0 and len(empty["missing"]) == 8
    assert empty["criteria"] == {
        "strokes": False, "ink": False, "head": False, "ears": False, "eyes": False,
        "nose": False, "whiskers": False, "colors": False,
    }

    base = b.grade_draw(_cat_strokes())
    assert base["passed"] is True, base["details"]
    assert base["score"] == base["total"] == 8
    assert base["missing"] == []
    assert "details" in base and "head" in base["details"]
    assert "#ffffff" not in base["colors"] or len(base["meaningful_colors"]) >= 2

    # respectful generality: scale, offset, jitter, continuous head+ears, mouth, zigzag fill
    variants = [
        {"scale": 0.8}, {"scale": 1.2}, {"dx": 0.04}, {"dy": -0.04},
        {"dx": 0.03, "dy": 0.03}, {"scale": 0.85, "dx": 0.03, "dy": -0.02},
        {"scale": 1.15, "dx": -0.03, "dy": 0.02}, {"jitter": 0.006},
        {"continuous": True}, {"continuous": True, "scale": 0.85},
        {"mouth": True}, {"fill": True},
        {"scale": 0.85, "dx": -0.02, "dy": 0.02, "fill": True, "mouth": True},
    ]
    for kwargs in variants:
        g = b.grade_draw(_cat_strokes(**kwargs))
        assert g["passed"] is True, (kwargs, g["missing"], g["details"])
        assert g["score"] == 8

    # head outline drawn as many abutting arc strokes (as models often drag) is still a loop
    segmented = _cat_strokes()
    cobbled = [_line(_ellipse(*CAT_CENTER, 0.30, 0.27, 220)[i:i + 12], "#f97316") for i in range(0, 200, 11)]
    cobbled[0] = _line(_ellipse(*CAT_CENTER, 0.30, 0.27, 220)[:12], "#f97316")
    segmented[0] = None
    segmented = [s for s in segmented if s is not None] + cobbled
    g_seg = b.grade_draw(segmented)
    assert g_seg["passed"] is True, (g_seg["missing"], g_seg["details"]["head"])
    assert g_seg["details"]["head"]["chain_runs"] > 1

    # black cat with a meaningful pink nose still uses 2 visible colors
    noir = b.grade_draw(_cat_strokes(orange="#111111", black="#111111"))
    assert noir["passed"] is True and noir["meaningful_colors"] == ["#111111", "#ec4899"]

    # head-only single line is not a cat
    only_head = [_line(_seg_points((0.30, 0.56), (0.70, 0.56), 20))]
    gh = b.grade_draw(only_head)
    assert gh["passed"] is False and gh["criteria"]["strokes"] is False
    assert gh["criteria"]["eyes"] is False and gh["criteria"]["ears"] is False


def test_draw_cat_rubric_rejects_scribbles_and_missing_parts():
    b = _bench()
    rnd = random.Random(1)

    # zone-spam taps / dots (old v1 rubric would have passed these)
    spam = []
    for zone in [(0.3, 0.3, 0.7, 0.8), (0.2, 0.15, 0.4, 0.35), (0.6, 0.15, 0.8, 0.35),
                 (0.36, 0.44, 0.45, 0.53), (0.56, 0.44, 0.65, 0.53), (0.46, 0.57, 0.54, 0.64),
                 (0.12, 0.53, 0.3, 0.66), (0.7, 0.53, 0.88, 0.66)]:
        for _ in range(8):
            x = rnd.uniform(zone[0], zone[2])
            y = rnd.uniform(zone[1], zone[3])
            spam.append(_line([(x, y), (x + 0.02, y + 0.01)], "#f97316" if rnd.random() < 0.5 else "#111111"))
    assert b.grade_draw(spam)["passed"] is False

    dots = []
    for i in range(40):
        x, y = rnd.uniform(0.1, 0.9), rnd.uniform(0.1, 0.9)
        dots.append(_line([(x, y), (x + 0.012, y + 0.004)], "#f97316" if i % 2 else "#111111"))
    assert b.grade_draw(dots)["passed"] is False

    # stripes matching the old per-zone layout (head is not a loop, ears/whiskers not shapes)
    stripes = b.grade_draw(_old_zone_stripes())
    assert stripes["passed"] is False
    assert stripes["criteria"]["head"] is False and stripes["criteria"]["ears"] is False
    assert stripes["criteria"]["whiskers"] is False

    # one long line crossing face zones is not eyes/nose/whiskers
    long_line = _line(_seg_points((0.08, 0.60), (0.92, 0.60), 40))
    g_line = b.grade_draw([long_line])
    assert g_line["passed"] is False and g_line["criteria"]["eyes"] is False
    assert g_line["criteria"]["nose"] is False and g_line["criteria"]["whiskers"] is False

    # white ink on white canvas is invisible and must never count as second color
    one_color = [_line(s["points"], "#111111") for s in _cat_strokes()]
    g1 = b.grade_draw(one_color)
    assert g1["passed"] is False and g1["criteria"]["colors"] is False
    assert g1["missing"] == [b.DRAW_CRITERIA_LABELS["colors"]]
    white_dot = one_color + [_line([(0.5, 0.3), (0.52, 0.32)], "#ffffff")]
    assert b.grade_draw(white_dot)["criteria"]["colors"] is False
    black_cat = _cat_strokes(orange="#111111", black="#111111", nose_color="#111111")
    white_head = [_line(s["points"], "#ffffff") if i == 0 else s for i, s in enumerate(black_cat)]
    gw = b.grade_draw(white_head)
    assert gw["passed"] is False and gw["criteria"]["colors"] is False and gw["criteria"]["head"] is False
    stray_orange = one_color + [_line([(0.5, 0.9), (0.505, 0.902)], "#f97316")]
    assert b.grade_draw(stray_orange)["criteria"]["colors"] is False
    # tap-only strokes are ignored
    taps = one_color + [_line([(0.5, 0.9), (0.5, 0.9)], "#f97316") for _ in range(12)]
    assert b.grade_draw(taps)["criteria"]["colors"] is False

    # missing / fake components
    base = _cat_strokes()
    assert b.grade_draw([s for i, s in enumerate(base) if i not in (1, 2)])["criteria"]["ears"] is False
    assert b.grade_draw([s for i, s in enumerate(base) if i not in (3, 4)])["criteria"]["eyes"] is False
    assert b.grade_draw([s for i, s in enumerate(base) if i != 5])["criteria"]["nose"] is False
    assert b.grade_draw([s for i, s in enumerate(base) if i < 6])["criteria"]["whiskers"] is False
    assert b.grade_draw([s for i, s in enumerate(base) if i not in (7, 9)])["criteria"]["whiskers"] is False

    # dot ears / single slash ears / vertical whiskers
    dot_ears = [s for i, s in enumerate(base) if i not in (1, 2)] + [
        _line([(0.31, 0.18), (0.32, 0.19), (0.315, 0.195)], "#f97316"),
        _line([(0.68, 0.18), (0.69, 0.19), (0.685, 0.195)], "#f97316"),
    ]
    assert b.grade_draw(dot_ears)["criteria"]["ears"] is False
    slashes = [s for i, s in enumerate(base) if i not in (1, 2)] + [
        _line(_seg_points((0.27, 0.25), (0.34, 0.12)), "#f97316"),
        _line(_seg_points((0.73, 0.25), (0.66, 0.12)), "#f97316"),
    ]
    assert b.grade_draw(slashes)["criteria"]["ears"] is False
    vertical_whisk = [s for i, s in enumerate(base) if i < 6] + [
        _line(_seg_points((0.25, 0.54), (0.26, 0.72)), "#111111"),
        _line(_seg_points((0.28, 0.58), (0.29, 0.74)), "#111111"),
        _line(_seg_points((0.75, 0.54), (0.74, 0.72)), "#111111"),
        _line(_seg_points((0.72, 0.58), (0.71, 0.74)), "#111111"),
    ]
    assert b.grade_draw(vertical_whisk)["criteria"]["whiskers"] is False

    # asymmetric eyes / giant eye scribble
    asym = list(base)
    asym[3] = _line(_circle(0.391, 0.425, 0.025), "#111111")
    assert b.grade_draw(asym)["criteria"]["eyes"] is False
    big_eye = list(base)
    big_eye[3] = _line(_circle(0.391, 0.50, 0.07, 20), "#111111")
    assert b.grade_draw(big_eye)["criteria"]["eyes"] is False

    # anti-scribble cap: full-canvas scribble fails ink/head/features
    scribble = []
    for i in range(25):
        y = 0.05 + i * 0.036
        pts = [(0.05 if (i + j) % 2 == 0 else 0.95, y + j * 0.03) for j in range(3)]
        scribble.append(_line(pts, "#f97316" if i % 3 else "#111111"))
    gs = b.grade_draw(scribble)
    assert gs["passed"] is False and gs["criteria"]["ink"] is False
    assert gs["length"] > b.DRAW_MAX_LENGTH
    single_zigzag = [_line([(0.05 if i % 2 == 0 else 0.95, 0.05 + (i // 2) * 0.05) for i in range(36)], "#f97316"),
                     _line([(0.05 if i % 2 == 0 else 0.95, 0.05 + (i // 2) * 0.05) for i in range(36)], "#111111")]
    assert b.grade_draw(single_zigzag)["passed"] is False


def test_draw_cat_requires_explicit_finish_and_saves_artifact(tmp_path):
    b = _bench()
    st = b.BenchState(artifacts_dir=tmp_path / "art")
    rid = st.new_run("draw_cat")
    snap = st.snapshot(rid)
    assert snap["rubric"]["passed"] is False and snap["strokes"] == 0
    assert snap["artifact_path"] is None

    strokes = _cat_strokes()
    # drawing the full cat does NOT auto-complete; explicit CONCLUIR is required
    for s in strokes:
        res = st.apply(rid, {"type": "stroke", "color": s["color"], "points": s["points"]})
    assert res["done"] is False and res["success"] is False
    assert res["rubric"]["passed"] is True

    # failed finish keeps drawing state, increments attempt/mistake, does not finish
    rid_fail = st.new_run("draw_cat")
    st.apply(rid_fail, {"type": "stroke", "color": strokes[0]["color"], "points": strokes[0]["points"]})
    fail = st.apply(rid_fail, {"type": "finish"})
    assert fail["done"] is False and fail["just_finished"] is True and fail["mistakes"] == 1
    assert fail["rubric"]["missing"]
    # can continue after a failed finish and then pass on a new explicit finish
    for s in strokes[1:]:
        st.apply(rid_fail, {"type": "stroke", "color": s["color"], "points": s["points"]})
    done = st.apply(rid_fail, {"type": "finish"})
    assert done["done"] is True and done["success"] is True and done["rubric"]["passed"] is True
    assert done["done_at"]

    # explicit finish for the first run, then artifact post (validated/saved server-side)
    fin = st.apply(rid, {"type": "finish"})
    assert fin["done"] is True and fin["success"] is True
    bad = st.apply(rid, {"type": "artifact", "image_png": "data:image/png;base64,AAAA"})
    assert bad.get("artifact_saved") is not True and bad.get("artifact_error")
    res = st.apply(rid, {"type": "artifact", "image_png": _png_data_url()})
    assert res["artifact_saved"] is True and res["artifact_error"] == ""
    path = Path(res["artifact_path"])
    assert path.exists() and path.name == f"draw_cat_{rid}.png"
    assert path.read_bytes() == _png_bytes()
    assert res["artifact_sha256"] == hashlib.sha256(_png_bytes()).hexdigest()
    assert res["artifact_source"] == "canvas" and res["artifact_bytes"] == len(_png_bytes())

    # after completion strokes are ignored; clear before completion resets strokes
    st.apply(rid, {"type": "stroke", "color": "#111111", "points": [[0.1, 0.1], [0.2, 0.2]]})
    assert st.snapshot(rid)["strokes"] == len(strokes)
    rid2 = st.new_run("draw_cat")
    st.apply(rid2, {"type": "stroke", "color": strokes[0]["color"], "points": strokes[0]["points"]})
    cleared = st.apply(rid2, {"type": "clear"})
    assert cleared["strokes"] == 0 and cleared["rubric"]["passed"] is False
    # invalid/too-short strokes are ignored server-side
    st.apply(rid2, {"type": "stroke", "color": "#111111", "points": [[0.1, 0.1]]})
    assert st.snapshot(rid2)["strokes"] == 0

    # artifact requires completed task
    rid3 = st.new_run("draw_cat")
    early = st.apply(rid3, {"type": "artifact", "image_png": _png_data_url()})
    assert early.get("artifact_error") == "tarefa não concluída"
    assert early["artifact_path"] is None


def test_png_validation_and_artifact_helpers(tmp_path):
    b = _bench()
    data, err = b.decode_png_data_url(_png_data_url())
    assert err == "" and data == _png_bytes()
    for bad_url in (
        "", "not-a-data-url", "data:image/jpeg;base64,AAAA",
        "data:image/png;base64,!!!notbase64",
        "data:image/png;base64," + base64.b64encode(b"not a png").decode("ascii"),
        _png_data_url(width=320, height=320),
    ):
        data, err = b.decode_png_data_url(bad_url)
        assert data is None and err
    too_big = "data:image/png;base64," + ("A" * (b.DRAW_ARTIFACT_MAX_DATAURL + 1))
    assert b.decode_png_data_url(too_big)[0] is None

    strokes = _cat_strokes()
    # fallback PNG rendering from strokes (no browser) + JSON sidecars for a failed run
    out_dir = tmp_path / "artifacts"
    result = {"success": False, "timed_out": True, "error": "timeout de 360s", "task_time_s": None,
              "attempts": 1, "mistakes": 1}
    snapshot = {"rubric": b.grade_draw(strokes), "artifact_path": None}
    arts = b.save_run_artifacts(
        out_dir, task_id="draw_cat", run_id="run_fail", result=result, snapshot=snapshot, strokes=strokes,
    )
    assert arts["png"] and arts["strokes_json"] and arts["state_json"]
    png_path = Path(arts["png"])
    if not png_path.is_absolute():
        png_path = ROOT / png_path
    assert png_path.exists()
    from PIL import Image

    with Image.open(png_path) as im:
        assert im.size == (b.DRAW_CANVAS_W, b.DRAW_CANVAS_H) and im.format == "PNG"
    assert arts["png_source"] == "rendered_from_strokes"
    sidecar = json.loads(Path(arts["strokes_json"]).read_text(encoding="utf-8"))
    assert sidecar["success"] is False and sidecar["timed_out"] is True
    assert len(sidecar["strokes"]) == len(strokes) and sidecar["rubric"]["passed"] is True
    assert arts["png_sha256"] == hashlib.sha256(png_path.read_bytes()).hexdigest()
    assert arts["strokes_json_sha256"] == hashlib.sha256(
        Path(arts["strokes_json"]).read_bytes()
    ).hexdigest()

    # when server already saved the canvas PNG, helper reuses it (source=canvas) and still writes sidecars
    server = b.BenchServer(artifacts_dir=tmp_path / "server_art")
    try:
        rid = server.state.new_run("draw_cat")
        for s in strokes:
            server.state.apply(rid, {"type": "stroke", "color": s["color"], "points": s["points"]})
        server.state.apply(rid, {"type": "finish"})
        res = server.state.apply(rid, {"type": "artifact", "image_png": _png_data_url(color=(255, 220, 180))})
        snap = server.state.snapshot(rid)
        arts2 = b.save_run_artifacts(
            tmp_path / "server_art", task_id="draw_cat", run_id=rid,
            result={"success": True, "error": "", "task_time_s": 1.0, "attempts": 1, "mistakes": 0},
            snapshot=snap, strokes=server.state.raw_strokes(rid),
        )
        assert arts2["png_source"] == "canvas"
        assert Path(arts2["png"]).read_bytes() == res_png(res)
        assert Path(arts2["strokes_json"]).exists() and Path(arts2["state_json"]).exists()
    finally:
        server.close()


def res_png(res):
    path = Path(res["artifact_path"])
    return path.read_bytes() if path.exists() else (ROOT / path).read_bytes()


def test_parse_opencode_events():
    b = _bench()
    lines = [
        "not json at all",
        json.dumps({"type": "step_start", "sessionID": "ses_abc", "part": {"type": "step-start"}}),
        json.dumps({"type": "tool_use", "sessionID": "ses_abc",
                    "part": {"type": "tool", "tool": "bemtevi_act"}}),
        json.dumps({"type": "tool_use", "sessionID": "ses_abc",
                    "part": {"type": "tool", "tool": "bemtevi_observe"}}),
        json.dumps({"type": "step_finish", "sessionID": "ses_abc",
                    "part": {"type": "step-finish", "cost": 0.0125,
                             "tokens": {"input": 100, "output": 20, "reasoning": 5,
                                        "cache": {"read": 40, "write": 2}}}}),
        json.dumps({"type": "text", "sessionID": "ses_abc", "part": {"type": "text", "text": "pronto"}}),
        json.dumps({"type": "error", "sessionID": "ses_abc", "error": "boom"}),
    ]
    out = b.parse_opencode_events("\n".join(lines))
    assert out["session_id"] == "ses_abc"
    assert out["events"] == 6 and out["model_calls"] == 1 and out["tool_calls"] == 2
    assert out["tools"] == ["bemtevi_act", "bemtevi_observe"]
    assert out["tokens"] == {"input": 100, "output": 20, "reasoning": 5, "cache_read": 40, "cache_write": 2}
    assert out["cost"] == 0.0125 and out["cost_found"] is True
    assert out["text_chars"] == len("pronto")
    assert out["errors"] == ["boom"]

    # hyphenated top-level variants + flat cache keys + numeric strings
    alt = "\n".join([
        json.dumps({"type": "tool", "properties": {"sessionID": "ses_xyz"}, "tool": "bemtevi_act"}),
        json.dumps({"type": "step-finish", "sessionId": "ses_xyz",
                    "tokens": {"input": "7", "output": "3", "cache_read": 2}, "cost": "0.5"}),
    ])
    out2 = b.parse_opencode_events(alt)
    assert out2["session_id"] == "ses_xyz" and out2["tool_calls"] == 1 and out2["model_calls"] == 1
    assert out2["tokens"]["input"] == 7 and out2["tokens"]["output"] == 3 and out2["tokens"]["cache_read"] == 2
    assert out2["cost"] == 0.5 and out2["cost_found"] is True
    assert b.parse_opencode_events("")["events"] == 0


def test_cli_parsing_and_task_selection(tmp_path):
    b = _bench()
    assert b.BENCHMARK_VERSION == "v2" and b.BENCHMARK_SCHEMA_VERSION == "0.2.0"
    args = b.parse_args([])
    assert args.tasks_list == ["returns", "browser_editor", "spreadsheet", "draw_cat"]
    assert args.trials == 1 and args.timeout == 0.0 and args.no_micro is False
    assert args.model_spec == b.rb.FAST_PLANNER and args.profile == "fast"
    assert args.artifacts_dir == ""
    assert b.resolve_artifacts_dir("") == ROOT / "docs" / "benchmarks" / "artifacts"
    assert b.resolve_artifacts_dir("", tmp_path / "bench" / "out.json") == tmp_path / "bench" / "artifacts"
    assert b.resolve_artifacts_dir("custom/dir") == ROOT / "custom" / "dir"

    args2 = b.parse_args([
        "--tasks", "spreadsheet,returns,spreadsheet,bogus", "--trials", "2", "--timeout", "90",
        "--model", "opencode-go:other-model", "--out", "x.json", "--no-micro",
        "--artifacts-dir", "tmp_art",
    ])
    assert args2.tasks_list == ["spreadsheet", "returns"]
    assert args2.trials == 2 and args2.timeout == 90.0 and args2.no_micro is True
    assert args2.model_spec == "opencode-go:other-model" and args2.profile == "after"
    assert args2.artifacts_dir == "tmp_art"
    assert b.parse_args(["--tasks", "all"]).tasks_list == list(b.TASKS)
    assert b.select_tasks("nope") == []
    assert b.task_timeout("draw_cat", 0.0) == 360.0
    assert b.task_timeout("returns", 0.0) == 180.0
    assert b.task_timeout("returns", 45.0) == 45.0


def test_task_grading_descriptions_are_dynamic():
    b = _bench()
    assert f"{len(b.RETURNS_ROWS)} rows" in b.task_grading_description("returns")
    assert b.EDITOR_TARGET["numero"] in b.task_grading_description("browser_editor")
    assert "Subtotal - Desconto" in b.task_grading_description("browser_editor")
    sheet_desc = b.task_grading_description("spreadsheet")
    assert f"{len(b.SPREADSHEET_EXPECTED_CELLS)} blank cells" in sheet_desc
    assert f"{len(b.SPREADSHEET_ROWS)} row totals" in sheet_desc
    draw_desc = b.task_grading_description("draw_cat")
    assert "Microsoft Paint" in draw_desc and "mspaint.exe" in draw_desc
    assert "raster" in draw_desc and "png" in draw_desc.lower() and "Ctrl+S" in draw_desc
    assert b.TASKS["draw_cat"]["goal"] == b.pct.DRAW_CAT_GOAL
    assert "Paint" in b.TASKS["draw_cat"]["app"]


def test_render_page_contains_task_markers():
    b = _bench()
    for task_id in b.TASKS:
        html = b.render_page(task_id, "run123", "nonce1")
        assert "<!doctype html>" in html and 'data-nonce="nonce1"' in html
        assert b.bench_title(task_id) in html

    returns_html = b.render_page("returns", "run123", "n")
    for label in ("Reembolso", "Crédito", "Escalonar", "SALVAR", "2026-12-22", "2026-11-22",
                  "2026-11-07", "VIP", "acima de $500", "tablebox"):
        assert label in returns_html
    assert returns_html.count('class="rbtn"') == 3 * len(b.RETURNS_ROWS)
    for row in b.RETURNS_ROWS:
        assert row["id"] in returns_html and row["cliente"] in returns_html

    list_html = b.render_page("browser_editor", "run123", "n", view="list")
    assert "INV-2087" in list_html and "Subtotal" in list_html and "Desconto" in list_html
    assert "tablebox" in list_html
    for inv in b.EDITOR_INVOICES:
        assert inv["numero"] in list_html
    editor_html = b.render_page("browser_editor", "run123", "n", view="editor")
    for label in ("Número", "Cliente", "Total (Subtotal − Desconto)", "Vencimento", "Status",
                  "Subtotal − Desconto"):
        assert label in editor_html

    sheet_html = b.render_page("spreadsheet", "run123", "n")
    assert "TOTAL GERAL" in sheet_html and "SUBTOTAL" in sheet_html and "FRETE" in sheet_html
    assert "Desconto/100" in sheet_html
    for label in ("Quantidade do Conjunto de canetas", "Preço unitário da Luminária de mesa",
                  "Quantidade do Mousepad", "Desconto (%) do Caderno",
                  "Preço unitário da Caneta destaque", "Desconto (%) do Suporte para monitor"):
        assert f'aria-label="{label}"' in sheet_html
    assert sheet_html.count('class="cell"') == len(b.SPREADSHEET_EXPECTED_CELLS)

    draw_html = b.render_page("draw_cat", "run123", "n")
    assert "<canvas" in draw_html and "Referência" in draw_html and "CONCLUIR" in draw_html
    assert 'width="640" height="640"' in draw_html
    assert "toDataURL" in draw_html and 'type: "artifact"' in draw_html
    assert "rubric.missing" not in draw_html and "Ainda falta" not in draw_html
    assert "Ainda não passou" in draw_html
    assert "Botão 1" in b.render_page("latency", "run123", "n")


def test_local_server_serves_grades_and_saves_artifact(tmp_path):
    b = _bench()
    server = b.BenchServer(artifacts_dir=tmp_path / "artifacts")
    try:
        rid = server.state.new_run("returns")
        base = f"http://127.0.0.1:{server.port}"

        def _get(path):
            with urllib.request.urlopen(base + path, timeout=5) as r:
                return r.status, r.read().decode("utf-8")

        def _post(payload):
            req = urllib.request.Request(
                base + "/api/event", data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read().decode("utf-8"))

        code, html = _get(f"/task/returns?run={rid}")
        assert code == 200 and "Fila de devoluções" in html
        _post({"run": rid, "type": "ready"})
        assert server.wait_ready(rid, timeout_s=1.0) is True
        state = json.loads(_get(f"/api/state?run={rid}")[1])
        assert state["ready"] is True and state["done"] is False
        for row_id, val in b.RETURNS_EXPECTED.items():
            _post({"run": rid, "type": "route", "row": row_id, "value": val})
        res = _post({"run": rid, "type": "save"})
        assert res["done"] is True and res["success"] is True

        # editor view + 404s
        try:
            _get(f"/task/browser_editor?run={rid}")
            raise AssertionError("expected 404 for mismatched task/run")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        rid_ed = server.state.new_run("browser_editor")
        code, html = _get(f"/task/browser_editor?run={rid_ed}&view=editor")
        assert code == 200 and "Editor de faturas" in html

        # draw_cat over HTTP: strokes do not auto-complete; finish + artifact does
        rid_draw = server.state.new_run("draw_cat")
        code, html = _get(f"/task/draw_cat?run={rid_draw}")
        assert code == 200 and "Desenhe um gato" in html
        for s in _cat_strokes():
            r = _post({"run": rid_draw, "type": "stroke", "color": s["color"], "points": s["points"]})
        assert r["done"] is False and r["rubric"]["passed"] is True
        r = _post({"run": rid_draw, "type": "finish"})
        assert r["done"] is True and r["success"] is True
        r = _post({"run": rid_draw, "type": "artifact", "image_png": _png_data_url()})
        assert r["artifact_saved"] is True and r["artifact_path"]
        assert Path(r["artifact_path"]).exists()

        # latency page counts clicks
        rid_lat = server.state.new_run("latency")
        code, html = _get(f"/latency?run={rid_lat}")
        assert code == 200 and "Botão 3" in html
        _post({"run": rid_lat, "type": "click"})
        _post({"run": rid_lat, "type": "click"})
        assert server.state.snapshot(rid_lat)["clicks"] == 2
    finally:
        server.close()


def test_summary_markdown_and_n_aware_totals():
    b = _bench()
    runs = [
        {"task": "returns", "trial": 0, "success": True, "task_time_s": 30.0, "engine_s": 33.0,
         "steps": 3, "model_calls": 4, "tool_calls": 5, "tokens": {"input": 100, "output": 20,
                                                                  "reasoning": 10, "cache_read": 50,
                                                                  "cache_write": 0},
         "cost_usd": 0.012, "error": "", "action_response_ms": [1200.0], "ttft_ms": [600.0],
         "context_end_tokens": 9000, "rubric": None, "timed_out": False},
        {"task": "returns", "trial": 1, "success": False, "task_time_s": None, "engine_s": 180.0,
         "steps": 6, "model_calls": 7, "tool_calls": 8, "tokens": {"input": 200, "output": 30,
                                                                   "reasoning": 20, "cache_read": 0,
                                                                   "cache_write": 0},
         "cost_usd": None, "error": "timeout de 180s", "action_response_ms": [], "ttft_ms": [],
         "context_end_tokens": 0, "rubric": None, "timed_out": True},
        {"task": "browser_editor", "trial": 0, "success": True, "task_time_s": 20.0, "engine_s": 23.0,
         "steps": 2, "model_calls": 3, "tool_calls": 4,
         "tokens": {"input": 50, "output": 10, "reasoning": 0, "cache_read": 0, "cache_write": 0},
         "cost_usd": 0.008, "error": "", "action_response_ms": [900.0], "ttft_ms": [400.0],
         "context_end_tokens": 7000, "rubric": None, "timed_out": False},
        {"task": "spreadsheet", "trial": 0, "success": True, "task_time_s": 10.0, "engine_s": 12.0,
         "steps": 2, "model_calls": 2, "tool_calls": 3,
         "tokens": {"input": 40, "output": 8, "reasoning": 0, "cache_read": 0, "cache_write": 0},
         "cost_usd": 0.005, "error": "", "action_response_ms": [800.0], "ttft_ms": [300.0],
         "context_end_tokens": 5000, "rubric": None, "timed_out": False},
        {"task": "draw_cat", "trial": 0, "success": True, "task_time_s": 90.0, "engine_s": 95.0,
         "steps": 4, "model_calls": 4, "tool_calls": 12, "tokens": {"input": 300, "output": 50,
                                                                     "reasoning": 5, "cache_read": 0,
                                                                     "cache_write": 0},
         "cost_usd": 0.05, "error": "", "action_response_ms": [1000.0], "ttft_ms": [500.0],
         "context_end_tokens": 8000, "rubric": {"passed": True, "score": 8, "total": 8, "missing": []},
         "timed_out": False,
         "artifact_path": "docs/benchmarks/artifacts/draw_cat_x.png",
         "artifacts": {"png": "docs/benchmarks/artifacts/draw_cat_x.png",
                       "strokes_json": "docs/benchmarks/artifacts/draw_cat_x.strokes.json",
                       "state_json": "docs/benchmarks/artifacts/draw_cat_x.state.json"}},
    ]
    s = b._summary(runs, ["returns", "browser_editor", "spreadsheet", "draw_cat"])
    assert s["overall"]["runs"] == 5 and s["overall"]["successes"] == 4
    assert s["overall"]["timeouts"] == 1
    assert s["per_task"]["returns"]["success_list"] == [True, False]
    assert s["per_task"]["returns"]["timeouts"] == 1
    assert s["per_task"]["returns"]["task_time_s"]["n"] == 1
    assert s["per_task"]["returns"]["cost_usd_total"] == 0.012
    assert s["per_task"]["returns"]["errors"] == ["timeout de 180s"]
    assert s["per_task"]["returns"]["model_calls_total"] == 11
    assert s["per_task"]["draw_cat"]["model_calls_mean"] == 4.0
    assert s["per_task"]["draw_cat"]["rubric_list"][0]["passed"] is True
    assert s["overall"]["tokens_total"]["input"] == 690
    # office total = trial 0 (30+20+10=60s), trial 1 incomplete (timeout) not counted
    assert s["office"]["trial_totals_s"] == [60.0]
    assert s["office"]["time_sum_or_mean_s"] == 60.0 and s["office"]["time_n"] == 1
    assert s["office"]["time_p50_s"] is None and s["office"]["timeouts"] == 1

    # n-aware office totals across two complete trials
    runs2 = [
        {"task": "returns", "trial": 0, "success": True, "task_time_s": 30.0, "timed_out": False},
        {"task": "browser_editor", "trial": 0, "success": True, "task_time_s": 20.0, "timed_out": False},
        {"task": "spreadsheet", "trial": 0, "success": True, "task_time_s": 10.0, "timed_out": False},
        {"task": "returns", "trial": 1, "success": True, "task_time_s": 50.0, "timed_out": False},
        {"task": "browser_editor", "trial": 1, "success": True, "task_time_s": 10.0, "timed_out": False},
        {"task": "spreadsheet", "trial": 1, "success": True, "task_time_s": 20.0, "timed_out": False},
    ]
    off = b.office_total_summary(runs2, ["returns", "browser_editor", "spreadsheet"])
    assert off["trial_totals_s"] == [60.0, 80.0]
    assert off["time_sum_or_mean_s"] == 70.0 and off["time_p50_s"] == 70.0 and off["time_n"] == 2

    payload = {
        "benchmark_version": "v2",
        "version": "0.22.0", "date": "2026-12-23T12:00:00", "model": "opencode-go/x",
        "trials": 1, "environment": {"opencode": "1.19.6", "monitor": {"width": 1920, "height": 1080}},
        "runs": runs, "summary": s, "notes": "nota",
        "micro_driver_latency": {
            "samples_ms": [100.0, 110.0], "total_ms_p50": 105.0, "clicks_ms_p50": 60.0,
            "reread_ms_p50": 45.0, "clicks_verified": 6, "clicks_expected": 6,
            "controls_seen": [20, 20], "error": "",
        },
    }
    md = b.render_markdown(payload)
    assert "Hermes PR #173479" in md and "191.3s" in md and "159.4s" in md
    assert "benchmark v2" in md
    assert "returns" in md and "draw_cat" in md and "timeout de 180s" in md
    assert "105.0 ms" in md and "6/6" in md
    assert "(n=1)" in md and "p50 (n=2)" not in md
    assert "timeout(s)" in md
    assert "draw_cat_x.png" in md and "Artefatos" in md
    assert b._model_slug("opencode-go:deepseek-v4.1-flash-fast") == "opencode-go-deepseek-v4.1-flash-fast"


def test_yellow_button_centers_from_screenshot():
    b = _bench()
    from PIL import Image

    im = Image.new("RGB", (1280, 720), (238, 242, 248))
    px = im.load()
    for left in (62, 222, 382):
        for y in range(168, 224):
            for x in range(left, left + 128):
                px[x, y] = (253, 230, 138)
    # small yellow noise blob (e.g. anti-aliased text) must be ignored
    for y in range(600, 603):
        for x in range(610, 613):
            px[x, y] = (253, 230, 138)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    centers = b._yellow_button_centers(buf.getvalue(), (1280, 720), n=3)
    assert len(centers) == 3
    for got, left in zip(centers, (62, 222, 382), strict=True):
        assert abs(got[0] - (left + 63.5)) <= 2.0
        assert abs(got[1] - 195.5) <= 2.0
    assert b._yellow_button_centers(b"", (1280, 720)) == []
    assert b._yellow_button_centers(buf.getvalue(), (640, 360)) == []
