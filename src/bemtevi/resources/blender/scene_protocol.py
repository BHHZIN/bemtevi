"""Declarative, bounded schema shared by the host and managed Blender."""
from __future__ import annotations

import math
import re

MAX_PRIMITIVES = 64
MAX_SESSION_PRIMITIVES = 512
PRIMITIVES = frozenset({"box", "sphere", "cylinder", "triangular_prism", "pyramid"})


def _vector(value, length, low, high, label):
    if not isinstance(value, (list, tuple)) or len(value) not in length:
        raise ValueError(f"Invalid scene {label}.")
    result = []
    for item in value:
        if type(item) not in (float, int) or not low <= item <= high or not math.isfinite(item):
            raise ValueError(f"Invalid scene {label}.")
        result.append(float(item))
    return result


def validate_primitives(primitives):
    """Return a new normalized list; fail before any piece is created."""
    if not isinstance(primitives, list) or not 1 <= len(primitives) <= MAX_PRIMITIVES:
        raise ValueError("Blender scene primitive budget exceeded.")
    result = []
    for item in primitives:
        if not isinstance(item, dict) or set(item) - {"kind", "name", "dimensions", "position", "rotation", "color"}:
            raise ValueError("Invalid Blender scene primitive fields.")
        kind = item.get("kind")
        if not isinstance(kind, str) or kind not in PRIMITIVES:
            raise ValueError("Unsupported Blender scene primitive.")
        name = item.get("name", kind)
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]{0,47}", name):
            raise ValueError("Use a simple Blender primitive name.")
        color = _vector(item.get("color", [.8, .8, .8, 1]), (3, 4), 0, 1, "color")
        if len(color) == 3:
            color.append(1.0)
        result.append({
            "kind": kind,
            "name": name,
            "dimensions": _vector(item.get("dimensions"), (3,), .001, 1000, "dimensions"),
            "position": _vector(item.get("position", [0, 0, 0]), (3,), -1000, 1000, "position"),
            "rotation": _vector(item.get("rotation", [0, 0, 0]), (3,), -360, 360, "rotation"),
            "color": color,
        })
    return result
