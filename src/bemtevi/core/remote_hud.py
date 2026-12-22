"""RemoteHud: forwards status / annotations / confirmations from an MCP server process to the bemtevi app.

When OpenCode, Hermes, Claude Code or another MCP client calls `bemtevi_*` tools, the visual layer is the
floating bemtevi app (popup). If it is not running, RemoteHud lazily opens it (`ensure_popup`), so the harness
keeps the brain (and the chosen model) while bemtevi is the on-screen companion. If the app cannot be reached,
RemoteHud falls back to the in-process TkHUD overlay so tools never go blind.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import time
from typing import Any

from .overlay import BaseHUD, TkHUD


def _enc(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _dec(token: str) -> Any:
    pad = "=" * (-len(token) % 4)
    return json.loads(base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8"))


class RemoteHud(BaseHUD):
    def __init__(self, config: Any = None, *, auto_spawn: bool = True):
        self.cfg = config
        self.auto_spawn = auto_spawn
        self._fallback: TkHUD | None = None
        self._spawn_failed_at = 0.0
        self.remote_ok = False
        self._last_ok = 0.0
        self._state_cache: tuple[tuple[int, int], int, str] | None = None
        self.on_remote_ready = None
        self._notified_ready = False

    # -- transport -------------------------------------------------------------
    @staticmethod
    def _state_file():
        from ..popup import _state_file

        return _state_file()

    def _call(self, command: str, *, timeout: float = 1.5) -> str | None:
        try:
            path = self._state_file()
            st = path.stat()
            key = (int(st.st_mtime_ns), int(st.st_size))
            cached = self._state_cache
            if cached is not None and cached[0] == key:
                port, token = cached[1], cached[2]
            else:
                info = json.loads(path.read_text(encoding="utf-8"))
                port, token = int(info["port"]), str(info["token"])
                self._state_cache = (key, port, token)
            with socket.create_connection(("127.0.0.1", port), timeout=min(1.0, timeout)) as sock:
                sock.settimeout(max(0.3, timeout))
                sock.sendall(f"{token} {command}\n".encode())
                data = b""
                while not data.endswith(b"\n") and len(data) < 2_000_000:
                    chunk = sock.recv(8192)
                    if not chunk:
                        break
                    data += chunk
            text = data.decode("utf-8", "replace").strip()
            if text.startswith("ok"):
                self.remote_ok = True
                self._last_ok = time.monotonic()
                return text
        except Exception:
            pass
        self.remote_ok = False
        return None

    def _ensure_remote(self) -> bool:
        # Fast path: a successful HUD call in the last few seconds means the popup is alive;
        # skip the extra status round-trip (halves connections/disks reads per tool call).
        if self.remote_ok and (time.monotonic() - self._last_ok) < 4.0:
            return True
        if self._call("status", timeout=0.7) is not None:
            if not self._notified_ready:
                self._notified_ready = True
                if self.on_remote_ready is not None:
                    try:
                        self.on_remote_ready()
                    except Exception:
                        pass
            return True
        if not self.auto_spawn or os.environ.get("BEMTEVI_NO_POPUP"):
            return False
        now = time.time()
        if now - self._spawn_failed_at < 4.0:
            return False
        try:
            from ..popup import ensure_popup

            ok, _msg = ensure_popup(show=True, quiet=True, extra_args=["--no-activate"])
            if ok:
                self._call("status", timeout=0.8)
                self._call("reveal", timeout=0.6)
                if not self._notified_ready:
                    self._notified_ready = True
                    if self.on_remote_ready is not None:
                        try:
                            self.on_remote_ready()
                        except Exception:
                            pass
                return True
        except Exception:
            pass
        self._spawn_failed_at = time.time()
        return False

    def _fb(self) -> TkHUD:
        if self._fallback is None:
            self._fallback = TkHUD()
            self._fallback.start()
        return self._fallback

    # -- BaseHUD ---------------------------------------------------------------
    def start(self) -> None:
        return None

    def stop(self) -> None:
        self.close()

    def close(self) -> None:
        fb = self._fallback
        self._fallback = None
        if fb is not None:
            try:
                fb.stop()
            except Exception:
                pass

    def status(self, text: str, state: str = "info") -> None:
        if self._ensure_remote():
            reply = self._call("hud_status " + _enc({"text": str(text), "state": str(state)}), timeout=0.9)
            if reply is not None:
                return
        self._fb().status(text, state)

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        if self._ensure_remote():
            reply = self._call("hud_annotate " + _enc({"items": items, "ttl_s": float(ttl_s)}), timeout=0.9)
            if reply is not None:
                return
        self._fb().annotate(items, ttl_s)

    def log(self, text: str, kind: str = "chip") -> None:
        if self._ensure_remote():
            reply = self._call("hud_log " + _enc({"text": str(text), "kind": str(kind)}), timeout=0.9)
            if reply is not None:
                return
        self._fb().log(text, kind)

    def say(self, text: str, ttl_s: float = 6.0) -> None:
        if self._ensure_remote():
            reply = self._call("hud_say " + _enc({"text": str(text), "ttl_s": float(ttl_s)}), timeout=0.9)
            if reply is not None:
                return
        fb = self._fb()
        say_fn = getattr(fb, "say", None)
        if callable(say_fn):
            say_fn(text, ttl_s)

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:
        payload = _enc({
            "text": str(text), "timeout_s": float(timeout_s),
            "anchor": [int(anchor[0]), int(anchor[1])] if anchor is not None else None,
        })
        if self._ensure_remote():
            reply = self._call("hud_confirm " + payload, timeout=float(timeout_s) + 8.0)
            if reply is not None:
                return reply.strip().split()[-1] == "1"
        try:
            return self._fb().ask_confirm(text, timeout_s=timeout_s, anchor=anchor)
        except TypeError:
            return self._fb().ask_confirm(text, timeout_s=timeout_s)

    def confirm_pending(self) -> bool:
        fb = self._fallback
        if fb is not None:
            try:
                return bool(fb.confirm_pending())
            except Exception:
                return False
        return False

    def resolve_confirm(self, answer: bool) -> None:
        fb = self._fallback
        if fb is not None:
            try:
                fb.resolve_confirm(bool(answer))
            except Exception:
                pass


__all__ = ["RemoteHud", "_enc", "_dec"]
