"""Adaptador do decalque assistido para a bancada de desenho."""

from __future__ import annotations

import argparse
from pathlib import Path

from bemtevi.trace import MAX_INPUT_BYTES, MAX_PIXELS, opacity_paths, save_trace, trace_image

__all__ = ["MAX_PIXELS", "opacity_paths", "trace"]


def trace(
    source_png: bytes, *, precision: int = 7, difference: int = 6, mode: str = "spline"
) -> tuple[str, bytes]:
    """Mantém os parâmetros e o retorno da bancada RC10."""
    result = trace_image(source_png, mode=mode, precision=precision, difference=difference)
    return result.svg, result.png


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    with args.reference.open("rb") as stream:
        result = trace_image(stream.read(MAX_INPUT_BYTES + 1), precision=7, difference=6)
    save_trace(result, args.out)


if __name__ == "__main__":
    main()
