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
    return Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser()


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
    """Markdown template for the OpenCode `/bemtevi` command (opens the floating pill + enters bemtevi mode)."""
    cmd, _ = mcp_command()
    cmd_str = f'"{cmd}"' if " " in cmd else cmd
    return f"""---
description: Modo bemtevi — abre o popup flutuante e opera o desktop com segurança
---
!`{cmd_str} popup --show --quiet`

[MODO BEMTEVI ATIVADO] O popup flutuante do bemtevi foi aberto na sua tela. A partir de agora, carregue a skill `bemtevi` e siga-a para qualquer pedido que envolva operar o computador:
- Use as ferramentas `bemtevi_observe`, `bemtevi_act` e `bemtevi_run_task` (MCP `bemtevi`) em vez de tentar adivinhar a tela. O `bemtevi_act` já devolve uma observação nova — não chame `observe` de novo sem motivo.
- O bemtevi escreve na sua tela: a pílula mostra o status e `callout #N "frase curta"` (ou `callout X Y "frase"`) desenha balões verdes numerados com seta apontando para os elementos; use 1–3 callouts curtos para explicar o que está fazendo ou o que encontrou.
- Ações de risco (enviar, excluir, pagar, confirmar…) mostram um pill de confirmação para o humano na tela (Enter = sim, Esc = não). Nunca tente burlar a política.
- Se o pedido do usuário abaixo vier vazio, apenas confirme em uma frase que o modo bemtevi está ativo e pergunte o que ele quer fazer.

Pedido do usuário: $ARGUMENTS
"""


def opencode_guide_command_text() -> str:
    """Markdown template for the OpenCode `/bemtevi-guia` command: opens the pill, guide mode writes callouts only."""
    cmd, _ = mcp_command()
    cmd_str = f'"{cmd}"' if " " in cmd else cmd
    return f"""---
description: Modo guia do bemtevi — só escreve balões na tela (não clica nem digita)
---
!`{cmd_str} popup --show --quiet`

[MODO GUIA DO BEMTEVI] O popup flutuante do bemtevi foi aberto na sua tela. Siga este procedimento à risca:
1. Chame `bemtevi_observe` para ver a tela e os elementos `#N` da janela em foco.
2. Chame `bemtevi_act` com `mode="guide"` e 1 a 3 linhas `callout #N "frase curta"` (ou `callout X Y "frase"`), apontando e explicando o que o usuário pediu. O modo `guide` só permite anotações (`callout`, `point`, `circle`, `highlight`, `clear`, `say`): click, type, press, drag, scroll e open são bloqueados pela política. O `bemtevi_act` já devolve uma observação nova.
3. Se o pedido envolver mais elementos, repita observe/act se precisar; depois responda em texto com um resumo curto do que foi apontado.
Se o pedido do usuário abaixo estiver vazio, explique em 2 ou 3 callouts os elementos mais importantes da janela em foco.

Pedido do usuário: $ARGUMENTS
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


def _enable_hermes_plugin(home: Path) -> str:
    exe = None if os.environ.get("BEMTEVI_NO_CLI_ENABLE") else shutil.which("hermes")
    if not exe:
        return "plugin /bemtevi-popup instalado; rode `hermes plugins enable bemtevi-popup` se ainda não aparecer"
    try:
        env = dict(os.environ)
        env["HERMES_HOME"] = str(home)
        proc = subprocess.run(
            [exe, "plugins", "enable", "bemtevi-popup"], capture_output=True, text=True, timeout=45,
            encoding="utf-8", errors="replace", env=env, creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        if proc.returncode == 0:
            return "plugin /bemtevi-popup instalado e habilitado no Hermes (novas conversas já enxergam o comando)"
        return "plugin /bemtevi-popup instalado; rode `hermes plugins enable bemtevi-popup` se ainda não aparecer"
    except Exception:
        return "plugin /bemtevi-popup instalado; rode `hermes plugins enable bemtevi-popup` se ainda não aparecer"


def _write_hermes_plugin(home: Path) -> Path:
    pdir = home / "plugins" / "bemtevi-popup"
    pdir.mkdir(parents=True, exist_ok=True)
    for name, content in hermes_plugin_files().items():
        (pdir / name).write_text(content, encoding="utf-8")
    return pdir


def setup_hermes(*, write: bool = False) -> dict[str, Any]:
    home = hermes_home()
    skill_path = _write_skill(home / "skills" / "desktop" / "bemtevi")
    plugin_dir = _write_hermes_plugin(home)
    cfg_path = home / "config.yaml"
    snippet = hermes_snippet()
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
    plugin_note = _enable_hermes_plugin(home) if write else (
        "plugin /bemtevi-popup instalado; rode `hermes plugins enable bemtevi-popup` (ou use --write) e abra uma nova conversa"
    )
    return {
        "skill": str(skill_path), "config": str(cfg_path), "snippet": snippet, "wrote_config": wrote_config,
        "note": note, "plugin": str(plugin_dir), "plugin_note": plugin_note,
    }


# ---------------------------------------------------------------------------
# OpenCode
# ---------------------------------------------------------------------------

def setup_opencode(*, write: bool = False, project_dir: str | None = None) -> dict[str, Any]:
    if project_dir:
        base = Path(project_dir).expanduser().resolve()
        skill_path = _write_skill(base / ".opencode" / "skills" / "bemtevi")
    else:
        base = opencode_config_dir()
        skill_path = _write_skill(base / "skills" / "bemtevi")
    # `/bemtevi` slash command (new style commands/ + legacy command/) — enters bemtevi mode in the chat.
    command_dirs = [base / ".opencode" / "commands", base / ".opencode" / "command"] if project_dir else [base / "commands", base / "command"]
    command_path = command_dirs[0] / "bemtevi.md"
    try:
        text_cmd = opencode_command_text()
        guide_cmd = opencode_guide_command_text()
        for d in command_dirs:
            d.mkdir(parents=True, exist_ok=True)
            (d / "bemtevi.md").write_text(text_cmd, encoding="utf-8")
            (d / "bemtevi-guia.md").write_text(guide_cmd, encoding="utf-8")
    except Exception:
        pass
    existing = _find_opencode_file(base, ("opencode.jsonc", "opencode.json"))
    cfg_path = existing or (base / "opencode.json")
    snippet = opencode_snippet()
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
        "note": note, "command": str(command_path),
    }


# ---------------------------------------------------------------------------
# Claude Code / Codex / Cursor
# ---------------------------------------------------------------------------

def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()


def claude_config_file() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_JSON")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".claude.json"


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()


def cursor_dir() -> Path:
    return Path(os.environ.get("CURSOR_CONFIG_DIR", "~/.cursor")).expanduser()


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
    """Add `mcpServers.bemtevi` to a JSON config (Claude Code `~/.claude.json`, Cursor `mcp.json`)."""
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


def _toml_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def codex_mcp_block() -> str:
    cmd, args = mcp_command()
    args_toml = ", ".join(_toml_str(a) for a in args)
    return f"[mcp_servers.bemtevi]\ncommand = {_toml_str(cmd)}\nargs = [{args_toml}]\n"


def _merge_codex_toml(original: str) -> tuple[str | None, str]:
    """Insert/replace `[mcp_servers.bemtevi]` in ~/.codex/config.toml, preserving the rest."""
    block = codex_mcp_block()
    lines = original.splitlines()
    header_idx = None
    for i, ln in enumerate(lines):
        if ln.strip() == "[mcp_servers.bemtevi]":
            header_idx = i
            break
    if header_idx is not None:
        end = len(lines)
        for j in range(header_idx + 1, len(lines)):
            if lines[j].strip().startswith("["):
                end = j
                break
        new_lines = lines[:header_idx] + block.rstrip("\n").splitlines() + lines[end:]
        new_text = "\n".join(new_lines).rstrip() + "\n"
        note = "mcp_servers.bemtevi atualizado no config.toml"
    else:
        new_text = (original.rstrip() + "\n\n" if original.strip() else "") + block
        note = "mcp_servers.bemtevi adicionado ao config.toml"
    try:
        import tomllib

        parsed = tomllib.loads(new_text)
        if "bemtevi" not in (parsed.get("mcp_servers") or {}):
            return None, "validação do TOML falhou; nada alterado"
    except Exception as exc:
        return None, f"o TOML resultante não seria válido ({exc}); nada alterado"
    return new_text, note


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


def setup_codex(*, write: bool = False) -> dict[str, Any]:
    """Install skill (~/.agents/skills), prompts and MCP entry for Codex CLI (~/.codex/config.toml)."""
    chome = codex_home()
    skill_path = _write_skill(Path.home() / ".agents" / "skills" / "bemtevi")
    commands = _write_agent_commands([chome / "prompts"])
    cfg_path = chome / "config.toml"
    wrote = False
    note = f"cole o bloco abaixo em {cfg_path} (ou rode com --write)"
    if write:
        try:
            original = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
            new_text, msg = _merge_codex_toml(original)
            if new_text is not None:
                if cfg_path.exists() and original:
                    backup = cfg_path.with_name(cfg_path.name + ".bak")
                    backup.write_text(original, encoding="utf-8")
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(new_text, encoding="utf-8")
                wrote = True
                note = msg + (f" (backup em {cfg_path.name}.bak)" if cfg_path.with_name(cfg_path.name + ".bak").exists() else "")
            else:
                note = msg
        except Exception as exc:
            note = f"não consegui escrever {cfg_path} ({exc}); adicione manualmente"
    return {
        "skill": str(skill_path), "commands": commands, "config": str(cfg_path), "snippet": codex_mcp_block(),
        "wrote_config": wrote, "note": note,
    }


def setup_cursor(*, write: bool = False) -> dict[str, Any]:
    """Install skill, commands and MCP entry for Cursor (~/.cursor/skills, commands and mcp.json)."""
    udir = cursor_dir()
    skill_path = _write_skill(udir / "skills" / "bemtevi")
    commands = _write_agent_commands([udir / "commands"])
    cfg_path = udir / "mcp.json"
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


def _codex_cfg_has_bemtevi(path: Path) -> bool:
    try:
        import tomllib

        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return "bemtevi" in (data.get("mcp_servers") or {})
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
    h_cfg = h / "config.yaml"
    h_cfg_ok = False
    if h_cfg.exists():
        try:
            import yaml

            data = yaml.safe_load(h_cfg.read_text(encoding="utf-8")) or {}
            h_cfg_ok = isinstance(data.get("mcp_servers"), dict) and "bemtevi" in data["mcp_servers"]
        except Exception:
            pass
    gdir = opencode_config_dir()
    gskill = gdir / "skills" / "bemtevi" / "SKILL.md"
    gcfg = _find_opencode_file(gdir, ("opencode.jsonc", "opencode.json"))
    lskill = Path.cwd() / ".opencode" / "skills" / "bemtevi" / "SKILL.md"
    lcfg = _find_opencode_file(Path.cwd(), ("opencode.jsonc", "opencode.json"))
    oc_cfg_ok = bool((gcfg and _oc_cfg_has_bemtevi(gcfg)) or (lcfg and _oc_cfg_has_bemtevi(lcfg)))
    oc_cmd = any(
        (d / "bemtevi.md").exists()
        for d in (gdir / "commands", gdir / "command", Path.cwd() / ".opencode" / "commands", Path.cwd() / ".opencode" / "command")
    )
    cdir = claude_dir()
    chome = codex_home()
    udir = cursor_dir()
    return {
        "hermes_skill": h_skill.exists(),
        "hermes_config": h_cfg_ok,
        "hermes_plugin": (h / "plugins" / "bemtevi-popup" / "__init__.py").exists(),
        "opencode_skill": gskill.exists() or lskill.exists(),
        "opencode_config": oc_cfg_ok,
        "opencode_command": oc_cmd,
        "claude_skill": (cdir / "skills" / "bemtevi" / "SKILL.md").exists(),
        "claude_config": _json_mcp_has_bemtevi(claude_config_file()),
        "claude_command": (cdir / "commands" / "bemtevi.md").exists(),
        "codex_skill": (Path.home() / ".agents" / "skills" / "bemtevi" / "SKILL.md").exists(),
        "codex_config": _codex_cfg_has_bemtevi(chome / "config.toml"),
        "codex_command": (chome / "prompts" / "bemtevi.md").exists(),
        "cursor_skill": (udir / "skills" / "bemtevi" / "SKILL.md").exists(),
        "cursor_config": _json_mcp_has_bemtevi(udir / "mcp.json"),
        "cursor_command": (udir / "commands" / "bemtevi.md").exists(),
    }


__all__ = [
    "skill_text", "mcp_command", "hermes_snippet", "opencode_snippet", "opencode_server_entry",
    "setup_hermes", "setup_opencode", "setup_claude_code", "setup_codex", "setup_cursor",
    "integration_status", "parse_jsonc", "strip_jsonc", "Config",
]
