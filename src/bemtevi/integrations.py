"""Hermes Agent and OpenCode integration: skill install + MCP config snippets/writers (YAML/JSONC aware)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import Config  # re-exported for convenience

# ---------------------------------------------------------------------------
# resources / snippets
# ---------------------------------------------------------------------------

def skill_text() -> str:
    """Canonical SKILL.md text: repo tap path first, then wheel resource."""
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "skills" / "bemtevi" / "SKILL.md",  # src/bemtevi/integrations.py -> repo root
        here.parent / "resources" / "SKILL.md",  # wheel force-include
    ]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    return "# bemtevi\n\n(SKILL.md não encontrado nesta instalação)"


def mcp_command() -> tuple[str, list[str]]:
    """Console command that starts the MCP server.

    Prefers the stable `uv tool` install (~/.local/bin/bemtevi) so generated configs keep working even
    when setup was run from a source checkout's virtualenv (whose path may move).
    """
    local = Path.home() / ".local" / "bin" / ("bemtevi.exe" if sys.platform == "win32" else "bemtevi")
    if local.exists():
        return str(local), ["mcp"]
    exe = shutil.which("bemtevi")
    if exe:
        return exe, ["mcp"]
    return sys.executable, ["-m", "bemtevi", "mcp"]


def hermes_home() -> Path:
    """Hermes profile home: explicit HERMES_HOME, else the active Hermes Desktop profile (e.g. operator)."""
    raw = str(os.environ.get("HERMES_HOME", "") or "").strip()
    if raw:
        p = Path(raw).expanduser()
        try:
            from .core.hermes_profile import detect_hermes_home, hermes_default_root

            # HERMES_HOME pointing at the profiles root (not a concrete profile) → follow the active profile.
            try:
                is_root = os.path.normcase(str(p.resolve())) == os.path.normcase(str(hermes_default_root().resolve()))
            except Exception:
                is_root = False
            if is_root and not (p / "config.yaml").is_file():
                home, _name = detect_hermes_home(None)
                if home:
                    return Path(home)
        except Exception:
            pass
        return p
    try:
        from .core.hermes_profile import detect_hermes_home

        home, _name = detect_hermes_home(None)
        if home:
            return Path(home)
    except Exception:
        pass
    return Path("~/.hermes").expanduser()


def opencode_config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "opencode"


def hermes_block(indent: str = "  ") -> str:
    cmd, args = mcp_command()
    args_yaml = "[" + ", ".join(json.dumps(a) for a in args) + "]"
    return (
        f"{indent}bemtevi:\n"
        f"{indent}  command: {json.dumps(cmd)}\n"
        f"{indent}  args: {args_yaml}\n"
        f"{indent}  timeout: 120\n"
    )


def hermes_snippet() -> str:
    return "mcp_servers:\n" + hermes_block("  ")


def opencode_server_entry(*, flat: bool = False) -> dict[str, Any]:
    cmd, args = mcp_command()
    entry: dict[str, Any] = {"type": "local", "command": [cmd, *args]}
    if flat:
        entry["enabled"] = True
    return entry


def opencode_snippet() -> str:
    return json.dumps(
        {"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"bemtevi": opencode_server_entry()}}},
        indent=2,
        ensure_ascii=False,
    )


def opencode_command_text() -> str:
    """Markdown template for the OpenCode `/bemtevi` command: enters bemtevi mode in this chat (no shell block)."""
    return """---
description: Modo bemtevi — usa as ferramentas MCP do bemtevi para operar o desktop com segurança
---

[MODO BEMTEVI ATIVADO] A partir de agora, carregue a skill `bemtevi` e siga-a para qualquer pedido que envolva operar o computador:
- Use as ferramentas `bemtevi_observe`, `bemtevi_act` e `bemtevi_run_task` (MCP `bemtevi`) em vez de tentar adivinhar a tela. O `bemtevi_act` já devolve uma observação nova — não chame `observe` de novo sem motivo.
- O bemtevi escreve na sua tela: a barra flutuante mostra o status e `callout #N "frase curta"` (ou `callout X Y "frase"`) desenha balões escuros arredondados com selo numerado âmbar e seta apontando para os elementos; use 1–3 callouts curtos para explicar o que está fazendo ou o que encontrou.
- Ações de risco (enviar, excluir, pagar, confirmar…) mostram um pill de confirmação para o humano na tela (Enter = sim, Esc = não). Nunca tente burlar a política.
- Se o usuário pedir para mostrar o app flutuante, chame `bemtevi_popup` com `action="show"`.
- Se o pedido do usuário abaixo vier vazio, apenas confirme em uma frase que o modo bemtevi está ativo e pergunte o que ele quer fazer.

Pedido do usuário: $ARGUMENTS
"""


def opencode_guide_command_text() -> str:
    """Markdown template for the OpenCode `/bemtevi-guia` command: guide mode writes callouts only (no shell block)."""
    return """---
description: Modo guia do bemtevi — só escreve balões na tela (não clica nem digita)
---

[MODO GUIA DO BEMTEVI] Siga este procedimento à risca:
1. Chame `bemtevi_observe` para ver a tela e os elementos `#N` da janela em foco.
2. Chame `bemtevi_act` com `mode="guide"` e 1 a 3 linhas `callout #N "frase curta"` (ou `callout X Y "frase"`), apontando e explicando o que o usuário pediu. O modo `guide` só permite anotações (`callout`, `point`, `circle`, `highlight`, `clear`, `say`): click, type, press, drag, scroll e open são bloqueados pela política. O `bemtevi_act` já devolve uma observação nova.
3. Se o pedido envolver mais elementos, repita observe/act se precisar; depois responda em texto com um resumo curto do que foi apontado.
Se o pedido do usuário abaixo estiver vazio, explique em 2 ou 3 callouts os elementos mais importantes da janela em foco.

Pedido do usuário: $ARGUMENTS
"""


def opencode_app_command_text() -> str:
    """Markdown template for `/bemtevi-app`: asks the model to render the bemtevi MCP App button in Desktop."""
    return """---
description: Botão do bemtevi no Desktop (MCP App) — abre a barra flutuante
---

[BOTÃO DO BEMTEVI] Chame agora a ferramenta MCP `bemtevi_app` (sem argumentos) para exibir o cartão/botão do bemtevi nesta conversa do OpenCode Desktop (MCP Apps). Depois responda em uma frase curta confirmando que o botão está disponível e que ele abre a barra flutuante do bemtevi. Se houver um pedido em $ARGUMENTS, use-o como contexto.
"""


def hermes_plugin_files() -> dict[str, str]:
    """Files of the tiny Hermes plugin that adds the /bemtevi-popup slash command."""
    manifest = (
        "name: bemtevi-popup\n"
        "version: 0.1.0\n"
        "description: Slash command /bemtevi-popup that opens the bemtevi floating popup chat\n"
    )
    init = '''"""Hermes plugin: /bemtevi-popup opens (or hides) the bemtevi floating chat popup."""

from __future__ import annotations

import shutil
import subprocess
import sys


def _open_popup(raw_args: str = "") -> str:
    args = ["popup", "--hide", "--quiet"] if "hide" in (raw_args or "").lower().split() else ["popup", "--show", "--quiet"]
    exe = shutil.which("bemtevi")
    cmd = [exe, *args] if exe else [sys.executable, "-m", "bemtevi", *args]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace",
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[-1] if out else "bemtevi: popup alternado"
    except Exception as exc:
        return f"bemtevi: não consegui abrir o popup ({exc})"


def register(ctx):
    ctx.register_command(
        "bemtevi-popup",
        handler=_open_popup,
        description="Abre o popup de chat do bemtevi (modo bemtevi) — use: /bemtevi-popup [hide]",
        args_hint="[hide]",
        busy_policy="dispatch",
    )
'''
    return {"plugin.yaml": manifest, "__init__.py": init}


def _write_skill(dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    p = dest_dir / "SKILL.md"
    p.write_text(skill_text(), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# JSONC helpers (comments + trailing commas, text-preserving insertion)
# ---------------------------------------------------------------------------

def strip_jsonc(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse_jsonc(text: str) -> Any:
    return json.loads(strip_jsonc(text))


def _skip_ws_comments(text: str, i: int) -> int:
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            break
    return i


def find_matching_brace(text: str, open_idx: int) -> int:
    """Given text[open_idx] in '{[' return the index of its matching closing bracket (-1 if none)."""
    depth = 0
    i, n = open_idx, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def find_matching_open(text: str, close_idx: int) -> int:
    """Forward scan with a bracket stack: index of the bracket matching text[close_idx] (-1 if none)."""
    stack: list[int] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if c in "{[":
            stack.append(i)
        elif c in "}]":
            if stack:
                opened = stack.pop()
                if i == close_idx:
                    return opened
        i += 1
    return -1


def _line_indent(text: str, idx: int) -> str:
    start = text.rfind("\n", 0, idx) + 1
    m = re.match(r"[ \t]*", text[start:idx])
    return m.group(0) if m else ""


def _insert_into_object(text: str, member: str, close_idx: int) -> str | None:
    """Insert `member` (e.g. '"bemtevi": {...}') as the last member of the object closing at close_idx."""
    open_idx = find_matching_open(text, close_idx)
    if open_idx < 0:
        return None
    inner = _skip_ws_comments(text, open_idx + 1)
    has_content = inner < close_idx
    line_start = text.rfind("\n", 0, close_idx) + 1
    closing_on_own_line = text[line_start:close_idx].strip() == ""
    if closing_on_own_line:
        base_indent = _line_indent(text, close_idx)
        child_indent = base_indent + "  "
        before = text[:line_start].rstrip()
        if before.endswith(","):
            before = before[:-1].rstrip()
        if has_content:
            return before + ",\n" + child_indent + member + "\n" + base_indent + "}" + text[close_idx + 1 :]
        return before + "\n" + child_indent + member + "\n" + base_indent + "}" + text[close_idx + 1 :]
    before = text[:close_idx].rstrip()
    sep = "" if before.endswith("{") else ", "
    return before + sep + member + " " + text[close_idx:]


def _find_key_object(text: str, key: str, start: int = 0, end: int | None = None) -> tuple[int, int] | None:
    region = text[start:end] if end else text[start:]
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\{', region)
    if not m:
        return None
    open_idx = start + m.end() - 1
    close_idx = find_matching_brace(text, open_idx)
    if close_idx < 0:
        return None
    return (open_idx, close_idx)


def _root_close(text: str) -> tuple[int, int] | None:
    open_idx = _skip_ws_comments(text, 0)
    if open_idx >= len(text) or text[open_idx] != "{":
        return None
    close_idx = find_matching_brace(text, open_idx)
    if close_idx < 0:
        return None
    return (open_idx, close_idx)


def _merge_opencode_text(text: str, entry_flat: dict[str, Any], entry_nested: dict[str, Any]) -> tuple[str | None, str]:
    """Insert the bemtevi MCP server into JSON/JSONC text, following the file's existing schema style."""
    try:
        data = parse_jsonc(text)
    except Exception as exc:
        return None, f"config do OpenCode não é JSON/JSONC válido ({exc}); adicione manualmente"
    if not isinstance(data, dict):
        return None, "config do OpenCode não é um objeto JSON; adicione manualmente"
    mcp = data.get("mcp")
    # V2 style: mcp.servers.<name>
    if isinstance(mcp, dict) and isinstance(mcp.get("servers"), dict) and not any(
        isinstance(v, dict) and v.get("type") for k, v in mcp.items() if k != "servers"
    ):
        if "bemtevi" in mcp["servers"]:
            return None, "config já tem mcp.servers.bemtevi; nada alterado"
        rng = _find_key_object(text, "servers")
        if not rng:
            return None, "não localizei o bloco mcp.servers no texto; adicione manualmente"
        new_text = _insert_into_object(text, '"bemtevi": ' + json.dumps(entry_nested, ensure_ascii=False), rng[1])
        return (new_text, "mcp.servers") if new_text else (None, "não consegui inserir em mcp.servers")
    # Legacy/flat style (OpenCode 1.19.x): mcp.<name>
    if isinstance(mcp, dict) and all(isinstance(v, dict) for v in mcp.values()):
        if "bemtevi" in mcp:
            return None, "config já tem mcp.bemtevi; nada alterado"
        rng = _find_key_object(text, "mcp")
        if not rng:
            return None, "não localizei o bloco mcp no texto; adicione manualmente"
        new_text = _insert_into_object(text, '"bemtevi": ' + json.dumps(entry_flat, ensure_ascii=False), rng[1])
        return (new_text, "mcp") if new_text else (None, "não consegui inserir em mcp")
    if mcp is not None:
        return None, "chave mcp em formato inesperado; adicione manualmente"
    # No mcp key yet -> add a new nested block before the root closing brace.
    root = _root_close(text)
    if not root:
        return None, "não localizei o objeto raiz do JSON; adicione manualmente"
    member = (
        '"mcp": {\n'
        '    "servers": {\n'
        '      "bemtevi": ' + json.dumps(entry_nested, ensure_ascii=False) + "\n"
        "    }\n"
        "  }"
    )
    new_text = _insert_into_object(text, member, root[1])
    return (new_text, "mcp.servers") if new_text else (None, "não consegui inserir o bloco mcp")


def _find_opencode_file(base: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        p = base / name
        if p.exists():
            return p
    return None


# ---------------------------------------------------------------------------
# Hermes
# ---------------------------------------------------------------------------

def _merge_hermes_yaml(text: str) -> tuple[str | None, str]:
    import yaml

    try:
        data = yaml.safe_load(text) or {}
    except Exception as exc:
        return None, f"config.yaml atual não é YAML válido ({exc}); edite manualmente"
    if not isinstance(data, dict):
        return None, "config.yaml inesperado; edite manualmente"
    servers = data.get("mcp_servers")
    if isinstance(servers, dict) and "bemtevi" in servers:
        return None, "config.yaml já tem mcp_servers.bemtevi; nada alterado"
    block = hermes_block("  ")
    if servers is None:
        new_text = text.rstrip() + "\n\nmcp_servers:\n" + block
    elif isinstance(servers, dict):
        m = re.search(r"(?m)^mcp_servers:\s*(#.*)?\r?\n", text)
        if not m:
            return None, "mcp_servers está em formato inline; adicione a entrada bemtevi manualmente"
        new_text = text[: m.end()] + block + text[m.end() :]
    else:
        return None, "mcp_servers em formato inesperado; adicione manualmente"
    try:
        parsed = yaml.safe_load(new_text)
        if not isinstance(parsed.get("mcp_servers"), dict) or "bemtevi" not in parsed["mcp_servers"]:
            return None, "validação do YAML falhou; nada alterado"
    except Exception as exc:
        return None, f"o YAML resultante não seria válido ({exc}); nada alterado"
    return new_text, "ok"


def _hermes_plugin_enabled_in_config(text: str, name: str = "bemtevi") -> bool:
    """Line-based check whether `plugins.enabled` in Hermes' config.yaml already lists `name`."""
    lines = text.splitlines()
    in_plugins = in_enabled = False
    plugins_indent = enabled_indent = 0
    item_re = re.compile(r"^[ 	]*-[ 	]*['\"]?" + re.escape(name) + r"['\"]?[ 	]*(#.*)?$")
    for raw in lines:
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" 	"))
        if in_plugins and indent <= plugins_indent and stripped and not stripped.startswith("#"):
            in_plugins = in_enabled = False
        if not in_plugins:
            if re.match(r"^plugins:\s*(#.*)?$", raw):
                in_plugins = True
                plugins_indent = indent
                in_enabled = False
            continue
        if in_enabled:
            if stripped and not stripped.startswith("#") and indent <= enabled_indent:
                in_enabled = False
            elif item_re.match(raw):
                return True
        if not in_enabled and re.match(r"^[ 	]+enabled:\s*(#.*)?$", raw):
            in_enabled = True
            enabled_indent = indent
    return False


def _enable_hermes_plugin(home: Path, name: str = "bemtevi") -> str:
    try:
        cfg_text = (home / "config.yaml").read_text(encoding="utf-8")
    except Exception:
        cfg_text = ""
    if (home / "plugins" / name).is_dir() and _hermes_plugin_enabled_in_config(cfg_text, name):
        # Already installed by a previous save/setup: skip the slow `hermes plugins enable` CLI (~10 s).
        return f"plugin {name} já instalado e habilitado no Hermes"
    exe = None if os.environ.get("BEMTEVI_NO_CLI_ENABLE") else shutil.which("hermes")
    if not exe:
        return f"plugin {name} instalado; rode `hermes plugins enable {name}` se ainda não aparecer"
    try:
        env = dict(os.environ)
        env["HERMES_HOME"] = str(home)
        proc = subprocess.run(
            [exe, "plugins", "enable", name], capture_output=True, text=True, timeout=45,
            encoding="utf-8", errors="replace", env=env, creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        if proc.returncode == 0:
            return f"plugin {name} instalado e habilitado no Hermes (novas conversas já usam)"
        return f"plugin {name} instalado; rode `hermes plugins enable {name}` se ainda não aparecer"
    except Exception:
        return f"plugin {name} instalado; rode `hermes plugins enable {name}` se ainda não aparecer"


def _write_hermes_plugin(home: Path) -> Path:
    pdir = home / "plugins" / "bemtevi-popup"
    pdir.mkdir(parents=True, exist_ok=True)
    for name, content in hermes_plugin_files().items():
        (pdir / name).write_text(content, encoding="utf-8")
    return pdir


# ---------------------------------------------------------------------------
# Native plugins (bundled in the wheel under resources/plugins/<app>/bemtevi/)
# ---------------------------------------------------------------------------

def native_plugin_source(app: str) -> Path:
    """Folder with the native plugin shipped for Hermes (`hermes`) or OpenCode (`opencode`)."""
    return Path(__file__).resolve().parent / "resources" / "plugins" / app / "bemtevi"


def gui_launch_command() -> dict[str, Any]:
    """Command the GUI plugin spawns to open the bemtevi app (prefers the GUI-subsystem launcher)."""
    local = Path.home() / ".local" / "bin"
    base = ("bemtevi.exe" if sys.platform == "win32" else "bemtevi")
    gui = ("bemteviw.exe" if sys.platform == "win32" else "bemteviw")
    for cand in (local / gui, local / base):
        if cand.exists():
            return {"program": str(cand), "args": []}
    exe = shutil.which(gui) or shutil.which("bemtevi")
    if exe:
        return {"program": exe, "args": []}
    return {"program": sys.executable, "args": ["-m", "bemtevi"]}


def install_native_plugin(app: str, dest: Path) -> Path:
    src = native_plugin_source(app)
    if not src.is_dir():
        raise FileNotFoundError(f"plugin nativo ausente no pacote: {src}")
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
    if app == "opencode":
        init_path = dest / "gui" / "init.js"
        if init_path.exists():
            try:
                text = init_path.read_text(encoding="utf-8")
                cmd = gui_launch_command()
                text = text.replace("__BEMTEVI_CMD_JSON__", json.dumps(cmd, ensure_ascii=False))
                init_path.write_text(text, encoding="utf-8")
            except Exception:
                pass
    return dest


def _remove_hermes_mcp_entry(text: str) -> tuple[str | None, str]:
    """Remove the `bemtevi` child of `mcp_servers:` from a YAML config (line-based; keeps the rest)."""
    lines = text.splitlines(keepends=True)
    mcp_idx = None
    for i, ln in enumerate(lines):
        if re.match(r"^mcp_servers:\s*(#.*)?\r?\n?$", ln):
            mcp_idx = i
            break
    if mcp_idx is None:
        return None, "config.yaml sem bloco mcp_servers; nada a migrar"
    block_end = len(lines)
    for j in range(mcp_idx + 1, len(lines)):
        raw = lines[j].rstrip("\r\n")
        if not raw.strip():
            continue
        if not raw.startswith((" ", "\t")):
            block_end = j
            break
    child_idx = None
    child_indent = 0
    for j in range(mcp_idx + 1, block_end):
        m = re.match(r"^([ \t]+)bemtevi:\s*(#.*)?\r?\n?$", lines[j])
        if m:
            child_idx = j
            child_indent = len(m.group(1))
            break
    if child_idx is None:
        return None, "config.yaml sem mcp_servers.bemtevi; nada a migrar"
    last = child_idx
    for j in range(child_idx + 1, block_end):
        raw = lines[j].rstrip("\r\n")
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        if indent > child_indent:
            last = j
        else:
            break
    new_lines = lines[:child_idx] + lines[last + 1 :]
    # Drop an mcp_servers header that became empty.
    for i, ln in enumerate(new_lines):
        if re.match(r"^mcp_servers:\s*(#.*)?\r?\n?$", ln):
            has_child = False
            for j in range(i + 1, len(new_lines)):
                raw = new_lines[j].rstrip("\r\n")
                if not raw.strip() or raw.lstrip().startswith("#"):
                    continue
                if not raw.startswith((" ", "\t")):
                    break
                has_child = True
                break
            if not has_child:
                del new_lines[i]
            break
    return "".join(new_lines), "entrada mcp_servers.bemtevi removida do config.yaml (o plugin nativo não usa MCP)"


def _drop_hermes_enabled_plugin(text: str, name: str = "bemtevi-popup") -> tuple[str, bool]:
    """Remove a legacy plugin name from `plugins.enabled` in Hermes' `config.yaml` (line-based)."""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    in_plugins = False
    in_enabled = False
    plugins_indent = 0
    enabled_indent = 0
    removed = False
    item_re = re.compile(
        r"^[ \t]*-[ \t]*['\"]?" + re.escape(name) + r"['\"]?[ \t]*(#.*)?\r?\n?$"
    )
    for ln in lines:
        raw = ln.rstrip("\r\n")
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" \t"))
        if in_plugins and indent <= plugins_indent and stripped and not stripped.startswith("#"):
            in_plugins = False
            in_enabled = False
        if not in_plugins:
            if re.match(r"^plugins:\s*(#.*)?$", raw):
                in_plugins = True
                plugins_indent = indent
                in_enabled = False
            out.append(ln)
            continue
        if in_enabled:
            if stripped and not stripped.startswith("#") and indent <= enabled_indent:
                in_enabled = False
            elif item_re.match(ln):
                removed = True
                continue
        if not in_enabled and re.match(r"^[ \t]+enabled:\s*(#.*)?$", raw):
            in_enabled = True
            enabled_indent = indent
        out.append(ln)
    return "".join(out), removed


def setup_hermes(*, write: bool = False, mcp: bool = False) -> dict[str, Any]:
    home = hermes_home()
    skill_path = _write_skill(home / "skills" / "desktop" / "bemtevi")
    cfg_path = home / "config.yaml"
    snippet = hermes_snippet()

    if mcp:
        # Legacy MCP mode: tiny /bemtevi-popup plugin + mcp_servers.bemtevi block in config.yaml.
        plugin_dir = _write_hermes_plugin(home)
        wrote_config = False
        note = "cole o trecho abaixo em ~/.hermes/config.yaml (ou rode com --write)"
        if write:
            try:
                if cfg_path.exists():
                    original = cfg_path.read_text(encoding="utf-8")
                    new_text, msg = _merge_hermes_yaml(original)
                    if new_text is not None:
                        backup = cfg_path.with_suffix(".yaml.bak")
                        backup.write_text(original, encoding="utf-8")
                        cfg_path.write_text(new_text, encoding="utf-8")
                        wrote_config = True
                        note = f"entrada bemtevi adicionada a {cfg_path} (backup em {backup.name})"
                    else:
                        note = msg
                else:
                    cfg_path.parent.mkdir(parents=True, exist_ok=True)
                    cfg_path.write_text(snippet, encoding="utf-8")
                    wrote_config = True
                    note = f"config.yaml criado em {cfg_path}"
            except Exception as exc:
                note = f"não consegui escrever config.yaml ({exc}); adicione manualmente"
        plugin_note = _enable_hermes_plugin(home, "bemtevi-popup") if write else (
            "plugin /bemtevi-popup instalado; rode `hermes plugins enable bemtevi-popup` (ou use --write)"
        )
        return {
            "skill": str(skill_path), "config": str(cfg_path), "snippet": snippet, "wrote_config": wrote_config,
            "note": note, "plugin": str(plugin_dir), "plugin_note": plugin_note, "native": False, "mcp": True,
        }

    # Native plugin mode (default): Hermes ganha as ferramentas bemtevi_* no registro nativo (toolset bemtevi).
    plugin_dir = install_native_plugin("hermes", home / "plugins" / "bemtevi")
    legacy = home / "plugins" / "bemtevi-popup"
    if legacy.exists():
        shutil.rmtree(legacy, ignore_errors=True)
    # Hermes Desktop button: copy desktop/plugin.js into <root>/desktop-plugins/bemtevi/ and the profile copy.
    desktop_dest: list[str] = []
    try:
        dsrc = plugin_dir / "desktop" / "plugin.js"
        if dsrc.exists():
            root = home.parent.parent if home.parent.name.lower() == "profiles" else home
            targets = [root / "desktop-plugins" / "bemtevi", home / "desktop-plugins" / "bemtevi"]
            seen: set[str] = set()
            for tgt in targets:
                key = str(tgt.resolve()) if tgt.exists() else str(tgt)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    tgt.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dsrc, tgt / "plugin.js")
                    desktop_dest.append(str(tgt / "plugin.js"))
                except Exception:
                    pass
    except Exception:
        pass
    wrote_config = False
    note = "plugin nativo instalado; rode `bemtevi setup hermes --write` para habilitar e remover o MCP antigo"
    if write:
        try:
            if cfg_path.exists():
                original = cfg_path.read_text(encoding="utf-8")
                mcp_text, msg = _remove_hermes_mcp_entry(original)
                notes: list[str] = []
                candidate = original
                if mcp_text is not None and mcp_text != original:
                    candidate = mcp_text
                    notes.append(msg)
                cleaned, stale = _drop_hermes_enabled_plugin(candidate, "bemtevi-popup")
                if stale:
                    candidate = cleaned
                    notes.append("plugin legado bemtevi-popup removido de plugins.enabled")
                if candidate != original:
                    backup = cfg_path.with_suffix(".yaml.bak")
                    backup.write_text(original, encoding="utf-8")
                    cfg_path.write_text(candidate, encoding="utf-8")
                    wrote_config = True
                    note = "; ".join(notes) or msg
                else:
                    note = msg
            else:
                note = "config.yaml não existe; o plugin nativo não precisa de mcp_servers (nada a migrar)"
        except Exception as exc:
            note = f"não consegui migrar config.yaml ({exc}); remova a entrada mcp_servers.bemtevi manualmente"
    plugin_note = _enable_hermes_plugin(home, "bemtevi") if write else (
        "plugin nativo instalado; rode `hermes plugins enable bemtevi` (ou use --write) e abra uma nova conversa"
    )
    return {
        "skill": str(skill_path), "config": str(cfg_path), "snippet": "", "wrote_config": wrote_config,
        "note": note, "plugin": str(plugin_dir), "plugin_note": plugin_note, "native": True, "mcp": False,
        "desktop": desktop_dest,
    }


# ---------------------------------------------------------------------------
# OpenCode
# ---------------------------------------------------------------------------

def _value_end(text: str, pos: int) -> int:
    """End index of the JSON value starting at/after `pos` (objects/arrays/strings/primitives)."""
    i = pos
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    if i >= len(text):
        return i
    ch = text[i]
    if ch == "{":
        close = find_matching_brace(text, i)
        return close + 1 if close >= 0 else i + 1
    if ch == "[":
        depth = 0
        in_str = False
        esc = False
        j = i
        while j < len(text):
            c = text[j]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "/" and j + 1 < len(text) and text[j + 1] == "/":
                nl = text.find("\n", j)
                j = nl if nl >= 0 else len(text)
                continue
            elif c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return i + 1
    if ch == '"':
        j = i + 1
        esc = False
        while j < len(text):
            c = text[j]
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                return j + 1
            j += 1
        return len(text)
    j = i
    while j < len(text) and text[j] not in ",}]\r\n":
        j += 1
    return j


def _remove_member_from_object(text: str, open_idx: int, close_idx: int, key: str) -> tuple[str | None, str]:
    region = text[open_idx + 1 : close_idx]
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*', region)
    if not m:
        return None, f"{key} não encontrado no objeto"
    ks = open_idx + 1 + m.start()
    vs = open_idx + 1 + m.end()
    ve = _value_end(text, vs)
    before = ks - 1
    while before > open_idx and text[before] in " \t\r\n":
        before -= 1
    if text[before] == ",":
        start, end = before, ve
    else:
        after = ve
        while after < close_idx and text[after] in " \t\r\n":
            after += 1
        if after < close_idx and text[after] == ",":
            end = after + 1
            while end < close_idx and text[end] in " \t":
                end += 1
        else:
            end = ve
        start = ks
    return text[:start] + text[end:], "ok"


def remove_opencode_mcp_entry(text: str) -> tuple[str | None, str]:
    """Remove mcp.bemtevi (flat 1.19.x) or mcp.servers.bemtevi (V2 docs) from JSONC, preserving comments."""
    cur = text
    changed = False
    loc = _find_key_object(cur, "mcp")
    if loc is None:
        return None, "sem bloco mcp; nada a migrar"
    o, c = loc
    srv = _find_key_object(cur, "servers", o + 1, c)
    if srv is not None and re.search(r'"bemtevi"\s*:', cur[srv[0] : srv[1]]):
        nt, msg = _remove_member_from_object(cur, srv[0], srv[1], "bemtevi")
        if nt is None:
            return None, msg
        cur = nt
        changed = True
        loc = _find_key_object(cur, "mcp")
        if loc is None:
            return (cur if changed else None), "ok"
        o, c = loc
    if re.search(r'"bemtevi"\s*:', cur[o:c]):
        nt, msg = _remove_member_from_object(cur, o, c, "bemtevi")
        if nt is None:
            return None, msg
        cur = nt
        changed = True
    if not changed:
        return None, "sem mcp.bemtevi; nada a migrar"
    try:
        parse_jsonc(cur)
    except Exception as exc:
        return None, f"remoção não validou o JSONC ({exc}); remova mcp.bemtevi manualmente"
    return cur, "entrada MCP bemtevi removida do opencode.json(c) (o plugin nativo cuida das ferramentas)"


def setup_opencode(*, write: bool = False, project_dir: str | None = None, mcp: bool = False) -> dict[str, Any]:
    if project_dir:
        base = Path(project_dir).expanduser().resolve()
        skill_path = _write_skill(base / ".opencode" / "skills" / "bemtevi")
        config_base = base / ".opencode"
    else:
        base = opencode_config_dir()
        config_base = base
        skill_path = _write_skill(base / "skills" / "bemtevi")
    # `/bemtevi` slash commands (new style commands/ + legacy command/) — enter bemtevi/guide mode in this chat.
    command_dirs = (
        [base / ".opencode" / "commands", base / ".opencode" / "command"]
        if project_dir
        else [base / "commands", base / "command"]
    )
    command_path = command_dirs[0] / "bemtevi.md"
    if mcp:
        # Legacy MCP mode keeps the markdown slash commands (/bemtevi, /bemtevi-guia, /bemtevi-app).
        try:
            text_cmd = opencode_command_text()
            guide_cmd = opencode_guide_command_text()
            app_cmd = opencode_app_command_text()
            for d in command_dirs:
                d.mkdir(parents=True, exist_ok=True)
                (d / "bemtevi.md").write_text(text_cmd, encoding="utf-8")
                (d / "bemtevi-guia.md").write_text(guide_cmd, encoding="utf-8")
                (d / "bemtevi-app.md").write_text(app_cmd, encoding="utf-8")
        except Exception:
            pass
    else:
        # Native mode: open bemtevi from the button (composer pill + palette), not from "/" chat commands.
        for d in command_dirs:
            for name in ("bemtevi.md", "bemtevi-guia.md", "bemtevi-app.md"):
                try:
                    (d / name).unlink(missing_ok=True)
                except Exception:
                    pass

    existing = _find_opencode_file(base, ("opencode.jsonc", "opencode.json"))
    cfg_path = existing or (base / "opencode.json")
    snippet = opencode_snippet()
    if mcp:
        # Legacy MCP mode: mcp.<bemtevi> entry in opencode.json(c).
        wrote_config = False
        note = "junte o trecho abaixo no seu opencode.json(c) (chave mcp.servers.bemtevi, ou mcp.bemtevi em versões antigas)"
        if write:
            try:
                entry_nested = opencode_server_entry(flat=False)
                entry_flat = opencode_server_entry(flat=True)
                if cfg_path.exists():
                    original = cfg_path.read_text(encoding="utf-8")
                    new_text, msg = _merge_opencode_text(original, entry_flat, entry_nested)
                    if new_text is not None:
                        try:
                            parsed = parse_jsonc(new_text)
                            m = parsed.get("mcp", {})
                            found = (isinstance(m.get("servers"), dict) and "bemtevi" in m["servers"]) or (
                                "bemtevi" in m and isinstance(m.get("bemtevi"), dict)
                            )
                            if not found:
                                raise ValueError("bemtevi não encontrado após inserção")
                        except Exception as exc:
                            note = f"inserção em {cfg_path.name} não validou ({exc}); adicione manualmente"
                            new_text = None
                    if new_text is not None:
                        backup = cfg_path.with_suffix(cfg_path.suffix + ".bak")
                        backup.write_text(original, encoding="utf-8")
                        cfg_path.write_text(new_text, encoding="utf-8")
                        wrote_config = True
                        note = f"entrada bemtevi ({msg}) gravada em {cfg_path} (backup em {backup.name})"
                    else:
                        note = msg
                else:
                    cfg_path.parent.mkdir(parents=True, exist_ok=True)
                    cfg_path.write_text(snippet + "\n", encoding="utf-8")
                    wrote_config = True
                    note = f"{cfg_path.name} criado em {cfg_path}"
            except Exception as exc:
                note = f"não consegui escrever {cfg_path} ({exc}); adicione manualmente"
        return {
            "skill": str(skill_path), "config": str(cfg_path), "snippet": snippet, "wrote_config": wrote_config,
            "note": note, "command": str(command_path), "native": False, "mcp": True,
        }

    # Native plugin mode (default): ~/.config/opencode/plugins/bemtevi/ (or .opencode/plugins/bemtevi/ in a project).
    plugin_dir = install_native_plugin("opencode", config_base / "plugins" / "bemtevi")
    wrote_config = False
    note = "plugin nativo instalado; opencode.json(c) não precisa de entrada MCP do bemtevi"
    if write and cfg_path.exists():
        try:
            original = cfg_path.read_text(encoding="utf-8")
            new_text, msg = remove_opencode_mcp_entry(original)
            if new_text is not None and new_text != original:
                backup = cfg_path.with_suffix(cfg_path.suffix + ".bak")
                backup.write_text(original, encoding="utf-8")
                cfg_path.write_text(new_text, encoding="utf-8")
                wrote_config = True
                note = msg
            else:
                note = msg
        except Exception as exc:
            note = f"não consegui migrar {cfg_path.name} ({exc}); remova mcp.bemtevi manualmente"
    deps = config_base / "node_modules" / "@opencode-ai" / "plugin"
    dep_note = ""
    if not deps.exists():
        dep_note = (
            "dependência @opencode-ai/plugin não encontrada em "
            f"{config_base / 'node_modules'}; se o OpenCode CLI não carregar o plugin rode: "
            f'npm install --prefix "{config_base}" @opencode-ai/plugin zod'
        )
    return {
        "skill": str(skill_path), "config": str(cfg_path), "snippet": "", "wrote_config": wrote_config,
        "note": (note + (" · " + dep_note if dep_note else "")), "command": str(command_path),
        "plugin": str(plugin_dir), "native": True, "mcp": False,
    }


# ---------------------------------------------------------------------------
# Claude Code
# ---------------------------------------------------------------------------

def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()


def claude_config_file() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_JSON")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".claude.json"


def _mcp_server_entry() -> dict[str, Any]:
    cmd, args = mcp_command()
    return {"command": cmd, "args": list(args)}


def snippet_mcp_json() -> str:
    return json.dumps({"mcpServers": {"bemtevi": _mcp_server_entry()}}, indent=2, ensure_ascii=False)


def _write_agent_commands(dirs: list[Path], command_dirs: list[Path] | None = None) -> list[str]:
    """Write /bemtevi + /bemtevi-guia markdown command files (and optional legacy command dirs)."""
    texts = {"bemtevi.md": opencode_command_text(), "bemtevi-guia.md": opencode_guide_command_text()}
    written: list[str] = []
    for d in list(dirs) + list(command_dirs or []):
        try:
            d.mkdir(parents=True, exist_ok=True)
            for name, content in texts.items():
                p = d / name
                p.write_text(content, encoding="utf-8")
                if str(p) not in written:
                    written.append(str(p))
        except Exception:
            pass
    return written


def _merge_json_mcp_config(path: Path, *, write: bool) -> tuple[bool, str]:
    """Add `mcpServers.bemtevi` to Claude Code's `~/.claude.json`."""
    if not write:
        return False, f"adicione mcpServers.bemtevi em {path} (ou rode com --write)"
    entry = _mcp_server_entry()
    try:
        if path.exists():
            raw = path.read_text(encoding="utf-8")
            if raw.strip():
                try:
                    data = json.loads(raw)
                except Exception as exc:
                    return False, f"{path.name} não é JSON válido ({exc}); nada alterado — adicione manualmente"
            else:
                data = {}
            if not isinstance(data, dict):
                return False, f"{path.name} não contém um objeto JSON; nada alterado"
            servers = data.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                return False, f"{path.name}: mcpServers não é um objeto; nada alterado"
            if "bemtevi" in servers:
                return False, f"{path.name} já tem mcpServers.bemtevi; nada alterado"
            servers["bemtevi"] = entry
            backup = path.with_name(path.name + ".bak")
            backup.write_text(raw, encoding="utf-8")
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return True, f"entrada bemtevi gravada em {path} (backup em {backup.name})"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mcpServers": {"bemtevi": entry}}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return True, f"{path.name} criado em {path.parent} com mcpServers.bemtevi"
    except Exception as exc:
        return False, f"não consegui escrever {path} ({exc}); adicione manualmente"


def setup_claude_code(*, write: bool = False) -> dict[str, Any]:
    """Install skill, slash commands and MCP entry for Claude Code (~/.claude + ~/.claude.json)."""
    cdir = claude_dir()
    skill_path = _write_skill(cdir / "skills" / "bemtevi")
    commands = _write_agent_commands([cdir / "commands"])
    cfg_path = claude_config_file()
    wrote, note = _merge_json_mcp_config(cfg_path, write=write)
    return {
        "skill": str(skill_path), "commands": commands, "config": str(cfg_path), "snippet": snippet_mcp_json(),
        "wrote_config": wrote, "note": note,
    }


def _json_mcp_has_bemtevi(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(data, dict) and isinstance(data.get("mcpServers"), dict) and "bemtevi" in data["mcpServers"]
    except Exception:
        return False


def _oc_cfg_has_bemtevi(p: Path) -> bool:
    if not p.exists():
        return False
    try:
        d = parse_jsonc(p.read_text(encoding="utf-8"))
        m = d.get("mcp") if isinstance(d, dict) else None
        if not isinstance(m, dict):
            return False
        return "bemtevi" in m or (isinstance(m.get("servers"), dict) and "bemtevi" in m["servers"])
    except Exception:
        return False


def integration_status() -> dict[str, Any]:
    h = hermes_home()
    h_skill = h / "skills" / "desktop" / "bemtevi" / "SKILL.md"
    h_skill_ok = h_skill.exists()
    h_cfg = h / "config.yaml"
    h_cfg_ok = False
    h_cfg_text = ""
    if h_cfg.exists():
        try:
            h_cfg_text = h_cfg.read_text(encoding="utf-8")
        except Exception:
            h_cfg_text = ""
        try:
            import yaml

            data = yaml.safe_load(h_cfg_text) or {}
            h_cfg_ok = isinstance(data.get("mcp_servers"), dict) and "bemtevi" in data["mcp_servers"]
        except Exception:
            pass
    gdir = opencode_config_dir()
    gskill = gdir / "skills" / "bemtevi" / "SKILL.md"
    gskill_ok = gskill.exists()
    gcfg = _find_opencode_file(gdir, ("opencode.jsonc", "opencode.json"))
    lskill = Path.cwd() / ".opencode" / "skills" / "bemtevi" / "SKILL.md"
    lcfg = _find_opencode_file(Path.cwd(), ("opencode.jsonc", "opencode.json"))
    lskill_ok = lskill.exists()
    oc_cfg_ok = bool((gcfg and _oc_cfg_has_bemtevi(gcfg)) or (lcfg and _oc_cfg_has_bemtevi(lcfg)))
    oc_cmd = any(
        (d / "bemtevi.md").exists()
        for d in (gdir / "commands", gdir / "command", Path.cwd() / ".opencode" / "commands", Path.cwd() / ".opencode" / "command")
    )
    cdir = claude_dir()
    hermes_native = (h / "plugins" / "bemtevi" / "__init__.py").exists()
    hermes_enabled = bool(hermes_native and _hermes_plugin_enabled_in_config(h_cfg_text, "bemtevi"))
    oc_native = (gdir / "plugins" / "bemtevi" / "index.js").exists() or (
        Path.cwd() / ".opencode" / "plugins" / "bemtevi" / "index.js"
    ).exists()
    c_skill_ok = (cdir / "skills" / "bemtevi" / "SKILL.md").exists()
    c_cfg_ok = _json_mcp_has_bemtevi(claude_config_file())
    # Native plugins replaced the legacy MCP entries for OpenCode/Hermes: both installation styles count.
    hermes_ready = bool(h_skill_ok and (h_cfg_ok or (hermes_native and hermes_enabled)))
    opencode_ready = bool((gskill_ok or lskill_ok) and (oc_cfg_ok or oc_native))
    claude_ready = bool(c_skill_ok and c_cfg_ok)
    return {
        "hermes_skill": h_skill_ok,
        "hermes_config": h_cfg_ok,
        "hermes_native": hermes_native,
        "hermes_enabled": hermes_enabled,
        "hermes_ready": hermes_ready,
        "hermes_plugin": (h / "plugins" / "bemtevi-popup" / "__init__.py").exists() or hermes_native,
        "opencode_skill": gskill_ok or lskill_ok,
        "opencode_config": oc_cfg_ok,
        "opencode_native": oc_native,
        "opencode_ready": opencode_ready,
        "opencode_command": oc_cmd,
        "claude_skill": c_skill_ok,
        "claude_config": c_cfg_ok,
        "claude_ready": claude_ready,
        "claude_command": (cdir / "commands" / "bemtevi.md").exists(),
    }


__all__ = [
    "skill_text", "mcp_command", "hermes_snippet", "opencode_snippet", "opencode_server_entry",
    "native_plugin_source", "install_native_plugin", "remove_opencode_mcp_entry",
    "setup_hermes", "setup_opencode", "setup_claude_code",
    "integration_status", "parse_jsonc", "strip_jsonc", "Config",
]
