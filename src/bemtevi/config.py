"""Configuration, paths and model/provider presets for bemtevi."""

from __future__ import annotations

import copy
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

APP_NAME = "bemtevi"
OPENAI_MODEL = "gpt-6.1-terra"
CLAUDE_MODEL = "claude-sonnet-5-6"
CLIENT_MODELS = {"codex": ("codex", "codex_model", OPENAI_MODEL), "claude-code": ("claude", "claude_model", "sonnet")}

DEFAULT_DENY_APPS = [
    "keepass*",
    "keepassxc*",
    "1password*",
    "bitwarden*",
    "dashlane*",
    "lastpass*",
    "enpass*",
    "protonpass*",
    "roboform*",
    "login *",
    "logonui*",
    "consent.exe",
]

DEFAULT_RISKY_WORDS = [
    "enviar", "send", "postar", "publicar", "publish", "tweetar", "tweet",
    "excluir", "delete", "apagar", "remover", "erase", "deletar", "encaminhar", "responder",
    "pagar", "pay", "pagamento", "comprar", "buy", "checkout", "finalizar compra", "place order",
    "transferir", "transfer", "confirmar compra", "confirm purchase", "confirmar envio",
    "excluir permanentemente", "permanentemente", "permanently",
    "formatar", "format", "uninstall", "desinstalar",
    "desligar", "shutdown", "reiniciar", "restart", "resetar", "reset",
    "trocar senha", "change password", "redefinir senha",
    "sair da conta", "sign out", "log out", "bloquear", "block",
    "denunciar", "report", "encerrar", "finalizar", "concluir", "submit",
    "confirmar", "confirm", "concordo", "aceito", "i agree", "accept",
    "allow", "permitir", "sempre permitir", "confiar", "trust", "run anyway", "executar assim mesmo",
]

DEFAULT_RISKY_KEYS = [
    "alt+f4", "ctrl+w", "ctrl+shift+w", "win+l", "win+r", "win+x", "ctrl+shift+esc",
    "shift+delete", "ctrl+enter", "ctrl+shift+enter", "alt+s",
]

DEFAULT_OPEN_DENY = [
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "wscript", "cscript",
    "mshta", "mshta.exe", "regedit", "regedt32", "taskkill", "diskpart", "format", "bcdedit",
    "vssadmin", "schtasks", "msiexec", "rundll32", "regsvr32", "certutil", "bitsadmin", "wmic",
    "bash", "wsl", "wt",
]

DEFAULT_SHELL_PATTERNS = [
    r"rm\s+-[a-z]*r[a-z]*f?[a-z]*\s+[/~]", r"rm\s+-[a-z]*f[a-z]*r[a-z]*\s+[/~]",
    r"remove-item\b[^\n]*-recurse", r"\bdel\s+/[sq]\b", r"\bformat\s+[a-z]:",
    r"cipher\s+/w", r"vssadmin\s+delete", r"\breg\s+delete\b", r"\btakeown\b",
    r"\bicacls\b[^\n]*/grant", r"curl\b[^\n]*\|\s*(ba)?sh", r"wget\b[^\n]*\|\s*(ba)?sh",
    r"\biwr\b[^\n]*\|\s*iex", r"\binvoke-expression\b", r"-encodedcommand\b",
    r"set-executionpolicy\b", r"\bdiskpart\b", r"\bbcdedit\b", r"\bschtasks\b[^\n]*/create",
    r"\bnet\s+user\b[^\n]*/add", r"\bsudo\s+rm\b", r"shutdown\s+/[sr]",
]

DEFAULT_SECRET_PATTERNS = [
    r"sk-[A-Za-z0-9_\-]{20,}", r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}",
    r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"xox[baprs]-[A-Za-z0-9\-]{10,}",
    r"AIza[0-9A-Za-z_\-]{30,}", r"ya29\.[0-9A-Za-z_\-]{20,}",
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}",
]

DEFAULTS: dict[str, Any] = {
    "roles": {
        "planner": "opencode-go:deepseek-v4.1-flash",
        "decider": "local",
        "stt": "local:faster-whisper:small",
        "pointer": "off",
    },
    "planner": {
        "reasoning_effort": "",
        "max_turns": 12,
        "max_lines_per_turn": 14,
        "max_tokens": 1200,
        "timeout_s": 90,
        "temperature": None,
        "reactive": True,
        "change_threshold": 0.03,
        "motion_strip": True,
        "motion_strip_tile_w": 360,
    },
    "stream": {
        "enabled": True,
        "backend": "auto",
        "fps": 15.0,
        "ring_s": 2.0,
        "motion_threshold": 0.01,
        "quiet_s": 0.8,
        # A local, exact window binding must also opt into MCP prefetch.
        "mcp_continuous": True,
        "mcp_fps": 8.0,
    },
    "overlay": {
        "cursor": "auto",
        "cursor_ms": 160,
        "cursor_ttl_s": 1.2,
        "cursor_label": "bemtevi",
        "presence": "off",
        "annotations": "off",
    },
    "meta": {"schema": 16},
    "speed": {"profile": "fast"},
    "history": {"retention_days": 30, "flagged_retention_days": 90},
    "providers": {
        "opencode_go": {
            "base_url": "https://opencode.ai/inference/go/openai/v1",
            "models_url": "https://opencode.ai/inference/go/v1/models",
            "api_key_env": "OPENCODE_API_KEY",
        },
        "ollama": {"base_url": "http://127.0.0.1:11434/v1"},
        "lmstudio": {"base_url": "http://127.0.0.1:1234/v1"},
        "vllm": {"base_url": "http://127.0.0.1:8000/v1"},
        "openai_compatible": {"base_url": "", "api_key_env": "OPENAI_COMPATIBLE_API_KEY"},
        "openai": {"base_url": "https://api.openai.com/v1", "api_key_env": "OPENAI_API_KEY", "api_mode": "responses"},
        "anthropic": {"base_url": "https://api.anthropic.com/v1", "api_key_env": "ANTHROPIC_API_KEY",
                      "version": "2026-10-21"},
        "openrouter": {"base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY"},
        "deepseek": {"base_url": "https://api.deepseek.com/v1", "api_key_env": "DEEPSEEK_API_KEY"},
        "gemini": {"base_url": "https://generativelanguage.googleapis.com", "api_key_env": "GEMINI_API_KEY"},
        "qwen": {"base_url": "https://dashscope-intl.aliyuncs.com", "api_key_env": "DASHSCOPE_API_KEY"},
    },
    "safety": {
        "mode": "review",
        "require_visual_verification": False,
        "private": False,
        "confirm_timeout_s": 45,
        "smooth_mouse_ms": 190,
        "type_interval_ms": 12,
        "deny_apps": list(DEFAULT_DENY_APPS),
        "risky_words": list(DEFAULT_RISKY_WORDS),
        "risky_keys": list(DEFAULT_RISKY_KEYS),
        "open_deny": list(DEFAULT_OPEN_DENY),
        "shell_patterns": list(DEFAULT_SHELL_PATTERNS),
        "secret_patterns": list(DEFAULT_SECRET_PATTERNS),
        "send_text_min_chars": 25,
        "terminal_apps": [
            "cmd.exe", "powershell.exe", "pwsh.exe", "wt.exe", "windowsterminal.exe", "conhost.exe",
            "bash.exe", "wsl.exe", "mintty.exe", "putty.exe", "terminus.exe", "alacritty.exe",
        ],
        "max_actions": 60,
        "max_runtime_s": 600,
        "repeat_click_limit": 3,
        "takeover_pause": True,
        "takeover_move_px": 6,
        "takeover_on_mouse": None,
        "input_scope": "monitor",
        "human_quiet_ms": 250,
        "human_guard_max_wait_ms": 800,
    },
    "capture": {"max_width": 1280, "quality": 72, "cursor": True, "max_elements": 120},
    "voice": {
        "hotkey": "ctrl+alt+space",
        "language": "pt",
        "target": "dive",
        "speak_replies": False,
        "tts_voice": "",
        "sample_rate": 16000,
        "max_record_s": 30,
        "always_listen": True,
        "overlay": True,
        "listen_hotkey": "ctrl+shift+space",
        "followup_s": 8,
        "partial_commands": True,
        "speech_rms": 0.014,
        "barge_in": True,
        "barge_in_rms": 0.035,
        "early_start": True,
    },
    "hud": {"enabled": True, "remote_popup": True, "mcp_visible": False},
    "desktop": {
        "workspace": "",
        "workspace_input": "auto",
        "blender_executable": "",
        "allow_legacy_global_touch": False,
        "isolated_input_session": 0,
        "isolated_session_target": "",
        "own_cursor": True,
        "background": False,
        "background_fallback": False,
        "monitor_isolation": True,
        "monitor_isolation_ttl_s": 120,
        "background_typing": True,
        "focus_restore": True,
        "own_cursor_fallback": "never",
    },
    "ui": {"theme": "midnight", "language": "pt"},
    "console": {"store_frames": False, "max_frames": 120, "frame_width": 640},
    "popup": {
        "engine": "dive",
        "hotkey": "ctrl+alt+b",
        "cwd": "",
        "opencode_agent": "",
        "opencode_model": "",
        "caption_width": 460,
        "caption_max_lines": 4,
        "caption_font_px": 15,
        "caption_autofit": True,
        "caption_cps": 100,
        "caption_catchup_cps": 1400,
        "caption_top": 74,
        "caption_dwell_s": 0.0,
        "opencode_mode_bemtevi": True,
        "opencode_pure": True,
        "opencode_variant": "low",
        "opencode_context_slim": True,
        "opencode_context_keep_tools": 2,
        "opencode_context_old_chars": 700,
        "opencode_preobserve": True,
        "opencode_continue_latest": False,
        "hermes_toolsets": "bemtevi",
        "hermes_profile": "",
        "hermes_continue_latest": False,
        "harness_compact": True,
        "claude_model": "",
        "codex_model": OPENAI_MODEL,
        "width": 440,
        "height": 580,
        "bar_width": 460,
        "bar_height": 462,
        "speak": True,
        "start_expanded": False,
        "compact_style": "bar",
        "mini": True,
        "mini_width": 420,
        "mini_height": 88,
        "tray": True,
        "orb_anchor": "bottom-right",
        "autostart": True,
    },
}


def _base_dir() -> Path:
    env = os.environ.get("BEMTEVI_HOME")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / APP_NAME
    return Path.home() / ".config" / APP_NAME


def _data_root() -> Path:
    env = os.environ.get("BEMTEVI_HOME")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


def config_dir() -> Path:
    d = _base_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_dir() -> Path:
    d = _data_root()
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return config_dir() / "config.toml"


def runs_dir() -> Path:
    d = data_dir() / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    d = data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_env_file(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from <config_dir>/.env without overriding real env vars."""
    p = path or (config_dir() / ".env")
    if not p.exists():
        return
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if v is None:
        return '""'
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{s}"'


def dumps_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []

    def emit(prefix: list[str], table: dict[str, Any]) -> None:
        scalars = {k: v for k, v in table.items() if not isinstance(v, dict)}
        tables = {k: v for k, v in table.items() if isinstance(v, dict)}
        if prefix:
            lines.append("")
            lines.append("[" + ".".join(prefix) + "]")
        for k, v in scalars.items():
            if v is None:
                continue  # TOML has no null: omit unset options instead of writing ""
            lines.append(f"{k} = {_toml_value(v)}")
        for k, sub in tables.items():
            emit(prefix + [k], sub)

    emit([], data)
    return "\n".join(lines).strip() + "\n"


def _migrate_legacy_config(data: dict[str, Any]) -> None:
    """Bring old persisted configs forward without touching explicit custom choices.

    v0.12 -> v0.13 (schema 13):
    - overlay.presence "auto" -> "off" (the orb now lives inside the movable mini chat)
    - overlay.cursor_ttl_s 4.0 -> 1.2 (cursor fades sooner)
    - popup.mini false -> true (mini chat is the default; the big bar stays one click away)
    v0.13 -> v0.14 (schema 14):
    - popup.mini_height <= 100 -> 90 (orb badge 40 + tiny chat pill 46; caption hangs below the window)
      popup.mini_width is now the maximum width the tiny pill grows to while typing.
    v0.13.1 -> v0.13.2 (schema 15):
    - popup.mini_height 90 -> 88 (slimmer chat pill 40 px + 8 px gap under the orb badge: 40 + 8 + 40).
    v0.13.2 -> v0.14.0 (schema 16):
    - popup.caption_cps 85 -> 100 and popup.caption_catchup_cps 620 -> 1400 (answers show up sooner).
    """
    meta = data.get("meta")
    try:
        schema = int(meta.get("schema", 0) or 0) if isinstance(meta, dict) else 0
    except Exception:
        schema = 0
    if schema < 13:
        ov = data.get("overlay")
        if isinstance(ov, dict):
            if str(ov.get("presence", "")).strip().lower() == "auto":
                ov["presence"] = "off"
            try:
                if float(ov.get("cursor_ttl_s", 0) or 0) == 4.0:
                    ov["cursor_ttl_s"] = 1.2
            except Exception:
                pass
        pp = data.get("popup")
        if isinstance(pp, dict) and pp.get("mini") is False:
            pp["mini"] = True
    if schema < 14:
        pp = data.get("popup")
        if isinstance(pp, dict):
            try:
                if int(pp.get("mini_height", 0) or 0) <= 100:
                    pp["mini_height"] = 90
            except Exception:
                pass
    if schema < 15:
        pp = data.get("popup")
        if isinstance(pp, dict):
            try:
                if int(pp.get("mini_height", 0) or 0) <= 90:
                    pp["mini_height"] = 88
            except Exception:
                pass
    if schema < 16:
        pp = data.get("popup")
        if isinstance(pp, dict):
            try:
                if int(pp.get("caption_cps", 0) or 0) == 85:
                    pp["caption_cps"] = 100
                if int(pp.get("caption_catchup_cps", 0) or 0) == 620:
                    pp["caption_catchup_cps"] = 1400
            except Exception:
                pass
    meta_out = data.get("meta")
    if isinstance(meta_out, dict):
        meta_out["schema"] = 16
    else:
        data["meta"] = {"schema": 16}


class Config:
    """Merged, dotted-path accessible configuration."""

    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None):
        self.path = path or config_path()
        self.data = _deep_merge(DEFAULTS, data or {})
        # Migrate the retired engine without changing other provider or window settings.
        self.data.pop("realtime", None)
        if self.get("popup.engine") == "live":
            self.set("popup.engine", "dive")

    @classmethod
    def load(cls) -> Config:
        load_env_file()
        p = config_path()
        data: dict[str, Any] = {}
        if p.exists():
            try:
                data = tomllib.loads(p.read_text(encoding="utf-8"))
            except Exception as e:  # corrupt config should not brick the CLI
                print(f"[bemtevi] aviso: config inválido em {p}: {e}", file=sys.stderr)
                data = {}
        meta = data.get("meta") if isinstance(data, dict) else None
        try:
            schema = int(meta.get("schema", 0) or 0) if isinstance(meta, dict) else 0
        except Exception:
            schema = 0
        if isinstance(data, dict) and data and schema < 16:
            _migrate_legacy_config(data)
        return cls(data, p)

    def get(self, path: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, path: str, value: Any) -> None:
        parts = path.split(".")
        cur = self.data
        for part in parts[:-1]:
            nxt = cur.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                cur[part] = nxt
            cur = nxt
        cur[parts[-1]] = value

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(dumps_toml(self.data), encoding="utf-8")
        return self.path

    def role(self, name: str) -> str:
        return str(self.get(f"roles.{name}", "") or "")

    def provider_cfg(self, provider_id: str) -> dict[str, Any]:
        key = provider_id.replace("-", "_")
        return dict(self.get(f"providers.{key}", {}) or {})


# Native OpenAI Responses and Anthropic Messages coexist with compatible Chat Completions servers.
PROVIDER_IDS = ["opencode-go", "ollama", "lmstudio", "vllm", "openai-compatible", "openai", "anthropic", "openrouter", "deepseek", "fake"]

PROVIDER_ALIASES = {
    "go": "opencode-go",
    "opencode": "opencode-go",
    "opencode_go": "opencode-go",
    "openai_compatible": "openai-compatible",
    "lm-studio": "lmstudio",
    "demo": "fake",
    "claude": "anthropic",
}


def normalize_provider_id(pid: str) -> str:
    p = (pid or "").strip().lower()
    return PROVIDER_ALIASES.get(p, p)


def split_spec(spec: str) -> tuple[str, str]:
    """'opencode-go:deepseek-v4.1-flash' -> ('opencode-go', 'deepseek-v4.1-flash')."""
    s = (spec or "").strip()
    if ":" not in s:
        raise ValueError(f"especificação de modelo inválida (use provedor:modelo): {spec!r}")
    pid, model = s.split(":", 1)
    pid = normalize_provider_id(pid)
    if pid not in PROVIDER_IDS:
        raise ValueError(f"provedor desconhecido: {pid!r} (disponíveis: {', '.join(PROVIDER_IDS)})")
    model = model.strip()
    if not model:
        raise ValueError(f"modelo vazio em {spec!r}")
    return pid, model


def active_model(cfg: Config) -> str:
    engine = cfg.get("popup.engine")
    if engine in CLIENT_MODELS:
        _, key, default = CLIENT_MODELS[engine]
        return f"{engine}:{cfg.get('popup.' + key) or default}"
    return cfg.role("planner")


def select_model(cfg: Config, spec: str, *, switch_engine: bool = True) -> str:
    """Select a signed-in client or a Dive planner without conflating their credentials."""
    pid, _, model = spec.strip().partition(":")
    if not model.strip() or model.startswith("-") or model.lower().startswith(("sk-", "bearer ")):
        raise ValueError("Informe um nome de modelo válido. Chaves pertencem apenas ao campo de API.")
    if pid in CLIENT_MODELS:
        cfg.set(f"popup.{CLIENT_MODELS[pid][1]}", model.strip())
        if switch_engine:
            cfg.set("popup.engine", pid)
    else:
        pid, model = split_spec(spec)
        cfg.set("roles.planner", f"{pid}:{model}")
        if switch_engine:
            cfg.set("popup.engine", "dive")
    return f"{pid}:{model.strip()}"
