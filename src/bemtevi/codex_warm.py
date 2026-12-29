"""One idle Codex app-server, with a fresh ephemeral thread and MCP for every task."""

from __future__ import annotations

import atexit
import base64
import json
import os
import queue
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path

from .engines import EngineRun
from .mcp_clients import (
    DESKTOP_DISABLED_FEATURES,
    DESKTOP_INSTRUCTIONS,
    TOOLS,
    CodexCommand,
    CodexStreamParser,
    client_environment,
    codex_command,
    desktop_command,
)

_IDLE_SECONDS = 120

_DISABLED = DESKTOP_DISABLED_FEATURES


def _require(ok):
    if not ok:
        raise RuntimeError("Codex app-server incompatível")


def _thread_config(cmd, config, cwd):
    # App-server lacks exec's --ignore-user-config. Prevent merging a different
    # provider, a same-name server, custom instructions or a notification hook.
    _require(config.get("web_search") == "disabled")
    _require(all(config.get(key) in (None, "default") for key in ("service_tier", "serviceTier")))
    _require(all(config["features"].get(key) is False for key in _DISABLED))
    _require(config.get("chatgpt_base_url") in (None, "https://chatgpt.com/backend-api/"))
    # Other providers can coexist in the user's configuration. Only the
    # built-in OpenAI transport is selected, and it must not be redefined.
    _require("openai" not in (config.get("model_providers") or {}))
    _require(not any(config.get(key) for key in (
        "notify", "instructions", "developer_instructions", "model_instructions_file",
        "openai_base_url", "profile",
    )))
    servers = config.get("mcp_servers") or {}
    _require("bemtevi" not in servers)
    result = {"mcp_servers": {name: {"enabled": False} for name in servers}}
    for path, value in cmd.settings.items():
        *fields, leaf = path.split(".")
        target = result
        for field in fields:
            target = target.setdefault(field, {})
        target[leaf] = value
    server = result["mcp_servers"]["bemtevi"]
    server["cwd"] = cwd
    return result


class _Server:
    def __init__(self, cmd, env, cwd):
        self.key = _key(cmd, env, cwd)
        self.tools = frozenset(cmd.settings["mcp_servers.bemtevi.enabled_tools"])
        _require(bool(self.tools) and self.tools <= set(TOOLS))
        self.prepared = None
        self.directory = None
        self.account = None
        launcher = cmd.launcher
        self.work = tempfile.TemporaryDirectory(prefix="bemtevi-codex-", ignore_cleanup_errors=True)
        args = [*launcher, "app-server", "--listen", "stdio://",
                "-c", "web_search='disabled'", "-c", "project_doc_max_bytes=0",
                "-c", "model_provider='openai'", "-c", "notify=[]",
                # Don't eagerly start any user-configured MCP server before auditing its inventory.
                "-c", "features.mcp_lazy_stdio_startup=true"]
        for feature in _DISABLED:
            args.extend(["-c", f"features.{feature}=false"])
        self.proc = subprocess.Popen(
            args, cwd=self.work.name, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            start_new_session=os.name != "nt",
        )
        self.inbox = queue.Queue()
        self.seq = 0
        self.thread_ids = set()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.inbox.put(json.loads(line))
        except (ValueError, OSError):
            pass
        finally:
            self.inbox.put(None)

    def close(self):
        if os.name != "nt":
            with suppress(OSError):
                os.killpg(self.proc.pid, signal.SIGKILL)
        elif self.proc.poll() is None:
            EngineRun._kill_proc(self.proc)
        with suppress(OSError, subprocess.TimeoutExpired):
            self.proc.wait(timeout=2)
            self.proc.stdin.close()
            self.proc.stdout.close()
        if self.directory:
            self.directory.cleanup()
        self.work.cleanup()

    def send(self, method, params, *, notify=False):
        self.seq += 1
        body = {"method": method, "params": params}
        if not notify:
            body["id"] = self.seq
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        self.proc.stdin.write(payload + b"\n")
        self.proc.stdin.flush()
        return self.seq

    def receive(self, stop, deadline, pending=None):
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                msg = self.inbox.get(timeout=.1)
            except queue.Empty:
                continue
            # No interactive approvals, dynamic tools or unsolicited server RPCs.
            _require(isinstance(msg, dict) and not ("id" in msg and "method" in msg))
            if "id" in msg or "result" in msg or "error" in msg:
                _require(type(msg.get("id")) is int and "result" in msg and "error" not in msg)
                _require(msg["id"] in pending if pending is not None else msg["id"] == self.seq)
            return msg
        raise TimeoutError

    def call(self, stop, method, params, timeout=10):
        self.send(method, params)
        deadline = time.monotonic() + timeout
        while True:
            msg = self.receive(stop, deadline)
            if "result" in msg:
                return msg["result"]

    def initialize(self, stop):
        params = {"clientInfo": {"name": "bemtevi", "title": "Bemtevi", "version": "1"}}
        # The UI consumes complete items, including final commentary.
        params["capabilities"] = {"experimentalApi": False, "optOutNotificationMethods": [
            "item/agentMessage/delta", "item/reasoning/textDelta",
            "item/reasoning/summaryTextDelta",
        ]}
        reply = self.call(stop, "initialize", params)
        self.send("initialized", {}, notify=True)
        self.home = Path(reply["codexHome"])
        self.auth_version = self.auth_stamp()

    def auth_stamp(self):
        try:
            stat = (self.home / "auth.json").stat()
            return stat.st_ino, stat.st_mtime_ns
        except FileNotFoundError:
            return None

    def config_stamp(self):
        try:
            stat = (self.home / "config.toml").stat()
            return stat.st_ino, stat.st_mtime_ns, stat.st_size
        except FileNotFoundError:
            return None

    def revalidate(self, stop, mark):
        # Independent reads on one JSONL stream. Only this checkout owns the reader.
        _require(self.prepared and self.prepared in self.thread_ids)
        _require(self.prepared_config == self.config_stamp())
        # prepare() audited the *full* inventory and disabled other servers.
        # Re-query the exact connection, not a new global discovery instance.
        catalog = {"threadId": self.prepared, "serverName": "bemtevi", "detail": "toolsAndAuthOnly"}
        pending = {
            self.send("account/read", {"refreshToken": False}): "account_s",
            self.send("mcpServerStatus/list", catalog): "catalog_s",
        }
        deadline = time.monotonic() + 10
        replies = {}
        while pending:
            msg = self.receive(stop, deadline, pending)
            _require(not msg.get("method", "").startswith(("mcpServer/", "config/")))
            if "result" in msg:
                key = pending.pop(msg["id"])
                replies[key] = msg["result"]
                if mark:
                    mark(key)
        # Recheck the on-disk credential stamp after both replies, in either order.
        self.check_account(replies["account_s"])
        self.check_mcp(replies["catalog_s"])
        _require(self.prepared_config == self.config_stamp())

    def check_account(self, account):
        _require(account["account"]["type"] == "chatgpt")
        _require(self.auth_version == self.auth_stamp())
        _require(self.account is None or self.account == account["account"])
        self.account = account["account"]

    def prepare(self, stop, cmd):
        self.prepared_config = self.config_stamp()
        self.check_account(self.call(stop, "account/read", {"refreshToken": False}))
        self.directory = tempfile.TemporaryDirectory(dir=self.work.name, ignore_cleanup_errors=True)
        cwd = self.directory.name
        config = self.call(stop, "config/read", {"cwd": cwd})["config"]
        params = {
            "cwd": cwd, "model": cmd.model, "modelProvider": "openai",
            "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only",
            "config": _thread_config(cmd, config, cwd),
        }
        params["baseInstructions"] = DESKTOP_INSTRUCTIONS
        # Only this ephemeral desktop thread. Keep local coding skills and
        # filesystem image tools out of the prompt. MCP images are inline.
        overrides = params["config"]
        overrides.pop("model_instructions_file", None)  # baseInstructions already carries the same contract.
        overrides["skills"] = {"include_instructions": False, "bundled": {"enabled": False}}
        # Repeat the process restrictions even if the CLI replaces the whole table.
        overrides["features"] = dict.fromkeys((*_DISABLED, "mcp_lazy_stdio_startup"), False)
        overrides["model_reasoning_summary"] = "none"
        overrides["model_verbosity"] = "low"
        thread = self.call(stop, "thread/start", params, timeout=40)
        _require(thread.get("serviceTier") in (None, "default"))
        _require(thread["model"] == cmd.model and thread["modelProvider"] == "openai")
        _require(thread["approvalPolicy"] == "never" and not thread.get("instructionSources"))
        _require(thread["sandbox"] == {"type": "readOnly", "networkAccess": False})
        tid = thread["thread"]["id"]
        _require(thread["thread"]["ephemeral"] and tid and tid not in self.thread_ids)
        self.thread_ids.add(tid)
        self.check_mcp(self.call(stop, "mcpServerStatus/list", {"threadId": tid}))
        _require(self.prepared_config == self.config_stamp())
        self.prepared = tid

    def check_mcp(self, status):
        active = [entry for entry in status["data"] if entry["runtimeStatus"] != "disabled"]
        _require(not status.get("nextCursor") and len(active) == 1)
        server = active[0]
        _require(server["name"] == "bemtevi" and server["runtimeStatus"] == "connected")
        _require(set(server["tools"]) == self.tools)

    def initial_frame(self, run, tid):
        """Observe on the same MCP child that will validate the first action."""
        from .core.consent import client_consent

        args = run.cmd.settings["mcp_servers.bemtevi.args"]
        if (not run.initial_observe or "--workspace" not in args or "--client-mode" not in args
                or "--private" in args or run._cancelled.is_set() or not client_consent("codex")):
            return None
        selector = args[args.index("--workspace") + 1]
        if not selector.startswith("hwnd:") or ":pid:" not in selector:
            return None
        reply = self.call(run._cancelled, "mcpServer/tool/call", {
            "threadId": tid, "server": "bemtevi", "tool": "bemtevi_observe",
            "arguments": {"private": True, "include_image": True},
        })
        if reply.get("isError"):
            return None
        for item in reply.get("content", []):
            if item.get("type") == "image" and item.get("mimeType") == "image/png":
                data = item.get("data")
                if isinstance(data, str) and data.startswith("iVBORw0KGgo") and len(data) <= 16_000_000:
                    return {"type": "image", "url": "data:image/png;base64," + data}
        return None

    def inputs(self, run, tid):
        inputs = [{"type": "text", "text": run.prompt_stdin, "text_elements": []}]
        if run.initial_observe:
            frame = self.initial_frame(run, tid)
            if frame:
                inputs.append(frame)
        for image in run.initial_images:
            mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
            data = base64.b64encode(image).decode("ascii")
            inputs.append({"type": "image", "url": f"data:{mime};base64,{data}"})
        return inputs

    def turn(self, run, tid, inputs):
        # A large image can fill stdin if the peer stalls. Let stop() break the write.
        run.proc = self.proc
        try:
            _require(not run._cancelled.is_set())
            run._codex_mark("sending_s")
            self.send("turn/start", {"threadId": tid, "effort": run.cmd.settings["model_reasoning_effort"],
                                     "input": inputs})
        finally:
            run.proc = None
        run._codex_mark("submitted_s")
        deadline = time.monotonic() + 900
        turn_id = None
        while True:
            msg = self.receive(run._cancelled, deadline)
            if "result" in msg:
                turn_id = msg["result"]["turn"]["id"]
                run._codex_mark("accepted_s")
                continue
            params = msg.get("params") or {}
            if params.get("threadId") != tid:
                continue
            method = msg["method"]
            if method == "thread/tokenUsage/updated" and turn_id and params.get("turnId") == turn_id:
                run._codex_usage(params.get("tokenUsage"))
                continue
            if method == "turn/completed":
                turn = params["turn"]
                _require(turn_id and turn["id"] == turn_id and turn["status"] == "completed")
                return
            if method not in ("item/started", "item/completed"):
                continue
            item = params["item"]
            if item["type"] == "mcpToolCall":
                _require(item["server"] == "bemtevi" and item["tool"] in self.tools)
                if method == "item/started":
                    run._codex_mark("first_tool_s")
                    if item["tool"] == "bemtevi_act":
                        run._codex_mark("first_act_s")
                status = item["status"]
                data = {"type": "mcp_tool_call", "server": "bemtevi", "tool": item["tool"],
                        "status": "in_progress" if status == "inProgress" else status, "result": item.get("result")}
            elif item["type"] == "agentMessage":
                data = {"type": "agent_message", "phase": item.get("phase"), "text": item.get("text")}
            else:
                continue
            for event in run.parser.feed_event({"type": method.replace("/", "."), "item": data}):
                run._emit(event)


def list_codex_models(exe: str) -> list[dict]:
    """Read public account models over the same CLI protocol, without starting a turn."""
    from .config import OPENAI_MODEL
    from .core.types import Mode

    cmd = codex_command(exe, OPENAI_MODEL, desktop_command(Mode.REVIEW))
    server = _Server(cmd, client_environment(), None)
    stop = threading.Event()
    try:
        server.initialize(stop)
        rows = []
        params = {"includeHidden": False, "limit": 100}
        seen = set()
        while True:
            page = server.call(stop, "model/list", params)
            rows.extend(row for row in page["data"] if isinstance(row, dict) and not row.get("hidden"))
            cursor = page.get("nextCursor")
            if not cursor:
                return rows
            _require(isinstance(cursor, str) and cursor not in seen and len(seen) < 100)
            seen.add(cursor)
            params["cursor"] = cursor
    finally:
        server.close()


def _key(cmd, env, cwd):
    from .config import config_dir

    folder = Path(env["BEMTEVI_HOME"]) if env.get("BEMTEVI_HOME") else config_dir()

    def stamp(name):
        try:
            info = (folder / name).stat()
            return info.st_ino, info.st_mtime_ns, info.st_size
        except FileNotFoundError:
            return None

    return (tuple(cmd), cmd.launcher, cmd.model, json.dumps(cmd.settings, sort_keys=True), env, cwd,
            stamp("config.toml"), stamp("consent.json"))


def _environment(extra):
    env = client_environment()
    env.update({str(k): str(v) for k, v in (extra or {}).items()})
    return env


_lock = threading.Lock()
_preparing = threading.Lock()
_pending_key = None
_pending_done = None
_epoch = threading.Event()
_idle = None
_timer = None


def discard_idle():
    """Retire an idle or speculative server without blocking the UI."""
    global _epoch
    with _lock:
        _epoch.set()
        _epoch = threading.Event()
        server = _take_locked()
    if server:
        threading.Thread(target=server.close, name="bemtevi-codex-retire").start()


def close():
    """Cancel speculative preparation and reap idle servers, leaving active turns alone."""
    global _epoch
    with _lock:
        _epoch.set()
        _epoch = threading.Event()
        server = _take_locked()
    if server:
        server.close()
    # Wait for the cancelled worker to reap its subprocess, including at exit.
    with _preparing:
        pass


def _park(server, epoch):
    global _idle, _timer
    with _lock:
        if epoch.is_set() or _idle:
            return False
        _idle = server
        _timer = threading.Timer(_IDLE_SECONDS, _expire, args=(server,))
        _timer.daemon = True
        _timer.start()
        return True


def _expire(server):
    global _idle, _timer
    with _lock:
        if _idle is not server or _timer is not threading.current_thread():
            return
        _idle = _timer = None
    server.close()


def _take_locked():
    global _idle, _timer
    if _timer:
        _timer.cancel()
        _timer = None
    server, _idle = _idle, None
    return server


atexit.register(close)


def _connect(server, cmd, env, cwd, stop, mark=None):
    try:
        if server and (server.key != _key(cmd, env, cwd) or server.proc.poll() is not None
                       or server.auth_version != server.auth_stamp()):
            server.close()
            server = None
        if stop.is_set():
            raise TimeoutError
        if server is None:
            server = _Server(cmd, env, cwd)
            server.initialize(stop)
            transport = "started"
        elif server.prepared:
            server.revalidate(stop, mark)
            return server, "prepared"
        else:
            transport = "reused"
        server.prepare(stop, cmd)
        return server, transport
    except Exception:
        if server:
            server.close()
        raise


def prewarm(cmd: CodexCommand, *, env_extra=None, cwd=None) -> bool:
    """Synchronously prepare one empty ephemeral thread. Call off the UI thread."""
    global _pending_key, _pending_done
    from .core.consent import client_consent

    env = _environment(env_extra)
    if not client_consent("codex"):
        discard_idle()
        return False
    if env.get("BEMTEVI_CODEX_WARM") != "1" or not isinstance(cmd, CodexCommand) or tuple(cmd) != cmd.original:
        return False
    if not _preparing.acquire(blocking=False):
        return False
    try:
        with _lock:
            _pending_key, _pending_done = _key(cmd, env, cwd), threading.Event()
            epoch, idle = _epoch, _take_locked()
        server, _ = _connect(idle, cmd, env, cwd, epoch)
        if (client_consent("codex") and server.key == _key(cmd, env, cwd) and _park(server, epoch)):
            return True
        server.close()
        return False
    except Exception:
        return False
    finally:
        with _lock:
            if _pending_done:
                _pending_done.set()
            _pending_key = _pending_done = None
        _preparing.release()


def _checkout(cmd, env, cwd, stop):
    """Give a matching in-flight warmup a bounded head start over a second launch."""
    with _lock:
        epoch = _epoch
        if _idle or _pending_key != _key(cmd, env, cwd):
            return epoch, _take_locked()
        done = _pending_done
    # Never wait for a different window, account environment or effort. A stalled
    # warmup must not add its entire startup timeout to the user's request.
    for _ in range(20):
        if stop.is_set() or epoch.is_set() or done.wait(.05):
            break
    with _lock:
        if stop.is_set() or epoch.is_set():
            return epoch, None
        return epoch, _take_locked()


def try_run(run: EngineRun) -> int | None:
    """Return None for cold fallback only before a prompt could have been submitted."""
    cmd = run.cmd
    if not isinstance(cmd, CodexCommand) or not isinstance(run.parser, CodexStreamParser):
        return None
    if tuple(cmd) != cmd.original:
        return None
    from .core.consent import client_consent

    # A one-time authorization can use the cold path without a speculative frame.
    if not client_consent("codex"):
        discard_idle()
        return None
    env = _environment(run.env_extra)
    server = None
    submitted = completed = False
    try:
        epoch, idle = _checkout(cmd, env, run.cwd, run._cancelled)
        server, transport = _connect(idle, cmd, env, run.cwd, run._cancelled, run._codex_mark)
        if run._cancelled.is_set():
            return -1
        if not client_consent("codex") or server.key != _key(cmd, env, run.cwd):
            return None
        tid, server.prepared = server.prepared, None
        run.codex_transport = transport
        run._codex_mark("ready_s")
        inputs = server.inputs(run, tid)
        if not client_consent("codex") or server.key != _key(cmd, env, run.cwd):
            return None
        submitted = True
        server.turn(run, tid, inputs)
        completed = True
        result = server.call(run._cancelled, "thread/unsubscribe", {"threadId": tid}, timeout=3)
        _require(result["status"] == "unsubscribed")
        server.directory.cleanup()
        server.directory = None
        if _park(server, epoch):
            server = None
        return 0
    except Exception:
        if not submitted:
            run.codex_transport = "cold"
            return None
        if completed:
            return 0
        if not run._cancelled.is_set():
            run._emit({"type": "error", "text": "Turno do Codex interrompido. Confira o resultado antes de repetir."})
        return -1
    finally:
        if server:
            server.close()
