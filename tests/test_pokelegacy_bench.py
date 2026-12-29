"""Checks for privacy-preserving public-game benchmark receipts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from pokelegacy_bench import tool_event  # noqa: E402


def test_tool_receipt_uses_timing_and_never_persists_screen_or_commands():
    item = {
        "tool": "bemtevi_act",
        "arguments": {"commands": "click 10 20\nkey enter"},
        "result": {"content": [
            {"type": "text", "text": "FAILED: example\nDENIED: example\nOK"},
            {"type": "image", "data": "never-log-image-payload"},
        ]},
    }
    assert tool_event(item, 1.0, 2.5) == {
        "tool": "bemtevi_act", "started_s": 1.0, "completed_s": 2.5,
        "duration_s": 1.5, "commands": 2, "failures": 2,
    }


def test_missing_start_event_does_not_invent_latency():
    receipt = tool_event({"tool": "bemtevi_observe"}, None, 2.0)
    assert receipt["started_s"] is None
    assert receipt["duration_s"] is None
    assert receipt["commands"] == receipt["failures"] == 0
