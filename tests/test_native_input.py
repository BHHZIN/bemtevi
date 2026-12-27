from __future__ import annotations

from bemtevi.core.native import NativeCore


def _core(monkeypatch):
    core = NativeCore.__new__(NativeCore)
    calls = []

    def fake_request(cmd, timeout=8.0, **args):
        calls.append((cmd, timeout, args))
        return {"ok": True}

    monkeypatch.setattr(core, "request", fake_request)
    return core, calls


def test_input_methods_send_native_commands(monkeypatch):
    core, calls = _core(monkeypatch)
    assert core.input_move(10, 20) is True
    assert core.input_click(30, 40, "right", 2) is True
    assert core.input_scroll(50, 60, 1, -3) is True
    assert core.input_key("ctrl+s") is True
    assert core.input_type("olá") is True
    assert [c[0] for c in calls] == [
        "input_move", "input_click", "input_scroll", "input_key", "input_type",
    ]
    assert calls[0][2] == {"x": 10, "y": 20}
    assert calls[1][2] == {"x": 30, "y": 40, "button": "right", "count": 2}
    assert calls[2][2] == {"x": 50, "y": 60, "dx": 1, "dy": -3}
    assert calls[3][2] == {"keys": "ctrl+s"}
    assert calls[4][2] == {"text": "olá"}


def test_input_methods_return_false_when_core_refuses(monkeypatch):
    core = NativeCore.__new__(NativeCore)
    monkeypatch.setattr(core, "request", lambda *a, **k: {"ok": False})
    assert core.input_move(1, 2) is False
    assert core.input_click(1, 2) is False
    assert core.input_scroll(1, 2, 0, 1) is False
    assert core.input_key("enter") is False
    assert core.input_type("x") is False
