"""Client for the native Rust core (`bemtevi-core.exe`): capture, JPEG, UIA, windows, live stream.

The core is a single per-process sidecar speaking JSON lines on stdin and framed binary messages on
stdout (`[u32 total][u32 header_len][JSON header][blob]`). It is optional: when the binary is missing
or `BEMTEVI_NATIVE=0`, every caller falls back to the pure-Python implementations.

Environment:
  BEMTEVI_NATIVE=auto|0|1     auto (default): use the core when found; 0: never; 1: require it
  BEMTEVI_NATIVE_BIN         explicit path to bemtevi-core.exe (highest priority)
  BEMTEVI_CORE / BEMTEVI_CORE_PATH   legacy explicit path aliases
"""
from __future__ import annotations

import atexit
import base64
import json
import os
import struct
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
EXE_NAME = "bemtevi-core.exe" if IS_WINDOWS else "bemtevi-core"

_LOCK = threading.RLock()
_INSTANCE: NativeCore | None = None
_DISABLED_REASON: str | None = None
_TRIED = False


class NativeUnavailable(RuntimeError):
    pass


class NativeCaptureError(RuntimeError):
    """Typed failure from the native capture backend (core error, malformed header/blob)."""


class NativeCaptureTimeout(NativeCaptureError):
    """The native core did not answer a capture request within the timeout."""


@dataclass(frozen=True)
class CaptureFrame:
    """One captured JPEG plus its image size and the physical screen rect it represents."""

    jpeg: bytes
    width: int
    height: int
    capture: tuple[int, int, int, int]

    @property
    def size(self) -> tuple[int, int]:
        return (self.width, self.height)


def native_mode() -> str:
    raw = str(os.environ.get("BEMTEVI_NATIVE", "auto") or "auto").strip().lower()
    if raw in ("0", "off", "false", "no", "never", "python"):
        return "off"
    if raw in ("1", "on", "true", "yes", "force", "native"):
        return "on"
    return "auto"


def find_core() -> Path | None:
    """Resolve the native core binary: env override → repo build → packaged wheel data → PATH."""
    for env in ("BEMTEVI_NATIVE_BIN", "BEMTEVI_CORE", "BEMTEVI_CORE_PATH"):
        p = os.environ.get(env)
        if p:
            cand = Path(p).expanduser()
            return cand if cand.is_file() else None
    here = Path(__file__).resolve()
    candidates = [
        # packaged wheel / resources copy (stable path, not locked by cargo builds)
        here.parents[1] / "resources" / "bin" / EXE_NAME,
        # repo dev build (src/bemtevi/core/native.py → repo root)
        here.parents[3] / "native" / "bemtevi-core" / "target" / "release" / EXE_NAME,
        here.parents[3] / "native" / "bemtevi-core" / "target" / "debug" / EXE_NAME,
    ]
    for c in candidates:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def _popen(cmd: list[str], **kw) -> subprocess.Popen:
    if IS_WINDOWS:
        kw.setdefault("creationflags", 0x08000000)  # CREATE_NO_WINDOW (no console flash under pythonw)
    return subprocess.Popen(cmd, **kw)


class NativeCore:
    def __init__(self, path: Path):
        self.path = str(path)
        self._proc: subprocess.Popen | None = None
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._id = 0
        self._listeners: list[Callable[[dict[str, Any], bytes], None]] = []
        self._listeners_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._alive = False
        self._closed = False
        self.version: str = ""
        self.last_error: str = ""

    # -- lifecycle -----------------------------------------------------------
    def _start(self) -> bool:
        if self._alive and self._proc is not None and self._proc.poll() is None:
            return True
        if self._closed:
            return False
        try:
            self._proc = _popen(
                [self.path, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0,
            )
        except Exception as exc:
            self.last_error = f"spawn falhou: {exc}"
            return False
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, name="bemtevi-native-reader", daemon=True)
        self._reader.start()
        try:
            res = self.request("ping", timeout=4.0)
            self.version = str(res.get("version", ""))
            return bool(res.get("ok"))
        except Exception as exc:
            self.last_error = f"ping falhou: {exc}"
            self._fail_all(str(exc))
            return False

    def _fail_all(self, reason: str) -> None:
        self._alive = False
        with self._pending_lock:
            pend = list(self._pending.values())
            self._pending.clear()
        for ev, box in pend:
            box["error"] = reason
            ev.set()
        proc = self._proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        self._proc = None

    def _read_exact(self, stream, n: int) -> bytes | None:
        chunks: list[bytes] = []
        left = n
        while left > 0:
            try:
                b = stream.read(left)
            except Exception:
                return None
            if not b:
                return None
            chunks.append(b)
            left -= len(b)
        return b"".join(chunks)

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        stream = proc.stdout
        reason = "core encerrou"
        try:
            while True:
                head = self._read_exact(stream, 4)
                if head is None:
                    break
                (total,) = struct.unpack("<I", head)
                if total < 4 or total > 512 * 1024 * 1024:
                    reason = f"frame inválido (total={total})"
                    break
                body = self._read_exact(stream, total)
                if body is None:
                    break
                (hlen,) = struct.unpack("<I", body[:4])
                if hlen > len(body) - 4:
                    reason = "header inválido"
                    break
                try:
                    header = json.loads(body[4 : 4 + hlen].decode("utf-8"))
                except Exception:
                    continue
                blob = body[4 + hlen :]
                if not isinstance(header, dict):
                    continue
                if "id" in header and "event" not in header:
                    with self._pending_lock:
                        item = self._pending.pop(_hashable_id(header["id"]), None)
                    if item is not None:
                        ev, box = item
                        box["header"] = header
                        box["blob"] = blob
                        ev.set()
                        continue
                for cb in self._listeners_snapshot():
                    try:
                        cb(header, blob)
                    except Exception:
                        pass
        finally:
            self._fail_all(reason)

    def _listeners_snapshot(self) -> list[Callable[[dict[str, Any], bytes], None]]:
        with self._listeners_lock:
            return list(self._listeners)

    def close(self) -> None:
        if not self._closed and self._alive:
            try:
                self.request("shutdown", timeout=1.0)
            except Exception:
                pass
        self._closed = True
        proc = self._proc
        self._proc = None
        self._alive = False
        if proc is not None:
            try:
                proc.stdin and proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    # -- events --------------------------------------------------------------
    def add_listener(self, cb: Callable[[dict[str, Any], bytes], None]) -> None:
        with self._listeners_lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[dict[str, Any], bytes], None]) -> None:
        with self._listeners_lock:
            if cb in self._listeners:
                self._listeners.remove(cb)

    # -- requests ------------------------------------------------------------
    def request(self, cmd: str, timeout: float = 8.0, **args: Any) -> dict[str, Any]:
        if self._closed:
            raise NativeUnavailable("core fechado")
        if not self._alive and cmd != "ping":
            raise NativeUnavailable("core indisponível")
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise NativeUnavailable("core não iniciado")
        with self._pending_lock:
            self._id += 1
            rid = self._id
            ev = threading.Event()
            box: dict[str, Any] = {}
            self._pending[rid] = (ev, box)
        payload = {"id": rid, "cmd": cmd, **args}
        line = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            with self._write_lock:
                proc.stdin.write(line)
                proc.stdin.flush()
        except Exception as exc:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise NativeUnavailable(f"escrita no core falhou: {exc}") from exc
        if not ev.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise TimeoutError(f"core não respondeu a {cmd!r} em {timeout:.1f}s")
        if "error" in box:
            raise NativeUnavailable(str(box["error"]))
        header = box.get("header") or {}
        header = dict(header)
        header["_blob"] = box.get("blob", b"")
        if header.get("ok") is False:
            raise RuntimeError(str(header.get("error", "erro no core nativo")))
        return header

    # -- high level helpers --------------------------------------------------
    def info(self) -> dict[str, Any]:
        return self.request("info")

    def monitors(self) -> list[dict[str, Any]]:
        return list(self.request("monitors").get("monitors") or [])

    def foreground(self) -> dict[str, Any] | None:
        return self.request("foreground").get("window")

    def windows(self, limit: int = 20) -> list[dict[str, Any]]:
        return list(self.request("windows", limit=int(limit)).get("windows") or [])

    def focus(self, hwnd: int) -> bool:
        return bool(self.request("focus", hwnd=int(hwnd), timeout=3.0).get("ok"))

    def input_move(self, x: int, y: int) -> bool:
        return bool(self.request("input_move", x=int(x), y=int(y), timeout=3.0).get("ok"))

    def input_click(self, x: int, y: int, button: str = "left", count: int = 1) -> bool:
        return bool(
            self.request("input_click", x=int(x), y=int(y), button=button, count=int(count), timeout=3.0).get("ok")
        )

    def input_scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> bool:
        return bool(
            self.request("input_scroll", x=int(x), y=int(y), dx=int(dx), dy=int(dy), timeout=3.0).get("ok")
        )

    def input_key(self, keys: str) -> bool:
        return bool(self.request("input_key", keys=str(keys), timeout=3.0).get("ok"))

    def input_type(self, text: str) -> bool:
        return bool(self.request("input_type", text=str(text), timeout=5.0).get("ok"))

    def capture(
        self,
        monitor: dict[str, Any] | list[int] | tuple[int, ...],
        crop: tuple[int, int, int, int] | None = None,
        *,
        max_width: int = 1280,
        cursor: bool = True,
        quality: int = 72,
        set_baseline: bool = False,
        diff_baseline: bool = False,
    ) -> dict[str, Any]:
        if isinstance(monitor, dict):
            mon = [int(monitor["left"]), int(monitor["top"]), int(monitor["width"]), int(monitor["height"])]
        else:
            mon = [int(v) for v in monitor]
        args: dict[str, Any] = {
            "monitor": mon, "max_width": int(max_width), "cursor": bool(cursor), "quality": int(quality),
        }
        if crop is not None:
            args["crop"] = [int(v) for v in crop]
        if set_baseline:
            args["set_baseline"] = True
        if diff_baseline:
            args["diff_baseline"] = True
        res = self.request("capture", timeout=6.0, **args)
        res["image"] = res.get("_blob") or b""
        return res

    def capture_frame(
        self,
        monitor: dict[str, Any] | list[int] | tuple[int, ...],
        crop: tuple[int, int, int, int] | None = None,
        *,
        max_width: int = 1280,
        cursor: bool = True,
        quality: int = 72,
        timeout: float = 6.0,
    ) -> CaptureFrame:
        """Capture through the core and return a validated :class:`CaptureFrame`.

        Raises :class:`NativeCaptureTimeout` on timeout, :class:`NativeCaptureError` on a
        malformed/empty response and :class:`NativeUnavailable` when the core is not running.
        """
        if isinstance(monitor, dict):
            mon = [int(monitor["left"]), int(monitor["top"]), int(monitor["width"]), int(monitor["height"])]
        else:
            mon = [int(v) for v in monitor]
        args: dict[str, Any] = {
            "monitor": mon, "max_width": int(max_width), "cursor": bool(cursor), "quality": int(quality),
        }
        if crop is not None:
            args["crop"] = [int(v) for v in crop]
        try:
            res = self.request("capture", timeout=timeout, **args)
        except TimeoutError as exc:
            raise NativeCaptureTimeout(f"captura nativa estourou {timeout:.1f}s") from exc
        blob = res.get("_blob") or b""
        try:
            width, height = int(res["image_w"]), int(res["image_h"])
        except (KeyError, TypeError, ValueError) as exc:
            raise NativeCaptureError("cabeçalho de captura sem image_w/image_h válidos") from exc
        if not blob or width <= 0 or height <= 0:
            raise NativeCaptureError(f"captura nativa vazia ({width}x{height}, {len(blob)} bytes)")
        cap = res.get("capture") or mon
        if not isinstance(cap, (list, tuple)) or len(cap) < 4:
            raise NativeCaptureError("retângulo de captura inválido no cabeçalho")
        return CaptureFrame(
            jpeg=bytes(blob),
            width=width,
            height=height,
            capture=(int(cap[0]), int(cap[1]), int(cap[2]), int(cap[3])),
        )

    def uia(self, hwnd: int, *, max_elements: int = 140, budget_ms: int = 1100, max_depth: int = 8) -> list[dict[str, Any]]:
        res = self.request(
            "uia", timeout=max(3.0, budget_ms / 1000.0 + 2.0), hwnd=int(hwnd),
            max_elements=int(max_elements), budget_ms=int(budget_ms), max_depth=int(max_depth),
        )
        return list(res.get("elements") or [])

    def validate(self, hwnd: int, el: dict[str, Any], *, budget_ms: int = 700) -> bool:
        res = self.request(
            "validate", timeout=max(3.0, budget_ms / 1000.0 + 2.0), hwnd=int(hwnd),
            role=str(el.get("role", "")), name=str(el.get("name", "")),
            runtime_id=str(el.get("runtime_id", "")), rect=[int(v) for v in el.get("rect", (0, 0, 0, 0))],
            budget_ms=int(budget_ms),
        )
        return bool(res.get("valid"))

    def jpeg_diff(self, a: bytes, b: bytes) -> float:
        res = self.request(
            "jpeg_diff", timeout=6.0,
            a=base64.b64encode(a).decode("ascii"), b=base64.b64encode(b).decode("ascii"),
        )
        return float(res.get("diff", 1.0))

    def stream_start(self, **opts: Any) -> dict[str, Any]:
        return self.request("stream_start", timeout=4.0, **opts)

    def stream_stop(self) -> dict[str, Any]:
        return self.request("stream_stop", timeout=5.0)

    def bench(self, n: int = 20, *, max_width: int = 1280, quality: int = 72, uia: bool = False) -> dict[str, Any]:
        res = self.request("bench", timeout=max(20.0, n * 0.25 + 12.0), n=int(n), max_width=int(max_width), quality=int(quality), uia=bool(uia))
        res.pop("_blob", None)
        return res


def _hashable_id(v: Any) -> Any:
    try:
        hash(v)
        return v
    except Exception:
        return json.dumps(v, sort_keys=True)


def get_native(auto_start: bool = True) -> NativeCore | None:
    """Return the process-wide native core (or None when disabled/missing)."""
    global _INSTANCE, _DISABLED_REASON, _TRIED
    mode = native_mode()
    if mode == "off":
        _DISABLED_REASON = "desligado (BEMTEVI_NATIVE=0)"
        return None
    with _LOCK:
        if _INSTANCE is not None and _INSTANCE._alive:
            return _INSTANCE
        if _TRIED and _INSTANCE is None and not auto_start:
            return None
        path = find_core()
        if path is None:
            _TRIED = True
            _INSTANCE = None
            _DISABLED_REASON = "binário bemtevi-core não encontrado"
            return None
        core = NativeCore(path)
        if not core._start():
            _TRIED = True
            _DISABLED_REASON = f"não consegui iniciar {path}: {core.last_error}"
            core.close()
            _INSTANCE = None
            if mode == "on":
                raise NativeUnavailable(_DISABLED_REASON)
            return None
        _INSTANCE = core
        _TRIED = True
        _DISABLED_REASON = None
        return core


def capture_frame(monitor, crop=None, **kwargs) -> CaptureFrame:
    """One-shot capture through the process-wide core (raises NativeUnavailable if absent)."""
    core = get_native()
    if core is None:
        raise NativeUnavailable("bemtevi-core indisponível")
    return core.capture_frame(monitor, crop, **kwargs)


def reset_native_for_tests(close: bool = True) -> None:
    """Drop the cached core so tests can switch BEMTEVI_NATIVE / BEMTEVI_CORE between cases."""
    global _INSTANCE, _DISABLED_REASON, _TRIED
    with _LOCK:
        if close and _INSTANCE is not None:
            try:
                _INSTANCE.close()
            except Exception:
                pass
        _INSTANCE = None
        _DISABLED_REASON = None
        _TRIED = False


def native_status() -> dict[str, Any]:
    """Diagnostics for `bemtevi doctor` (never raises)."""
    mode = native_mode()
    path = find_core()
    out: dict[str, Any] = {
        "mode": mode, "available": False, "path": str(path) if path else "", "version": "",
        "detail": _DISABLED_REASON or "",
    }
    if mode == "off":
        out["detail"] = "desligado por BEMTEVI_NATIVE=0"
        return out
    if path is None:
        out["detail"] = "binário bemtevi-core não encontrado (usando Python)"
        return out
    try:
        core = get_native()
        if core is not None:
            info = core.info()
            out.update(available=True, version=str(info.get("version", core.version)), detail="ok",
                       uia_ready=bool(info.get("uia_ready")), monitors=len(info.get("monitors") or []))
    except Exception as exc:
        out["detail"] = f"{type(exc).__name__}: {exc}"
    return out


def atexit_close() -> None:  # pragma: no cover - process teardown helper
    try:
        if _INSTANCE is not None:
            _INSTANCE.close()
    except Exception:
        pass



atexit.register(atexit_close)

__all__ = [
    "CaptureFrame", "NativeCaptureError", "NativeCaptureTimeout", "NativeCore", "NativeUnavailable",
    "capture_frame", "find_core", "get_native", "native_mode", "native_status", "reset_native_for_tests",
]
