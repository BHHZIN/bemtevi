from __future__ import annotations

import sys
import threading
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from bemtevi import trace_ui, ui


def test_convert_reads_a_bounded_snapshot_and_reuses_it(monkeypatch, tmp_path):
    path = tmp_path / "demo.png"
    Image.new("RGBA", (8, 6), (10, 30, 60, 128)).save(path)
    png = path.read_bytes()

    def convert(data, *, mode):
        assert threading.current_thread() is not threading.main_thread()
        assert data == png
        return SimpleNamespace(png=png, mode=mode)

    core = SimpleNamespace(MAX_INPUT_BYTES=len(png), trace_image=convert)
    monkeypatch.setitem(sys.modules, "bemtevi.trace", core)
    source, result, previews = trace_ui._worker(trace_ui._convert, path, None, "spline").result(5)
    assert result.mode == "spline"
    assert all(im.getpixel((0, 0)) == (10, 30, 60, 128) for im in previews)
    path.write_bytes(png + b"x")
    with pytest.raises(ValueError, match="8 MiB"):
        trace_ui._convert(path, None, "exact")
    _, result, _ = trace_ui._worker(trace_ui._convert, path, source, "polygon").result(5)
    assert result.mode == "polygon"


def test_export_never_reuses_a_folder(monkeypatch, tmp_path):
    def save(result, destination):
        assert threading.current_thread() is not threading.main_thread()
        destination.mkdir()
        (destination / "trace.svg").write_text(result)

    monkeypatch.setitem(sys.modules, "bemtevi.trace", SimpleNamespace(save_trace=save))
    path = trace_ui._worker(trace_ui._export, "svg1", tmp_path, "demo-trace").result(5)
    with pytest.raises(FileExistsError):
        trace_ui._worker(trace_ui._export, "svg2", tmp_path, "demo-trace").result(5)
    assert (path / "trace.svg").read_text() == "svg1"


def test_preview_fits_and_shows_transparency():
    image = Image.new("RGBA", (20, 10))
    mat = trace_ui._preview(image, 100, 100, 10)
    assert mat.size == (100, 50)
    assert mat.getpixel((0, 0)) != mat.getpixel((10, 0))
    assert trace_ui._preview(image, 1, 1, 1).size == (1, 1)
    assert image.getbbox() is None


def test_metric_zero_and_undefined_are_distinct():
    result = SimpleNamespace(paths=0, metrics=dict(silhouette_iou=None, exact_rgba=0, premultiplied_rgb_mae=0))
    assert trace_ui._values(result) == ("0", "—", "0.00%", "0.000")


@pytest.mark.parametrize("size", [(1, 4096), (4096, 1), (300, 400), (320, 240)])
def test_zoom_keeps_both_images_in_the_same_bounded_crop(size):
    im = Image.new("RGBA", size, "navy")
    for center in [(0, 0), (.5, .5), (1, 1), (9, -5)]:
        (l, t, r, b), _ = trace_ui._viewport(size, (241, 165), 16, center)
        assert 0 <= l < r <= im.width and 0 <= t < b <= im.height
        preview = trace_ui._preview(im, 241, 165, 8, 16, center)
        assert 0 < preview.width <= 241 and 0 < preview.height <= 165


@pytest.mark.parametrize("theme", ui.THEMES)
def test_mode_change_busy_and_error_clear_stale_result(monkeypatch, tmp_path, theme):
    job = Future()
    worker = Mock(return_value=job)
    monkeypatch.setattr(trace_ui, "_worker", worker)
    studio = trace_ui.TraceStudio.__new__(trace_ui.TraceStudio)
    studio.closed = False
    studio.window = Mock()
    studio.pal = ui.palette(theme)
    studio.path = tmp_path / "demo.png"
    studio.source = b"cached"
    studio.busy = False
    studio.mode = "spline"
    studio.result = object()
    studio.previews = [object()]
    studio.status = Mock()
    studio.open_button = Mock()
    studio.save_button = Mock()
    studio.zoom_in = studio.zoom_out = studio.fit = Mock()
    studio.zoom = 1
    studio.canvases = []
    studio.buttons = {"spline": Mock(), "polygon": Mock(), "exact": Mock()}
    studio.details = [Mock(), Mock()]
    studio.numbers = [Mock() for _ in range(4)]
    studio.resize_timer = None

    studio.select("exact")
    assert studio.busy and studio.result is None and not studio.previews
    assert studio.save_button.configure.call_args.kwargs["state"] == "disabled"
    studio.select("polygon")
    studio.load(tmp_path / "second.png")
    assert studio.mode == "exact"
    worker.assert_called_once_with(trace_ui._convert, studio.path, b"cached", "exact")
    poll = studio.window.after.call_args.args[1]
    poll()
    assert studio.busy
    job.set_exception(ValueError("PNG inválido"))
    poll()
    assert not studio.busy and studio.result is None
    studio.status.configure.assert_called_with(text="PNG inválido", fg=studio.pal["ERR"])
    studio.open_button.configure.assert_called_with(state="normal")
    assert studio.save_button.configure.call_args.kwargs["state"] == "disabled"


def test_menu_reuses_window_only_on_request(monkeypatch):
    from bemtevi.popup import PopupChat

    parent, window = Mock(), Mock()
    open_window = Mock(return_value=window)
    monkeypatch.setattr(trace_ui, "open_trace_window", open_window)
    chat = SimpleNamespace(root=parent)
    PopupChat._open_trace(chat)
    PopupChat._open_trace(chat)
    open_window.assert_called_once_with(parent)
    window.deiconify.assert_called_once()
    window.lift.assert_called_once()
