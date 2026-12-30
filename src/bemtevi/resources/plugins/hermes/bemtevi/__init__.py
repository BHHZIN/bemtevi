"""bemtevi — plugin nativo do Hermes Agent / Hermes Desktop.

Registra as ferramentas do bemtevi diretamente no registro de tools do Hermes (toolset ``bemtevi``). As chamadas
falam com um único processo filho ``bemtevi mcp`` via JSON-RPC (stdio), que também sobe a barra flutuante quando o
autostart está ligado. O app flutuante é aberto pelo botão do Hermes Desktop (desktop/plugin.js) — nenhum arquivo
``mcp_servers`` é necessário no config.yaml.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import threading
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

    def __init__(self, *, fake: bool = False) -> None:
        self._fake = fake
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
        # The Hermes venv (Python 3.14) env must not leak into the bemtevi tool venv (Python 3.12):
        # PYTHON* / __PYVENV_LAUNCHER__ make the launcher start the wrong interpreter / misconfigure sys.path.
        for key in list(env):
            if key.startswith("PYTHON") or key in ("VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__", "UV_PROJECT_ENVIRONMENT"):
                env.pop(key, None)
        env["BEMTEVI_NO_AUTO_UPDATE"] = env.get("BEMTEVI_NO_AUTO_UPDATE", "1")
        env.setdefault("BEMTEVI_HERMES_DELTAS", "1")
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

    def _request(self, method: str, params: dict, timeout_s: float) -> dict:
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
        if not ev.wait(timeout_s):
            with self._lock:
                self._pending.pop(rid, None)
            # The client deadline does not stop a server-side gesture. Request
            # cancellation on this exact child; never reconnect or replay the input.
            cancellation = None
            if method == "tools/call" and params.get("name") == "bemtevi_act":
                cancellation = {"name": "bemtevi_stop", "arguments": {}}
            if cancellation:
                try:
                    self._write(proc, {"jsonrpc": "2.0", "id": f"stop-{rid}", "method": "tools/call",
                                       "params": cancellation})
                except (OSError, RuntimeError, ValueError):
                    pass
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
                        "clientInfo": {"name": "hermes-bemtevi-plugin", "version": "0.24.0-rc.16.3"},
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

    def call_tool(self, name: str, arguments: dict, timeout_s: float = 180.0) -> dict:
        self.ensure()
        return self._request("tools/call", {"name": name, "arguments": arguments or {}}, timeout_s)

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


_BRIDGE = _Bridge()
atexit.register(_BRIDGE.close)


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


def _handler(tool_name: str):
    def _handle(args: dict | None = None, **_kwargs):
        try:
            result = _BRIDGE.call_tool(tool_name, dict(args or {}))
            return _convert(result)
        except Exception as exc:
            return json.dumps({"error": f"bemtevi: {type(exc).__name__}: {exc}"}, ensure_ascii=False)

    return _handle


def _schema(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    params: dict = {"type": "object", "properties": properties or {}}
    if required:
        params["required"] = list(required)
    return {"name": name, "description": description, "parameters": params}


_BOOL = {"type": "boolean"}
_STR = {"type": "string"}
_RECT = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}
_VISUAL = {
    "regions": {"type": "array", "items": _RECT, "maxItems": 4,
                "description": "Optional native-frame detail crops [left,top,right,bottom]"},
    "comparison": {"type": "object", "properties": {
        "reference": _RECT, "target": _RECT,
        "threshold": {"type": "number", "minimum": 0, "maximum": 1},
        "tolerance": {"type": "integer", "minimum": 0, "maximum": 255},
        "include_heatmap": _BOOL, "verify_on_done": _BOOL,
    }, "required": ["reference", "target"], "description": "Compare same-frame regions; register a gate via observe before acting."},
}
_REFLEX = {"type": "object", "additionalProperties": False, "properties": {
    "region": _RECT, "condition": {"type": "string", "enum": ["color", "change"]},
    "color": {**_STR, "pattern": "^#[0-9a-fA-F]{6}$"},
    "action": {**_STR, "description": "click_match, click X Y, press KEY, or observe"},
    "tolerance": {"type": "integer", "minimum": 0, "maximum": 64},
    "min_pixels": {"type": "integer", "minimum": 4, "maximum": 50000},
    "max_pixels": {"type": "integer", "minimum": 4, "maximum": 250000},
    "timeout_ms": {"type": "integer", "minimum": 100, "maximum": 30000},
    "poll_ms": {"type": "integer", "minimum": 50, "maximum": 500},
    "repeat": {"type": "integer", "minimum": 1, "maximum": 12},
}, "required": ["region", "condition"], "description": "Local bounded visual reaction; use commands=\"\"."}
_PROGRAM = {**_STR, "maxLength": 32768, "description": (
    "Preferred for multi-step work in an independent bound window; omit commands or use commands=\"\". "
    "Generator-body JS: click(x,y) or click('#N'), double/right, move, drag(x1,y1,x2,y2) or drag(points), "
    "stroke(points), curve(points), scroll(x,y,dx,dy), type(text) or type('#N',text), key(keys), wait(ms). "
    "Use ui() for current metadata, yield refresh() for an authorized checkpoint, center(rectOrElement), point(x,y). "
    "Scroll by notches (+dy down, +dx right). Use yield checkpoint() between dependent groups, "
    "return yield* selectThen(selection,destination) or yield* runPlan(groups) for exact {role,name} controls. "
    "Inspect needs_observation and never replay uncertain input. "
    "state and define(name, fn) persist locally. No shell, files, DOM, or network access. Use ordinary done after verification."
)}

TOOLS: list[tuple[str, dict, str]] = [
    (
        "bemtevi_observe",
        _schema(
            "bemtevi_observe",
            "Observe the desktop or bound window, returning a screenshot and numbered UI Automation elements "
            "(#N) in image coordinates. Observe when there is no current image or after a target change. Use the next observation returned by act. "
            "Stable bound windows return incremental observations. Keep unlisted references on a delta. "
            "Use since='start' to force a full observation. Metadata-only observations support click #N. "
            "In automatic sessions use target='list' to discover windows, target='apps' for installed apps, and target='<listed ID>' to select the requested window. "
            "A fixed session remains restricted to its original window. Open a registered app using a standalone open command in bemtevi_act. "
            "For visible reference reproduction register comparison with verify_on_done=true; regions provides detail crops.",
            {
                "private": {**_BOOL, "description": "Capture only the target window"},
                "include_image": {**_BOOL, "description": "Include screenshot (default true)"},
                "rebind": {**_BOOL, "description": "Rebind only on explicit user request"},
                "target": {**_STR, "description": "Automatic sessions: list, apps, or an exact window ID/name"},
                "since": {**_STR, "description": "Use start then the snapshot token to omit unchanged images and elements for 30 seconds"},
                **_VISUAL,
            },
        ),
        "bemtevi: observe screenshot and numbered elements",
    ),
    (
        "bemtevi_act",
        _schema(
            "bemtevi_act",
            "Execute desktop input through policy and physical confirmation. Prefer program for multi-step work, geometry and repeated actions in a bound window. Use ordinary commands for single actions and done. FAST REFLEXES: group 2–6 "
            "predictable commands. Wait only for asynchronous UI changes (200–500 ms, or 900–1200 ms for actual loading). For computer-use "
            "web navigation use press ctrl+t, press ctrl+l, type search terms, press enter and observe results. "
            "Use current #N references. Commands include click, double, right, move, drag, scroll, type, press, "
            "focus, open, wait, say, callout, point, circle, highlight, done and fail. In an operator-configured "
            "bound workspace, stroke X1 Y1 X2 Y2 ... or curve X0 Y0 C1X C1Y C2X C2Y X1 Y1 [more cubic segments] "
            "draw a continuous path. Regions and comparison use the resulting frame; done requires a passing registered gate. "
            "In a bound window, set commands=\"\" and reflex to react to a unique color or visual change locally. "
            "For complex grouped interaction, use commands=\"\" and program to calculate geometry and queue UI primitives in a bounded JavaScript notebook. "
            "A new browser URL opens a managed session. For a specific browser use open \"Brave https://example.com/\" "
            "as a standalone command. Never send focus plus an action. Use exact IDs for existing windows. "
            "focus_mode=exclusive permits the selected secondary window to keep focus, never the physical mouse. "
            "If a click changes focus, check its effects and never replay uncertain input. "
            "For controls taught by the user, learn short verified notebook routines using yield* learnRoutine(name,steps), "
            "inspect listRoutines(true), and use yield* runRoutine(name) only on a fresh matching screen. "
            "When coordinate_input is accessible_control_only use exact web controls. A canvas requires a managed browser or explicit local exclusive focus. "
            "Refine discrepancies in a pending gate until verified or the task budget ends. Explain outcomes simply (ELI5).",
            {
                "commands": {**_STR, "default": "", "description": "One desktop command per line; omit when using the notebook."},
                "mode": {**_STR, "description": "dry-run | review | auto | guide (empty means current mode)"},
                "private": _BOOL,
                "include_image": _BOOL,
                "rebind": {**_BOOL, "description": "Rebind only on explicit user request"},
                "since": {**_STR, "description": "Use start then the snapshot token to omit unchanged images and elements for 30 seconds"},
                **_VISUAL,
                "reflex": _REFLEX,
                "program": _PROGRAM,
                "workflow": {"type": "array", "maxItems": 64, "items": {"type": "object"},
                             "description": "One route per call. Use {command} for UI, {click:{role,name},verify:{role,name}} for checked controls, or {create:{kind,dimensions,position,color}} only with scene_creation enabled in an authorized new Blender scene."},
                "background": {**_BOOL, "description": "Use supported background input without moving the physical pointer"},
            },
        ),
        "bemtevi: execute commands through safety policy",
    ),
    (
        "bemtevi_run_task",
        _schema(
            "bemtevi_run_task",
            "Start a background Dive task. Returns task_id. Monitor with bemtevi_task_status. "
            "Simple direct commands may run without a model.",
            {
                "text": {**_STR, "description": "Goal in natural language"},
                "mode": _STR,
                "provider": {**_STR, "description": "e.g. opencode-go:deepseek-v4.1-flash or ollama:qwen4"},
                "decider": _STR,
                "private": _BOOL,
                "max_turns": {"type": "integer"},
                "background_mode": _BOOL,
            },
            ["text"],
        ),
        "bemtevi: start a background Dive task",
    ),
    (
        "bemtevi_task_status",
        _schema(
            "bemtevi_task_status",
            "Check the active, latest or specified Dive task.",
            {"task_id": _STR},
        ),
        "bemtevi: task status",
    ),
    (
        "bemtevi_stop",
        _schema("bemtevi_stop", "Stop the specified or active Dive task.", {"task_id": _STR}),
        "bemtevi: stop the active task",
    ),
    (
        "bemtevi_set_mode",
        _schema(
            "bemtevi_set_mode",
            "Set the permitted mode: dry-run, review, auto or guide.",
            {"mode": _STR},
            ["mode"],
        ),
        "bemtevi: set safety mode",
    ),
    (
        "bemtevi_models",
        _schema("bemtevi_models", "List configured roles, safety mode and vision models."),
        "bemtevi: configured models",
    ),
    (
        "bemtevi_confirm",
        _schema(
            "bemtevi_confirm",
            "Request physical human confirmation (Enter approves, Esc declines).",
            {"question": _STR},
            ["question"],
        ),
        "bemtevi: physical confirmation",
    ),
    (
        "bemtevi_popup",
        _schema(
            "bemtevi_popup",
            "Control the floating bar: show, hide, toggle, new, ask, stop, status. Ask sends message.",
            {"action": _STR, "message": _STR},
        ),
        "bemtevi: floating bar",
    ),
]


def register(ctx) -> None:
    """Hermes plugin entry point: native tools (toolset 'bemtevi')."""
    for name, schema, description in TOOLS:
        ctx.register_tool(
            name=name, toolset="bemtevi", schema=schema, handler=_handler(name),
            description=description, emoji="\U0001f426",
        )
