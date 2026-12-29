"""First-run onboarding and Settings wizard (Tk): model/provider, safety, look and integrations."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from . import integrations as integ
from .config import (
    CLAUDE_MODEL,
    CLIENT_MODELS,
    OPENAI_MODEL,
    PROVIDER_IDS,
    Config,
    active_model,
    normalize_provider_id,
    select_model,
    split_spec,
)
from .core.consent import client_consent, ensure_consent, load_consents
from .core.policy import mode_from_str
from .core.secrets import load_secrets, save_secret
from .core.types import Mode
from .ui import LANGUAGES, THEMES, palette, rounded_window, set_language, tr
from .ui import tr3 as T

PRESETS: list[dict[str, Any]] = [
    {
        "id": "codex", "prefix": "codex", "title": "ChatGPT · Codex MCP",
        "models": [OPENAI_MODEL, "gpt-6.3-astra"], "model": OPENAI_MODEL, "env": "",
    },
    {
        "id": "claude-code", "prefix": "claude-code", "title": "Claude Code · MCP",
        "models": ["sonnet", "opus", "haiku"], "model": "sonnet", "env": "",
    },
    {
        "id": "openai", "prefix": "openai", "title": "OpenAI API",
        "models": [OPENAI_MODEL, "gpt-5.4-mini", "gpt-4.1"], "model": OPENAI_MODEL, "env": "OPENAI_API_KEY",
    },
    {
        "id": "anthropic", "prefix": "anthropic", "title": "Claude API · Anthropic",
        "models": [CLAUDE_MODEL, "claude-opus-5-6", "claude-haiku-5-5"], "model": CLAUDE_MODEL,
        "env": "ANTHROPIC_API_KEY",
    },
    {
        "id": "opencode-go", "prefix": "opencode-go", "title": "OpenCode Go",
        "subtitle": "DeepSeek / GLM / Qwen pelo OpenCode Go",
        "models": ["deepseek-v4.1-flash", "deepseek-v4.1-flash-fast", "glm-5.3-flash", "qwen3.8-flash"],
        "model": "deepseek-v4.1-flash", "env": "OPENCODE_API_KEY",
        "hint": "usa a mesma OPENCODE_API_KEY do OpenCode (cota mensal Go)",
    },
    {
        "id": "ollama", "prefix": "ollama", "title": "Ollama (local)",
        "subtitle": "Grátis, offline, roda na sua máquina",
        "models": ["qwen4", "qwen3-vl:8b", "llama3.2-vision:11b"],
        "model": "qwen4", "env": "",
        "hint": "precisa de `ollama serve` em 127.0.0.1:11434 (use um modelo com visão)",
    },
    {
        "id": "openrouter", "prefix": "openrouter", "title": "OpenRouter",
        "models": [], "model": "", "env": "OPENROUTER_API_KEY", "subtitle": "OPENROUTER_API_KEY",
    },
    {
        "id": "deepseek", "prefix": "deepseek", "title": "DeepSeek API",
        "models": [], "model": "", "env": "DEEPSEEK_API_KEY", "subtitle": "DEEPSEEK_API_KEY",
    },
    {
        "id": "lmstudio", "prefix": "lmstudio", "title": "LM Studio",
        "models": [], "model": "", "env": "", "subtitle": "LM Studio · local",
    },
    {
        "id": "vllm", "prefix": "vllm", "title": "vLLM",
        "models": [], "model": "", "env": "", "subtitle": "vLLM · local",
    },
    {
        "id": "openai-compatible", "prefix": "openai-compatible", "title": "OpenAI-compatible",
        "models": [], "model": "", "env": "OPENAI_COMPATIBLE_API_KEY",
    },
    {
        "id": "fake", "prefix": "fake", "title": "Demo offline",
        "subtitle": "Sem chave e sem rede — só para conhecer",
        "models": ["demo", "callout", "enviar"], "model": "demo", "env": "",
        "hint": "testa a interface e a trava de segurança sem gastar nada",
    },
]


INTEGRATION_TARGETS = ("opencode", "hermes", "claude-code")
INTEGRATION_LABELS = {
    "opencode": "OpenCode", "hermes": "Hermes Agent", "claude-code": "Claude Code",
}
INTEGRATION_BINS = {
    "opencode": ("opencode",), "hermes": ("hermes",), "claude-code": ("claude",),
}
INTEGRATION_STATUS_KEYS = {"opencode": "opencode", "hermes": "hermes", "claude-code": "claude"}
OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"
OLLAMA_TIMEOUT_S = 1.0  # short on purpose: onboarding must never hang on a dead local server

SAFETY_DESCRIPTIONS = {
    "review": "Recomendado: ações de risco pedem confirmação física (Enter/Esc, botão ou voz).",
    "auto": "Não pede confirmação para ações de risco (bloqueios duros continuam).",
    "dry-run": "Só planeja e mostra o que faria; nada é clicado ou digitado.",
    "guide": "Só aponta e explica na tela (balões/realces), nunca age.",
}
THEME_LABELS = {"midnight": "Midnight (escuro quente)", "aurora": "Aurora (verde/ciano)", "daylight": "Daylight (claro)"}
COMPACT_LABELS = {"bar": "Barra flutuante (estilo Skydive)", "orb": "Orbe no canto"}


def _preset_title(p: dict[str, Any]) -> str:
    return {
        "openai-compatible": T("Outros provedores", "Other providers", "Otros proveedores"),
        "fake": T("Demo offline", "Offline demo", "Demo offline"),
    }.get(str(p.get("id")), str(p.get("title", "")))


def _preset_subtitle(p: dict[str, Any]) -> str:
    return {
        "opencode-go": T("DeepSeek / GLM / Qwen pelo OpenCode Go", "DeepSeek / GLM / Qwen via OpenCode Go", "DeepSeek / GLM / Qwen por OpenCode Go"),
        "ollama": T("Grátis, offline, roda na sua máquina", "Free, offline, runs on your machine", "Gratis, offline, corre en tu máquina"),
        "openai": "Responses API · OPENAI_API_KEY",
        "anthropic": "Messages API · ANTHROPIC_API_KEY",
        "codex": T("Login do Codex CLI, sem chave de API", "Codex login, no API key", "Sesión de Codex, sin clave"),
        "claude-code": T("Login do Claude Code, sem chave de API", "Claude Code login, no API key", "Sesión de Claude Code, sin clave"),
        "openai-compatible": T("Endpoint configurado", "Configured endpoint", "Endpoint configurado"),
        "fake": T("Sem chave e sem rede — só para conhecer", "No key and no network — just to try it", "Sin clave y sin red — solo para conocer"),
    }.get(str(p.get("id")), str(p.get("subtitle", "")))


def _preset_hint(p: dict[str, Any]) -> str:
    return {
        "opencode-go": T("usa a mesma OPENCODE_API_KEY do OpenCode (cota mensal Go)", "uses the same OPENCODE_API_KEY as OpenCode (Go monthly quota)", "usa la misma OPENCODE_API_KEY de OpenCode (cuota mensual Go)"),
        "ollama": T("precisa de `ollama serve` em 127.0.0.1:11434 (use um modelo com visão)", "needs `ollama serve` at 127.0.0.1:11434 (use a vision model)", "necesita `ollama serve` en 127.0.0.1:11434 (usa un modelo con visión)"),
        "openai": T("API da OpenAI. Cobrança separada do ChatGPT.", "OpenAI API. Billed separately from ChatGPT.", "API de OpenAI. Facturación separada de ChatGPT."),
        "anthropic": T("API da Anthropic. Cobrança separada do Claude Code.", "Anthropic API. Billed separately from Claude Code.", "API de Anthropic. Facturación separada de Claude Code."),
        "codex": T("Use codex login. O modelo recebe a tela pelo MCP ao observar.", "Use codex login. The model receives the screen via MCP on observation.", "Usa codex login. El modelo recibe la pantalla por MCP al observar."),
        "claude-code": T("Use claude auth login. O modelo recebe a tela pelo MCP ao observar.", "Use claude auth login. The model receives the screen via MCP on observation.", "Usa claude auth login. El modelo recibe la pantalla por MCP al observar."),
        "openai-compatible": T("Use provedor:modelo ou configure providers.openai_compatible.base_url.", "Use provider:model or configure providers.openai_compatible.base_url.", "Usa proveedor:modelo o configura providers.openai_compatible.base_url."),
        "fake": T("testa a interface e a trava de segurança sem gastar nada", "tests the interface and the safety gate without spending anything", "prueba la interfaz y el freno de seguridad sin gastar nada"),
    }.get(str(p.get("id")), str(p.get("hint", "")))


def _safety_desc(mode: str) -> str:
    return {
        "review": T("Recomendado: ações de risco pedem confirmação física (Enter/Esc, botão ou voz).", "Recommended: risky actions ask for physical confirmation (Enter/Esc, button or voice).", "Recomendado: las acciones de riesgo piden confirmación física (Enter/Esc, botón o voz)."),
        "auto": T("Não pede confirmação para ações de risco (bloqueios duros continuam).", "Does not ask confirmation for risky actions (hard blocks still apply).", "No pide confirmación para acciones de riesgo (los bloqueos duros siguen)."),
        "dry-run": T("Só planeja e mostra o que faria; nada é clicado ou digitado.", "Only plans and shows what it would do; nothing is clicked or typed.", "Solo planifica y muestra lo que haría; nada se clica ni se escribe."),
        "guide": T("Só aponta e explica na tela (balões/realces), nunca age.", "Only points and explains on screen (callouts/highlights), never acts.", "Solo señala y explica en pantalla (globos/realces), nunca actúa."),
    }.get(str(mode), "")


def _theme_labels() -> dict[str, str]:
    return {name: name.title() for name in THEMES}


def _compact_labels() -> dict[str, str]:
    return {
        "bar": T("Barra flutuante", "Floating bar", "Barra flotante"),
        "orb": T("Orbe no canto", "Corner orb", "Orbe en la esquina"),
    }


def preset_for_spec(spec: str) -> dict[str, Any]:
    pid = normalize_provider_id(str(spec or "").split(":", 1)[0])
    for p in PRESETS:
        if p["id"] == pid or p["prefix"] == pid:
            return p
    return next(p for p in PRESETS if p["id"] == "openai-compatible")


def key_for_spec(cfg: Config, spec: str) -> str:
    pid = normalize_provider_id(spec.partition(":")[0])
    if pid in CLIENT_MODELS or pid == "fake":
        return ""
    return str(cfg.provider_cfg(pid).get("api_key_env") or "")


def _validate_key(pid: str, key: str) -> None:
    if ("\n" in key.strip() or "\r" in key.strip() or not key.isascii()
            or (pid == "openai" and key.strip().startswith("sk-ant-"))
            or (pid == "anthropic" and key.strip().startswith(("sk-proj-", "sk-svcacct-")))):
        raise ValueError("Confira se a chave pertence ao provedor selecionado.")


def check_api_key(cfg: Config, spec: str, key: str) -> tuple[bool, str]:
    """Verify credentials by listing models; never persist or send any screen data."""
    from .brain.providers.base import ProviderError
    from .brain.providers.registry import create_provider

    pid, model = split_spec(spec)
    host = f"https://api.{pid}.com/v1"
    if pid not in ("openai", "anthropic") or str(cfg.provider_cfg(pid).get("base_url", "")).rstrip("/") != host:
        raise ValueError("Selecione o endpoint oficial de OpenAI ou Anthropic.")
    provider = create_provider(spec, cfg)
    key = key.strip() or provider.api_key or load_secrets().get(provider.api_key_env, "")
    if not key:
        raise ProviderError(f"Defina {provider.api_key_env}.")
    _validate_key(pid, key)
    provider.api_key = key
    provider.headers["Authorization"] = f"Bearer {key}"
    cards = provider.list_models()
    if any(card.id == model for card in cards):
        return True, T("Chave válida e modelo listado.", "Valid key and model listed.", "Clave válida y modelo disponible.")
    return False, T("Chave aceita. Modelo ausente nesta lista.", "Key accepted. Model missing from this list.",
                    "Clave aceptada. Modelo ausente de esta lista.")


def compose_planner(prefix: str, model: str) -> str:
    model = str(model or "").strip()
    prefix = str(prefix or "").strip()
    if ":" in model:
        head = model.split(":", 1)[0].strip().lower()
        if normalize_provider_id(head) in PROVIDER_IDS or head in CLIENT_MODELS:
            return model
        # Ollama tags and OpenRouter variants are part of the model ID.
    return f"{prefix}:{model}" if prefix else model


def catalog_ids(cfg: Config, pid: str, draft_key: str = "") -> list[str]:
    """Read a single provider's catalog, using only that route's credentials."""
    from .brain.providers.registry import client_catalog, probe_provider

    if pid in CLIENT_MODELS:
        cards = client_catalog(pid)
    else:
        provider = probe_provider(pid, cfg)
        key = draft_key.strip()
        if key:
            _validate_key(pid, key)
            if not provider.api_key_env or provider.api_key_env != key_for_spec(cfg, pid + ":probe"):
                raise ValueError("Wrong catalog credential.")
            if pid in ("openai", "anthropic") and provider.base_url != f"https://api.{pid}.com/v1":
                raise ValueError("Use a separate compatible provider for custom endpoints.")
        elif not provider.api_key and provider.api_key_env:
            key = load_secrets().get(provider.api_key_env, "")
        if key:
            provider.api_key = key
            provider.headers["Authorization"] = f"Bearer {key}"
        cards = provider.list_models()
    # List all available IDs. Prefer known visual models, preserving provider order.
    return list(dict.fromkeys(card.id for card in sorted(cards, key=lambda card: not card.vision)
                              if card.id and not card.id.startswith("-") and card.id.isprintable()))


def ollama_base_url(cfg: Config | None = None) -> str:
    """Ollama root URL: BEMTEVI_OLLAMA_URL / OLLAMA_HOST override providers.ollama.base_url."""
    env = (os.environ.get("BEMTEVI_OLLAMA_URL") or os.environ.get("OLLAMA_HOST") or "").strip()
    if env:
        return (env if "://" in env else f"http://{env}").rstrip("/")
    base = str(cfg.get("providers.ollama.base_url", "") or "") if cfg is not None else ""
    root = (base or f"{OLLAMA_DEFAULT_URL}/v1").rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    return root.rstrip("/") or OLLAMA_DEFAULT_URL


def list_ollama_models(
    cfg: Config | None = None, *, timeout: float = OLLAMA_TIMEOUT_S, transport: Any = None,
) -> tuple[list[str], str]:
    """List local Ollama models via GET /api/tags.

    Returns (models, hint): on failure models is empty and hint tells the user what to do.
    """
    url = ollama_base_url(cfg)
    try:
        import httpx

        wait = min(max(0.2, float(timeout)), OLLAMA_TIMEOUT_S)
        with httpx.Client(timeout=httpx.Timeout(wait), transport=transport, trust_env=False) as client:
            resp = client.get(f"{url}/api/tags")
        if resp.status_code >= 400:
            return [], T(
                f"Ollama respondeu HTTP {resp.status_code} em {url}",
                f"Ollama answered HTTP {resp.status_code} at {url}",
                f"Ollama respondió HTTP {resp.status_code} en {url}",
            )
        data = resp.json()
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            return [], T("Resposta inválida do Ollama", "Invalid Ollama response", "Respuesta inválida de Ollama")
    except Exception:
        return [], T(
            f"Ollama não encontrado em {url}; rode `ollama serve`",
            f"Ollama not found at {url}; run `ollama serve`",
            f"Ollama no encontrado en {url}; ejecuta `ollama serve`",
        )
    names: list[str] = []
    for item in data["models"]:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model")
        if isinstance(name, str) and name.strip() and name.isprintable():
            names.append(name.strip())
    names = sorted(dict.fromkeys(names))
    if not names:
        return [], T(
            f"Ollama em {url} não tem modelos; baixe um com `ollama pull <modelo>`",
            f"No models in Ollama at {url}; pull one with `ollama pull <model>`",
            f"Ollama en {url} no tiene modelos; descarga uno con `ollama pull <modelo>`",
        )
    return names, ""


def env_key_status(env_name: str, *, saved_names: set[str] | None = None) -> tuple[str, str]:
    """Return (state, label): state in ('env', 'secret', 'missing', 'not_needed')."""
    if not env_name:
        return "not_needed", T("não precisa de chave", "no key needed", "no necesita clave")
    if os.environ.get(env_name):
        return "env", T(f"{env_name} detectada no ambiente", f"{env_name} detected in the environment", f"{env_name} detectada en el entorno")
    if env_name in (load_secrets() if saved_names is None else saved_names):
        return "secret", T(f"{env_name} salva com DPAPI (Windows)", f"{env_name} saved with DPAPI (Windows)", f"{env_name} guardada con DPAPI (Windows)")
    return "missing", T(f"{env_name} ausente — cole a chave no campo ou defina a variável", f"{env_name} missing — paste the key in the field or set the variable", f"{env_name} ausente — pega la clave en el campo o define la variable")


def detection_summary() -> dict[str, Any]:
    consents = load_consents().get("accepted", [])
    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "consents": list(consents),
        "integrations": integ.integration_status(),
        "secrets": sorted(load_secrets().keys()),
    }


def integration_status_prefix(target: str) -> str:
    """Map a wizard integration target to its key prefix in integrations.integration_status()."""
    t = str(target or "").strip().lower().replace("_", "-")
    if t == "claude":
        t = "claude-code"
    return INTEGRATION_STATUS_KEYS.get(t, t)


def integration_state(st: dict[str, Any], target: str) -> str:
    """installed / partial / missing from integration_status(): native plugins count as configured."""
    key = integration_status_prefix(target)
    ok_skill = bool(st.get(f"{key}_skill"))
    ok_cfg = bool(st.get(f"{key}_config"))
    ok_native = bool(st.get(f"{key}_native"))
    if key == "hermes" and ok_native and ok_cfg and st.get("hermes_enabled", True):
        return "partial"
    ready = st.get(f"{key}_ready")
    if ready is None:
        ready = ok_skill and (ok_cfg or ok_native)
    if ready:
        return "installed"
    if ok_skill or ok_cfg or ok_native:
        return "partial"
    return "missing"


def integration_detected(target: str) -> bool:
    cfg_dir = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "opencode"
    if target == "opencode":
        return cfg_dir.exists() or bool(shutil.which("opencode"))
    if target == "hermes":
        return Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser().exists() or bool(shutil.which("hermes"))
    if target == "claude-code":
        return (Path.home() / ".claude").exists() or bool(shutil.which("claude"))
    return False


def apply_onboarding(
    cfg: Config,
    *,
    planner_spec: str,
    hermes_profile: str | None = None,
    safety_mode: str = "review",
    theme: str = "midnight",
    language: str = "pt",
    compact_style: str = "bar",
    background: bool = False,
    listen: bool = True,
    consent: bool = False,
    env_key_name: str = "",
    env_key_value: str = "",
    integrations: tuple[str, ...] | list[str] = (),
    stt_model: str = "",
    select_engine: bool = True,
) -> dict[str, Any]:
    """Persist the wizard choices (headless-testable): config, DPAPI secret, consent, agent setups."""
    planner = str(planner_spec or "").strip()
    if not planner:
        raise ValueError("planner vazio")
    mode_obj = mode_from_str(safety_mode, None) or Mode.REVIEW
    notes: list[str] = []
    consents: list[str] = []
    pid = planner.partition(":")[0]
    if pid in CLIENT_MODELS:
        if env_key_value:
            raise ValueError("O cliente MCP usa o login da CLI.")
    else:
        pid, model = split_spec(planner)
        planner = f"{pid}:{model}"
        if env_key_value and pid != "fake":
            _validate_key(pid, env_key_value)
            if not env_key_name or env_key_name != key_for_spec(cfg, planner):
                raise ValueError("A chave não corresponde ao provedor escolhido.")
            if sys.platform != "win32":
                raise ValueError(f"Defina {env_key_name} no ambiente. O armazenamento DPAPI requer Windows.")
            if pid in ("openai", "anthropic"):
                host = str(cfg.provider_cfg(pid).get("base_url", "")).rstrip("/")
                if host != f"https://api.{pid}.com/v1":
                    raise ValueError("Use um provedor compatível separado para endereços personalizados.")
    planner = select_model(cfg, planner, switch_engine=select_engine)
    cfg.set("safety.mode", mode_obj.value)
    cfg.set("ui.theme", theme if theme in THEMES else "midnight")
    cfg.set("ui.language", language if language in LANGUAGES else "pt")
    cfg.set("popup.compact_style", compact_style if compact_style in ("bar", "orb") else "bar")
    cfg.set("desktop.background", bool(background))
    cfg.set("voice.always_listen", bool(listen))
    if hermes_profile is not None:
        cfg.set("popup.hermes_profile", str(hermes_profile or "").strip())
    if stt_model:
        from .voice.stt import normalize_stt_role

        stt_role = normalize_stt_role(stt_model)
        if stt_role:
            cfg.set("roles.stt", stt_role)
    if env_key_name and env_key_value:
        save_secret(env_key_name, env_key_value)
        os.environ[env_key_name] = env_key_value.strip()
        notes.append(T(f"chave {env_key_name} salva com DPAPI", f"key {env_key_name} saved with DPAPI", f"clave {env_key_name} guardada con DPAPI"))
    cfg_path = cfg.save()
    set_language(str(cfg.get("ui.language", "pt")))
    if consent and pid != "fake":
        accepted = (client_consent(pid, grant=True) if pid in CLIENT_MODELS else
                    ensure_consent(planner, config=cfg, assume_yes=True, interactive=False, quiet=True))
        if accepted:
            consents.append(planner)
    installed: dict[str, Any] = {}
    setup_fns = {
        "opencode": lambda: integ.setup_opencode(write=True),
        "hermes": lambda: integ.setup_hermes(write=True),
        "claude-code": lambda: integ.setup_claude_code(write=True),
    }
    for target in integrations:
        t = str(target).strip().lower().replace("_", "-")
        if t == "claude":
            t = "claude-code"
        fn = setup_fns.get(t)
        if fn is None:
            continue
        try:
            res = fn()
            if not res.get("config_ok", True):
                installed[t] = {"error": res["note"]}
                continue
            installed[t] = {
                "skill": res.get("skill"), "config": res.get("config"), "wrote_config": res.get("wrote_config"),
                "note": res.get("note"), "native": bool(res.get("native")), "plugin": res.get("plugin", ""),
            }
        except Exception as exc:
            installed[t] = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "engine": cfg.get("popup.engine") if select_engine else None,
        "config_path": str(cfg_path), "planner": planner, "safety_mode": mode_obj.value,
        "theme": str(cfg.get("ui.theme", "midnight")), "language": str(cfg.get("ui.language", "pt")),
        "compact_style": str(cfg.get("popup.compact_style", "bar")),
        "stt": str(cfg.get("roles.stt", "")),
        "consents": consents, "installed": installed, "notes": notes,
    }


class SetupApp:
    """Tk wizard for first-run onboarding (`mode='onboard'`) and settings (`mode='settings'`)."""

    def __init__(
        self, *, mode: str = "onboard", config: Config | None = None, initial_step: int = 0,
        parent: Any | None = None, embedded: bool = False, on_close: Any | None = None, on_saved: Any | None = None,
    ):
        import tkinter as tk

        self.tk = tk
        self.mode = "settings" if mode == "settings" else "onboard"
        self.cfg = config or Config.load()
        set_language(str(self.cfg.get("ui.language", "pt")))
        self.theme_name = str(self.cfg.get("ui.theme", "midnight") or "midnight")
        self.pal = palette(self.theme_name)
        # Embedded mode: build inside a host Frame (the bemtevi popup) instead of opening a separate window.
        self._parent = parent
        self._embedded = bool(embedded and parent is not None)
        self._on_close_cb = on_close
        self._on_saved_cb = on_saved
        self._closed = False
        self._saving = False
        self._lang_at_open = str(self.cfg.get("ui.language", "pt") or "pt")
        self.steps = ["welcome", "model", "safety", "integrations", "done"] if self.mode == "onboard" else ["model", "safety", "integrations", "done"]
        self.step_idx = max(0, min(len(self.steps) - 1, int(initial_step)))
        self.result: dict[str, Any] | None = None
        self._step_frames: dict[str, Any] = {}
        self._step_buttons: dict[str, Any] = {}
        self._preset_id = preset_for_spec(active_model(self.cfg))["id"]
        self._route_selected = False
        self._integ_vars: dict[str, Any] = {}
        self._integration_info: dict[str, Any] | None = None
        self._integration_labels: dict[str, Any] = {}
        self._integration_touched: set[str] = set()
        self._updating_integrations = False
        self._saved_names: set[str] | None = None
        self._cli_available: dict[str, bool] = {}
        self._key_rendered: tuple[str, ...] | None = None
        self._preset_rendered = ""
        self._switching_preset = False
        self._page_key = ""
        self._wrap_labels: dict[Any, int] = {}
        self._resize_job = None
        self._scheduled: set[str] = set()
        self._build()
        self._show_step(self.step_idx)
        self._scan_devices()

    # ------------------------------------------------------------------ build
    def _c(self, key: str, default: str = "#ffffff") -> str:
        return self.pal.get(key, default)

    def _build(self) -> None:
        tk = self.tk
        c = self._c
        emb = self._embedded
        if emb:
            self.root = tk.Frame(self._parent, bg=c("BG"))
            self.root.pack(fill="both", expand=True)
        else:
            from .ui import create_root

            self.root = create_root()
            self.root.title("bemtevi — " + tr("onboard.title" if self.mode == "onboard" else "settings.title"))
            width = min(round(750 * float(self.root.tk.call("tk", "scaling"))), self.root.winfo_screenwidth() - 24)
            height = min(760, self.root.winfo_screenheight() - 100)
            self.root.geometry(f"{max(640, width)}x{max(390, height)}")
            self.root.minsize(min(640, self.root.winfo_screenwidth() - 24), 390)
            self.root.configure(bg=c("BG"))
            rounded_window(self.root, dark_titlebar=self.theme_name != "daylight")
            self.root.protocol("WM_DELETE_WINDOW", self._close)
            try:
                self.root.attributes("-topmost", True)
                self._schedule(500, lambda: self.root.attributes("-topmost", False))
            except Exception:
                pass
        self.root.bind("<Destroy>", self._window_destroyed, add="+")

        from PIL import ImageTk

        from .bar_ui import app_icon

        header = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 24, pady=10 if emb else 15)
        header.pack(fill="x")
        self.brand_icon = ImageTk.PhotoImage(app_icon(self.root.winfo_pixels("26p"), self.pal), master=self.root)
        if not emb:
            self.root.iconphoto(False, self.brand_icon)
        tk.Label(header, image=self.brand_icon, bg=c("BG")).pack(side="left")
        tk.Label(header, text="bemtevi", bg=c("BG"), fg=c("FG"), font=("Segoe UI", 15, "bold")).pack(side="left", padx=8)
        tk.Label(header, text=tr("onboard.title" if self.mode == "onboard" else "settings.title"),
                 bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 10)).pack(side="left")
        self.progress_label = tk.Label(header, bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 9))
        self.progress_label.pack(side="right")

        body = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 24)
        body.pack(fill="both", expand=True)
        sidebar = tk.Frame(body, bg=c("BG"))
        sidebar.pack(side="left", fill="y", padx=(0, 10 if emb else 16))
        progress = tk.Frame(sidebar, bg=c("BG"))
        progress.pack(fill="x", pady=(4, 12))
        self.progress_segments = []
        for _ in self.steps:
            segment = tk.Frame(progress, height=3, bg=c("BORDER"))
            segment.pack(side="left", expand=True, fill="x", padx=2)
            self.progress_segments.append(segment)
        # Reserve a thin scrollbar rail even on short pages. Toggling its geometry
        # from yscrollcommand can change the viewport width, rewrap text and create
        # another yscrollcommand callback.
        self.viewport = tk.Canvas(body, bg=c("PANEL"), width=1, height=1, highlightthickness=0,
                                  yscrollincrement=12)
        scroll = self._scrollbar(body)
        scroll.pack(side="right", fill="y")
        self.viewport.configure(yscrollcommand=scroll.set)
        self.viewport.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.viewport, bg=c("PANEL"))
        self._content_item = self.viewport.create_window(0, 0, window=self.content, anchor="nw")
        self.viewport.bind("<Configure>", self._layout_changed)
        self.content.bind("<Configure>", self._layout_changed)
        for i, key in enumerate(self.steps):
            b = tk.Button(
                sidebar, text=f"{i + 1}. {tr('step.' + key)}", command=lambda idx=i: self._show_step(idx),
                bg=c("BG"), fg=c("DIM"), activebackground=c("PANEL2"), activeforeground=c("FG"),
                anchor="w", relief="flat", bd=0,
                padx=12, pady=9 if not emb else 7, cursor="hand2", highlightthickness=1, highlightcolor=c("ACCENT"),
                highlightbackground=c("BG"), font=("Segoe UI", 9 if emb else 10, "bold"),
            )
            b.pack(fill="x", pady=3 if not emb else 2)
            self._bind_button_feedback(b)
            self._step_buttons[key] = b

        footer = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 24, pady=9 if emb else 16)
        footer.pack(side="bottom", fill="x", before=body)
        self.status_lbl = tk.Label(
            footer, text="", bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 8 if emb else 9), anchor="w", justify="left",
            wraplength=210 if emb else 360,
        )
        self.btn_close = self._button(footer, tr("btn.cancel"), self._close, primary=False, small=emb)
        self.btn_close.pack(side="right", padx=(8, 0))
        self.btn_next = self._button(footer, tr("btn.next"), self._next, primary=True, small=emb)
        self.btn_next.pack(side="right", padx=(8, 0))
        self.btn_back = self._button(footer, tr("btn.back"), self._back, primary=False, small=emb)
        self.btn_back.pack(side="right")
        self.status_lbl.pack(side="left", fill="x", expand=True)

    def _button(self, parent, text: str, command, *, primary: bool = False, small: bool = False):
        tk = self.tk
        c = self._c
        bg = c("ACCENT") if primary else c("PANEL2")
        fg = c("ACCENT_FG") if primary else c("FG")
        button = tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg, activebackground=c("ACCENT") if primary else c("BORDER"),
            activeforeground=fg, disabledforeground=c("DIM"), highlightcolor=c("ACCENT"),
            highlightbackground=parent.cget("bg"), highlightthickness=1, relief="flat", bd=0,
            padx=15 if not small else 10, pady=8 if not small else 5,
            font=("Segoe UI", 9 if small else 10, "bold" if primary else "normal"), cursor="hand2",
        )
        self._bind_button_feedback(button, primary=primary)
        return button

    def _bind_button_feedback(self, button, *, primary: bool = False) -> None:
        """Let Tk render hover and pressed states without caching or restoring stale colors."""
        from .bar_ui import mix

        button.configure(activebackground=mix(str(button.cget("bg")), self._c("FG"), 0.075 if primary else 0.11))
        button.bind("<Return>", lambda _event: (button.invoke(), "break")[1])

    def _scrollbar(self, parent):
        """Use recolorable Tk elements without changing the active theme of other windows."""
        from tkinter import ttk

        c = self._c
        style = ttk.Style(parent)
        name = f"BemteviSetup{self.theme_name.title()}.Vertical.TScrollbar"
        trough, thumb = "BemteviSetup.Scrollbar.trough", "BemteviSetup.Scrollbar.thumb"
        try:
            names = style.element_names()
            for element, source in ((trough, "trough"), (thumb, "thumb")):
                if element not in names:
                    style.element_create(element, "from", "clam", source)
            style.layout(name, [
                (trough, {"sticky": "nswe", "children": [(thumb, {"expand": True, "sticky": "nswe"})]}),
            ])
            style.configure(name, arrowsize=10, borderwidth=0, relief="flat",
                            background=c("BORDER"), troughcolor=c("PANEL"), bordercolor=c("PANEL"),
                            lightcolor=c("BORDER"), darkcolor=c("BORDER"))
            style.map(name, background=[("active", c("DIM")), ("pressed", c("DIM"))])
            scroll = ttk.Scrollbar(parent, orient="vertical", command=self.viewport.yview,
                                   style=name, takefocus=True)
        except self.tk.TclError:
            scroll = self.tk.Scrollbar(parent, command=self.viewport.yview, width=8, takefocus=True)
        view = self.viewport
        scroll.bind("<MouseWheel>", lambda e: view.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        for key, amount, unit in (("<Up>", -1, "units"), ("<Down>", 1, "units"),
                                  ("<Prior>", -1, "pages"), ("<Next>", 1, "pages")):
            scroll.bind(key, lambda _e, a=amount, u=unit: (view.yview_scroll(a, u), "break")[1])
        scroll.bind("<Home>", lambda _e: (view.yview_moveto(0), "break")[1])
        scroll.bind("<End>", lambda _e: (view.yview_moveto(1), "break")[1])
        return scroll

    def _layout_changed(self, _event=None) -> None:
        if self._resize_job is None and not self._closed:
            self._resize_job = self.root.after_idle(self._layout_viewport)

    def _layout_viewport(self) -> None:
        self._resize_job = None
        if self._closed:
            return
        view = self.viewport
        width = view.winfo_width()
        if width <= 1:
            return
        if int(float(view.itemcget(self._content_item, "width"))) != width:
            view.itemconfigure(self._content_item, width=width)
        body_width = max(100, width - (32 if self._embedded else 44))
        if hasattr(self, "_cards") and self._cards:
            scale = max(1.0, float(self.root.tk.call("tk", "scaling")) / (96 / 72))
            columns = 2 if body_width >= round(460 * scale) else 1
            if columns != getattr(self, "_card_columns", 0):
                self._card_columns = columns
                grid = self._provider_grid
                grid.grid_columnconfigure(0, weight=1, uniform="provider")
                grid.grid_columnconfigure(1, weight=int(columns == 2), uniform="provider" if columns == 2 else "")
                for i, card in enumerate(self._cards.values()):
                    card.grid(row=i // columns, column=i % columns, sticky="nsew",
                              padx=(0, 8) if columns == 2 and i % 2 == 0 else 0, pady=(0, 6))
            limit = max(96, body_width // columns - (50 if columns == 2 else 48))
            for card in self._cards.values():
                title, subtitle, _mark = card._provider_labels
                for label in (title, subtitle):
                    if int(float(label.cget("wraplength"))) != limit:
                        label.configure(wraplength=limit)
        for label, max_width in tuple(self._wrap_labels.items()):
            if not label.winfo_exists():
                self._wrap_labels.pop(label, None)
                continue
            limit = min(max_width, body_width)
            if int(float(label.cget("wraplength"))) != limit:
                label.configure(wraplength=limit)
        view.configure(scrollregion=view.bbox(self._content_item))
        if hasattr(self, "btn_back"):
            budget = max(90, self.root.winfo_width() - (32 if self._embedded else 48)
                         - sum(b.winfo_reqwidth() for b in (self.btn_back, self.btn_next, self.btn_close)) - 30)
            if int(float(self.status_lbl.cget("wraplength"))) != budget:
                self.status_lbl.configure(wraplength=budget)

    def _wrap(self, label, max_width: int = 640):
        self._wrap_labels[label] = max_width
        return label

    def _schedule(self, ms: int, callback):
        """Own polling jobs so a closed or replaced settings panel cannot run stale callbacks."""
        if self._closed:
            return None
        if not hasattr(self, "_scheduled"):
            self._scheduled = set()

        def run():
            self._scheduled.discard(token)
            if not self._closed:
                callback()

        token = self.root.after(ms, run)
        self._scheduled.add(token)
        return token

    def _window_destroyed(self, event) -> None:
        if event.widget is not self.root:
            return
        self._closed = True
        self._cancel_jobs()

    def _cancel_jobs(self) -> None:
        jobs = set(self._scheduled)
        if self._resize_job is not None:
            jobs.add(self._resize_job)
        self._scheduled.clear()
        self._resize_job = None
        for job in jobs:
            try:
                self.root.after_cancel(job)
            except self.tk.TclError:
                pass

    def _scan_devices(self) -> None:
        """Collect local metadata off the UI thread; keep no credential values in the result."""
        result: list[dict[str, Any]] = []

        cfg = self.cfg

        def work() -> None:
            data: dict[str, Any] = {}
            try:
                data["status"] = integ.integration_status()
                data["detected"] = {target: integration_detected(target) for target in INTEGRATION_TARGETS}
            except Exception:
                data["status"], data["detected"] = {}, {}
            try:
                from .core import hermes_profile

                data["profiles"] = hermes_profile.profile_choices(cfg)
            except Exception:
                data["profiles"] = {}
            try:
                data["saved_names"] = set(load_secrets())
            except Exception:
                data["saved_names"] = set()
            data["cli"] = {}
            for pid, (cli, *_rest) in CLIENT_MODELS.items():
                try:
                    data["cli"][pid] = bool(shutil.which(cli))
                except Exception:
                    data["cli"][pid] = False
            result.append(data)

        def poll() -> None:
            if self._closed:
                return
            if not result:
                self._schedule(25, poll)
                return
            data = result[0]
            self._integration_info = data
            self._saved_names = data["saved_names"]
            self._cli_available = data["cli"]
            if self._saving:
                return
            self._refresh_welcome_status()
            if hasattr(self, "key_var"):
                self._key_rendered = None
                # Preserve a submitted key test or an editable draft.
                if self._key_probe is None:
                    self._update_key_status()
            self._populate_integration_status()
            self._populate_profiles()
            if self.steps[self.step_idx] == "done":
                self._refresh_summary()

        threading.Thread(target=work, daemon=True, name="bemtevi-setup-scan").start()
        self._schedule(15, poll)

    def _key_status(self, env: str) -> tuple[str, str]:
        if env and not os.environ.get(env) and self._saved_names is None:
            return "checking", T("Conferindo chave local…", "Checking local key…", "Comprobando clave local…")
        return env_key_status(env, saved_names=self._saved_names or set())

    # ------------------------------------------------------------------ step content
    def _frame(self, key: str):
        if key in self._step_frames:
            return self._step_frames[key]
        tk = self.tk
        c = self._c
        emb = self._embedded
        f = tk.Frame(self.content, bg=c("PANEL"), padx=16 if emb else 22, pady=10 if emb else 18)
        builder = {
            "welcome": self._build_welcome, "model": self._build_model, "safety": self._build_safety,
            "integrations": self._build_integrations, "done": self._build_done,
        }.get(key)
        if builder is not None:
            builder(f)
        self._bind_scroll(f)
        self._step_frames[key] = f
        return f

    def _bind_scroll(self, widget) -> None:
        # Keep wheel events local to this page, including when embedded in the popup.
        if not getattr(widget, "_bemtevi_scroll_bound", False):
            widget._bemtevi_scroll_bound = True
            widget.bind("<FocusIn>", self._reveal_focus, add="+")
            if widget.winfo_class() not in ("TCombobox", "Menu"):
                widget.bind("<MouseWheel>", lambda e: self.viewport.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        if widget.winfo_class() not in ("TCombobox", "Menu"):
            for child in widget.winfo_children():
                self._bind_scroll(child)

    def _reveal_focus(self, event) -> None:
        widget = event.widget
        view = self.viewport
        offset = widget.winfo_rooty() - view.winfo_rooty()
        visible = view.winfo_height()
        if offset < 0 or offset + widget.winfo_height() > visible:
            top = view.canvasy(0) + offset - visible / 3
            view.yview_moveto(max(0, top) / max(1, self.content.winfo_height()))

    def _heading(self, parent, title: str, sub: str = "") -> None:
        c = self._c
        self._wrap(self.tk.Label(parent, text=title, bg=c("PANEL"), fg=c("FG"),
                                 font=("Segoe UI", 16 if not self._embedded else 14, "bold"),
                                 anchor="w", justify="left")).pack(fill="x")
        if sub:
            self._wrap(self.tk.Label(parent, text=sub, bg=c("PANEL"), fg=c("DIM"),
                                     font=("Segoe UI", 10 if not self._embedded else 9),
                                     anchor="w", justify="left")).pack(fill="x", pady=(4, 16))
        else:
            self.tk.Frame(parent, bg=c("PANEL"), height=12).pack(fill="x")

    def _build_welcome(self, f) -> None:
        tk, c = self.tk, self._c
        tk.Label(f, text=T("Boas-vindas ao bemtevi", "Welcome to bemtevi", "Bienvenido a bemtevi"),
                 bg=c("PANEL"), fg=c("FG"), font=("Segoe UI", 19, "bold"), anchor="w").pack(fill="x")
        self._wrap(tk.Label(f, text=T(
            "Veja como o bemtevi destaca itens na tela. A demonstração usa uma área de trabalho simulada e dispensa chave de API.",
            "See how bemtevi highlights items on screen. The demo uses a simulated desktop and requires no API key.",
            "Descubre cómo bemtevi destaca elementos en pantalla. La prueba usa un escritorio simulado y no requiere clave de API.",
        ), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 10), wraplength=535, justify="left", anchor="w"), 535).pack(fill="x", pady=(5, 0))
        quick = tk.Frame(f, bg=c("PANEL"))
        quick.pack(fill="x", pady=(16, 6))
        self._button(quick, T("Testar sem chave", "Try without a key", "Probar sin clave"),
                     self._test_demo, primary=True).pack(side="left")
        self._button(quick, T("Buscar modelos no Ollama", "Find Ollama models", "Buscar modelos en Ollama"),
                     self._choose_ollama).pack(side="left", padx=8)
        tk.Label(f, text=T("O teste salva o histórico localmente.", "The demo saves its history locally.",
                           "La prueba guarda el historial localmente."), bg=c("PANEL"), fg=c("DIM"),
                 font=("Segoe UI", 9), anchor="w").pack(fill="x")
        tk.Label(f, text=T("Configuração atual", "Current settings", "Configuración actual"),
                 bg=c("PANEL"), fg=c("FG"), font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", pady=(22, 6))
        self._welcome_rows = tk.Frame(f, bg=c("PANEL"))
        self._welcome_rows.pack(fill="x")
        self._refresh_welcome_status()
        tk.Frame(f, height=1, bg=c("BORDER")).pack(fill="x")
        self._wrap(tk.Label(f, text=T(
            "Avance para escolher o modelo, revisar permissões e conectar seus agentes.",
            "Continue to choose a model, review permissions and connect your agents.",
            "Avanza para elegir el modelo, revisar permisos y conectar tus agentes.",
        ), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9), anchor="w", justify="left", wraplength=530), 530).pack(fill="x", pady=(16, 0))

    def _refresh_welcome_status(self) -> None:
        if not hasattr(self, "_welcome_rows"):
            return
        st = (self._integration_info or {}).get("status", {})
        hermes = integration_state(st, "hermes")
        profile = {
            "missing": T("Disponível para configurar", "Available to set up", "Disponible para configurar"),
            "partial": T("Configuração parcial", "Partially configured", "Configuración parcial"),
            "installed": T("Configurado", "Configured", "Configurado"),
        }[hermes]
        if self._integration_info is None:
            profile = T("Detectando…", "Detecting…", "Detectando…")
        elif st.get("hermes_config"):
            profile = T("Revisar registros", "Review registrations", "Revisar registros") if st.get("hermes_native") and st.get("hermes_enabled", True) else T("MCP direto", "Direct MCP", "MCP directo")
        elif st.get("hermes_native") and hermes == "installed":
            profile = T("Plugin nativo", "Native plugin", "Plugin nativo") + " · MCP stdio"
        planner = active_model(self.cfg)
        state, _ = self._key_status(key_for_spec(self.cfg, planner))
        key_status = {
            "checking": T("Conferindo…", "Checking…", "Comprobando…"),
            "missing": T("Chave ausente", "Missing key", "Falta la clave"),
            "not_needed": T("Dispensa chave", "No key needed", "Sin clave"),
            "env": T("Detectada no ambiente", "Found in environment", "Detectada en el entorno"),
            "secret": T("Salva no dispositivo", "Saved on device", "Guardada en el dispositivo"),
        }[state]
        self._settings_rows(self._welcome_rows, [
            (T("Modelo", "Model", "Modelo"), planner),
            (T("Chave de API", "API key", "Clave de API"), key_status),
            ("Hermes", profile),
            (T("Modo de segurança", "Safety mode", "Modo de seguridad"), str(self.cfg.get("safety.mode", "review"))),
        ], spacious=True)

    def _settings_rows(self, parent, rows, *, spacious=False):
        tk, c = self.tk, self._c
        cells = getattr(parent, "_setting_cells", [])
        while len(cells) < len(rows):
            index = len(cells)
            fg1 = c("DIM")
            tk.Frame(parent, height=1, bg=c("BORDER")).grid(row=index * 2, column=0, columnspan=2, sticky="ew")
            left = tk.Label(parent, bg=c("PANEL"), fg=fg1, font=("Segoe UI", 9), anchor="nw", justify="left",
                            wraplength=145)
            left.grid(row=index * 2 + 1, column=0, sticky="nw", pady=10 if spacious else 7, padx=(0, 8))
            right = tk.Label(parent, bg=c("PANEL"), fg=c("FG"), font=("Segoe UI", 9, "bold"),
                             anchor="ne", justify="right", wraplength=345)
            right.grid(row=index * 2 + 1, column=1, sticky="new", pady=10 if spacious else 7)
            cells.append((left, right))
        parent.grid_columnconfigure(1, weight=1)
        parent._setting_cells = cells
        if not getattr(parent, "_settings_resize_bound", False):
            parent._settings_resize_bound = True

            def resize(event):
                left_width = max(76, min(145, event.width // 3))
                right_width = max(90, event.width - left_width - 18)
                for old_left, old_right in parent._setting_cells:
                    for widget, limit in ((old_left, left_width), (old_right, right_width)):
                        if int(float(widget.cget("wraplength"))) != limit:
                            widget.configure(wraplength=limit)

            parent.bind("<Configure>", resize, add="+")
        for (left, right), (label, value) in zip(cells, rows, strict=True):
            if str(left.cget("text")) != str(label):
                left.configure(text=label)
            if str(right.cget("text")) != str(value):
                right.configure(text=value)

    def _choose_ollama(self) -> None:
        self._show_step(self.steps.index("model"))
        if self._preset_id != "ollama":
            self._select_preset("ollama")

    def _build_model(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("model.head"), T("Use o login de um agente via MCP ou uma chave de API.", "Sign in through an MCP client or use an API key.", "Elige un cliente MCP o una clave de API."))
        planner = active_model(self.cfg)
        prefix = planner.split(":", 1)[0] if ":" in planner else "opencode-go"
        model = planner.split(":", 1)[1] if ":" in planner else planner
        if normalize_provider_id(prefix) != preset_for_spec(planner)["prefix"]:
            model = planner
        prefix = preset_for_spec(planner)["prefix"]
        self.prefix_var = tk.StringVar(value=prefix)
        self.model_var = tk.StringVar(value=model)
        self.key_var = tk.StringVar(value="")
        self.key_status_lbl = None
        self._cards: dict[str, Any] = {}

        cards = self._provider_grid = tk.Frame(f, bg=c("PANEL"))
        for i, p in enumerate(PRESETS):
            card = tk.Frame(cards, bg=c("PANEL2"), highlightthickness=1, highlightbackground=c("BORDER"),
                            padx=11, pady=7, cursor="hand2")
            card.configure(takefocus=True, highlightcolor=c("ACCENT"))
            for key in ("<Return>", "<space>"):
                card.bind(key, lambda _e, pid=p["id"]: self._select_preset(pid))
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, 8) if i % 2 == 0 else 0, pady=(0, 6))
            cards.grid_columnconfigure(i % 2, weight=1, uniform="provider")
            mark = tk.Label(card, text="○", bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 11, "bold"), anchor="ne")
            mark.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(7, 0))
            title = tk.Label(card, text=_preset_title(p), bg=c("PANEL2"), fg=c("FG"),
                             font=("Segoe UI", 10, "bold"), justify="left", anchor="w", wraplength=230)
            title.grid(row=0, column=0, sticky="ew")
            subtitle = tk.Label(card, text=_preset_subtitle(p), bg=c("PANEL2"), fg=c("DIM"),
                                font=("Segoe UI", 9 if not self._embedded else 8), justify="left", anchor="w",
                                wraplength=230)
            subtitle.grid(row=1, column=0, sticky="ew", pady=(3, 0))
            card.grid_columnconfigure(0, weight=1)
            card._provider_labels = title, subtitle, mark
            for w in (card,) + tuple(card.winfo_children()):
                w.bind("<Button-1>", lambda _e, pid=p["id"]: self._select_preset(pid))
            self._cards[p["id"]] = card
        self._card_columns = 2

        row = tk.Frame(f, bg=c("PANEL"))
        row.pack(fill="x", pady=(12, 4))
        tk.Label(row, text=T("Modelo:", "Model:", "Modelo:"), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).pack(side="left")
        self.prefix_lbl = tk.Label(row, text=f"{prefix}:", bg=c("PANEL"), fg=c("ACCENT"), font=("Segoe UI", 10, "bold"))
        self.prefix_lbl.pack(side="left", padx=(6, 2))
        from tkinter import ttk

        self.model_picker = ttk.Combobox(row, textvariable=self.model_var, height=12, width=12, font=("Segoe UI", 10))
        self.model_picker.pack(side="left", fill="x", expand=True, ipady=3)
        self._catalog_request = None
        self._catalog_values: dict[str, list[str]] = {}
        self.preset_models_frame = tk.Frame(f, bg=c("PANEL"))
        self.preset_models_frame.pack(fill="x", pady=(2, 8))
        self.catalog_button = self._button(
            self.preset_models_frame, T("Atualizar modelos", "Refresh models", "Actualizar modelos"),
            self._load_catalog, small=True,
        )
        self.catalog_label = self._wrap(tk.Label(
            self.preset_models_frame, bg=c("PANEL"), fg=c("DIM"), anchor="w", justify="left", font=("Segoe UI", 9),
        ), 260)
        self.preset_hint = self._wrap(tk.Label(f, text="", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9),
                                              anchor="w", justify="left", wraplength=470), 640)
        self.preset_hint.pack(fill="x")
        # Live Ollama model list (filled only when the Ollama preset is selected).
        self.ollama_models_frame = tk.Frame(f, bg=c("PANEL"))
        self.ollama_hint_lbl = self._wrap(tk.Label(f, text="", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9),
                                                anchor="w", justify="left", wraplength=640))
        self._ollama_cache: dict[str, tuple[list[str], str]] = {}

        key_box = self.key_box = tk.Frame(f, bg=c("PANEL"))
        key_box.pack(fill="x", pady=(10, 4))
        tk.Label(key_box, text=tr("model.key") + ":", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).pack(anchor="w")
        key_row = tk.Frame(key_box, bg=c("PANEL"))
        key_row.pack(fill="x", pady=(3, 0))
        self.key_entry = tk.Entry(
            key_row, textvariable=self.key_var, show="•", bg=c("PANEL2"), fg=c("FG"), insertbackground=c("ACCENT"),
            relief="flat", font=("Segoe UI", 10), highlightthickness=1, highlightbackground=c("BORDER"), highlightcolor=c("ACCENT"),
        )
        self.key_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.check_key_button = self._button(key_row, T("Testar chave", "Test key", "Probar clave"),
                                             self._check_key, small=True)
        self._key_probe = None
        self.key_var.trace_add("write", self._catalog_key_changed)
        self.key_status_lbl = self._wrap(tk.Label(f, text="", bg=c("PANEL"), fg=c("DIM"),
                                               font=("Segoe UI", 9), anchor="w", justify="left"))
        self.key_status_lbl.pack(fill="x", pady=(2, 0))
        self.login_button = self._button(
            f, T("Verificar login", "Check login", "Verificar sesión"), self._check_key, small=True,
        )

        cards.pack(fill="x", pady=(12, 0))
        self._select_preset(preset_for_spec(planner)["id"], keep_model=True)
        self.model_var.trace_add("write", self._model_changed)

    def _model_changed(self, *_):
        if self._switching_preset:
            return
        self._route_selected = True
        if key_for_spec(self.cfg, self._chosen_planner()) != getattr(self, "_key_name", ""):
            if self.key_var.get():
                self.key_var.set("")
        self._key_edited()

    def _catalog_key_changed(self, *_):
        if not self._switching_preset:
            self._catalog_request = None
            self._catalog_values.pop(self._preset_id, None)
            self._display_catalog()
        self._key_edited()

    def _display_catalog(self, *, failed=False):
        pid = self._preset_id
        preset = next(item for item in PRESETS if item["id"] == pid)
        values = self._catalog_values.get(pid)
        self.model_picker.configure(values=values or preset["models"])
        self.catalog_button.configure(state="normal")
        if pid in ("fake", "ollama"):
            self.catalog_button.pack_forget()
            self.catalog_label.pack_forget()
            return
        self.catalog_button.pack(side="right", padx=(5, 0))
        self.catalog_label.pack(side="left", fill="x", expand=True)
        if failed:
            label = T("Catálogo indisponível. Digite o ID.", "Catalog unavailable. Enter an ID.", "Catálogo no disponible. Escribe el ID.")
        elif values:
            label = T(f"{len(values)} modelos", f"{len(values)} models", f"{len(values)} modelos")
        else:
            label = T("Digite o ID ou atualize a lista.", "Enter an ID or refresh the list.", "Escribe el ID o actualiza la lista.")
        self.catalog_label.configure(text=label, fg=self._c("WARN" if failed else "DIM"))

    def _load_catalog(self):
        pid = self._preset_id
        if self._chosen_planner().partition(":")[0] != pid:
            self.catalog_label.configure(text=T("Selecione o provedor do ID.", "Select the ID's provider.", "Selecciona el proveedor del ID."), fg=self._c("WARN"))
            return
        key = self.key_var.get() if pid not in CLIENT_MODELS else ""
        request = self._catalog_request = object()
        self.catalog_button.configure(state="disabled")
        self.catalog_label.configure(text=T("Buscando modelos…", "Loading models…", "Buscando modelos…"), fg=self._c("DIM"))
        result = []

        def work():
            try:
                result.append(catalog_ids(self.cfg, pid, key))
            except Exception:
                result.append([])

        def poll():
            if self._closed or request is not self._catalog_request or pid != self._preset_id:
                return
            if not result:
                self._schedule(80, poll)
                return
            if result[0]:
                self._catalog_values[pid] = result[0]
            self._display_catalog(failed=not result[0])
            self._layout_changed()

        threading.Thread(target=work, name="bemtevi-model-catalog", daemon=True).start()
        self._schedule(80, poll)

    def _key_edited(self, *_):
        if self._switching_preset:
            return
        self._key_probe = None
        self.check_key_button.configure(state="normal")
        self.login_button.configure(state="normal")
        self._update_key_status()

    def _check_key(self) -> None:
        from .brain.providers.base import ProviderError

        spec, key = self._chosen_planner(), self.key_var.get()
        request = self._key_probe = object()
        self.check_key_button.configure(state="disabled")
        self.login_button.configure(state="disabled")
        self._key_rendered = None
        self.key_status_lbl.configure(text=T("Verificando acesso…", "Checking access…", "Verificando acceso…"))
        client = spec.partition(":")[0]
        result = []

        def work():
            try:
                if client in CLIENT_MODELS:
                    from .mcp_clients import signed_in

                    ok = signed_in(client)
                    label = T("Login confirmado.", "Signed in.", "Sesión iniciada.") if ok else T(
                        "Login não detectado.", "Not signed in.", "Sin sesión activa.",
                    )
                    result.append((ok, label))
                else:
                    result.append(check_api_key(self.cfg, spec, key))
            except ProviderError as exc:
                result.append((False, str(exc)))
            except Exception:
                result.append((False, T("Confira o modelo e o provedor.", "Check model and provider.", "Revisa el modelo y el proveedor.")))

        def poll():
            if self._closed or request is not self._key_probe:
                return
            if not result:
                self._schedule(100, poll)
                return
            self.check_key_button.configure(state="normal")
            self.login_button.configure(state="normal")
            ok, text = result[0]
            self.key_status_lbl.configure(text=text, fg=self._c("OK" if ok else "WARN"))
            self._key_rendered = None

        threading.Thread(target=work, daemon=True, name="bemtevi-check-key").start()
        self._schedule(100, poll)

    def _select_preset(self, pid: str, *, keep_model: bool = False) -> None:
        c = self._c
        p = next((x for x in PRESETS if x["id"] == pid), PRESETS[0])
        if not keep_model:
            self._route_selected = True
        if self._preset_rendered == p["id"]:
            return  # repeated clicks do not clear a typed model or rebuild the controls
        self._switching_preset = True
        try:
            if self._preset_id != p["id"]:
                self.key_var.set("")
            self._preset_id = p["id"]
            self._preset_rendered = p["id"]
            self._key_probe = None
            self._key_rendered = None
            self.check_key_button.configure(state="normal")
            self.login_button.configure(state="normal")
            for k, card in self._cards.items():
                selected = k == p["id"]
                bg = c("USER_BG") if selected else c("PANEL2")
                card.configure(bg=bg, highlightbackground=c("ACCENT") if selected else c("BORDER"))
                title, subtitle, mark = card._provider_labels
                title.configure(bg=bg)
                subtitle.configure(bg=bg)
                mark.configure(bg=bg, fg=c("ACCENT") if selected else c("DIM"), text="●" if selected else "○")
            self.prefix_lbl.configure(text=f"{p['prefix']}:")
            if not keep_model:
                self.model_var.set(p["model"])
        finally:
            self._switching_preset = False
        if hasattr(self, "prefix_lbl"):
            self.preset_hint.configure(text=_preset_hint(p) or T(
                "Para controlar a tela, escolha um modelo com visão.",
                "Choose a vision model for desktop control.",
                "Elige un modelo con visión para controlar la pantalla.",
            ))
            self._catalog_request = None
            self._display_catalog()
            if pid in CLIENT_MODELS and pid not in self._catalog_values:
                self._load_catalog()
            if p["id"] == "ollama":
                self._refresh_ollama_models()
            else:
                self._clear_ollama_models()
            self._update_key_status()
            self._layout_changed()
            if not keep_model:
                self.viewport.yview_moveto(0)
                self.model_picker.focus_set()

    def _reveal_model_details(self) -> None:
        if self._closed or self.steps[self.step_idx] != "model":
            return
        view = self.viewport
        last = self.login_button if self.login_button.winfo_manager() else self.key_status_lbl
        bottom = last.winfo_rooty() + last.winfo_height() - view.winfo_rooty()
        if bottom > view.winfo_height():
            target = view.canvasy(0) + bottom - view.winfo_height() + 12
            view.yview_moveto(target / max(1, self.content.winfo_height()))

    def _clear_ollama_models(self) -> None:
        frame = getattr(self, "ollama_models_frame", None)
        hint = getattr(self, "ollama_hint_lbl", None)
        if frame is None or hint is None:
            return
        for w in frame.winfo_children():
            w.destroy()
        try:
            frame.pack_forget()
            hint.pack_forget()
        except Exception:
            pass
        hint.configure(text="")

    def _refresh_ollama_models(self, *, force: bool = False) -> None:
        """Fetch Ollama models in a worker thread (never blocks the Tk loop) and render chips."""
        frame = getattr(self, "ollama_models_frame", None)
        hint = getattr(self, "ollama_hint_lbl", None)
        if frame is None or hint is None:
            return
        url = ollama_base_url(self.cfg)
        self._ollama_request = request = object()
        frame.pack(fill="x", pady=(6, 0), before=self.key_status_lbl)
        hint.pack(fill="x", before=self.key_status_lbl)
        cached = self._ollama_cache.get(url)
        if cached is not None and not force:
            self._render_ollama_models(*cached)
            return
        for w in frame.winfo_children():
            w.destroy()
        hint.configure(text=T(f"Procurando modelos do Ollama em {url}…", f"Looking for Ollama models at {url}…", f"Buscando modelos de Ollama en {url}…"), fg=self._c("DIM"))
        box: dict[str, Any] = {"done": False, "models": [], "err": "", "url": url}

        def work() -> None:
            box["models"], box["err"] = list_ollama_models(self.cfg)
            box["done"] = True

        def poll() -> None:
            if self._closed or request is not self._ollama_request or self._preset_id != "ollama":
                return
            if not box["done"]:
                try:
                    self._schedule(80, poll)
                except Exception:
                    pass
                return
            if not box["err"]:  # keep failures out of the cache so switching back retries
                self._ollama_cache[box["url"]] = (box["models"], box["err"])
            self._render_ollama_models(box["models"], box["err"])

        threading.Thread(target=work, name="bemtevi-ollama-models", daemon=True).start()
        try:
            self._schedule(80, poll)
        except Exception:
            pass

    def _render_ollama_models(self, models: list[str], err: str) -> None:
        frame = getattr(self, "ollama_models_frame", None)
        hint = getattr(self, "ollama_hint_lbl", None)
        if frame is None or hint is None:
            return
        c = self._c
        try:
            for w in frame.winfo_children():
                w.destroy()
            if not frame.winfo_exists() or not hint.winfo_exists():
                return
        except Exception:
            return
        if err:
            hint.configure(text=err, fg=c("WARN"))
            retry = self.tk.Label(
                frame, text=T("Tentar de novo", "Try again", "Intentar de nuevo"), bg=c("PANEL2"), fg=c("FG"),
                font=("Segoe UI", 8), padx=8, pady=2, cursor="hand2",
            )
            retry.pack(side="left")
            retry.bind("<Button-1>", lambda _e: self._refresh_ollama_models(force=True))
            return
        hint.configure(text=T(f"{len(models)} modelo(s) no Ollama ({ollama_base_url(self.cfg)})", f"{len(models)} model(s) in Ollama ({ollama_base_url(self.cfg)})", f"{len(models)} modelo(s) en Ollama ({ollama_base_url(self.cfg)})"), fg=c("OK"))
        self.model_picker.configure(values=models)
        self._button(frame, T("Atualizar", "Refresh", "Actualizar"),
                     lambda: self._refresh_ollama_models(force=True), small=True).pack(side="right", padx=6)

    def _update_key_status(self) -> None:
        if not hasattr(self, "key_status_lbl"):
            return
        p = next((x for x in PRESETS if x["id"] == self._preset_id), PRESETS[0])
        env = self._key_name = key_for_spec(self.cfg, self._chosen_planner())
        state, label = self._key_status(env)
        if p["id"] in CLIENT_MODELS:
            cli = CLIENT_MODELS[p["id"]][0]
            available = self._cli_available.get(p["id"])
            state = "checking" if available is None else ("env" if available else "missing")
            label = {
                "checking": T("Detectando CLI", "Detecting CLI", "Detectando CLI"),
                "env": T("CLI instalada", "CLI installed", "CLI instalada"),
                "missing": T("Instale a CLI", "Install the CLI", "Instala la CLI"),
            }[state] + f" · {cli}"
        if env and self.key_var.get().strip():
            label = T(
                "O teste consulta a lista de modelos, sem enviar a tela.",
                "The test checks the model list without sending the screen.",
                "La prueba consulta la lista de modelos sin enviar la pantalla.",
            )
            state = "not_needed"
        if env and sys.platform != "win32":
            label = T(f"Defina {env} no ambiente.", f"Set {env} in the environment.", f"Define {env} en el entorno.")
        rendered = (p["id"], env, state, label)
        if rendered == self._key_rendered:
            return
        self._key_rendered = rendered
        color = {"env": self._c("OK"), "secret": self._c("OK"), "missing": self._c("WARN")}.get(state, self._c("DIM"))
        try:
            if p["id"] in CLIENT_MODELS:
                self.login_button.pack(anchor="w", pady=(6, 0), after=self.key_status_lbl)
            else:
                self.login_button.pack_forget()
            self.key_status_lbl.configure(text=label, fg=color)
            self.key_entry.configure(state="normal" if env else "disabled")
            if p["id"] in ("openai", "anthropic"):
                self.check_key_button.pack(side="right", padx=(6, 0))
            else:
                self.check_key_button.pack_forget()
            if env:
                if sys.platform != "win32":
                    self.key_entry.configure(state="disabled")
                self.key_box.pack(fill="x", pady=(10, 4), before=self.key_status_lbl)
            else:
                self.key_box.pack_forget()
        except Exception:
            pass

    def _build_safety(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("safety.head"))
        self.mode_var = tk.StringVar(value=str(self.cfg.get("safety.mode", "review")))
        self.theme_var = tk.StringVar(value=self.theme_name)
        self.lang_var = tk.StringVar(value=str(self.cfg.get("ui.language", "pt")))
        _style = str(self.cfg.get("popup.compact_style", "bar") or "bar")
        self.compact_var = tk.StringVar(value="orb" if _style == "orb" else "bar")
        self.bg_var = tk.BooleanVar(value=bool(self.cfg.get("desktop.background", False)))
        self.listen_var = tk.BooleanVar(value=bool(self.cfg.get("voice.always_listen", True)))
        self.consent_var = tk.BooleanVar(value=False)

        tk.Label(f, text=tr("safety.mode"), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9), anchor="w").pack(fill="x")
        mode_rows = {}
        for m in ("review", "auto", "dry-run", "guide"):
            row = tk.Frame(f, bg=c("PANEL2"), padx=9, pady=5,
                           highlightthickness=1, highlightbackground=c("BORDER"))
            row.pack(fill="x", pady=(4, 0))
            choice = tk.Radiobutton(
                row, text={"review": T("Revisão", "Review", "Revisión"), "auto": T("Automático", "Automatic", "Automático"),
                           "dry-run": T("Simular", "Dry run", "Simular"), "guide": T("Guiar", "Guide", "Guiar")}[m],
                variable=self.mode_var, value=m, bg=c("PANEL2"), fg=c("FG"), selectcolor=c("PANEL"),
                activebackground=c("PANEL2"), activeforeground=c("FG"), font=("Segoe UI", 9, "bold"), anchor="w",
                highlightcolor=c("ACCENT"), highlightbackground=c("PANEL2"), cursor="hand2",
            )
            choice.pack(fill="x")
            description = self._wrap(tk.Label(row, text=_safety_desc(m), bg=c("PANEL2"), fg=c("DIM"),
                                     wraplength=460, justify="left", anchor="w", font=("Segoe UI", 9)), 460)
            description.pack(fill="x", padx=(23, 0), pady=(0, 3))
            description.bind("<Button-1>", lambda _e, b=choice: b.invoke())
            mode_rows[m] = (row, choice, description)

        def show_mode(*_):
            selected = self.mode_var.get()
            for value, (row, choice, description) in mode_rows.items():
                bg = c("USER_BG") if value == selected else c("PANEL2")
                row.configure(bg=bg, highlightbackground=c("ACCENT") if value == selected else c("BORDER"))
                choice.configure(bg=bg, activebackground=bg, highlightbackground=bg)
                description.configure(bg=bg)

        self.mode_var.trace_add("write", show_mode)
        show_mode()

        self._wrap(tk.Checkbutton(
            f, text=tr("safety.consent"), variable=self.consent_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w", wraplength=620, justify="left",
        )).pack(fill="x", pady=(12, 5))
        self._wrap(tk.Checkbutton(
            f, text=tr("safety.bg"), variable=self.bg_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w", justify="left",
        )).pack(fill="x", pady=4)
        self._wrap(tk.Checkbutton(
            f, text=tr("safety.listen"), variable=self.listen_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w", justify="left",
        )).pack(fill="x", pady=4)

        grid = tk.Frame(f, bg=c("PANEL2"), padx=12, pady=9, highlightthickness=1, highlightbackground=c("BORDER"))
        grid.pack(fill="x", pady=(15, 0))
        grid.grid_columnconfigure(1, weight=1)
        for i, (label, var, labels) in enumerate((
            (tr("safety.theme"), self.theme_var, _theme_labels()),
            (tr("safety.lang"), self.lang_var, {"pt": "Português (BR)", "en": "English", "es": "Español"}),
            (tr("safety.compact"), self.compact_var, _compact_labels()),
        )):
            tk.Label(grid, text=label, bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 9),
                     anchor="w", justify="left", wraplength=120).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 12))
            self._choice_menu(grid, var, labels).grid(row=i, column=1, sticky="ew", pady=5)
        self._build_stt_picker(f)

    def _choice_menu(self, parent, var, labels):
        """Display localized choice titles while keeping the existing config values."""
        tk, c = self.tk, self._c
        display = tk.StringVar(value=labels.get(var.get(), var.get()))
        menu = tk.OptionMenu(parent, display, *labels.values())
        menu.configure(bg=c("PANEL"), fg=c("FG"), activebackground=c("PANEL2"), activeforeground=c("FG"),
                       highlightthickness=1, highlightbackground=c("BORDER"), highlightcolor=c("ACCENT"),
                       bd=0, relief="flat", font=("Segoe UI", 9), padx=9, pady=5, anchor="w", takefocus=True)
        choices = menu["menu"]
        choices.configure(bg=c("PANEL"), fg=c("FG"), activebackground=c("USER_BG"),
                          activeforeground=c("FG"), tearoff=0, font=("Segoe UI", 9))
        choices.delete(0, "end")
        for value, text in labels.items():
            choices.add_command(label=text, command=lambda v=value: var.set(v))
        var.trace_add("write", lambda *_: display.set(labels.get(var.get(), var.get())))
        return menu

    def _build_stt_picker(self, f) -> None:
        from .voice.stt import parse_stt_role, whisper_model_ids, whisper_model_label

        tk, c = self.tk, self._c
        current_role = str(self.cfg.get("roles.stt", "") or "")
        _provider, current_model = parse_stt_role(current_role)
        ids = whisper_model_ids()
        if current_model not in ids:
            current_model = "small"
        box = tk.Frame(f, bg=c("PANEL2"), padx=12, pady=8)
        box.pack(fill="x", pady=(12, 0))
        tk.Label(
            box, text=T("Voz: modelo de transcrição (STT)", "Voice: transcription model (STT)", "Voz: modelo de transcripción (STT)"),
            bg=c("PANEL2"), fg=c("FG"), font=("Segoe UI", 10, "bold"), anchor="w",
        ).pack(fill="x")
        self._stt_label_map: dict[str, str] = {whisper_model_label(mid): mid for mid in ids}
        self.stt_label_var = tk.StringVar(value=whisper_model_label(current_model))
        self._stt_dirty = False
        try:
            self.stt_label_var.trace_add("write", lambda *_a: setattr(self, "_stt_dirty", True))
        except Exception:
            pass
        row = tk.Frame(box, bg=c("PANEL2"))
        row.pack(fill="x", pady=(6, 0))
        om = tk.OptionMenu(row, self.stt_label_var, *self._stt_label_map)
        try:
            om.configure(
                bg=c("PANEL"), fg=c("FG"), activebackground=c("ACCENT"), activeforeground=c("BG"),
                highlightthickness=1, highlightbackground=c("BORDER"), bd=0, font=("Segoe UI", 9), padx=8, pady=3,
                cursor="hand2",
            )
            om["menu"].configure(
                bg=c("PANEL"), fg=c("FG"), activebackground=c("ACCENT"), activeforeground=c("BG"), font=("Segoe UI", 9),
                tearoff=0,
            )
        except Exception:
            pass
        om.pack(side="left")
        self.stt_download_btn = self._button(
            row, T("Baixar modelo", "Download model", "Descargar modelo"), self._download_stt_model, small=True,
        )
        self.stt_download_btn.pack(side="left", padx=(8, 0))
        self.stt_status_lbl = tk.Label(
            box, text=T(f"atual: {current_role}", f"current: {current_role}", f"actual: {current_role}"),
            bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w", justify="left", wraplength=640,
        )
        self.stt_status_lbl.pack(fill="x", pady=(6, 0))

    def _stt_choice(self) -> str:
        """Selected whisper model, only when the user actually changed the picker."""
        if not hasattr(self, "stt_label_var") or not getattr(self, "_stt_dirty", False):
            return ""
        return self._stt_label_map.get(self.stt_label_var.get(), "")

    def _download_stt_model(self) -> None:
        from .voice.stt import download_whisper_model, normalize_stt_role

        model = getattr(self, "_stt_label_map", {}).get(self.stt_label_var.get(), "") if hasattr(self, "stt_label_var") else ""
        if not model:
            return
        btn = getattr(self, "stt_download_btn", None)
        lbl = getattr(self, "stt_status_lbl", None)
        if btn is not None:
            try:
                btn.configure(state="disabled")
            except Exception:
                pass
        box: dict[str, Any] = {"done": False, "path": "", "err": "", "msg": T("Baixando…", "Downloading…", "Descargando…"), "frac": None}

        def progress(msg: str, frac: float | None = None) -> None:
            box["msg"], box["frac"] = msg, frac

        def work() -> None:
            try:
                box["path"] = download_whisper_model(model, progress=progress)
            except Exception as exc:  # noqa: BLE001 - shown in the UI
                box["err"] = str(exc)
            box["done"] = True

        def poll() -> None:
            if not box["done"]:
                if lbl is not None:
                    frac = box["frac"]
                    pct = f" {int(frac * 100)}%" if isinstance(frac, int | float) else ""
                    try:
                        lbl.configure(text=str(box["msg"]) + pct, fg=self._c("DIM"))
                    except Exception:
                        pass
                try:
                    self._schedule(100, poll)
                except Exception:
                    pass
                return
            if box["err"]:
                if lbl is not None:
                    try:
                        lbl.configure(text="✗ " + str(box["err"]), fg=self._c("ERR"))
                    except Exception:
                        pass
            else:
                role = normalize_stt_role(model)
                try:
                    self.cfg.set("roles.stt", role)
                    self.cfg.save()
                except Exception:
                    pass
                self._stt_dirty = False
                if lbl is not None:
                    try:
                        lbl.configure(
                            text=T(f"✓ {model} baixado e selecionado ({role})", f"✓ {model} downloaded and selected ({role})", f"✓ {model} descargado y seleccionado ({role})"),
                            fg=self._c("OK"),
                        )
                    except Exception:
                        pass
                try:
                    self._refresh_summary()
                except Exception:
                    pass
            if btn is not None:
                try:
                    btn.configure(state="normal")
                except Exception:
                    pass

        threading.Thread(target=work, name="bemtevi-stt-download", daemon=True).start()
        try:
            self._schedule(100, poll)
        except Exception:
            pass

    def _copy_mcp(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(integ.snippet_mcp_json())
        self.status_lbl.configure(text=T("JSON do MCP copiado.", "MCP JSON copied.", "JSON de MCP copiado."), fg=self._c("OK"))

    def _build_integrations(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("integrations.head"), T(
            "Hermes recomendado · O plugin nativo inicia bemtevi mcp via stdio.\nUse o botão no Desktop. Evite ativar também mcp_servers.bemtevi.",
            "Recommended for Hermes · The native plugin starts bemtevi mcp over stdio.\nUse the Desktop button. Avoid also enabling mcp_servers.bemtevi.",
            "Recomendado para Hermes · El plugin nativo inicia bemtevi mcp por stdio.\nUsa el botón en Desktop. Evita activar también mcp_servers.bemtevi.",
        ))
        self._button(f, T("Copiar JSON MCP para outro cliente", "Copy MCP JSON for another client",
                          "Copiar JSON MCP para otro cliente"), self._copy_mcp).pack(anchor="w", pady=(0, 10))
        for target in ("hermes", "opencode", "claude-code"):
            row = tk.Frame(f, bg=c("PANEL2"), padx=13, pady=11,
                           highlightbackground=c("BORDER"), highlightthickness=1)
            row.pack(fill="x", pady=4)
            var = tk.BooleanVar(value=False)
            self._integ_vars[target] = var
            var.trace_add("write", lambda *_, t=target: self._integration_changed(t))
            tk.Checkbutton(
                row, text=INTEGRATION_LABELS[target], variable=var, bg=c("PANEL2"), fg=c("FG"), selectcolor=c("PANEL"),
                activebackground=c("PANEL2"), activeforeground=c("FG"), font=("Segoe UI", 10, "bold"), anchor="w",
            ).pack(fill="x")
            label = tk.Label(row, text=T("Detectando…", "Detecting…", "Detectando…"), bg=c("PANEL2"),
                             fg=c("DIM"), font=("Segoe UI", 9), anchor="w", justify="left", wraplength=400)
            self._wrap(label).pack(fill="x", padx=(20, 0), pady=(3, 0))
            self._integration_labels[target] = label
        self._populate_integration_status()
        self._build_hermes_profile_picker(f)

    def _integration_changed(self, target: str) -> None:
        if not self._updating_integrations:
            self._integration_touched.add(target)

    def _populate_integration_status(self) -> None:
        info = self._integration_info
        if info is None:
            return
        st = info.get("status", {})
        detected = info.get("detected", {})
        c = self._c
        for target, label in self._integration_labels.items():
            key = integration_status_prefix(target)
            ok_skill, ok_cfg = bool(st.get(f"{key}_skill")), bool(st.get(f"{key}_config"))
            ok_native = bool(st.get(f"{key}_native"))
            selected = bool(detected.get(target)) or ok_skill or ok_cfg or ok_native
            if target == "hermes" and ok_cfg:
                selected = False
            if target not in self._integration_touched:
                # Once the review is visible the operator has already seen these
                # selections. Never add a late installation to the reviewed set.
                if self.steps[self.step_idx] != "done":
                    self._updating_integrations = True
                    try:
                        self._integ_vars[target].set(selected)
                    finally:
                        self._updating_integrations = False
            state_code = integration_state(st, target)
            state_txt = {
                "installed": T("instalado", "installed", "instalado"),
                "partial": T("parcial", "partial", "parcial"),
                "missing": T("não configurado", "not configured", "no configurado"),
            }[state_code]
            if target == "hermes" and ok_cfg:
                state_txt = T("MCP direto · marque para migrar", "Direct MCP · select to migrate", "MCP directo · marca para migrar")
                if ok_native and st.get("hermes_enabled", True):
                    state_txt = T("Duas configurações · revise", "Two configurations · review", "Dos configuraciones · revisa")
            color = c("OK") if state_code == "installed" else (c("WARN") if state_code == "partial" else c("DIM"))
            label.configure(text=state_txt, fg=color)

    def _profile_labels(self, info: dict[str, Any]) -> tuple[dict[str, str], str]:
        profiles = list(info.get("profiles") or [])
        active = str(info.get("active") or "")
        configured = str(self.cfg.get("popup.hermes_profile", "") or "").strip()
        if configured and configured not in profiles:
            profiles.append(configured)
        active_txt = T(f"ativa agora: {active}", f"active now: {active}", f"activo ahora: {active}") if active else T("nenhum perfil ativo detectado", "no active profile detected", "ningún perfil activo detectado")
        if self._integration_info is None:
            active_txt = T("detectando…", "detecting…", "detectando…")
        auto_lbl = T(f"Automático — seguir o Hermes ({active_txt})", f"Automatic — follow Hermes ({active_txt})", f"Automático — seguir a Hermes ({active_txt})")
        mapping: dict[str, str] = {auto_lbl: ""}
        for name in profiles:
            lbl = f"{name}" + (T("  • ativo agora", "  • active now", "  • activo ahora") if name == active else "")
            mapping[lbl] = name
        default_lbl = next((lbl for lbl, nm in mapping.items() if nm == configured), auto_lbl)
        return mapping, default_lbl

    def _build_hermes_profile_picker(self, f) -> None:
        tk, c = self.tk, self._c
        self._hermes_profile_map, default_lbl = self._profile_labels((self._integration_info or {}).get("profiles", {}))
        choices = list(self._hermes_profile_map)
        self.hermes_profile_var = tk.StringVar(value=default_lbl)
        box = tk.Frame(f, bg=c("PANEL2"), padx=13, pady=11, highlightthickness=1, highlightbackground=c("BORDER"))
        box.pack(fill="x", pady=(10, 2))
        top = tk.Frame(box, bg=c("PANEL2"))
        top.pack(fill="x")
        tk.Label(
            top, text=T("Perfil do Hermes (motor Hermes):", "Hermes profile (Hermes engine):", "Perfil de Hermes (motor Hermes):"), bg=c("PANEL2"), fg=c("FG"), font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")
        om = self._hermes_profile_menu = tk.OptionMenu(top, self.hermes_profile_var, *choices)
        try:
            om.configure(
                bg=c("PANEL"), fg=c("FG"), activebackground=c("ACCENT"), activeforeground=c("BG"),
                highlightthickness=1, highlightbackground=c("BORDER"), bd=0, font=("Segoe UI", 9), padx=8, pady=3,
                cursor="hand2",
            )
            om["menu"].configure(
                bg=c("PANEL"), fg=c("FG"), activebackground=c("ACCENT"), activeforeground=c("BG"), font=("Segoe UI", 9),
                tearoff=0,
            )
        except Exception:
            pass
        om.pack(fill="x", pady=(7, 0))
        self._wrap(tk.Label(
            box,
            text=T(
                "O bemtevi usa este perfil quando o motor escolhido é Hermes. Em Automático ele segue o perfil ativo "
                "do Hermes Desktop; escolher um perfil aqui fixa a escolha e vale já no próximo turno do popup.",
                "bemtevi uses this profile when the selected engine is Hermes. On Automatic it follows the active profile "
                "of Hermes Desktop; picking a profile here pins the choice and applies on the popup's next turn.",
                "bemtevi usa este perfil cuando el motor elegido es Hermes. En Automático sigue el perfil activo "
                "de Hermes Desktop; elegir un perfil aquí fija la elección y vale ya en el próximo turno del popup.",
            ),
            bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w", justify="left", wraplength=540,
        ), 540).pack(fill="x", pady=(6, 0))

    def _populate_profiles(self) -> None:
        if not hasattr(self, "_hermes_profile_menu") or self._integration_info is None:
            return
        selected = self._hermes_profile_map.get(self.hermes_profile_var.get(), "")
        mapping, default = self._profile_labels(self._integration_info.get("profiles", {}))
        label = next((key for key, value in mapping.items() if value == selected), default)
        menu = self._hermes_profile_menu["menu"]
        menu.delete(0, "end")
        for key in mapping:
            menu.add_command(label=key, command=lambda value=key: self.hermes_profile_var.set(value))
        self._hermes_profile_map = mapping
        self.hermes_profile_var.set(label)

    def _build_done(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, T("Revise suas escolhas", "Review your settings", "Revisa tus ajustes"),
                      T("Confira o que será aplicado ao salvar.", "Check what will be applied when you save.",
                        "Comprueba qué se aplicará al guardar."))
        self.summary_rows = tk.Frame(f, bg=c("PANEL"))
        self.summary_rows.pack(fill="x")
        self.summary_lbl = tk.Label(
            f, text="", bg=c("PANEL2"), fg=c("FG"), font=("Consolas", 9), justify="left", anchor="nw", padx=12, pady=10,
            wraplength=555,
        )
        btns = self.summary_actions = tk.Frame(f, bg=c("PANEL"))
        btns.pack(fill="x", pady=(14, 0))
        self._button(btns, tr("btn.test"), self._test_demo, primary=False).pack(side="left")
        if not self._embedded:
            self._open_popup_button = self._button(btns, T("Abrir barra", "Open bar", "Abrir barra"), self._open_popup, primary=False)
            self._open_popup_button.pack(side="left", padx=(8, 0))
            self._button(btns, T("Abrir Console", "Open Console", "Abrir Consola"), self._open_console, primary=False).pack(side="left", padx=(8, 0))
        else:
            self._button(btns, tr("btn.back_chat"), self._close, primary=False).pack(side="left", padx=(8, 0))

    # ------------------------------------------------------------------ navigation / actions
    def _show_step(self, idx: int) -> None:
        if self._saving:
            return
        self.step_idx = max(0, min(len(self.steps) - 1, idx))
        c = self._c
        key = self.steps[self.step_idx]
        if key == "done":
            for previous in ("model", "safety", "integrations"):
                self._frame(previous)
        frame = self._frame(key)
        if self._page_key != key:
            old = self._step_frames.get(self._page_key)
            if old is not None:
                old.pack_forget()
            frame.pack(fill="both", expand=True)
            self.viewport.yview_moveto(0)
            self._page_key = key
            self.status_lbl.configure(text="", fg=c("DIM"))
        self.progress_label.configure(text=f"{T('Etapa', 'Step', 'Paso')}  {self.step_idx + 1} / {len(self.steps)}")
        from .bar_ui import mix

        for i, (k, b) in enumerate(self._step_buttons.items()):
            self.progress_segments[i].configure(bg=c("ACCENT") if i <= self.step_idx else c("BORDER"))
            bg = c("USER_BG") if k == key else c("BG")
            b.configure(bg=bg, activebackground=mix(bg, c("FG"), 0.11),
                        fg=c("FG") if k == key else c("DIM"),
                        highlightbackground=c("ACCENT") if k == key else c("BG"))
        if key == "model":
            self._update_key_status()
        if key == "integrations":
            self._populate_integration_status()
        last = self.step_idx == len(self.steps) - 1
        self.btn_back.configure(state="normal" if self.step_idx > 0 else "disabled", fg=c("FG") if self.step_idx > 0 else c("DIM"))
        self.btn_next.configure(text=(tr("btn.finish") if self.mode == "onboard" else tr("btn.save")) if last else tr("btn.next"))
        if key == "done":
            self._refresh_summary()
        self._layout_changed()

    def _next(self) -> None:
        if self.steps[self.step_idx] == "model":
            try:
                chosen = self._chosen_planner()
                select_model(Config(), chosen)
                if self.key_var.get().strip():
                    _validate_key(normalize_provider_id(chosen.partition(":")[0]), self.key_var.get())
            except ValueError:
                self.status_lbl.configure(text=T(
                    "Confira o modelo e use o campo de chave separado.",
                    "Check the model and use the separate key field.",
                    "Comprueba el modelo y usa el campo de clave separado.",
                ), fg=self._c("WARN"))
                return
        if self.step_idx >= len(self.steps) - 1:
            self._finish()
            return
        self._show_step(self.step_idx + 1)

    def _back(self) -> None:
        if self.step_idx > 0:
            self._show_step(self.step_idx - 1)

    def _chosen_planner(self) -> str:
        model = self.model_var.get().strip() if hasattr(self, "model_var") else "deepseek-v4.1-flash"
        p = next((x for x in PRESETS if x["id"] == self._preset_id), PRESETS[0])
        return compose_planner(p["prefix"], model)

    def _refresh_summary(self) -> None:
        if not hasattr(self, "summary_lbl"):
            return
        env_name = key_for_spec(self.cfg, self._chosen_planner())
        key_line = self._key_status(env_name)[1]
        if env_name and self.key_var.get().strip():
            key_line = f"{env_name}: " + T("vou salvar a chave digitada (DPAPI)", "will save the typed key (DPAPI)", "guardaré la clave escrita (DPAPI)")
        integs = [t for t, v in self._integ_vars.items() if v.get()]
        def onoff(on):
            return T("ligado", "on", "activado") if on else T("desligado", "off", "desactivado")
        stt_now = self._stt_choice() or str(self.cfg.get("roles.stt", "") or "")
        rows = [
            (T("Modelo", "Model", "Modelo"), self._chosen_planner()),
            (T("Chave", "Key", "Clave"), key_line),
            (T("Voz", "Voice", "Voz"), stt_now or T("Padrão", "Default", "Predeterminado")),
            (T("Segurança", "Safety", "Seguridad"), self.mode_var.get()),
            (T("Consentimento ao provedor", "Provider consent", "Consentimiento al proveedor"),
             T("Sim", "Yes", "Sí") if self.consent_var.get() else T("Não", "No", "No")),
            (T("Aparência e idioma", "Look and language", "Apariencia e idioma"),
             f"{self.theme_var.get()}  ·  {self.compact_var.get()}  ·  {self.lang_var.get()}"),
            (T("Segundo plano", "Background mode", "Segundo plano"), onoff(bool(self.bg_var.get()))),
            (T("Mãos livres", "Hands-free", "Manos libres"), onoff(bool(self.listen_var.get()))),
            (T("Integrações a instalar", "Integrations to install", "Integraciones a instalar"),
             ", ".join(INTEGRATION_LABELS.get(t, t) for t in integs) or T("Nenhuma", "None", "Ninguna")),
            (T("Perfil Hermes", "Hermes profile", "Perfil Hermes"), self._hermes_profile_label()),
        ]
        self.summary_lbl.pack_forget()
        self.summary_rows.pack(fill="x", before=self.summary_actions)
        self._settings_rows(self.summary_rows, rows)

    def _hermes_profile_label(self) -> str:
        try:
            lbl = self.hermes_profile_var.get() if hasattr(self, "hermes_profile_var") else ""
        except Exception:
            lbl = ""
        val = getattr(self, "_hermes_profile_map", {}).get(lbl, "")
        return T(f"{val} (fixo)", f"{val} (fixed)", f"{val} (fijo)") if val else T("Automático (segue o perfil ativo do Hermes)", "Automatic (follows the active Hermes profile)", "Automático (sigue el perfil activo de Hermes)")

    def _finish(self) -> None:
        if getattr(self, "_saving", False):
            return
        self._refresh_summary()
        env_name = key_for_spec(self.cfg, self._chosen_planner())
        key_val = self.key_var.get().strip()
        hp_lbl = self.hermes_profile_var.get() if hasattr(self, "hermes_profile_var") else ""
        hp_name = getattr(self, "_hermes_profile_map", {}).get(hp_lbl, "")
        integs = [t for t, v in self._integ_vars.items() if v.get()]
        args = dict(
            select_engine=self._route_selected or self.mode == "onboard",
            planner_spec=self._chosen_planner(), safety_mode=self.mode_var.get(), theme=self.theme_var.get(),
            language=self.lang_var.get(), compact_style=self.compact_var.get(),
            background=bool(self.bg_var.get()), listen=bool(self.listen_var.get()),
            consent=bool(self.consent_var.get()),
            env_key_name=env_name if (env_name and key_val) else "", env_key_value=key_val,
            integrations=integs, hermes_profile=hp_name, stt_model=self._stt_choice(),
        )
        # Saving may run slow integration setup (e.g. `hermes plugins enable`, ~10 s): never block the Tk loop.
        self._saving = True
        try:
            self.status_lbl.configure(text=T("Salvando…", "Saving…", "Guardando…"), fg=self._c("DIM"))
            self.btn_next.configure(state="disabled", text=T("Salvando…", "Saving…", "Guardando…"))
            self.root.configure(cursor="watch")
        except Exception:
            pass

        box: dict[str, Any] = {"done": False, "res": None, "exc": None}

        def work() -> None:
            # Worker thread: never touch Tk here (Tkinter is not thread-safe); the UI polls `box`.
            try:
                box["res"] = apply_onboarding(self.cfg, **args)
            except Exception as err:  # noqa: BLE001 - reported in the UI
                box["exc"] = err
            box["done"] = True

        def poll() -> None:
            if box["done"]:
                self._finish_done(box["res"], box["exc"])
                return
            try:
                self._schedule(40, poll)
            except Exception:
                pass

        threading.Thread(target=work, name="bemtevi-settings-save", daemon=True).start()
        try:
            self._schedule(40, poll)
        except Exception:
            pass

    def _finish_done(self, res: Any, exc: BaseException | None) -> None:
        if not exc and res:
            if self.key_var.get().strip():
                if self._saved_names is None:
                    self._saved_names = set()
                self._saved_names.add(self._key_name)
            self.key_var.set("")
        self._saving = False
        try:
            self.root.configure(cursor="")
        except Exception:
            pass
        try:
            self.btn_next.configure(state="normal")
            self._show_step(self.step_idx)  # restores the localized button label/state
        except Exception:
            pass
        self.summary_rows.pack_forget()
        self.summary_lbl.pack(fill="x", before=self.summary_actions)
        self.viewport.yview_moveto(0)
        if exc is not None or res is None:
            if exc is not None:
                text = T(f"✗ Não consegui salvar: {type(exc).__name__}: {exc}", f"✗ Could not save: {type(exc).__name__}: {exc}", f"✗ No pude guardar: {type(exc).__name__}: {exc}")
            else:
                text = T("✗ Não consegui salvar.", "✗ Could not save.", "✗ No pude guardar.")
            try:
                self.status_lbl.configure(text=T("Erro ao salvar.", "Error saving.", "Error al guardar."), fg=self._c("ERR"))
                self.summary_lbl.configure(text=text)
            except Exception:
                pass
            return
        self.result = res
        lines = [
            T("✔ Configuração salva!", "✔ Settings saved!", "✔ ¡Configuración guardada!"),
            f"config: {res['config_path']}",
            f"planner: {res['planner']} · " + T("modo: ", "mode: ", "modo: ") + str(res['safety_mode']),
            T("consentimentos novos: ", "new consents: ", "consentimientos nuevos: ") + (", ".join(res['consents']) if res['consents'] else T("nenhum", "none", "ninguno")),
        ]
        for target, out in res.get("installed", {}).items():
            if out.get("error"):
                lines.append(f"✗ {INTEGRATION_LABELS.get(target, target)}: {out['error']}")
            else:
                lines.append(f"✓ {INTEGRATION_LABELS.get(target, target)}: {out.get('note', T('instalado', 'installed', 'instalado'))}")
        for n in res.get("notes", []):
            lines.append("• " + n)
        lines.append(T("Dica: feche e reabra o agente (OpenCode/Hermes/Claude Code) para ele recarregar o MCP/skill.", "Tip: close and reopen the agent (OpenCode/Hermes/Claude Code) so it reloads the MCP/skill.", "Consejo: cierra y vuelve a abrir el agente (OpenCode/Hermes/Claude Code) para que recargue el MCP/skill."))
        if self._embedded:
            lines.append(T("• Tema e idioma valem ao reabrir o bemtevi; o resto já vale no próximo turno.", "• Theme and language apply after reopening bemtevi; everything else applies on the next turn.", "• Tema e idioma se aplican al reabrir bemtevi; el resto ya vale en el próximo turno."))
            lang_changed = str(res.get("language", "")) != getattr(self, "_lang_at_open", str(self.cfg.get("ui.language", "pt")))
            if lang_changed:
                lines.append(T("• Idioma alterado: as Configurações já estão no idioma novo; reabra o bemtevi para aplicar no app todo.", "• Language changed: Settings is already in the new language; reopen bemtevi to apply it to the whole app.", "• Idioma cambiado: Configuración ya está en el nuevo idioma; vuelve a abrir bemtevi para aplicarlo a toda la app."))
        text = "\n".join(lines)
        try:
            self.status_lbl.configure(text=T("Configuração salva.", "Settings saved.", "Configuración guardada."), fg=self._c("OK"))
            self.summary_lbl.configure(text=text)
        except Exception:
            pass
        self.pal = palette(self.theme_var.get() if hasattr(self, "theme_var") else self.theme_name)
        if self._embedded and self._on_saved_cb is not None:
            try:
                self._on_saved_cb(self.result)
            except Exception:
                pass

    def _test_demo(self) -> None:
        if getattr(self, "_testing", False):
            return
        self._testing = True
        self.status_lbl.configure(text=T("Rodando demo no desktop simulado…", "Running simulated demo…", "Ejecutando demo simulada…"))
        result: list[str] = []

        def work():
            msg = ""
            try:
                from .runtime import Runtime

                rt = Runtime(Config(), fake=True, headless=True, no_hooks=True)
                res = rt.run_goal("mostra uma anotação de teste", planner="fake:callout", decider="local",
                                  mode="guide", use_instant=False, interactive=False)
                msg = T(f"Demo offline: status={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run salvo para você ver no Console)", f"Offline demo: status={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run saved so you can inspect it in the Console)", f"Demo offline: estado={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run guardado para que lo veas en la Consola)")
            except Exception as exc:
                msg = T(f"Demo falhou: {type(exc).__name__}: {exc}", f"Demo failed: {type(exc).__name__}: {exc}", f"La demo falló: {type(exc).__name__}: {exc}")
            result.append(msg)

        def poll():
            if self._closed:
                return
            if not result:
                self._schedule(80, poll)
                return
            self._testing = False
            self.status_lbl.configure(text=result[0])

        threading.Thread(target=work, name="bemtevi-onboard-demo", daemon=True).start()
        self._schedule(80, poll)

    def _open_popup(self) -> None:
        if self._closed or self._saving or getattr(self, "_opening_popup", False):
            return
        self._opening_popup = True
        button = getattr(self, "_open_popup_button", None)
        if button is not None:
            button.configure(state="disabled")
        self.status_lbl.configure(text=T("Abrindo barra…", "Opening bar…", "Abriendo barra…"), fg=self._c("DIM"))
        result: list[bool] = []

        def work():
            try:
                from .popup import ensure_popup

                ok, _ = ensure_popup(show=True, quiet=True)
                result.append(ok)
            except Exception:
                result.append(False)

        def poll():
            if self._closed:
                return
            if not result:
                self._schedule(40, poll)
                return
            self._opening_popup = False
            if button is not None:
                button.configure(state="normal")
            self.status_lbl.configure(
                text=T("Barra aberta", "Bar opened", "Barra abierta") if result[0] else T(
                    "Não foi possível abrir a barra. Tente novamente.",
                    "Could not open the bar. Try again.",
                    "No se pudo abrir la barra. Inténtalo de nuevo.",
                ),
                fg=self._c("OK" if result[0] else "ERR"),
            )

        threading.Thread(target=work, name="bemtevi-open-bar", daemon=True).start()
        self._schedule(40, poll)

    def _open_console(self) -> None:
        try:
            subprocess.Popen([sys.executable, "-m", "bemtevi", "console"])
        except Exception:
            pass

    def _close(self) -> None:
        if self._saving:
            return
        if self._closed:
            return
        self._closed = True
        self._cancel_jobs()
        if self._embedded:
            cb = self._on_close_cb
            if cb is not None:
                try:
                    cb()
                except Exception:
                    pass
            return
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> int:
        if self._embedded:
            return 0
        self.root.mainloop()
        return 0


def run_setup_app(*, mode: str = "onboard", config: Config | None = None, initial_step: int = 0) -> int:
    app = SetupApp(mode=mode, config=config, initial_step=initial_step)
    return app.run()


__all__ = [
    "OLLAMA_DEFAULT_URL", "OLLAMA_TIMEOUT_S", "PRESETS", "SetupApp", "apply_onboarding", "compose_planner",
    "preset_for_spec", "env_key_status", "detection_summary", "integration_detected", "integration_status_prefix",
    "list_ollama_models", "ollama_base_url", "run_setup_app",
]
