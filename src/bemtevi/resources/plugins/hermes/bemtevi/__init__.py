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
            if method == "tools/call" and params.get("name") == "bemtevi_act":
                try:
                    self._write(proc, {"jsonrpc": "2.0", "id": f"stop-{rid}", "method": "tools/call",
                                       "params": {"name": "bemtevi_stop", "arguments": {}}})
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
                        "clientInfo": {"name": "hermes-bemtevi-plugin", "version": "0.24.0-rc.12"},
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

TOOLS: list[tuple[str, dict, str]] = [
    (
        "bemtevi_observe",
        _schema(
            "bemtevi_observe",
            "Observa o desktop: screenshot do monitor ativo (quando include_image=true) + janela em foco + elementos "
            "de UI Automation numerados (#N) com retângulos no espaço da imagem. Chame antes de agir e quando a tela mudar.",
            {
                "private": {**_BOOL, "description": "capturar só a janela em foco (resto preto)"},
                "include_image": {**_BOOL, "description": "incluir o screenshot (padrão true)"},
                "rebind": {**_BOOL, "description": "mudar para a janela atual do usuário só quando ele pedir"},
                "since": {**_STR, "description": "use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s"},
            },
        ),
        "bemtevi: observa a tela (screenshot + elementos #N)",
    ),
    (
        "bemtevi_act",
        _schema(
            "bemtevi_act",
            "Executa linhas de comando no desktop pela trava de segurança do bemtevi (confirmação física em ações de "
            "risco). Devolve o resultado por comando + observação nova. REFLEXO RÁPIDO: cada volta ao modelo custa "
            "segundos — agrupe 2–6 comandos previsíveis da mesma tela no mesmo bemtevi_act com waits curtos "
            "(200–500 ms; 900–1200 ms só quando carregar de verdade). Aja como uma pessoa no PC (estilo Skydive): "
            "pesquisar = press ctrl+t, press ctrl+l, type \"termo\", press enter, wait 900; depois observe/clique/role "
            "os resultados (nunca responda de memória). Abrir site = press ctrl+l, type \"url\", press enter. "
            "Escreva say/callout/done e a resposta final em linguagem simples (estilo ELI5). "
            "Comandos: click #N | click X Y | double | right | "
            "move X Y | drag X1 Y1 X2 Y2 | scroll X Y DX DY | type \"texto\" | type #N \"texto\" | press ctrl+s | "
            "focus \"janela\" | open \"notepad\" | wait MS | say \"...\" | callout #N \"frase\" | point/circle/highlight | "
            "done \"resumo\" | fail \"motivo\".",
            {
                "commands": {**_STR, "description": "linhas de comando, uma por linha"},
                "mode": {**_STR, "description": "dry-run | review | auto | guide (vazio = modo atual)"},
                "private": _BOOL,
                "include_image": _BOOL,
                "rebind": {**_BOOL, "description": "mudar para a janela atual do usuário só quando ele pedir"},
                "since": {**_STR, "description": "use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s"},
                "background": {**_BOOL, "description": "agir sem mover o cursor físico (UIA + mensagens; best-effort)"},
            },
            ["commands"],
        ),
        "bemtevi: executa comandos no desktop pela política de segurança",
    ),
    (
        "bemtevi_run_task",
        _schema(
            "bemtevi_run_task",
            "Inicia uma tarefa Dive em background (loop próprio: observar → planejar → política → executar), com "
            "voz/barge-in opcional. Devolve task_id; acompanhe com bemtevi_task_status. Comandos instantâneos simples "
            "rodam sem modelo.",
            {
                "text": {**_STR, "description": "objetivo em linguagem natural"},
                "mode": _STR,
                "provider": {**_STR, "description": "ex.: opencode-go:deepseek-v4.1-flash ou ollama:qwen4"},
                "decider": _STR,
                "private": _BOOL,
                "max_turns": {"type": "integer"},
                "background_mode": _BOOL,
            },
            ["text"],
        ),
        "bemtevi: inicia tarefa Dive em background",
    ),
    (
        "bemtevi_task_status",
        _schema(
            "bemtevi_task_status",
            "Status de uma tarefa Dive do bemtevi (task_id opcional: ativa ou a última).",
            {"task_id": _STR},
        ),
        "bemtevi: status da tarefa",
    ),
    (
        "bemtevi_stop",
        _schema("bemtevi_stop", "Para a tarefa Dive ativa do bemtevi (ou o task_id informado).", {"task_id": _STR}),
        "bemtevi: para a tarefa ativa",
    ),
    (
        "bemtevi_set_mode",
        _schema(
            "bemtevi_set_mode",
            "Troca o modo de segurança padrão do bemtevi: dry-run, review, auto ou guide.",
            {"mode": _STR},
            ["mode"],
        ),
        "bemtevi: troca o modo de segurança",
    ),
    (
        "bemtevi_models",
        _schema("bemtevi_models", "Lista os papéis configurados (planner/decider/stt), o modo e os modelos de visão."),
        "bemtevi: modelos configurados",
    ),
    (
        "bemtevi_confirm",
        _schema(
            "bemtevi_confirm",
            "Pergunta ao humano algo pela cápsula de confirmação na tela do bemtevi (Enter = sim, Esc = não).",
            {"question": _STR},
            ["question"],
        ),
        "bemtevi: confirmação física",
    ),
    (
        "bemtevi_popup",
        _schema(
            "bemtevi_popup",
            "Controla a barra flutuante do bemtevi: show, hide, toggle, new, ask, stop, status ('ask' envia message à barra).",
            {"action": _STR, "message": _STR},
        ),
        "bemtevi: barra flutuante",
    ),
]


def register(ctx) -> None:
    """Hermes plugin entry point: native tools (toolset 'bemtevi')."""
    for name, schema, description in TOOLS:
        ctx.register_tool(
            name=name, toolset="bemtevi", schema=schema, handler=_handler(name),
            description=description, emoji="\U0001f426",
        )
