"""Chat engines for the popup: Hermes Agent and OpenCode CLI runners with streaming JSON parsing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Any

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def find_exe(name: str) -> str | None:
    exe = shutil.which(name)
    if exe:
        return exe
    if sys.platform == "win32":
        for ext in (".cmd", ".exe", ".bat"):
            cand = shutil.which(name + ext)
            if cand:
                return cand
    return None


# ---------------------------------------------------------------------------
# command builders
# ---------------------------------------------------------------------------

def build_hermes_command(exe: str, text: str, *, session_id: str | None = None, cwd: str | None = None, skills: str = "bemtevi") -> list[str]:
    cmd = [exe, "chat", "-Q", "--format", "stream-json"]
    if skills:
        cmd += ["-s", skills]
    if session_id:
        cmd += ["--resume", session_id]
    elif cwd:
        cmd += ["--in", cwd]
    cmd.append("--query=" + text)
    return cmd


def build_opencode_command(
    exe: str,
    text: str,
    *,
    session_id: str | None = None,
    continue_last: bool = False,
    cwd: str | None = None,
    agent: str | None = None,
    pure: bool = True,
) -> list[str]:
    # `--pure` skips external OpenCode plugins (a broken goal plugin used to abort every prompt with
    # "Unexpected server error"); MCP servers from opencode.json(c) still load.
    cmd = [exe, "run"] + (["--pure"] if pure else []) + ["--format", "json"]
    if session_id:
        cmd += ["--session", session_id]
    elif continue_last:
        cmd += ["--continue"]
    if cwd:
        cmd += ["--dir", cwd]
    if agent:
        cmd += ["--agent", agent]
    if text.startswith("-"):
        cmd.append("--")
    cmd.append(text)
    return cmd


def build_claude_code_command(
    exe: str,
    text: str,
    *,
    continue_latest: bool = False,
    model: str = "",
) -> list[str]:
    """Headless Claude Code one-shot prompt (`claude -p --output-format json [--continue]`)."""
    cmd = [exe, "-p", "--output-format", "json"]
    if continue_latest:
        cmd.append("--continue")
    if model:
        cmd += ["--model", str(model)]
    cmd.append(text)
    return cmd


# ---------------------------------------------------------------------------
# stream parsers
# ---------------------------------------------------------------------------

class HermesStreamParser:
    """Parses `hermes chat -Q --format stream-json` output lines into UI events."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.text_chunks = 0

    def feed(self, line: str) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        s = (line or "").strip()
        if not s:
            return events
        if not s.startswith("{"):
            if s.lower().startswith("session_id:"):
                self.session_id = s.split(":", 1)[1].strip() or self.session_id
            return events
        try:
            obj = json.loads(s)
        except Exception:
            return events
        if not isinstance(obj, dict):
            return events
        t = str(obj.get("type") or "").lower()
        if t == "text":
            tx = obj.get("text") or obj.get("delta") or ""
            if isinstance(tx, str) and tx:
                self.text_chunks += 1
                events.append({"type": "text_delta", "text": tx})
        elif t in ("tool", "tool_call", "tool_use", "tool_start", "tool_end", "tool_result"):
            if t != "tool_result":
                name = obj.get("name") or obj.get("tool") or (obj.get("data") or {}).get("name") or "tool"
                events.append({"type": "tool", "name": str(name), "status": str(obj.get("status") or obj.get("subtype") or t)})
        elif t == "result":
            sid = obj.get("session_id")
            if sid:
                self.session_id = str(sid)
            events.append(
                {
                    "type": "result",
                    "session_id": str(sid) if sid else self.session_id,
                    "exit_code": obj.get("exit_code", 0),
                    "text": str(obj.get("text") or ""),
                    "duration_ms": obj.get("duration_ms"),
                    "tokens": obj.get("tokens") or {},
                }
            )
        elif t == "error" or obj.get("error"):
            err = obj.get("error") or obj.get("message") or obj.get("text") or "erro"
            if isinstance(err, dict):
                err = err.get("message") or err.get("data") or json.dumps(err, ensure_ascii=False)
            events.append({"type": "error", "text": str(err)[:400]})
        return events


class OpenCodeStreamParser:
    """Tolerant parser for `opencode run --format json` lines (schema varies across versions)."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.text_chunks = 0
        self._tool_ids: set[str] = set()

    def feed(self, line: str) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        s = (line or "").strip()
        if not s or not s.startswith("{"):
            return events
        try:
            obj = json.loads(s)
        except Exception:
            return events
        if not isinstance(obj, dict):
            return events
        props = obj.get("properties") if isinstance(obj.get("properties"), dict) else {}
        part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        sid = obj.get("sessionID") or obj.get("sessionId") or obj.get("session_id") or props.get("sessionID") or props.get("sessionId")
        if not sid and isinstance(obj.get("session"), dict):
            sid = obj["session"].get("id")
        if sid:
            self.session_id = str(sid)
        t = str(obj.get("type") or "").lower()
        if t == "error" or (obj.get("error") and "tool" not in t):
            err = obj.get("error") or obj.get("message") or ""
            if isinstance(err, dict):
                data = err.get("data") if isinstance(err.get("data"), dict) else {}
                err = data.get("message") or err.get("message") or err.get("name") or json.dumps(err, ensure_ascii=False)[:200]
            events.append({"type": "error", "text": str(err)[:400]})
            return events
        # Tool events (any shape with "tool" in the type or part type).
        ptype = str(part.get("type") or props.get("type") or "").lower()
        if "tool" in t or ptype == "tool" or t in ("tool_use", "tool_call"):
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            name = part.get("tool") or state.get("title") or obj.get("tool") or props.get("tool") or props.get("name") or obj.get("name") or "tool"
            status = str(state.get("status") or obj.get("status") or props.get("status") or "")
            tid = str(obj.get("id") or part.get("callID") or part.get("id") or f"{name}:{status}")
            if tid not in self._tool_ids and (status in ("", "running", "pending", "completed", "error", "failed") or t in ("tool_use", "tool_call")):
                self._tool_ids.add(tid)
                events.append({"type": "tool", "name": str(name), "status": status})
            return events
        # Text deltas: inspect the common locations used by OpenCode JSON events.
        candidates: list[Any] = [
            obj.get("delta"), obj.get("text"), part.get("text"), props.get("delta"), props.get("text"),
            (props.get("part") or {}).get("text") if isinstance(props.get("part"), dict) else None,
        ]
        text = next((c for c in candidates if isinstance(c, str) and c), None)
        if text and (t in ("text", "message", "assistant", "delta", "part", "text-delta", "") or "text" in t or "delta" in t):
            self.text_chunks += 1
            events.append({"type": "text_delta", "text": text})
        return events


class ClaudeCodeStreamParser:
    """Parses `claude -p --output-format json` output (a result object, or a list of events)."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.text_chunks = 0
        self._emitted = False

    def feed(self, line: str) -> list[dict[str, Any]]:
        s = (line or "").strip()
        if not s or not s.startswith(("{", "[")):
            return []
        try:
            obj = json.loads(s)
        except Exception:
            return []
        items = obj if isinstance(obj, list) else [obj]
        events: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            sid = item.get("session_id") or item.get("sessionId")
            if sid:
                self.session_id = str(sid)
            is_err = (
                bool(item.get("is_error"))
                or str(item.get("subtype") or "").lower() in ("error", "error_max_turns")
                or item.get("type") == "error"
            )
            if is_err:
                err = item.get("result") or item.get("error") or item.get("message") or "erro"
                if isinstance(err, dict):
                    err = err.get("message") or json.dumps(err, ensure_ascii=False)[:200]
                if str(err).strip():
                    events.append({"type": "error", "text": str(err)[:400]})
                continue
            tx = item.get("result") if isinstance(item.get("result"), str) else None
            if tx is None and isinstance(item.get("text"), str):
                tx = item["text"]
            if tx and not self._emitted:
                self._emitted = True
                self.text_chunks += 1
                events.append({"type": "text_delta", "text": tx})
        return events


# ---------------------------------------------------------------------------
# subprocess runner
# ---------------------------------------------------------------------------

class EngineRun:
    """Runs an engine subprocess in a thread and emits parser events plus exit."""

    def __init__(
        self,
        cmd: list[str],
        parser: Any,
        *,
        cwd: str | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        env_extra: dict[str, str] | None = None,
    ):
        self.cmd = cmd
        self.parser = parser
        self.cwd = cwd
        self.on_event = on_event or (lambda _ev: None)
        self.env_extra = dict(env_extra or {})
        self.proc: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="bemtevi-engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._cancelled.set()
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass

    def _emit(self, ev: dict[str, Any]) -> None:
        try:
            self.on_event(ev)
        except Exception:
            pass

    def _run(self) -> None:
        tail: list[str] = []
        code = -1
        try:
            env = dict(os.environ)
            env.setdefault("NO_COLOR", "1")
            if self.env_extra:
                env.update({str(k): str(v) for k, v in self.env_extra.items()})
            self.proc = subprocess.Popen(
                self.cmd,
                cwd=self.cwd if self.cwd and os.path.isdir(self.cwd) else None,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=_CREATE_NO_WINDOW,
                env=env,
            )
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                if self._cancelled.is_set():
                    break
                s = line.strip()
                if s and not s.startswith("{"):
                    tail.append(s)
                    tail = tail[-6:]
                for ev in self.parser.feed(line):
                    self._emit(ev)
            code = self.proc.wait()
        except FileNotFoundError as exc:
            self._emit({"type": "error", "text": f"executável não encontrado: {exc}"})
            return
        except Exception as exc:
            self._emit({"type": "error", "text": f"falha ao rodar motor: {type(exc).__name__}: {exc}"})
            return
        self._emit(
            {
                "type": "exit",
                "code": code,
                "cancelled": self._cancelled.is_set(),
                "session_id": getattr(self.parser, "session_id", None),
                "tail": tail[-2:],
            }
        )
