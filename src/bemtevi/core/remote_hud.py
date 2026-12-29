"""RemoteHud: forwards status / annotations / confirmations from an MCP server process to the bemtevi app.

An operator can opt into the floating app for visual agent feedback. Quiet external MCP sessions suppress
routine status, log and speech banners while preserving explicit annotations, confirmations and Stop. If
the floating app cannot be reached, the platform HUD is created lazily. Unavailable confirmations are denied.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import socket
import sys
import threading
import time
from contextlib import contextmanager
from typing import Any

from .overlay import BaseHUD, NullHUD, TkHUD


def _enc(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _dec(token: str) -> Any:
    pad = "=" * (-len(token) % 4)
    return json.loads(base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8"))


class RemoteHud(BaseHUD):
    def __init__(self, config: Any = None, *, auto_spawn: bool = True, quiet: bool = False,
                 connect_popup: bool = True):
        self.cfg = config
        self.quiet = quiet
        self.connect_popup = connect_popup
        self.auto_spawn = auto_spawn and not quiet and connect_popup
        self._fallback: BaseHUD | None = None
        self._spawn_failed_at = 0.0
        self.remote_ok = False
        self._last_ok = 0.0
        self._state_cache: tuple[tuple[int, int], int, str] | None = None
        self.on_remote_ready = None
        self._notified_ready = False
        # fire-and-forget HUD pushes are queued to a tiny sender thread so tool actions never wait on
        # the popup's Tk pump or on loopback connect jitter
        self._push_q: queue.Queue[str | None] = queue.Queue()
        self._push_thread: threading.Thread | None = None
        self._push_lock = threading.Lock()

    # -- transport -------------------------------------------------------------
    @staticmethod
    def _state_file():
        from ..popup import _state_file

        return _state_file()

    def _endpoint(self) -> tuple[int, str]:
        path = self._state_file()
        st = path.stat()
        key = (int(st.st_mtime_ns), int(st.st_size))
        cached = self._state_cache
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        info = json.loads(path.read_text(encoding="utf-8"))
        port, token = int(info["port"]), str(info["token"])
        self._state_cache = (key, port, token)
        return port, token

    @staticmethod
    def _connect(port: int, timeout: float) -> socket.socket:
        # Direct AF_INET connect: socket.create_connection resolves the host via getaddrinfo, which
        # costs ~10-25 ms on Windows for every HUD push.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(float(timeout))
            sock.connect(("127.0.0.1", int(port)))
            return sock
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise

    def _notify(self, command: str) -> bool:
        """Fire-and-forget push: send the command and close without waiting for the popup's Tk pump reply."""
        try:
            port, token = self._endpoint()
            with self._connect(port, 0.35) as sock:
                sock.sendall(f"{token} {command}\n".encode())
            self.remote_ok = True
            self._last_ok = time.monotonic()
            return True
        except Exception:
            self.remote_ok = False
            return False

    def _push_loop(self) -> None:
        while True:
            cmd = self._push_q.get()
            try:
                if cmd is None:
                    return
                if not self._notify(cmd):
                    # transient hiccup (backlog / popup restarting): one short retry, then mark remote down
                    time.sleep(0.015)
                    if not self._notify(cmd):
                        self.remote_ok = False
                        self._last_ok = 0.0
            finally:
                self._push_q.task_done()

    def _push(self, command: str) -> bool:
        if not self._ensure_remote():
            return False
        with self._push_lock:
            th = self._push_thread
            if th is None or not th.is_alive():
                th = threading.Thread(target=self._push_loop, name="bemtevi-hud-push", daemon=True)
                self._push_thread = th
                th.start()
        self._push_q.put(command)
        return True

    def _flush_pushes(self, timeout: float = 0.8) -> None:
        """Wait until queued fire-and-forget pushes were sent (keeps ask_confirm ordering)."""
        if self._push_thread is None:
            return
        deadline = time.monotonic() + timeout
        while self._push_q.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.002)

    def _call(self, command: str, *, timeout: float = 1.5) -> str | None:
        try:
            port, token = self._endpoint()
            with self._connect(port, max(0.3, float(timeout))) as sock:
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
        if not self.connect_popup:
            return False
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
        if (not self.auto_spawn or os.environ.get("BEMTEVI_NO_POPUP") == "1"
                or os.environ.get("BEMTEVI_NO_AUTOSTART") == "1"):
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

    @contextmanager
    def watch_stop(self, batch_stop: threading.Event):
        """Follow the local Stop button while an external MCP batch owns execution."""
        if not self.connect_popup:
            yield
            return
        initial = self._call("stop_epoch", timeout=.3)
        if not initial or not initial.startswith("ok epoch="):
            yield
            return
        finished = threading.Event()

        def watch():
            while not finished.wait(.08):
                reply = self._call("stop_epoch", timeout=.3)
                if reply != initial:
                    if not finished.is_set():
                        batch_stop.set()
                    return

        thread = threading.Thread(target=watch, name="bemtevi-panel-stop", daemon=True)
        thread.start()
        try:
            yield
        finally:
            finished.set()
            thread.join(timeout=.8)

    def _fb(self) -> BaseHUD:
        if self._fallback is None:
            # Cocoa aborts the process if Tk creates a window on a worker thread.
            self._fallback = NullHUD() if sys.platform == "darwin" else TkHUD(status_visible=not self.quiet)
            self._fallback.start()
        return self._fallback

    # -- BaseHUD ---------------------------------------------------------------
    def start(self) -> None:
        return None

    def stop(self) -> None:
        self.close()

    def close(self) -> None:
        th = self._push_thread
        if th is not None and th.is_alive():
            self._flush_pushes(0.5)
            self._push_q.put(None)
        self._push_thread = None
        fb = self._fallback
        self._fallback = None
        if fb is not None:
            try:
                fb.stop()
            except Exception:
                pass

    def status(self, text: str, state: str = "info") -> None:
        if self.quiet:
            return
        if self._ensure_remote():
            if self._push("hud_status " + _enc({"text": str(text), "state": str(state)})):
                return
        self._fb().status(text, state)

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        if self.quiet and not items:
            # A clear must not create a new overlay solely to hide it.
            if self._fallback is not None:
                self._fallback.annotate(items, ttl_s)
            if self.remote_ok:
                self._push("hud_annotate " + _enc({"items": items, "ttl_s": float(ttl_s)}))
            return
        if self._ensure_remote():
            if self._push("hud_annotate " + _enc({"items": items, "ttl_s": float(ttl_s)})):
                return
        self._fb().annotate(items, ttl_s)

    def log(self, text: str, kind: str = "chip") -> None:
        if self.quiet:
            return
        if self._ensure_remote():
            if self._push("hud_log " + _enc({"text": str(text), "kind": str(kind)})):
                return
        self._fb().log(text, kind)

    def say(self, text: str, ttl_s: float = 6.0) -> None:
        if self.quiet:
            return
        if self._ensure_remote():
            if self._push("hud_say " + _enc({"text": str(text), "ttl_s": float(ttl_s)})):
                return
        fb = self._fb()
        say_fn = getattr(fb, "say", None)
        if callable(say_fn):
            say_fn(text, ttl_s)

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:
        self._flush_pushes()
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
