"""Provas sintéticas em memória para o verificador de desenho."""

import io
import json
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def fidelity(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evals"))
    import drawing_fidelity

    return drawing_fidelity


RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)


def test_scale_and_hidden_rgb_do_not_change_visible_pixels(fidelity):
    small = Image.new("RGBA", (3, 2), (255, 100, 0, 0))
    small.putpixel((1, 0), (13, 5, 25, 129))
    large = Image.new("RGBA", (6, 4))
    large.paste((13, 5, 25, 129), (2, 0, 4, 2))
    for a, b in [(small, large), (large, small)]:
        result = fidelity.compare_images(a, b)
        assert result["grid_size"] == [6, 4]
        assert result["visible_union_px"] == 4
        assert result["silhouette_union_px"] == 4
        for metric in ("silhouette_iou", "exact_rgba", "contour_f1", "bbox_iou"):
            assert result[metric] == 1
        for metric in ("centroid_distance_px", "alpha_mae", "premultiplied_rgb_mae"):
            assert result[metric] == 0
    assert small.getpixel((0, 0)) == (255, 100, 0, 0)


def test_visible_union_excludes_shared_background_and_penalizes_extra_ink(fidelity):
    a = Image.new("RGBA", (100, 100))
    a.putpixel((0, 0), RED)
    a.putpixel((1, 0), RED)
    b = Image.new("RGBA", a.size)
    b.putpixel((1, 0), RED)
    b.putpixel((2, 0), BLUE)
    result = fidelity.compare_images(a, b)
    assert result["visible_union_px"] == 3
    assert result["exact_rgba"] == result["silhouette_iou"] == result["bbox_iou"] == 1 / 3
    assert result["contour_f1"] == 0.5
    assert result["centroid_distance_px"] == 1
    assert result["alpha_mae"] == 170
    assert result["premultiplied_rgb_mae"] == pytest.approx(170 / 3)


def test_color_change_only(fidelity):
    result = fidelity.compare_images(Image.new("RGBA", (1, 1), RED), Image.new("RGBA", (1, 1), BLUE))
    assert result["exact_rgba"] == result["alpha_mae"] == 0
    assert result["premultiplied_rgb_mae"] == 170
    assert result["silhouette_iou"] == result["contour_f1"] == 1


def test_fractional_alpha_preserved_below_silhouette_threshold(fidelity):
    a = Image.new("RGBA", (1, 1), (1, 1, 1, 127))
    b = Image.new("RGBA", (1, 1), (1, 1, 1, 128))
    result = fidelity.compare_images(a, b)
    assert result["silhouette_union_px"] == 1
    assert result["silhouette_iou"] == result["contour_f1"] == result["bbox_iou"] == 0
    assert result["centroid_distance_px"] is None
    assert result["alpha_mae"] == 1
    assert result["premultiplied_rgb_mae"] == pytest.approx(1 / 255)


def test_hole_changes_inner_contour_even_with_equal_bounding_boxes(fidelity):
    solid = Image.new("RGBA", (5, 5), RED)
    hollow = solid.copy()
    hollow.putpixel((2, 2), (0, 0, 0, 0))
    result = fidelity.compare_images(solid, hollow)
    assert result["bbox_iou"] == 1
    assert result["centroid_distance_px"] == 0
    assert result["silhouette_iou"] == 24 / 25
    assert result["contour_f1"] == 32 / (16 + 24)


def test_blank_candidate_and_empty_union(fidelity):
    blank = Image.new("RGBA", (3, 3))
    result = fidelity.compare_images(Image.new("RGBA", blank.size, RED), blank)
    assert result["exact_rgba"] == result["silhouette_iou"] == 0
    assert result["alpha_mae"] == 255
    result = fidelity.compare_images(blank, blank)
    assert result["visible_union_px"] == result["silhouette_union_px"] == 0
    for metric in (
        "silhouette_iou",
        "contour_f1",
        "bbox_iou",
        "centroid_distance_px",
        "exact_rgba",
        "alpha_mae",
        "premultiplied_rgb_mae",
    ):
        assert result[metric] is None


def test_invalid_input(fidelity):
    a = Image.new("RGBA", (2, 3), RED)
    with pytest.raises(ValueError, match="proporção"):
        fidelity.compare_images(a, Image.new("RGBA", (2, 2)))
    stream = io.BytesIO()
    a.save(stream, "PNG", save_all=True, append_images=[Image.new("RGBA", a.size, BLUE)])
    with Image.open(stream) as animated, pytest.raises(ValueError, match="estáticas"):
        fidelity.compare_images(a, animated)


def test_cli_reports_json(fidelity, monkeypatch, capsys):
    images = {"a.png": Image.new("RGBA", (1, 1), RED), "b.png": Image.new("RGBA", (2, 2), BLUE)}
    monkeypatch.setattr(Image, "open", images.__getitem__)
    fidelity.main(["a.png", "b.png"])
    result = json.loads(capsys.readouterr().out)
    assert result["reference_size"] == [1, 1]
    assert result["candidate_size"] == [2, 2]
    assert result["exact_rgba"] == 0
