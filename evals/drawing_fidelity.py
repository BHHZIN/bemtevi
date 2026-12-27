"""Métricas independentes de desenho em uma grade comum, sem alinhar ou recortar.

Uso: python evals/drawing_fidelity.py referencia.png desenho.png
Razões em [0, 1], erros absolutos médios em [0, 255]. Um denominador vazio
produz null, assim como a distância entre centroides sem duas silhuetas.
"""

from __future__ import annotations

import argparse
import json
import math

from PIL import Image, ImageChops, ImageFilter, ImageOps

THRESHOLD = 128


def _contour(mask: Image.Image) -> Image.Image:
    # Borda interna com oito vizinhos. Fora da tela também é fundo.
    padded = ImageOps.expand(mask, border=1, fill=0)
    interior = padded.filter(ImageFilter.MinFilter(3)).crop((1, 1, mask.width + 1, mask.height + 1))
    return ImageChops.subtract(mask, interior)


def _bbox_iou(first, second) -> float | None:
    if not first or not second:
        return 0.0 if first or second else None
    x, y, right, bottom = first
    u, v, end, base = second
    overlap = max(0, min(right, end) - max(x, u)) * max(0, min(bottom, base) - max(y, v))
    return overlap / ((right - x) * (bottom - y) + (end - u) * (base - v) - overlap)


def _centroid(mask: Image.Image) -> tuple[float, float]:
    area = sx = sy = 0
    for index, value in enumerate(mask.tobytes()):
        if value:
            area += 1
            sx += index % mask.width
            sy += index // mask.width
    return sx / area, sy / area


def _geometry(reference: Image.Image, candidate: Image.Image) -> dict:
    a, b = (
        im.getchannel("A").point(lambda alpha: 255 if alpha >= THRESHOLD else 0)
        for im in (reference, candidate)
    )
    overlap = ImageChops.darker(a, b).histogram()[255]
    union = ImageChops.lighter(a, b).histogram()[255]
    edge_a, edge_b = _contour(a), _contour(b)
    common = ImageChops.darker(edge_a, edge_b).histogram()[255]
    total = edge_a.histogram()[255] + edge_b.histogram()[255]
    box_a, box_b = a.getbbox(), b.getbbox()
    distance = math.dist(_centroid(a), _centroid(b)) if box_a and box_b else None
    return {
        "silhouette_threshold": THRESHOLD,
        "silhouette_union_px": union,
        "silhouette_iou": overlap / union if union else None,
        "contour_f1": 2 * common / total if total else None,
        "bbox_iou": _bbox_iou(box_a, box_b),
        "centroid_distance_px": distance,
    }


def _colors(reference: Image.Image, candidate: Image.Image) -> dict:
    first, second = reference.load(), candidate.load()
    visible = matches = rgb_error = alpha_error = 0
    for y in range(reference.height):
        for x in range(reference.width):
            p, q = first[x, y], second[x, y]
            r, g, b, a = p
            u, v, w, t = q
            if not (a or t):
                continue
            visible += 1
            matches += p == q
            # Preserva frações de canal até a divisão final.
            rgb_error += abs(r * a - u * t) + abs(g * a - v * t) + abs(b * a - w * t)
            alpha_error += abs(a - t)
    return {
        "visible_union_px": visible,
        "exact_rgba": matches / visible if visible else None,
        "premultiplied_rgb_mae": rgb_error / (3 * 255 * visible) if visible else None,
        "alpha_mae": alpha_error / visible if visible else None,
    }


def compare_images(reference: Image.Image, candidate: Image.Image) -> dict:
    """Amplia a menor por vizinho mais próximo. A união visível inclui todo alfa > 0."""
    for im in (reference, candidate):
        if getattr(im, "n_frames", 1) != 1:
            raise ValueError("Use imagens estáticas de um único quadro.")
        if not im.width or not im.height:
            raise ValueError("Dimensões devem ser positivas.")
    if reference.width * candidate.height != candidate.width * reference.height:
        raise ValueError("As imagens precisam ter a mesma proporção.")
    size = max(reference.size, candidate.size)
    a, b = (im.convert("RGBA") for im in (reference, candidate))
    if a.size != size:
        a = a.resize(size, Image.Resampling.NEAREST)
    if b.size != size:
        b = b.resize(size, Image.Resampling.NEAREST)
    return {
        "reference_size": list(reference.size),
        "candidate_size": list(candidate.size),
        "grid_size": list(size),
        "resampling": "nearest",
        **_geometry(a, b),
        **_colors(a, b),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("candidate")
    args = parser.parse_args(argv)
    try:
        with Image.open(args.reference) as reference, Image.open(args.candidate) as candidate:
            report = compare_images(reference, candidate)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
