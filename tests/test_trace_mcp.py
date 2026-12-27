"""Contrato do decalque MCP com dados sintéticos e sem runtime de desktop."""

import asyncio
import base64
import io
import json

import pytest
from PIL import Image, PngImagePlugin

from bemtevi import trace_mcp
from bemtevi.trace import MAX_DIMENSION, MAX_INPUT_BYTES


def _reference(size=(48, 48)):
    image = Image.new("RGBA", size, "red")
    image.paste("blue", (4, 4, 24, 24))
    image.putpixel((0, 0), (82, 83, 84, 0))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "SEGREDO_LOCAL")
    buf = io.BytesIO()
    image.save(buf, format="PNG", pnginfo=metadata)
    return buf.getvalue()


def _call(server, name="bemtevi_act", **arguments):
    result = asyncio.run(server.call_tool(name, arguments))
    return result.model_dump(by_alias=True)


def _png(reply):
    assert not reply["isError"]
    text, image = reply["content"]
    assert text["type"] == "text"
    assert image["type"] == "image" and image["mimeType"] == "image/png"
    png = base64.b64decode(image["data"], validate=True)
    assert b"SEGREDO_LOCAL" not in png
    return png


def test_reference_and_tools(tmp_path):
    server = trace_mcp.build_trace_server(_reference(), tmp_path / "novo")
    tools = {t.name: t.model_dump(by_alias=True)["inputSchema"] for t in asyncio.run(server.list_tools())}
    assert set(tools) == {"bemtevi_observe", "bemtevi_act"}
    assert tools["bemtevi_observe"]["properties"] == {}
    assert set(tools["bemtevi_act"]["properties"]) == {"mode", "precision", "difference"}
    png = _png(_call(server, "bemtevi_observe"))
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((0, 0)) == (0, 0, 0, 0)
        assert image.getpixel((8, 8)) == (0, 0, 255, 255)


def test_latest_preview_only_and_single_save(tmp_path):
    destination = tmp_path / "novo"
    server = trace_mcp.build_trace_server(_reference(), destination)
    assert _call(server, mode="save")["isError"]
    for mode in ("spline", "polygon", "exact"):
        preview = _call(server, mode=mode)
        assert mode in preview["content"][0]["text"]
        assert _png(_call(server, "bemtevi_observe")) == _png(preview)
    assert not destination.exists()
    assert not _call(server, mode="save")["isError"]
    assert (destination / "trace.png").read_bytes() == _png(preview)
    assert json.loads((destination / "metrics.json").read_bytes())["mode"] == "exact"
    assert (destination / "trace.svg").is_file()
    destination.rename(tmp_path / "guardado")
    assert _call(server, mode="save")["isError"]
    assert not destination.exists()


def test_reject_unknown_fields_even_on_save(tmp_path):
    destination = tmp_path / "novo"
    server = trace_mcp.build_trace_server(_reference(), destination)
    _png(_call(server, mode="exact"))
    assert _call(server, "bemtevi_observe", path="SEGREDO_LOCAL")["isError"]
    assert _call(server, "bemtevi_popup")["isError"]
    for arguments in (
        {"path": "SEGREDO_LOCAL"},
        {"source": b"SEGREDO_LOCAL"},
        {"commands": "click 1 1"},
        {"precision": "8"},
        {"precision": 9},
        {"difference": True},
        {"difference": 0},
    ):
        reply = _call(server, mode="save", **arguments)
        assert reply["isError"] and "SEGREDO_LOCAL" not in str(reply)
        assert not destination.exists()
    assert _call(server, mode="SEGREDO_LOCAL")["isError"]


def test_failed_conversion_invalidates_previous_preview(monkeypatch, tmp_path):
    destination = tmp_path / "novo"
    server = trace_mcp.build_trace_server(_reference(), destination)
    _png(_call(server, mode="exact"))

    def failed(*args, **kwargs):
        raise ValueError("private detail")

    monkeypatch.setattr(trace_mcp, "trace_image", failed)
    assert _call(server, mode="spline")["isError"]
    assert _call(server, mode="save")["isError"]
    assert not destination.exists()


def test_invalid_reference_never_starts_stdio(tmp_path, monkeypatch):
    monkeypatch.setattr(trace_mcp.MCPServer, "run", lambda *_: pytest.fail("stdio iniciado"))
    for data in (
        b"SEGREDO_LOCAL",
        _reference()[:-1],
        _reference((MAX_DIMENSION + 1, 1)),
        _reference((1025, 1024)),
        b"x" * (MAX_INPUT_BYTES + 1),
    ):
        with pytest.raises(ValueError, match="PNG") as error:
            trace_mcp.run_trace_mcp(data, tmp_path / "novo")
        assert "SEGREDO_LOCAL" not in str(error.value)


def test_destination_collision_and_private_errors(tmp_path, monkeypatch):
    destination = tmp_path / "SEGREDO_LOCAL"
    server = trace_mcp.build_trace_server(_reference(), destination)
    _png(_call(server, mode="exact"))
    destination.mkdir()
    with pytest.raises(ValueError) as exc:
        trace_mcp.build_trace_server(_reference(), destination)
    assert "SEGREDO_LOCAL" not in str(exc.value)
    reply = _call(server, mode="save")
    assert reply["isError"] and "SEGREDO_LOCAL" not in str(reply)
    assert not list(destination.iterdir())

    def fail(*args, **kwargs):
        raise OSError(str(destination))

    monkeypatch.setattr(trace_mcp, "trace_image", fail)
    reply = _call(server, mode="polygon")
    assert reply["isError"] and "SEGREDO_LOCAL" not in str(reply)
