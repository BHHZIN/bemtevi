"""The source archive must not inherit per-user state or native build paths."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_release.py"
spec = importlib.util.spec_from_file_location("release_inspection", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.mark.parametrize("name", [
    "docs/RETOMADA.md", "MEMORY.md", "tests/.env.dev", "src/example/agent-hub.sqlite3-wal",
    "src/example/secrets.dat", "evals/results/attempt.json", ".codex/credentials.json",
    "credentials.pfx", "src/example/runs/latest.json", "../outside", "D:/outside",
])
def test_reject_local_files(name):
    with pytest.raises(ValueError):
        release.check_file(name, b"", ())


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le"])
def test_native_profile_path_is_detected_without_disclosure(tmp_path, encoding):
    profile = tmp_path / "example profile"
    data = (str(profile).upper() + "/build/private").encode(encoding)
    markers = release.path_markers(profile)
    with pytest.raises(ValueError) as error:
        release.check_file("bemtevi-core.exe", data, markers)
    assert "example profile" not in str(error.value).lower()
    release.check_file("bemtevi-core.exe", b"/cargo/registry/src/crate", markers)
