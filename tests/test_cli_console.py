from __future__ import annotations

import io
import sys

import pytest


def test_cli_help_does_not_crash_on_legacy_codepage(monkeypatch):
    """`bemtevi --help` must never die with UnicodeEncodeError on a cp1252 console."""
    from bemtevi import cli

    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)

    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])

    assert exc.value.code == 0
    stream.flush()
    assert b"usage: bemtevi" in raw.getvalue()
