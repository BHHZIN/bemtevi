"""Isolated benchmark protocol, no real provider or input required."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "daily_terra", Path(__file__).resolve().parents[1] / "evals/fixtures/daily_terra.py"
)
terra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(terra)


@pytest.mark.parametrize("bad", [
    "open calc", "focus another", "press alt+tab", "click #2", "click 0 0", "click 9999 100",
    "type \"=HYPERLINK(A2)\"", "click 122 610\n" * 6, "press ctrl+v",
])
def test_whole_batch_must_be_safe(bad):
    with pytest.raises(ValueError):
        terra.parse_batch("click 124 170\n" + bad, 1060, 760)


def test_allowed_batch_and_refusal_stop(monkeypatch):
    trial = terra.Trial("test", 101, None, None, lambda _: None)
    calls = []
    monkeypatch.setattr(trial, "observe", lambda: {"text": "frame"})
    monkeypatch.setattr(trial, "act", lambda c: calls.append(c.kind) or ("stop" if c.kind == "type" else "ok"))
    batch = 'click 233 210\ntype "=A2*B2"\npress enter'
    assert "primeiro" in trial.call(batch)["text"]
    assert not calls
    trial.size = (1060, 760)
    result = trial.call(batch)
    assert "stop" in result["text"]
    assert calls == ["click", "type"]
