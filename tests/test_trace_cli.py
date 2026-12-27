import json
from unittest.mock import Mock

import pytest
from PIL import Image

from bemtevi import cli, trace_mcp, trace_ui
from bemtevi.core import secrets
from bemtevi.trace_io import local_path


@pytest.mark.parametrize("mode", ["exact", "spline", "polygon"])
def test_export_stays_local_and_does_not_overwrite(tmp_path, capsys, monkeypatch, mode):
    source = tmp_path / "nome privado.png"
    dest = tmp_path / "resultado"
    image = Image.new("RGBA", (28, 28), "navy")
    image.paste("orange", (3, 4, 18, 24))
    image.save(source)
    fetch = Mock()
    monkeypatch.setattr(secrets, "apply_secrets_to_env", fetch)
    args = ["trace", str(source), "--mode", mode, "--out", str(dest)]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == json.loads((dest / "metrics.json").read_bytes())
    assert (dest / "trace.png").is_file() and (dest / "trace.svg").is_file()
    assert cli.main(args) != 0
    assert "nome privado" not in capsys.readouterr().err
    fetch.assert_not_called()


def test_cli_trace_requires_explicit_operator_paths_for_mcp(monkeypatch, tmp_path):
    gui, server = Mock(), Mock(return_value=0)
    monkeypatch.setattr(trace_ui, "open_trace_window", gui)
    monkeypatch.setattr(trace_mcp, "run_trace_mcp", server)
    src = tmp_path / "a.png"
    target = tmp_path / "output"
    Image.new("RGB", (12, 12), "red").save(src)
    assert cli.main(["trace", "--mcp"]) != 0
    assert cli.main(["trace", str(src), "--mcp"]) != 0
    assert cli.main(["trace", str(src), "--mcp", "--out", str(target)]) == 0
    server.assert_called_once_with(src.read_bytes(), target.resolve())
    gui.assert_not_called()
    assert not target.exists()
    assert cli.main(["trace", str(src)]) == 0
    gui.assert_called_once_with(initial=src)


def test_trace_blocks_unc_before_accessing_a_share():
    from pathlib import Path

    with pytest.raises(ValueError, match="local"):
        local_path(Path("//example.invalid/share/test.png"))
