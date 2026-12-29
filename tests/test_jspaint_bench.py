"""Validate browser drawing benchmark geometry using synthetic documents only."""

import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from jspaint_bench import find_canvas, initial_document  # noqa: E402


@pytest.mark.parametrize("mode", ["replica", "original"])
def test_locate_actual_document_and_reject_white_loading_viewport(tmp_path, mode):
    source_path = tmp_path / "synthetic.png"
    source = Image.new("RGBA", (360, 587), (0, 0, 0, 0))
    ImageDraw.Draw(source).rectangle((100, 20, 200, 500), fill="cyan")
    source.save(source_path)
    document, reference = initial_document(source_path, mode)
    screenshot = Image.new("RGB", (1160, 940), "#4488aa")
    screenshot.paste(document, (69, 68))
    assert find_canvas(screenshot, document, reference, mode) == (69, 68)
    loading = Image.new("RGB", screenshot.size, "white")
    assert find_canvas(loading, document, reference, mode) is None
