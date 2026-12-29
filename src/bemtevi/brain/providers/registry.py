"""Provider registry: `provider:model` specs → provider instances and live model catalogs."""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict
from typing import Any

from ...config import CLIENT_MODELS, Config, normalize_provider_id, split_spec
from .base import ChatProvider, ModelCard, ProviderError
from .fake import FakeProvider
from .native_api import VisionAPI
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatProvider

CATALOG_TTL_S = 6 * 3600
_CACHE_FILE = "models.json"


def new_session_id() -> str:
    return "ses_bemtevi_" + uuid.uuid4().hex[:16]


def _env_key(config: Config, pid: str, default_env: str) -> tuple[str | None, str]:
    cfg = config.provider_cfg(pid)
    env = str(cfg.get("api_key_env") or default_env)
    key = os.environ.get(env) or (cfg.get("api_key") or None)
    return (str(key) if key else None), env


def _default_opts(config: Config) -> dict[str, Any]:
    eff = config.get("planner.reasoning_effort", "") or None
    if isinstance(eff, str) and eff.strip().lower() in ("none", "off", "default"):
        eff = None
    temp = config.get("planner.temperature")
    if isinstance(temp, str) and not temp.strip():
        temp = None  # old configs saved `temperature = ""` for the None default
    return {"reasoning_effort": eff, "temperature": temp}


def _auto_effort(config: Config, pid: str, model: str, opts: dict[str, Any]) -> None:
    """When the user did not pick an effort, use 'low' for models whose catalog lists it (faster, less thinking)."""
    if opts.get("reasoning_effort") or pid == "fake":
        return
    try:
        entry = (_load_cache(config).get("providers") or {}).get(pid) or {}
        for m in entry.get("models", []):
            if m.get("id") == model:
                efforts = (m.get("extra") or {}).get("efforts") or []
                if "low" in efforts:
                    opts["reasoning_effort"] = "low"
                return
    except Exception:
        return


def create_provider(spec: str, config: Config, session_id: str | None = None) -> ChatProvider:
    pid, model = split_spec(spec)
    sid = session_id or new_session_id()
    cfg = config.provider_cfg(pid)
    timeout_s = float(config.get("planner.timeout_s", 90) or 90)
    opts = _default_opts(config)

    if pid == "fake":
        return FakeProvider(spec, model, sid)

    if pid == "opencode-go":
        key, env = _env_key(config, pid, "OPENCODE_API_KEY")
        base = str(cfg.get("base_url") or "https://opencode.ai/inference/go/openai/v1")
        models_url = str(cfg.get("models_url") or "https://opencode.ai/inference/go/v1/models")
        _auto_effort(config, pid, model, opts)
        return OpenAICompatProvider(
            spec, model, base_url=base, api_key=key, api_key_env=env, models_url=models_url,
            session_id=sid, extra_headers={"x-opencode-session": sid}, timeout_s=timeout_s,
            default_opts=opts, require_key=True,
        )

    if pid == "ollama":
        base = str(cfg.get("base_url") or "http://127.0.0.1:11434/v1")
        key = os.environ.get("OLLAMA_API_KEY") or None
        return OllamaProvider(spec, model, base_url=base, api_key=key, session_id=sid, timeout_s=timeout_s, default_opts=opts)

    if pid in ("lmstudio", "vllm"):
        default_base = "http://127.0.0.1:1234/v1" if pid == "lmstudio" else "http://127.0.0.1:8000/v1"
        base = str(cfg.get("base_url") or default_base)
        key = os.environ.get("LMSTUDIO_API_KEY" if pid == "lmstudio" else "VLLM_API_KEY") or None
        return OpenAICompatProvider(spec, model, base_url=base, api_key=key, api_key_env="", session_id=sid, timeout_s=timeout_s, require_key=False, default_opts=opts)

    if pid == "openai-compatible":
        base = str(cfg.get("base_url") or "")
        if not base:
            raise ProviderError("defina providers.openai_compatible.base_url (ex.: http://127.0.0.1:1234/v1) em config.toml")
        key, env = _env_key(config, pid, "OPENAI_COMPATIBLE_API_KEY")
        return OpenAICompatProvider(spec, model, base_url=base, api_key=key, api_key_env=env, session_id=sid, timeout_s=timeout_s, require_key=False, default_opts=opts)

    if pid in ("openai", "anthropic"):
        key, env = _env_key(config, pid, f"{pid.upper()}_API_KEY")
        base = str(cfg.get("base_url") or f"https://api.{pid}.com/v1").rstrip("/")
        cls = VisionAPI
        headers = {}
        if pid == "anthropic":
            headers["anthropic-version"] = str(cfg.get("version") or "2026-10-21")
        elif base != "https://api.openai.com/v1" or cfg.get("api_mode") == "chat-completions":
            # Preserve existing custom OpenAI-compatible routes.
            cls = OpenAICompatProvider
        return cls(f"{pid}:{model}", model, base_url=base, api_key=key, api_key_env=env,
                   session_id=sid, timeout_s=timeout_s, default_opts=opts, extra_headers=headers)

    if pid == "openrouter":
        key, env = _env_key(config, pid, "OPENROUTER_API_KEY")
        base = str(cfg.get("base_url") or "https://openrouter.ai/api/v1")
        return OpenAICompatProvider(spec, model, base_url=base, api_key=key, api_key_env=env, session_id=sid, timeout_s=timeout_s, default_opts=opts)

    if pid == "deepseek":
        key, env = _env_key(config, pid, "DEEPSEEK_API_KEY")
        base = str(cfg.get("base_url") or "https://api.deepseek.com/v1")
        return OpenAICompatProvider(spec, model, base_url=base, api_key=key, api_key_env=env, session_id=sid, timeout_s=timeout_s, default_opts=opts)

    raise ProviderError(f"provedor não suportado: {pid}")


def probe_provider(pid: str, config: Config) -> ChatProvider:
    """Provider instance only used to list models."""
    probe_model = "demo" if pid == "fake" else "probe"
    return create_provider(f"{pid}:{probe_model}", config)


def _card_from_dict(d: dict[str, Any]) -> ModelCard:
    known = {k: v for k, v in d.items() if k in ModelCard.__dataclass_fields__}
    return ModelCard(**known)


def _load_cache(config: Config) -> dict[str, Any]:
    from ...config import cache_dir

    p = cache_dir() / _CACHE_FILE
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cache(config: Config, data: dict[str, Any]) -> None:
    from ...config import cache_dir

    try:
        (cache_dir() / _CACHE_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def configured_catalogs(config: Config) -> list[str]:
    providers = ["opencode-go", "ollama", "fake"]
    for pid in ("openai", "anthropic", "openrouter", "deepseek", "openai-compatible", "lmstudio", "vllm"):
        if pid == "openai-compatible" and not config.provider_cfg(pid).get("base_url"):
            continue
        if _env_key(config, pid, f"{pid.upper()}_API_KEY")[0]:
            providers.append(pid)
    return providers


def client_catalog(pid: str) -> list[ModelCard]:
    """Use the active CLI account. Never mix a CLI picker with an API key or disk cache."""
    from ...codex_warm import list_codex_models
    from ...engines import find_exe
    from ...mcp_clients import list_claude_models

    executable = find_exe(CLIENT_MODELS[pid][0])
    if not executable:
        raise ProviderError(f"{pid}: CLI unavailable")
    try:
        rows = list_codex_models(executable) if pid == "codex" else list_claude_models(executable)
        cards = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("hidden"):
                continue
            model = row.get("id") if pid == "codex" else row.get("value")
            if not isinstance(model, str) or not model.strip() or model.startswith("-"):
                continue
            modalities = row.get("inputModalities")
            cards[model] = ModelCard(
                id=model, provider=pid, name=row.get("displayName") or model,
                tools=True, vision=not modalities or "image" in modalities,
                extra={"vision_known": bool(modalities)},
            )
        if cards:
            return list(cards.values())
    except Exception:
        # A client failure may include the CLI's account metadata or private paths.
        pass
    raise ProviderError(f"{pid}: model catalog unavailable. Check the CLI login.")


def list_all_models(
    config: Config,
    pids: list[str] | None = None,
    *,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Return {provider_id: {'models': [ModelCard], 'error': str|None, 'cached': bool}}."""
    pids = list(dict.fromkeys(normalize_provider_id(pid) for pid in (pids or configured_catalogs(config))))
    cache = _load_cache(config)
    out: dict[str, dict[str, Any]] = {}
    dirty = False
    now = time.time()
    for pid in pids:
        if pid in CLIENT_MODELS:
            try:
                out[pid] = {"models": client_catalog(pid), "error": None, "cached": False}
            except ProviderError as exc:
                out[pid] = {"models": [], "error": str(exc), "cached": False}
            continue
        entry = (cache.get("providers") or {}).get(pid)
        fresh = bool(entry and (now - float(entry.get("ts", 0)) < CATALOG_TTL_S) and entry.get("models"))
        if fresh and not refresh:
            out[pid] = {
                "models": [_card_from_dict(m) for m in entry["models"]],
                "error": None,
                "cached": True,
            }
            continue
        try:
            cards = probe_provider(pid, config).list_models()
            out[pid] = {"models": cards, "error": None, "cached": False}
            cache.setdefault("providers", {})[pid] = {"ts": now, "models": [asdict(c) for c in cards]}
            dirty = True
        except Exception as exc:
            err = str(exc)
            out[pid] = {"models": [], "error": err, "cached": False}
            if pid != "ollama":  # keep last good catalog for remote providers on transient failure
                if entry and entry.get("models"):
                    out[pid]["models"] = [_card_from_dict(m) for m in entry["models"]]
                    out[pid]["cached"] = True
    if dirty:
        _save_cache(config, cache)
    return out


def find_model_card(config: Config, spec: str, refresh: bool = False) -> ModelCard | None:
    try:
        pid, model = split_spec(spec)
    except Exception:
        return None
    data = list_all_models(config, [pid], refresh=refresh)
    for card in data.get(pid, {}).get("models", []):
        if card.id == model:
            return card
    return None
