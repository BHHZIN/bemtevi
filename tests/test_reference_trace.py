import io
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def tracing(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evals"))
    import reference_trace

    return reference_trace


def test_opacity_preserves_open_regions_and_groups_adjacent_samples(tracing):
    canvas = Image.new("RGBA", (6, 2))
    canvas.putpixel((1, 0), (255, 0, 0, 128))
    canvas.putpixel((2, 0), (0, 255, 0, 128))
    canvas.putpixel((5, 1), (0, 0, 255, 255))
    paths = tracing.opacity_paths(canvas)
    assert paths.count("<path") == 2
    assert "M1 0h2v1h-2z" in paths and "M5 1h1v1h-1z" in paths
    assert "0.5019608" in paths
    assert "href" not in paths


def test_invalid_traces_are_rejected_before_optional_imports(tracing):
    with pytest.raises(ValueError):
        tracing.trace(b"", mode="custom")
    with pytest.raises(ValueError):
        tracing.opacity_paths(Image.new("RGBA", (3, 2)))
    with io.BytesIO() as out:
        Image.new("RGB", (5, 7)).save(out, format="JPEG")
        with pytest.raises(ValueError):
            tracing.trace(out.getvalue())
