from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_ENV_KEYS = (
    "OPENCODE_API_KEY", "OPENAI_API_KEY", "OPENAI_COMPATIBLE_API_KEY", "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY", "GROQ_API_KEY", "VOICE_TOOLS_OPENAI_KEY", "OLLAMA_API_KEY", "STT_OPENAI_BASE_URL",
)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Every test gets its own BEMTEVI_HOME and no provider credentials from the real environment."""
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path / "bemtevi-home"))
    monkeypatch.setenv("BEMTEVI_NO_CLI_ENABLE", "1")
    monkeypatch.setenv("BEMTEVI_NO_VOICE", "1")
    # Unit tests exercise the pure-Python paths deterministically; tests/test_native.py enables the core.
    monkeypatch.setenv("BEMTEVI_NATIVE", "0")
    for k in _ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    yield tmp_path
