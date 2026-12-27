from __future__ import annotations

import gc
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_ENV_KEYS = (
    "OPENCODE_API_KEY", "OPENAI_API_KEY", "OPENAI_COMPATIBLE_API_KEY", "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY", "GROQ_API_KEY", "VOICE_TOOLS_OPENAI_KEY", "OLLAMA_API_KEY", "STT_OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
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


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """Collect destroyed Tk widgets on the test thread before starting more workers."""
    yield
    if {"tk_display", "chat"} & set(item.fixturenames):
        gc.collect()


@pytest.fixture
def pending_save(monkeypatch):
    """Keep a real save pending until the test has observed Tk's disabled state."""
    from bemtevi import onboard

    apply = onboard.apply_onboarding
    release = threading.Event()

    def save(*args, **kwargs):
        assert threading.current_thread() is not threading.main_thread()
        assert release.wait(8), "the UI never released the background job"
        return apply(*args, **kwargs)

    monkeypatch.setattr(onboard, "apply_onboarding", save)
    try:
        yield release
    finally:
        release.set()


@pytest.fixture
def tk_display():
    from bemtevi.ui import create_root

    tk = pytest.importorskip("tkinter")
    try:
        probe = create_root()
    except tk.TclError as exc:
        if "display" not in str(exc).lower():
            raise
        pytest.skip(f"Tk sem display: {exc}")
    probe.withdraw()
    probe.destroy()
