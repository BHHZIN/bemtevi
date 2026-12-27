"""Native capture client: success, timeout, missing binary, malformed output and fallback.

The fake core is a small Python script speaking the real stdio protocol
(JSON request lines on stdin, `[u32 total][u32 header_len][JSON header][blob]` frames on stdout);
`native._popen` is monkeypatched to run it with the current interpreter, so no Rust toolchain or
prebuilt binary is needed.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from bemtevi.core import native, screen

MON = {"left": 0, "top": 0, "width": 4, "height": 3, "is_primary": True}

FAKE_CORE = r'''
import json
import os
import struct
import sys
import time

MODE = os.environ.get("FAKE_CORE_MODE", "success")


def send(header, blob=b""):
    hdr = json.dumps(header).encode("utf-8")
    total = 4 + len(hdr) + len(blob)
    out = sys.stdout.buffer
    out.write(struct.pack("<I", total) + struct.pack("<I", len(hdr)) + hdr + blob)
    out.flush()


for line in sys.stdin:
    try:
        req = json.loads(line)
    except Exception:
        continue
    cmd = req.get("cmd", "")
    rid = req.get("id")
    if cmd == "ping":
        send({"id": rid, "ok": True, "pong": True, "version": "fake-1"})
    elif cmd == "shutdown":
        send({"id": rid, "ok": True, "bye": True})
        break
    elif cmd == "capture":
        if MODE == "sleep":
            time.sleep(30)
            continue
        if MODE == "truncated":
            sys.stdout.buffer.write(struct.pack("<I", 40) + struct.pack("<I", 40))
            sys.stdout.buffer.flush()
            break
        if MODE == "malformed":
            send({"id": rid, "ok": True}, b"\xff\xd8fake")
            continue
        if MODE == "empty":
            send({"id": rid, "ok": True, "image_w": 0, "image_h": 0, "capture": [0, 0, 0, 0]})
            continue
        send(
            {"id": rid, "ok": True, "image_w": 4, "image_h": 3, "capture": [10, 20, 4, 3]},
            b"\xff\xd8FAKEJPEG",
        )
'''


class _Shot:
    size = (4, 3)
    rgb = bytes(4 * 3 * 3)


class _Sct:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def grab(self, region):
        return _Shot()


def _fake_mss(monkeypatch):
    monkeypatch.setattr(screen, "_mss_ctor", lambda: _Sct)


@pytest.fixture
def fake_core(tmp_path, monkeypatch):
    """Point the client at a fake core script; yields the list of spawned command lines."""
    script = tmp_path / "fake-core.py"
    script.write_text(FAKE_CORE, encoding="utf-8")
    monkeypatch.setenv("BEMTEVI_NATIVE", "auto")
    monkeypatch.setenv("BEMTEVI_NATIVE_BIN", str(script))
    monkeypatch.delenv("BEMTEVI_CORE", raising=False)
    monkeypatch.delenv("BEMTEVI_CORE_PATH", raising=False)
    monkeypatch.delenv("BEMTEVI_NATIVE_CAPTURE", raising=False)
    monkeypatch.setenv("FAKE_CORE_MODE", "success")
    spawned: list[list[str]] = []
    real_popen = subprocess.Popen

    def fake_popen(cmd, **kw):
        spawned.append(list(cmd))
        return real_popen([sys.executable, str(script), *list(cmd)[1:]], **kw)

    monkeypatch.setattr(native, "_popen", fake_popen)
    native.reset_native_for_tests()
    yield spawned
    native.reset_native_for_tests(close=True)


def test_native_bin_env_has_priority(tmp_path, monkeypatch):
    script = tmp_path / "fake-core.py"
    script.write_text(FAKE_CORE, encoding="utf-8")
    monkeypatch.setenv("BEMTEVI_NATIVE_BIN", str(script))
    monkeypatch.setenv("BEMTEVI_CORE", str(tmp_path / "missing.exe"))
    assert native.find_core() == script


def test_capture_frame_success(fake_core):
    frame = native.capture_frame(MON)
    assert frame.jpeg == b"\xff\xd8FAKEJPEG"
    assert frame.size == (4, 3)
    assert frame.capture == (10, 20, 4, 3)
    assert fake_core and fake_core[0][1] == "serve"


def test_capture_timeout_is_typed(fake_core, monkeypatch):
    monkeypatch.setenv("FAKE_CORE_MODE", "sleep")
    core = native.get_native()
    assert core is not None
    with pytest.raises(native.NativeCaptureTimeout):
        core.capture_frame(MON, timeout=0.3)


def test_missing_binary_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_NATIVE", "auto")
    monkeypatch.setenv("BEMTEVI_NATIVE_BIN", str(tmp_path / "does-not-exist.exe"))
    native.reset_native_for_tests()
    try:
        assert native.find_core() is None
        assert native.get_native() is None
        with pytest.raises(native.NativeUnavailable):
            native.capture_frame(MON)
    finally:
        native.reset_native_for_tests()


@pytest.mark.parametrize("mode", ["malformed", "empty"])
def test_malformed_output_raises_typed_error(fake_core, monkeypatch, mode):
    monkeypatch.setenv("FAKE_CORE_MODE", mode)
    core = native.get_native()
    assert core is not None
    with pytest.raises(native.NativeCaptureError):
        core.capture_frame(MON)


def test_truncated_frame_raises_typed_error(fake_core, monkeypatch):
    monkeypatch.setenv("FAKE_CORE_MODE", "truncated")
    core = native.get_native()
    assert core is not None
    with pytest.raises(native.NativeUnavailable):
        core.capture_frame(MON, timeout=2.0)


def test_screen_uses_native_capture_when_opted_in(fake_core, monkeypatch):
    monkeypatch.setattr(screen.privacy, "protected_rects", set)
    monkeypatch.setenv("BEMTEVI_NATIVE_CAPTURE", "1")
    monkeypatch.setattr(screen, "_mss_ctor", lambda: pytest.fail("mss não deveria ser usado"))
    jpeg, size, cap = screen.capture_screen(MON)
    assert jpeg == b"\xff\xd8FAKEJPEG"
    assert size == (4, 3)
    assert cap == (10, 20, 4, 3)


def test_screen_falls_back_when_native_capture_fails(fake_core, monkeypatch):
    monkeypatch.setattr(screen.privacy, "protected_rects", set)
    monkeypatch.setenv("BEMTEVI_NATIVE_CAPTURE", "1")
    monkeypatch.setenv("FAKE_CORE_MODE", "malformed")
    _fake_mss(monkeypatch)
    jpeg, size, cap = screen.capture_screen(MON)
    assert jpeg[:2] == b"\xff\xd8" and len(jpeg) > 10
    assert size == (4, 3)
    assert cap == (0, 0, 4, 3)


def test_config_native_capture_enables(monkeypatch):
    monkeypatch.delenv("BEMTEVI_NATIVE_CAPTURE", raising=False)

    class _Cfg:
        def get(self, path, default=None):
            assert path == "desktop.native_capture"
            return True

    monkeypatch.setattr("bemtevi.config.Config.load", classmethod(lambda cls: _Cfg()))
    screen._native_capture_config.cache_clear()
    try:
        assert screen._native_capture_enabled() is True
    finally:
        screen._native_capture_config.cache_clear()


def test_capture_without_opt_in_does_not_spawn(monkeypatch):
    monkeypatch.setattr(screen.privacy, "protected_rects", set)
    monkeypatch.setenv("BEMTEVI_NATIVE_CAPTURE", "0")
    calls: list[int] = []
    monkeypatch.setattr(screen, "get_native", lambda *a, **k: calls.append(1))

    def boom(*a, **k):
        raise AssertionError("o core nativo não deveria ser iniciado no caminho padrão")

    monkeypatch.setattr(native, "_popen", boom)
    _fake_mss(monkeypatch)
    jpeg, size, cap = screen.capture_screen(MON)
    assert jpeg[:2] == b"\xff\xd8" and size == (4, 3) and cap == (0, 0, 4, 3)
    assert calls == []
