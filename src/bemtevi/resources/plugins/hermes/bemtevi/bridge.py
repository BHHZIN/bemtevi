"""Persistent stdio transport used by the Hermes plugin."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
# Windows can spend tens of seconds loading a freshly installed Python runtime.
# Wait on the same request so concurrent callers share one child. Tool deadlines
# and cancellation are independent of the time spent negotiating the session.
_INITIALIZE_TIMEOUT_S = 90.0 if sys.platform == "win32" else 30.0


def _find_bemtevi() -> str | None:
    for var in ("BEMTEVI_BIN", "BEMTEVI_CLI"):
        path = os.environ.get(var)
        if path and os.path.isfile(path):
            return path
    try:
        path = json.loads(Path(__file__).with_name("launcher.json").read_text(encoding="utf-8"))["bin"]
        if os.path.isabs(path) and os.path.isfile(path):
            return path
    except (OSError, ValueError, KeyError, TypeError):
        pass
    exe = shutil.which("bemtevi")
    if exe:
        return exe
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, ".local", "bin", "bemtevi.exe"),
        os.path.join(home, ".local", "bin", "bemtevi"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


class _Bridge:
    """One persistent `bemtevi mcp` child speaking JSON-RPC over newline-delimited stdio."""

    def __init__(self, *, fake: bool = False, profile_home: Path | None = None) -> None:
        self._fake = fake
        self._profile_home = profile_home
        self._lock = threading.RLock()
        self._init_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._next_id = 0
        self._pending: dict[int, tuple[threading.Event, dict]] = {}
        self._ready = False

    # -- process management ---------------------------------------------------
    def _alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _fail_all(self, reason: str) -> None:
        with self._lock:
            self._ready = False
            for ev, box in self._pending.values():
                box["error"] = reason
                ev.set()
            self._pending.clear()

    def _spawn(self) -> None:
        bin_path = _find_bemtevi()
        if not bin_path:
            raise RuntimeError("bemtevi não encontrado no PATH (instale o bemtevi ou defina BEMTEVI_BIN)")
        env = dict(os.environ)
        if self._profile_home is not None:
            env["HERMES_HOME"] = str(self._profile_home)
        # The Hermes venv (Python 3.14) env must not leak into the bemtevi tool venv (Python 3.12):
        # PYTHON* / __PYVENV_LAUNCHER__ make the launcher start the wrong interpreter / misconfigure sys.path.
        for key in list(env):
            if key.startswith("PYTHON") or key in ("VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__", "UV_PROJECT_ENVIRONMENT"):
                env.pop(key, None)
        env["BEMTEVI_NO_AUTO_UPDATE"] = env.get("BEMTEVI_NO_AUTO_UPDATE", "1")
        args = [bin_path, "mcp"]
        if self._fake:
            args.extend(["--fake", "--headless", "--no-hooks"])
        proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1, env=env, creationflags=_CREATE_NO_WINDOW,
        )
        with self._lock:
            self._proc = proc
            self._ready = False
        threading.Thread(target=self._reader, args=(proc,), name="bemtevi-hermes-bridge", daemon=True).start()

    def _reader(self, proc: subprocess.Popen) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                if isinstance(msg, dict) and type(msg.get("id")) is int:
                    with self._lock:
                        if self._proc is not proc:
                            return
                        item = self._pending.pop(msg["id"], None)
                    if item is not None:
                        ev, box = item
                        error = msg.get("error")
                        if error is not None:
                            box["error"] = (error.get("message") if isinstance(error, dict) else None) or str(error)
                        elif not isinstance(msg.get("result"), dict):
                            box["error"] = "resposta MCP inválida"
                        else:
                            box["result"] = msg["result"]
                        ev.set()
        finally:
            # An old reader may finish after a new server has initialized.
            # Never clear the new server's requests or expose raw stderr to a model.
            with self._lock:
                owns = self._proc is proc
                if owns:
                    self._proc = None
                    self._fail_all(f"bemtevi mcp encerrou (code {proc.poll()})")
            if owns and proc.poll() is None:
                self._shutdown(proc)

    def _write(self, proc, obj: dict) -> None:
        with self._write_lock:
            if proc is None or proc is not self._proc or proc.stdin is None or proc.poll() is not None:
                raise RuntimeError("bemtevi mcp não está rodando")
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            proc.stdin.flush()

    def _request(self, method: str, params: dict, timeout_s: float, *, interrupted: Callable[[], bool] | None = None) -> dict:
        with self._lock:
            proc = self._proc
            if proc is None or (method != "initialize" and not self._ready):
                raise RuntimeError("sessão MCP indisponível, observe novamente antes de agir")
            self._next_id += 1
            rid = self._next_id
            ev = threading.Event()
            box: dict = {}
            self._pending[rid] = (ev, box)
        try:
            self._write(proc, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        except Exception as exc:
            with self._lock:
                self._pending.pop(rid, None)
            raise RuntimeError(str(exc)) from exc
        cancelled = False
        if interrupted is None:
            ready = ev.wait(timeout_s)
        else:
            deadline = time.monotonic() + timeout_s
            ready = ev.is_set()
            while not ready and time.monotonic() < deadline:
                if interrupted():
                    cancelled = True
                    break
                ready = ev.wait(min(0.1, max(0.0, deadline - time.monotonic())))
        if not ready:
            with self._lock:
                self._pending.pop(rid, None)
            # The client deadline does not stop a server-side gesture. Request
            # cancellation on this exact child; never reconnect or replay the input.
            if method == "tools/call" and params.get("name") in ("bemtevi_act", "bemtevi_run_task"):
                try:
                    self._write(proc, {"jsonrpc": "2.0", "id": f"stop-{rid}", "method": "tools/call",
                                       "params": {"name": "bemtevi_stop", "arguments": {}}})
                except (OSError, RuntimeError, ValueError):
                    pass
            if cancelled:
                raise InterruptedError("Hermes interrupted the Bemtevi tool call")
            raise TimeoutError(f"bemtevi não respondeu {method} em {timeout_s:.0f}s")
        if "error" in box:
            raise RuntimeError(str(box["error"]))
        return box.get("result") or {}

    def ensure(self) -> None:
        with self._init_lock:
            if self._ready and self._alive():
                return
            if not self._alive():
                self._fail_all("reiniciando")
                self._spawn()
            try:
                self._request(
                    "initialize",
                    {
                        "protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "hermes-bemtevi-plugin", "version": "0.24.0-rc.13"},
                    },
                    _INITIALIZE_TIMEOUT_S,
                )
                proc = self._proc
                self._write(proc, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
                with self._lock:
                    if proc is not self._proc:
                        raise RuntimeError("bemtevi mcp encerrou durante a inicialização")
                    self._ready = True
            except Exception:
                self.close()
                raise

    def call_tool(self, name: str, arguments: dict, timeout_s: float = 180.0, *, interrupted: Callable[[], bool] | None = None) -> dict:
        self.ensure()
        if interrupted is not None and interrupted():
            raise InterruptedError("Hermes interrupted the Bemtevi tool call")
        params = {"name": name, "arguments": arguments or {}}
        if interrupted is not None:
            return self._request("tools/call", params, timeout_s, interrupted=interrupted)
        return self._request("tools/call", params, timeout_s)

    def close(self) -> None:
        with self._init_lock:
            with self._lock:
                proc = self._proc
                self._proc = None
                self._fail_all("fechado")
            if proc is not None:
                self._shutdown(proc)

    @staticmethod
    def _shutdown(proc) -> None:
        # EOF lets the runtime release hooks, overlays and its native process.
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)


def _convert(result: dict):
    """MCP CallToolResult -> Hermes tool result (text string or multimodal envelope)."""
    content = result.get("content") if isinstance(result, dict) else None
    items = content if isinstance(content, list) else []
    texts = [str(c.get("text", "")) for c in items if isinstance(c, dict) and c.get("type") == "text"]
    images = [c for c in items if isinstance(c, dict) and c.get("type") == "image" and c.get("data")]
    text = "\n".join(t for t in texts if t).strip()
    if result.get("isError") if isinstance(result, dict) else False:
        text = text or "erro no bemtevi"
        if not text.lower().startswith("erro"):
            text = "erro: " + text
        return text
    if not images:
        return text or "ok"
    out_content: list[dict] = [{"type": "text", "text": text or "ok"}]
    for img in images:
        img_mime = img.get("mimeType") or "image/jpeg"
        out_content.append({"type": "image_url", "image_url": {"url": f"data:{img_mime};base64,{img['data']}"}})
    return {"_multimodal": True, "content": out_content, "text_summary": (text or "bemtevi screenshot")[:1500]}
