"""Compare serial and grouped Paint workflows on a synthetic canvas.

The same native adapter orchestration runs against a small in-memory test
double. It records planned UI contacts, observations and independent region
coverage. It makes no model calls and never opens or controls a real window.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw

from bemtevi import __version__

if __package__:
    from .paint_native import PaintSession
    from .paint_regions import group_gestures, shape_coverage
else:
    from paint_native import PaintSession
    from paint_regions import group_gestures, shape_coverage


SIZE = (360, 420)
BACKGROUND = (255, 255, 255)


@dataclass(frozen=True)
class Region:
    name: str
    color: tuple[int, int, int]
    vertices: tuple[tuple[int, int], ...]

    def gesture(self):
        return (self.name, "shape", self.color, 2, list(self.vertices))


def _region(name, color, *vertices):
    return Region(name, color, (*vertices, vertices[0]))


def fixture():
    """A fictional geometric character with separately scored skin regions."""
    hair = (30, 160, 175)
    skin = (250, 208, 178)
    clothing = (56, 65, 85)
    accent = (130, 117, 200)
    return [
        _region("left hair", hair, (42, 35), (102, 23), (117, 115), (93, 258), (25, 242)),
        _region("right hair", hair, (247, 23), (309, 35), (333, 242), (267, 258), (242, 115)),
        _region("face", skin, (142, 30), (214, 30), (233, 64), (221, 111), (185, 128), (145, 111), (129, 64)),
        _region("neck", skin, (162, 139), (202, 139), (202, 165), (162, 165)),
        _region("left hand", skin, (113, 190), (126, 187), (132, 216), (120, 224), (109, 211)),
        _region("right hand", skin, (235, 187), (249, 190), (253, 211), (241, 224), (230, 216)),
        _region("left knee", skin, (137, 290), (169, 290), (170, 317), (135, 321)),
        _region("right knee", skin, (195, 290), (228, 290), (229, 321), (194, 317)),
        _region("jacket", clothing, (146, 175), (216, 175), (226, 235), (137, 235)),
        _region("skirt", clothing, (132, 246), (229, 246), (244, 280), (117, 280)),
        _region("left boot", clothing, (133, 332), (171, 332), (169, 396), (120, 396)),
        _region("right boot", clothing, (193, 332), (231, 332), (244, 396), (195, 396)),
        _region("left cuff", accent, (106, 165), (132, 165), (132, 176), (106, 176)),
        _region("right cuff", accent, (231, 165), (257, 165), (257, 176), (231, 176)),
    ]


class SyntheticPaint(PaintSession):
    """Renders the adapter's pointer events in memory for the offline benchmark."""

    def __init__(self, *, drop_fill=False):
        self.image = Image.new("RGB", SIZE, BACKGROUND)
        self.width = None
        self.color = None
        self.drop_fill = drop_fill
        self.metrics = dict(observations=0, tool_selects=0, palette_checks=0, palette_changes=0, contacts=0, points=0)
        self.desktop = SimpleNamespace(touch=SimpleNamespace(contacts=0))
        self.count = self.completed = 0
        self.history = []

    def canvas(self):
        self.metrics["observations"] += 1
        return self.image.copy()

    def select(self, width):
        if self.width != width:
            self.metrics["tool_selects"] += 1
            self.width = width

    def choose(self, color):
        self.metrics["palette_checks"] += 1
        if self.color != color:
            self.color = color
            self.metrics["palette_changes"] += 1
        return self.color

    def on_canvas(self, points):
        self.metrics["contacts"] += 1
        self.metrics["points"] += len(points)
        self.desktop.touch.contacts += 1
        self.history.append(self.image.copy())
        if not self.width:
            if self.drop_fill:
                self.drop_fill = False
                return
            ImageDraw.floodfill(self.image, points[0], self.color)
        else:
            ImageDraw.Draw(self.image).line(points, fill=self.color, width=self.width)

    def button(self, x, y, name, pause=0.06):
        if name != "Undo" or not self.history:
            raise RuntimeError("Unsupported synthetic button")
        self.image = self.history.pop()

    def log(self, event, **fields):
        pass


def score(image, regions):
    scores = {}
    for region in regions:
        report = shape_coverage(image, region.vertices, region.color)
        scores[region.name] = {"pixels": report.expected, "matched": report.matched, "pass": report.complete}
    return scores


def trial(regions, *, grouped):
    gestures = [r.gesture() for r in regions]
    groups = list(group_gestures(gestures)) if grouped else [[gesture] for gesture in gestures]
    canvas = SyntheticPaint()
    started = time.perf_counter()
    outcomes = [outcome for group in groups for outcome in canvas.paint_group(group)]
    elapsed = (time.perf_counter() - started) * 1000
    scores = score(canvas.image, regions)
    return {
        "elapsed_ms": round(elapsed, 3), "groups": len(groups), "regions": len(regions),
        "completed": sum(outcome.complete for outcome in outcomes), "all_regions_pass": all(s["pass"] for s in scores.values()),
        **canvas.metrics,
        "coverage": scores, "pixel_sha256": hashlib.sha256(canvas.image.tobytes()).hexdigest(),
    }


def run(trials):
    regions = fixture()
    outputs = {"serial": [], "grouped": []}
    for i in range(trials):
        # Alternate execution order to reduce systematic warm-up effects.
        order = ("serial", "grouped") if i % 2 == 0 else ("grouped", "serial")
        for name in order:
            outputs[name].append(trial(regions, grouped=name == "grouped"))
    hashes = {result["pixel_sha256"] for results in outputs.values() for result in results}
    valid = len(hashes) == 1 and all(r["all_regions_pass"] for results in outputs.values() for r in results)
    summaries = {
        name: {"median_compute_ms": statistics.median(r["elapsed_ms"] for r in results),
               **{key: results[0][key] for key in ("groups", "observations", "tool_selects", "palette_checks", "contacts", "points")}}
        for name, results in outputs.items()
    }
    git_state = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    git_status = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, check=False)
    return {
        "protocol": "synthetic-assisted-drawing-workflow", "version": __version__, "git": git_state.stdout.strip(),
        "git_dirty": bool(git_status.stdout.strip()) if git_status.returncode == 0 else None,
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "reference": "fictional geometric figure", "real_window": False, "model": None, "trials_per_strategy": trials,
        "equivalent_pixels_and_verified_regions": valid, "summary": summaries, "trials": outputs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not 1 <= args.trials <= 100:
        parser.error("Use 1..100 trials")
    if args.out.exists():
        parser.error("Choose a fresh output file")
    result = run(args.trials)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "trials"}, indent=2))
    if not result["equivalent_pixels_and_verified_regions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
