"""Decalque local de um PNG estático em curvas, polígonos ou faixas RGBA."""

from __future__ import annotations

import io
import json
import re
import struct
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 1024 * 1024
MAX_DIMENSION = 4096
_MAX_PATHS = 131072
_MAX_SVG = 32 * 1024 * 1024


@dataclass(frozen=True)
class TraceResult:
    svg: str
    png: bytes
    width: int
    height: int
    paths: int
    mode: str
    metrics: dict[str, float | None]


def _decode(source: bytes) -> Image.Image:
    if not isinstance(source, bytes) or len(source) > MAX_INPUT_BYTES:
        raise ValueError("Use um PNG estático de até 8 MiB.")
    # Pillow.verify() para ao encontrar IEND, antes de conferir o CRC final.
    if not source.endswith(b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"):
        raise ValueError("PNG inválido ou incompleto.")
    try:
        with Image.open(io.BytesIO(source), formats=["PNG"]) as im:
            if im.width * im.height > MAX_PIXELS or max(im.size) > MAX_DIMENSION:
                raise ValueError("Use até 1 megapixel e até 4096 pixels por lado.")
            if im.n_frames != 1 or im.get_format_mimetype() == "image/apng":
                raise ValueError("Use um PNG estático.")
            # O RGBA do Pillow tem oito bits por canal. Evite conversão com perda.
            if source[24] > 8:
                raise ValueError("Use um PNG com até 8 bits por canal.")
            im.verify()
        with Image.open(io.BytesIO(source), formats=["PNG"]) as im:
            rgba = im.convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("PNG inválido ou incompleto.") from exc
    rgba.info.clear()
    alpha = rgba.getchannel("A")
    if not alpha.getbbox():
        raise ValueError("A referência está completamente transparente.")
    rgba.paste((0, 0, 0, 0), mask=alpha.point(lambda a: 255 if a == 0 else 0))
    return rgba


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _bands(source: Image.Image, proof: Image.Image | None = None) -> str:
    """Sem prova, agrupa por alfa. Com prova, repinta cada faixa em RGBA."""
    pixels = source.getchannel("A") if proof is None else source
    paths = defaultdict(list)
    pattern = re.compile(rb"(.)\1*" if proof is None else rb"(.{4})\1*", re.DOTALL)
    stride = len(pixels.getbands())
    for y in range(source.height):
        row = pixels.crop((0, y, source.width, y + 1)).tobytes()
        for match in pattern.finditer(row):
            ink = match[1]
            if not ink[-1]:
                continue
            start, end = match.start() // stride, match.end() // stride
            length = end - start
            if proof is not None:
                proof.paste(tuple(ink), (start, y, end, y + 1))
            paths[ink].append(f"M{start} {y}h{length}v1h-{length}z")
            if len(paths) > _MAX_PATHS:
                raise ValueError("A imagem tem cores demais para o decalque exato.")
    if not paths:
        raise ValueError("A referência está completamente transparente.")
    elements = []
    for ink, parts in sorted(paths.items()):
        color = "white" if proof is None else "#" + ink[:3].hex()
        elements.append(f'<path fill="{color}" fill-opacity="{ink[-1] / 255:.7f}" d="{"".join(parts)}"/>')
    return "".join(elements)


def opacity_paths(source: Image.Image) -> str:
    return _bands(source.convert("RGBA"))


def _vector(source: Image.Image, mode: str, precision: int, difference: int) -> str:
    import vtracer

    config = vtracer.Config(
        filter_speckle=0,
        color_precision=precision,
        layer_difference=difference,
        length_threshold=2.0,
        corner_threshold=45,
        mode=mode,
        path_precision=3,
    )
    rendered = vtracer.convert_bytes(_png(source), config, format="png")
    if len(rendered) > _MAX_SVG or rendered.count("<path") > _MAX_PATHS:
        raise ValueError("O decalque vetorial excedeu o limite de complexidade.")
    doc = ET.fromstring(rendered)
    if not len(doc) or any(e.tag.split("}")[-1] != "path" for e in doc):
        raise ValueError("Não foi possível gerar caminhos. Tente o modo exact.")
    geometry = []
    for item in doc:
        element = ET.Element(
            "path", {k: item.attrib[k] for k in ("fill", "d", "transform") if k in item.attrib}
        )
        if not re.fullmatch("#[0-9a-fA-F]{6}", element.get("fill", "")):
            raise ValueError("Preenchimento não suportado.")
        geometry.append(ET.tostring(element, encoding="unicode"))
    w, h = source.size
    return (
        f'<defs><mask id="alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="{w}" height="{h}">'
        f'{_bands(source)}</mask></defs><g mask="url(#alpha)">{"".join(geometry)}</g>'
    )


def _measure(source: Image.Image, proof: Image.Image) -> dict[str, float | None]:
    """Mesma grade e convenções do verificador independente drawing_fidelity."""
    union = overlap = visible = matches = error = 0
    first = struct.iter_unpack("4B", source.tobytes())
    second = struct.iter_unpack("4B", proof.tobytes())
    for p, q in zip(first, second, strict=True):
        r, g, b, a = p
        u, v, w, t = q
        if not (a or t):
            continue
        union += a >= 128 or t >= 128
        overlap += a >= 128 and t >= 128
        visible += 1
        matches += p == q
        error += abs(r * a - u * t) + abs(g * a - v * t) + abs(b * a - w * t)
    return {
        "silhouette_iou": overlap / union if union else None,
        "exact_rgba": matches / visible if visible else None,
        "premultiplied_rgb_mae": error / (3 * 255 * visible) if visible else None,
    }


def trace_image(
    source: bytes, *, mode: str = "spline", precision: int = 8, difference: int = 1
) -> TraceResult:
    """Gera o SVG, a prova PNG no tamanho original e métricas sobre a união visível."""
    if (
        mode not in ("spline", "polygon", "exact")
        or type(precision) is not int
        or not 4 <= precision <= 8
        or type(difference) is not int
        or not 1 <= difference <= 64
    ):
        raise ValueError("Parâmetros de vetorização fora dos limites.")
    image = _decode(source)
    w, h = image.size
    if mode == "exact":
        proof = Image.new("RGBA", image.size)
        content = f'<g shape-rendering="crispEdges">{_bands(image, proof)}</g>'
        png = _png(proof)
    else:
        content = _vector(image, mode, precision, difference)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f"{content}</svg>"
    )
    if len(svg) > _MAX_SVG:
        raise ValueError("O SVG excedeu 32 MiB.")
    if mode != "exact":
        import resvg_py

        png = resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True)
        with Image.open(io.BytesIO(png)) as rendered:
            proof = rendered.convert("RGBA")
    return TraceResult(svg, png, w, h, svg.count("<path"), mode, _measure(image, proof))


def save_trace(result: TraceResult, destination: Path) -> None:
    """Cria uma pasta exclusiva para uma execução, sem substituir arquivos."""
    report = {
        "width": result.width,
        "height": result.height,
        "mode": result.mode,
        "paths": result.paths,
        **result.metrics,
    }
    destination.mkdir(parents=True, exist_ok=False)
    for name, data in (
        ("trace.svg", result.svg.encode("utf-8")),
        ("trace.png", result.png),
        ("metrics.json", json.dumps(report, indent=2, allow_nan=False).encode("utf-8")),
    ):
        with (destination / name).open("xb") as stream:
            stream.write(data)
