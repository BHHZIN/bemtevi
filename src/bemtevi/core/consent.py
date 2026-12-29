"""Consent before the first frame leaves the computer (per provider/host)."""

from __future__ import annotations

import json
import sys
from urllib.parse import urlparse

from ..config import config_dir, normalize_provider_id, split_spec


def _consent_file():
    return config_dir() / "consent.json"


def load_consents() -> dict:
    p = _consent_file()
    if not p.exists():
        return {"accepted": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("accepted", []), list):
            return data
    except Exception:
        pass
    return {"accepted": []}


def save_consents(data: dict) -> None:
    try:
        _consent_file().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def provider_host(spec: str, config=None) -> str:
    pid, _model = split_spec(spec)
    if pid == "fake":
        return "offline (demo)"
    base = ""
    if config is not None:
        base = str(config.provider_cfg(pid).get("base_url", "") or "")
    if not base:
        base = {
            "opencode-go": "https://opencode.ai",
            "ollama": "http://127.0.0.1:11434/v1",
            "lmstudio": "http://127.0.0.1:1234/v1",
            "vllm": "http://127.0.0.1:8000/v1",
            "openai": "https://api.openai.com/v1",
            "anthropic": "https://api.anthropic.com/v1",
            "openrouter": "https://openrouter.ai/api/v1",
            "deepseek": "https://api.deepseek.com/v1",
        }.get(pid, "")
    host = urlparse(base).netloc or base or pid
    return host


def ensure_consent(
    spec: str,
    *,
    config=None,
    what: list[str] | None = None,
    assume_yes: bool = False,
    interactive: bool | None = None,
    quiet: bool = False,
) -> bool:
    """Return True if this provider may receive screen frames/text for this session."""
    try:
        pid, model = split_spec(spec)
    except Exception:
        return False
    if pid == "fake":
        return True
    host = provider_host(spec, config)
    key = f"{pid}@{host}"
    data = load_consents()
    if key in data.get("accepted", []):
        return True
    if assume_yes:
        data.setdefault("accepted", []).append(key)
        save_consents(data)
        return True
    if interactive is None:
        interactive = sys.stdin.isatty()
    if not interactive:
        return False
    lines = [
        "",
        "[bemtevi] O que sai do seu computador enquanto a tarefa roda:",
    ]
    for item in what or [
        "capturas de tela (até uma por turno, incluindo a janela ativa)",
        "texto dos elementos de interface do app ativo (nunca valores de campos de senha)",
        "seu objetivo, histórico de ações e textos que você ditar",
    ]:
        lines.append(f"  - {item}")
    lines.append(f"  para: {pid} ({host}) — modelo {model}")
    lines.append("  O histórico local pode incluir o objetivo. Revogue com bemtevi consent --revoke.")
    lines.append("")
    print("\n".join(lines))
    if quiet:
        return False
    try:
        ans = input("Aceita e continua? [Enter = sim / n = não]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if ans in ("", "s", "sim", "y", "yes"):
        data.setdefault("accepted", []).append(key)
        save_consents(data)
        return True
    return False


def revoke_consents() -> None:
    save_consents({"accepted": []})


def client_consent(client: str, *, grant: bool = False) -> bool:
    """Permission for the signed-in MCP client is separate from any API key."""
    if client not in ("codex", "claude-code"):
        raise ValueError("cliente MCP desconhecido")
    data = load_consents()
    key = f"{client}@mcp"
    if key in data.get("accepted", []):
        return True
    if grant:
        data.setdefault("accepted", []).append(key)
        save_consents(data)
        return True
    return False


__all__ = ["ensure_consent", "revoke_consents",
           "load_consents", "provider_host", "normalize_provider_id"]
