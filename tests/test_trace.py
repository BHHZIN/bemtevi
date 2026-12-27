import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from bemtevi.trace import MAX_INPUT_BYTES, save_trace, trace_image


def _png(image, **kwargs):
    out = io.BytesIO()
    image.save(out, format="PNG", **kwargs)
    return out.getvalue()


def _sample():
    image = Image.new("RGBA", (32, 32), (12, 13, 14, 0))
    image.paste((255, 12, 1, 179), (4, 4, 24, 24))
    image.paste((10, 10, 231, 255), (10, 10, 20, 20))
    image.paste((0, 0, 0, 0), (12, 12, 18, 18))
    return image


@pytest.mark.parametrize("mode", ["exact", "spline", "polygon"])
def test_proof_against_independent_metrics(mode, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evals"))
    from drawing_fidelity import compare_images

    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "private-marker")
    image = _sample()
    result = trace_image(_png(image, pnginfo=metadata), mode=mode)
    assert result.mode == mode and (result.width, result.height) == image.size
    assert "private-marker" not in result.svg
    assert "href" not in result.svg and "data:" not in result.svg
    tags = [e.tag.split("}")[-1] for e in ET.fromstring(result.svg).iter()]
    assert set(tags) <= {"svg", "path", "g", "defs", "mask"}
    assert tags.count("path") == result.paths > 0
    with Image.open(io.BytesIO(result.png)) as proof:
        assert proof.size == image.size and proof.format == "PNG"
        assert "Comment" not in proof.info
        assert proof.getpixel((15, 15))[3] == 0
        report = compare_images(image, proof)
        assert result.metrics == {
            name: report[name] for name in ("silhouette_iou", "exact_rgba", "premultiplied_rgb_mae")
        }
        assert result.metrics["silhouette_iou"] > 0.9


def test_exact_rebuilds_visible_samples_and_clears_hidden_rgb():
    image = Image.new("RGBA", (4, 1), (10, 10, 10, 1))
    image.putpixel((2, 0), (18, 19, 20, 0))
    image.putpixel((3, 0), (4, 5, 6, 127))
    result = trace_image(_png(image), mode="exact")
    assert result.metrics == {"silhouette_iou": None, "exact_rgba": 1.0, "premultiplied_rgb_mae": 0.0}
    assert result.paths == 2
    assert 'shape-rendering="crispEdges"' in result.svg
    assert 'fill="#0a0a0a" fill-opacity="0.0039216" d="M0 0h2v1h-2z"' in result.svg
    assert "#121314" not in result.svg
    image.putpixel((2, 0), (0, 0, 0, 0))
    with Image.open(io.BytesIO(result.png)) as proof:
        assert proof.tobytes() == image.tobytes()


def test_save_new_directory_only(tmp_path):
    result = trace_image(_png(_sample()), mode="exact")
    destination = tmp_path / "new" / "trace"
    save_trace(result, destination)
    assert (destination / "trace.png").read_bytes() == result.png
    assert (destination / "trace.svg").read_text() == result.svg
    assert json.loads((destination / "metrics.json").read_text()) == {
        **result.metrics,
        "mode": "exact",
        "width": 32,
        "height": 32,
        "paths": 2,
    }
    (destination / "trace.png").write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        save_trace(result, destination)
    assert (destination / "trace.png").read_bytes() == b"preserve"


@pytest.mark.parametrize(
    "params",
    [
        {"mode": "other"},
        {"precision": 3},
        {"precision": 9},
        {"precision": 4.0},
        {"difference": 0},
        {"difference": 65},
        {"difference": True},
    ],
)
def test_reject_invalid_options(params):
    with pytest.raises(ValueError):
        trace_image(_png(_sample()), **params)


def test_only_bounded_static_png():
    sample = _sample()
    for data in (
        b"not PNG",
        b"x" * (MAX_INPUT_BYTES + 1),
        _png(sample)[:-20],
        _png(sample)[:-1],
        _png(Image.new("L", (4097, 1))),
        _png(Image.new("L", (1024, 1025))),
        _png(Image.new("RGBA", (2, 2))),
        _png(Image.new("I;16", (2, 2))),
        _png(sample, save_all=True, append_images=[Image.new("RGBA", sample.size)]),
    ):
        with pytest.raises(ValueError):
            trace_image(data, mode="exact")
