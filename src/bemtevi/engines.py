"""Chat engines for the popup: Hermes Agent and OpenCode CLI runners with streaming JSON parsing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _unwrap_windows_shim(path: str | None) -> str | None:
    """Resolve npm ``.cmd``/``.bat`` shims to the real ``.exe`` when their target is discoverable.

    Batch shims re-parse ``%*`` through ``cmd.exe``: quotes, ``&`` or ``%`` in long arguments
    (e.g. a prompt with an attached observation of window titles) can break argument passing and
    even run text as a command. Calling the target exe directly also skips a cmd.exe hop.
    """
    if not path or sys.platform != "win32":
        return path
    from pathlib import Path

    p = Path(path)
    if p.suffix.lower() not in (".cmd", ".bat"):
        return path
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return path
    import re

    for m in re.finditer(r'"%(?:~dp0|dp0%)\\([^"\r\n]+?\.exe)"', text, re.IGNORECASE):
        try:
            cand = p.parent / m.group(1)
            if cand.is_file():
                return str(cand)
        except Exception:
            continue
    return path


def find_exe(name: str) -> str | None:
    exe = shutil.which(name)
    if not exe and sys.platform == "win32":
        for ext in (".exe", ".cmd", ".bat"):
            exe = shutil.which(name + ext)
            if exe:
                break
    return _unwrap_windows_shim(exe)


# ---------------------------------------------------------------------------
# command builders
# ---------------------------------------------------------------------------

BEMTEVI_MODE_PREFIX = """[MODO BEMTEVI ATIVADO] Você é um agente de computer use estilo Skydive: enxerga a tela e opera o PC como uma pessoa de verdade — cliques, digitação, atalhos, abas, rolagem. Siga estas regras em TODOS os turnos:
- Suas ferramentas são `bemtevi_observe` e `bemtevi_act` (e `bemtevi_run_task` se pedido). webfetch, websearch, skills, terminal, leitura/edição de arquivos, open-computer-use, computer_use e cua-driver estão DESATIVADOS — não tente usá-los nem substitua a ação na tela por respostas de memória ou explicações.
- Para ações diretas: `bemtevi_observe` → `bemtevi_act` → continuar até concluir. Não pare no primeiro observe; se o pedido envolve abrir, clicar, navegar, pesquisar, jogar ou mexer em app/site/arquivo, FAÇA no PC.
- Se a ferramenta informar seleção automática, descubra o aplicativo com `bemtevi_observe(target="list")`, selecione pelo ID e observe. Abra aplicativos com `open "nome"` sozinho e selecione a janela resultante. Para mudar de aplicativo, use outra observação com o novo ID. Não tente mover o foco do usuário nem use referências antigas.
- REFLEXO RÁPIDO: cada volta ao modelo leva vários segundos. Num só `bemtevi_act`, encadeie 2–6 comandos previsíveis da mesma tela (ex.: `click A\\nwait 250\\nclick B\\nwait 250\\npress esc`). Use `wait` curto (200–500 ms; 900–1200 ms só quando a página/app realmente carrega) e não gaste uma chamada inteira com um único clique quando o próximo passo já é previsível. Se um comando falhar, adapte; não repita o mesmo clique.
- Pesquisar/consultar na internet = como uma pessoa: `press ctrl+t` (nova aba; se preciso antes `open "brave"`/`open "msedge"`/`focus "Brave"`), `press ctrl+l`, `type "termo"`, `press enter`, `wait 900`; depois observe os resultados, clique/role/leia a página (use `press ctrl+f` se precisar achar texto) e só então responda. Nunca pesquise de memória.
- Abrir site/app: `press ctrl+l`, `type "url"`, `press enter`; ou `open "notepad"`/`open "brave"`; para apps use `open`, Iniciar (`press ctrl+esc` e digite) ou a barra de tarefas. Formulários: clique no campo, `type` e `press enter`/`click` no botão; confirme pelo que aparece na tela.
- Prefira `click #N` (ou `double #N`, `right #N`, `type #N "texto"`) da última observação. Se o humano interromper, pare e aguarde. Após erro, confira o efeito na tela antes de replanejar. Nunca repita uma ação negada ou de efeito incerto.
- Mostre na tela: `say "frase curta"` e/ou `callout #N "frase"` curtos; o usuário vê o orbe/chat, a legenda e o cursor, não o seu chat interno.
- FALE SIMPLES (estilo ELI5) em `say`, `callout`, `done` e na resposta final: comece com a resposta em 1 frase; use palavras do dia a dia e frases curtas; sem jargão (se precisar, explique entre parênteses); organize em 3–6 bullets ou parágrafos curtos (nunca um textão); termine com o próximo passo. Preserve números e limites importantes.
- Ações de risco pedem confirmação física do humano (Enter = sim, Esc = não). Nunca tente burlar a política.
"""


BEMTEVI_INITIAL_OBS_BLOCK = (
    "[TELA INICIAL JÁ ANEXADA] A imagem anexada e a observação abaixo são a tela atual. "
    "Comece direto com bemtevi_act usando coordenadas em pixels da imagem anexada "
    "(ou #N da observação se tiver certeza); NÃO chame bemtevi_observe primeiro. "
    "OBSERVAÇÃO INICIAL: "
)
_BEMTEVI_INITIAL_OBS_MAX_CHARS = 12000


def bemtevi_mode_prompt(text: str, *, initial_obs: str = "") -> str:
    """Prefix a user request with the bemtevi-mode contract used by the harness engines.

    Single line on purpose: OpenCode's CLI argument parser on Windows truncates multi-line
    positional messages at the first newline (the model only saw the first paragraph).
    When ``initial_obs`` is given (the prompt-time pre-observation), an eager-action block is
    appended so the model acts on the attached initial screenshot instead of calling
    ``bemtevi_observe`` first (saves a whole model round trip on the first action).
    """
    prefix = " ".join(BEMTEVI_MODE_PREFIX.split())
    request = " ".join(str(text or "").split())
    prompt = prefix + " Pedido do usuário: " + request
    obs = " ".join(str(initial_obs or "").split())
    if obs:
        if len(obs) > _BEMTEVI_INITIAL_OBS_MAX_CHARS:
            obs = obs[: _BEMTEVI_INITIAL_OBS_MAX_CHARS - 1].rstrip() + "…"
        prompt += " " + BEMTEVI_INITIAL_OBS_BLOCK + obs
    return prompt


def bemtevi_mode_prompt_with_observation(text: str, obs_text: str) -> str:
    """Bemtevi-mode prompt for a pre-observed screen (single line, see ``bemtevi_mode_prompt``)."""
    return bemtevi_mode_prompt(text, initial_obs=obs_text)


def opencode_engine_base() -> Path:
    """Isolated OpenCode config base used by the popup's bemtevi mode (XDG_CONFIG_HOME)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    root = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return root / "opencode" / "bemtevi-engine"


def opencode_engine_model(cfg: Any, planner: str | None = None) -> str:
    """OpenCode model id (provider/model) derived from config, planner role or the default."""
    raw = str(cfg.get("popup.opencode_model", "") or "").strip() if cfg is not None else ""
    if raw:
        return raw.replace(":", "/", 1) if ":" in raw and "/" not in raw else raw
    spec = str(planner or (cfg.get("roles.planner", "") if cfg is not None else "") or "").strip()
    if ":" in spec:
        prov, model = spec.split(":", 1)
        if prov and model and prov not in ("fake", "chat", "local"):
            return f"{prov}/{model}"
    return "opencode-go/deepseek-v4.1-flash"


def _bemtevi_skill_source() -> Path | None:
    here = Path(__file__).resolve()
    for cand in (
        here.parent / "resources" / "SKILL.md",  # wheel: site-packages/bemtevi/resources/SKILL.md
        here.parents[2] / "skills" / "bemtevi" / "SKILL.md",  # source checkout: <repo>/skills/bemtevi/SKILL.md
        Path.home() / ".config" / "opencode" / "skills" / "bemtevi" / "SKILL.md",
    ):
        if cand.exists():
            return cand
    return None


def _ensure_opencode_plugin(root: Path) -> None:
    """Install the native OpenCode plugin into the engine config only when its source changed.

    The engine dir is rebuilt lazily; comparing a small file stamp avoids rmtree/copytree on the
    Tk thread for every single message (a per-send latency win).
    """
    import json

    from .integrations import install_native_plugin, native_plugin_source

    dest = root / "plugins" / "bemtevi"
    stamp_path = root / ".bemtevi-plugin-stamp.json"
    try:
        from .integrations import gui_launch_command

        cmd = gui_launch_command()
    except Exception:
        cmd = {}
    src = native_plugin_source("opencode")
    files: list[list[Any]] = []
    try:
        for path in sorted(p for p in src.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            st = path.stat()
            files.append([str(path.relative_to(src)).replace("\\", "/"), int(st.st_size), int(st.st_mtime_ns)])
    except Exception:
        files = []
    stamp = {"files": files, "cmd": cmd}
    try:
        old = json.loads(stamp_path.read_text(encoding="utf-8"))
    except Exception:
        old = None
    if (
        files and old == json.loads(json.dumps(stamp, ensure_ascii=False))
        and (dest / "index.js").exists() and (dest / "mcp-client.js").exists()
        and (dest / "plugin.toml").exists()
    ):
        return
    install_native_plugin("opencode", dest)
    try:
        stamp_path.write_text(json.dumps(stamp, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def prepare_opencode_engine(cfg: Any, *, planner: str | None = None) -> dict[str, str]:
    """Create/refresh the sandboxed OpenCode config that runs in bemtevi mode.

    It lives under ``<user-open-code-config>/bemtevi-engine`` so Node resolves
    ``@opencode-ai/plugin``/``zod`` from the user's existing ``node_modules``. Only our
    native plugin, skill and the chosen model are loaded — no other plugins or MCP
    servers (so no open-computer-use / broken third-party plugins). Returns env vars
    to pass to the child (``XDG_CONFIG_HOME``); auth stays in the shared OpenCode data dir.
    """
    import json

    if planner is None and cfg is not None:
        planner = str(cfg.get("roles.planner", "") or "")
    base = opencode_engine_base()
    root = base / "opencode"
    root.mkdir(parents=True, exist_ok=True)

    _ensure_opencode_plugin(root)

    skill_src = _bemtevi_skill_source()
    if skill_src is not None:
        skill_dst = root / "skills" / "bemtevi" / "SKILL.md"
        skill_dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if not skill_dst.exists() or skill_dst.read_bytes() != skill_src.read_bytes():
                skill_dst.write_bytes(skill_src.read_bytes())
        except Exception:
            pass

    model_id = opencode_engine_model(cfg, planner)
    payload = {
        "$schema": "https://opencode.ai/config.json",
        "model": model_id,
        "plugin": ["./plugins/bemtevi"],
        "mcp": {},
        # Skydive-style computer use only: built-in coding/web/skill tools are denied so the model
        # observes the screen and clicks the PC with the bemtevi_* tools instead of webfetch/skills.
        "permission": {
            "read": "deny",
            "edit": "deny",
            "glob": "deny",
            "grep": "deny",
            "list": "deny",
            "bash": "deny",
            "task": "deny",
            "todowrite": "deny",
            "webfetch": "deny",
            "websearch": "deny",
            "skill": "deny",
            "question": "deny",
            "lsp": "deny",
        },
        "experimental": {"mcp_apps": False},
    }
    # Default reasoning effort for the engine agents (e.g. "low"): DeepSeek V4.1 Flash spends
    # seconds thinking before each tool call by default; low cuts the pause for computer use.
    variant = "low"
    if cfg is not None:
        try:
            variant = str(cfg.get("popup.opencode_variant", "low") or "").strip()
        except Exception:
            variant = "low"
    if variant:
        names = {"build"}
        try:
            extra_agent = str(cfg.get("popup.opencode_agent", "") or "").strip() if cfg is not None else ""
        except Exception:
            extra_agent = ""
        if extra_agent:
            names.add(extra_agent)
        payload["agent"] = {name: {"model": model_id, "variant": variant} for name in sorted(names)}
    config_path = root / "opencode.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        if not config_path.exists() or config_path.read_text(encoding="utf-8") != text:
            config_path.write_text(text, encoding="utf-8")
    except Exception:
        config_path.write_text(text, encoding="utf-8")
    return {"XDG_CONFIG_HOME": str(base)}


def build_hermes_command(
    exe: str,
    text: str,
    *,
    session_id: str | None = None,
    cwd: str | None = None,
    skills: str = "bemtevi",
    toolsets: str | None = None,
) -> list[str]:
    cmd = [exe, "chat", "-Q", "--format", "stream-json"]
    if skills:
        cmd += ["-s", skills]
    if toolsets:
        cmd += ["-t", toolsets]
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
    variant: str | None = None,
    files: list[str] | None = None,
) -> list[str]:
    # `--pure` skips external OpenCode plugins (a broken goal plugin used to abort every prompt with
    # "Unexpected server error"); MCP servers from opencode.json(c) still load.
    # `--variant` picks the provider reasoning effort (e.g. "low"): DeepSeek V4.1 Flash thinks for
    # seconds before every tool call by default; low cuts that pause a lot for computer use.
    cmd = [exe, "run"] + (["--pure"] if pure else []) + ["--format", "json"]
    if variant:
        cmd += ["--variant", str(variant)]
    if session_id:
        cmd += ["--session", session_id]
    elif continue_last:
        cmd += ["--continue"]
    if cwd:
        cmd += ["--dir", cwd]
    if agent:
        cmd += ["--agent", agent]
    file_args: list[str] = []
    for path in files or []:
        p = str(path or "").strip()
        if p:
            file_args += ["-f", p]
    cmd += file_args
    # yargs treats `-f a b` as an array of files and would swallow the positional message as another
    # attachment; `--` ends option parsing so the message stays positional. Without files the command
    # is unchanged (only messages starting with "-" need the old separator).
    if file_args or text.startswith("-"):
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
        prompt_stdin: str | None = None,
        initial_images: list[bytes] | None = None,
        initial_observe: bool = False,
        require_client_consent: bool = False,
    ):
        self.cmd = cmd
        self.parser = parser
        self.cwd = cwd
        self.on_event = on_event or (lambda _ev: None)
        self.env_extra = dict(env_extra or {})
        self.prompt_stdin = prompt_stdin
        self.initial_observe = initial_observe
        self.require_client_consent = require_client_consent
        self.initial_images = tuple(initial_images or ())
        for image in self.initial_images:
            if not isinstance(image, bytes) or not image.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                raise ValueError("Imagem inicial deve estar em PNG ou JPEG.")
        self.codex_transport = "cold"
        self.codex_timings: dict[str, float] = {}
        self.codex_first_usage: dict[str, int] = {}
        self.proc: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self._thread: threading.Thread | None = None

    def _codex_mark(self, key: str) -> None:
        self.codex_timings.setdefault(key, time.monotonic() - self._started_at)

    def _codex_usage(self, usage: object) -> None:
        """Keep only numeric counts from the first nonempty usage notification."""
        if self.codex_first_usage or not isinstance(usage, dict):
            return
        last = usage.get("last")
        if not isinstance(last, dict) or type(last.get("inputTokens")) is not int or last["inputTokens"] <= 0:
            return
        fields = ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")
        self.codex_first_usage = {
            name: last[name] for name in fields if type(last.get(name)) is int and last[name] >= 0
        }

    def start(self) -> None:
        self._started_at = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="bemtevi-engine", daemon=True)
        self._thread.start()

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread is None:
            raise RuntimeError("Motor ainda não iniciado.")
        self._thread.join(timeout)
        return not self._thread.is_alive()

    @staticmethod
    def _kill_proc(p: subprocess.Popen) -> None:
        """Kill the engine process AND its children (npm .CMD shim, opencode.exe, MCP bridge)."""
        try:
            from .core.proctree import kill_tree, own_popup_pid

            # Keep the popup alive even when its MCP bridge spawned it as a child of the engine tree.
            kill_tree(int(p.pid), protect={own_popup_pid()})
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
        except Exception:
            pass

    def stop(self) -> None:
        self._cancelled.set()
        p = self.proc
        if p is not None:
            self._kill_proc(p)

    def _emit(self, ev: dict[str, Any]) -> None:
        try:
            self.on_event(ev)
        except Exception:
            pass

    def _client_authorized(self) -> bool:
        if not self.require_client_consent:
            return True
        from .core.consent import client_consent
        from .mcp_clients import CodexStreamParser

        client = "codex" if isinstance(self.parser, CodexStreamParser) else "claude-code"
        if client_consent(client):
            return True
        self._emit({"type": "error", "text": "Consentimento do cliente MCP revogado."})
        self._emit({"type": "exit", "code": -1, "cancelled": False, "session_id": None, "tail": []})
        return False

    def _run(self) -> None:
        if not self._client_authorized():
            return
        warm = self.env_extra.get("BEMTEVI_CODEX_WARM", os.getenv("BEMTEVI_CODEX_WARM"))
        if self.prompt_stdin is not None and warm == "1":
            from .codex_warm import try_run

            result = try_run(self)
            if result is not None or self._cancelled.is_set():
                self._emit({"type": "exit", "code": result if result is not None else -1,
                            "cancelled": self._cancelled.is_set(), "session_id": None, "tail": []})
                return
        if not self._client_authorized():
            return
        tail: list[str] = []
        code = -1
        work = None
        cold_codex = False
        try:
            if self.prompt_stdin is not None:
                from .mcp_clients import CodexStreamParser, client_environment

                work = tempfile.TemporaryDirectory(prefix="bemtevi-client-", ignore_cleanup_errors=True)
                env = client_environment()
                cold_codex = isinstance(self.parser, CodexStreamParser)
            else:
                env = dict(os.environ)
            env.setdefault("NO_COLOR", "1")
            if self.env_extra:
                env.update({str(k): str(v) for k, v in self.env_extra.items()})
            popen_kw: dict[str, Any] = {}
            if sys.platform == "win32":
                popen_kw["creationflags"] = _CREATE_NO_WINDOW
            else:
                popen_kw["start_new_session"] = True
            self.proc = subprocess.Popen(
                self.cmd,
                cwd=work.name if work else self.cwd if self.cwd and os.path.isdir(self.cwd) else None,
                stdin=subprocess.PIPE if self.prompt_stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                **popen_kw,
            )
            if cold_codex:
                self._codex_mark("cold_process_s")
            if self._cancelled.is_set():
                # stop() ran between spawn and proc publication: kill right away.
                self._kill_proc(self.proc)
            elif self.prompt_stdin is not None:
                assert self.proc.stdin is not None
                with self.proc.stdin:
                    try:
                        self.proc.stdin.write(self.prompt_stdin)
                    except BrokenPipeError:
                        pass
                if cold_codex:
                    self._codex_mark("cold_prompt_s")
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                if self._cancelled.is_set():
                    break
                s = line.strip()
                if self.prompt_stdin is None and s and not s.startswith("{"):
                    tail.append(s)
                    tail = tail[-6:]
                for ev in self.parser.feed(line):
                    if cold_codex and ev.get("type") == "tool" and ev.get("status") == "in_progress":
                        self._codex_mark("first_tool_s")
                        if ev.get("name") == "bemtevi_act":
                            self._codex_mark("first_act_s")
                    self._emit(ev)
            code = self.proc.wait()
        except FileNotFoundError as exc:
            self._emit({"type": "error", "text": f"executável não encontrado: {exc}"})
        except Exception as exc:
            if self.proc is not None and self.proc.poll() is None:
                self._kill_proc(self.proc)
            self._emit({"type": "error", "text": f"falha ao rodar motor: {type(exc).__name__}: {exc}"})
        finally:
            if work:
                work.cleanup()
        self._emit(
            {
                "type": "exit",
                "code": code,
                "cancelled": self._cancelled.is_set(),
                "session_id": getattr(self.parser, "session_id", None),
                "tail": tail[-2:],
            }
        )
