"""Bounded PNG transport for screenshots of an authorized managed Blender scene."""
from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

CAPTURE_SECONDS = 10
MAX_CAPTURE_REQUESTS = 16_384
MAX_CAPTURE_BYTES = 32 * 1024 * 1024
MAX_CAPTURE_PIXELS = 25_000_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def capture_path(folder: Path, nonce: str) -> Path:
    """Derive the only permitted screenshot path from the authenticated nonce."""
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("Invalid Blender capture nonce.")
    return folder / f"capture-{nonce}.png"


def capture_dimensions(width, height):
    if (type(width) is not int or type(height) is not int or not 0 < width <= 16384
            or not 0 < height <= 16384 or width * height > MAX_CAPTURE_PIXELS):
        raise ValueError("Invalid Blender capture dimensions.")
    return width, height


def read_capture(path: Path):
    """Read and describe a bounded PNG; the caller authenticates its description."""
    if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError("Invalid Blender capture path.")
    with path.open("rb") as stream:
        payload = stream.read(MAX_CAPTURE_BYTES + 1)
    if (not 24 <= len(payload) <= MAX_CAPTURE_BYTES or not payload.startswith(PNG_SIGNATURE)
            or payload[8:16] != b"\x00\x00\x00\x0dIHDR"):
        raise ValueError("Invalid Blender capture PNG.")
    width, height = capture_dimensions(*struct.unpack(">II", payload[16:24]))
    description = {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                   "width": width, "height": height}
    return payload, description
