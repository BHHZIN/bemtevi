"""bemtevi command line interface."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

from . import __version__
from .config import (
    CLIENT_MODELS,
    Config,
    active_model,
    config_dir,
    config_path,
    dumps_toml,
    runs_dir,
    select_model,
    split_spec,
)
from .core.journal import format_replay, list_runs, load_events, summarize_events
from .core.policy import mode_from_str
from .core.types import Mode

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _out(text: str = "") -> None:
    try:
        print(text)
    except Exception:
        pass


def _err(text: str) -> None:
    try:
        print(text, file=sys.stderr)
    except Exception:
        pass


def _parse_value(raw: str) -> Any:
    try:
        return tomllib.loads(f"v = {raw}")["v"]
    except Exception:
        return raw


def _resolve_run_dir(arg: str | None) -> Path | None:
    if arg and arg not in ("--last", "last"):
        p = Path(arg).expanduser()
        if p.is_dir():
            return p
        cand = runs_dir() / arg
        if cand.is_dir():
            return cand
    runs = list_runs(runs_dir())
    return runs[0] if runs else None


def _workspace_args(cfg: Config, args: argparse.Namespace) -> None:
    selector = getattr(args, "workspace", None)
    inherited = os.environ.get("BEMTEVI_WORKSPACE")
    if inherited and not getattr(args, "fake", False):
        if selector and selector != inherited:
            raise ValueError("A janela foi vinculada pelo operador do bemtevi.")
        selector = inherited
    if selector is not None:
        if not selector.strip():
            raise ValueError("Escolha o processo, título ou hwnd da janela do agente.")
        cfg.set("desktop.workspace", selector.strip())
    transport = getattr(args, "workspace_input", None) or (
        os.environ.get("BEMTEVI_WORKSPACE_INPUT") if selector else None
    )
    if transport:
        cfg.set("desktop.workspace_input", transport)
    elif selector is not None:
        cfg.set("desktop.workspace_input", "auto")
    if cfg.get("desktop.workspace"):
        if getattr(args, "background", None) is False or getattr(args, "fake", False):
            raise ValueError("A janela vinculada é incompatível com --foreground e --fake.")
        cfg.set("safety.private", True)
    elif transport:
        raise ValueError("--workspace-input exige uma janela em --workspace.")


def _runtime_from_args(args: argparse.Namespace, *, for_voice: bool = False):
    from .runtime import Runtime

    cfg = Config.load()
    _workspace_args(cfg, args)
    return Runtime(
        cfg,
        fake=bool(getattr(args, "fake", False)),
        headless=bool(getattr(args, "no_hud", False)),
        no_hooks=bool(getattr(args, "no_hooks", False)),
        assume_yes=bool(getattr(args, "yes", False)),
        background=getattr(args, "background", None),
    )


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

def _check_provider_model(cfg: Config, spec: str, role: str) -> list[tuple[str, str, str]]:
    """Return list of (level, title, detail) for a provider spec."""
    from .brain.providers.registry import list_all_models

    checks: list[tuple[str, str, str]] = []
    try:
        pid, model = split_spec(spec)
    except Exception as exc:
        return [("FAIL", f"{role}: spec inválida", f"{spec!r}: {exc}")]
    checks.append(("OK", f"{role} configurado", spec))

    if pid == "fake":
        checks.append(("OK", f"{role}: demo offline", "não precisa de chave nem rede"))
        return checks

    if pid == "opencode-go":
        key = os.environ.get("OPENCODE_API_KEY")
        checks.append(("OK", "OPENCODE_API_KEY presente", "lida do ambiente") if key else ("FAIL", "OPENCODE_API_KEY ausente", "defina no ambiente (OpenCode Go)"))
    elif pid == "ollama":
        checks.append(("OK", f"{role}: Ollama local", "http://127.0.0.1:11434"))
    else:
        env_name = str(cfg.provider_cfg(pid).get("api_key_env") or f"{pid.upper()}_API_KEY")
        if pid in ("lmstudio", "vllm", "openai-compatible"):
            checks.append(("OK", f"{role}: endpoint compatível", env_name))
        else:
            key = os.environ.get(env_name)
            checks.append(("OK", f"{env_name} presente", "lida do ambiente") if key else ("FAIL", f"{env_name} ausente", f"necessária para {spec}"))

    try:
        data = list_all_models(cfg, [pid], refresh=False)
        entry = data.get(pid, {})
        models = entry.get("models", [])
        if entry.get("error") and not models:
            lvl = "WARN" if pid == "ollama" else "FAIL"
            checks.append((lvl, f"{role}: catálogo de {pid} indisponível", str(entry.get("error"))[:160]))
        else:
            card = next((c for c in models if c.id == model), None)
            if card is None:
                checks.append(("WARN", f"{role}: modelo não está no catálogo de {pid}", f"{model!r} — confira o id"))
            else:
                if role == "planner":
                    if card.vision:
                        checks.append(("OK", "modelo enxerga imagens (visão)", f"{card.name} — preço {card.price_str()}/1M, Go mensal {card.usage_str()}"))
                    elif card.extra.get("vision_known", True):
                        checks.append(("FAIL", "modelo NÃO aceita imagem", f"{card.name} é só texto; escolha um modelo de visão para o planner"))
                    else:
                        checks.append(("WARN", "visão do modelo não declarada", f"{card.name}: o catálogo não informa; teste com --ping ou use outro"))
    except Exception as exc:
        checks.append(("WARN", f"{role}: não consegui checar o catálogo", f"{type(exc).__name__}: {exc}"))
    return checks


def cmd_doctor(args: argparse.Namespace) -> int:
    import importlib

    cfg = Config.load()
    checks: list[tuple[str, str, str]] = []

    def add(level: str, title: str, detail: str = "") -> None:
        checks.append((level, title, detail))

    add("OK", "bemtevi", f"v{__version__} — Python {sys.version.split()[0]} em {sys.platform}")
    if sys.platform != "win32":
        add("FAIL", "plataforma", "o MVP roda no Windows 10/11; em outros SOs só o modo --fake funciona")
    else:
        try:
            build = sys.getwindowsversion().build
            add("OK" if build >= 19041 else "WARN", "Windows build", str(build))
        except Exception:
            pass
        try:
            from .core.winapi import enable_dpi_awareness

            enable_dpi_awareness()
            add("OK", "DPI awareness", "processo per-monitor DPI aware")
        except Exception as exc:
            add("WARN", "DPI awareness", str(exc))

    for mod in ("mcp", "httpx", "yaml", "mss", "PIL", "pydantic"):
        try:
            importlib.import_module(mod)
            add("OK", f"dependência {mod}", "importada")
        except Exception as exc:
            add("FAIL", f"dependência {mod}", str(exc)[:120])
    for mod, what in (("uiautomation", "UI Automation"), ("win32gui", "pywin32")):
        try:
            importlib.import_module(mod)
            add("OK" if sys.platform == "win32" else "WARN", f"dependência {mod}", what)
        except Exception as exc:
            add("WARN" if sys.platform != "win32" else "FAIL", f"dependência {mod}", str(exc)[:120])
    # Optional voice stack
    try:
        import tkinter  # noqa: F401

        add("OK", "HUD (tkinter)", "disponível")
    except Exception as exc:
        add("WARN", "HUD (tkinter)", f"indisponível: {exc}")
    try:
        from .voice.stt import stt_available

        ok, detail = stt_available(cfg.role("stt"))
        add("OK" if ok else "WARN", "STT", detail)
    except Exception as exc:
        add("WARN", "STT", str(exc))
    try:
        from .voice.listen import mic_available

        ok, detail = mic_available()
        add("OK" if ok else "WARN", "microfone", detail)
    except Exception as exc:
        add("WARN", "microfone", str(exc))
    for mod, what in (("sounddevice", "áudio do popup"),):
        try:
            importlib.import_module(mod)
            add("OK", f"opcional {mod}", what)
        except Exception as exc:
            add("WARN", f"opcional {mod}", f"ausente ({str(exc)[:40]}) — instale o extra [voice] para {what}")
    native_info: dict[str, Any] = {}
    try:
        from .core.native import native_status

        native_info = native_status()
        if native_info.get("available"):
            add(
                "OK", "núcleo nativo (Rust)",
                f"bemtevi-core v{native_info.get('version', '?')} — captura/JPEG/UIA/stream nativos ({native_info.get('path', '')})",
            )
        else:
            add("WARN", "núcleo nativo (Rust)", f"{native_info.get('detail', 'indisponível')} — usando Python")
    except Exception as exc:
        add("WARN", "núcleo nativo (Rust)", str(exc)[:120])

    if sys.platform == "win32" and not args.offline:
        try:
            from .core.desktop import WindowsDesktop

            desk = WindowsDesktop()
            t0 = time.perf_counter()
            obs = desk.observe(include_image=True, include_elements=True)
            ms = int((time.perf_counter() - t0) * 1000)
            add("OK", "captura + UIA", f"{obs.image_size[0]}x{obs.image_size[1]}px, {len(obs.elements)} elementos, {ms} ms (captura {obs.capture_ms} ms, UIA {obs.uia_ms} ms)")
            if obs.foreground:
                add("OK", "janela em foco", f"{obs.foreground.title[:48]!r} [{obs.foreground.process}]")
            if not obs.elements:
                add("WARN", "elementos UIA", "nenhum elemento lido da janela em foco (alguns apps expõem pouco)")
            try:
                from .core.screen import list_monitors

                mons = list_monitors()
                desc = ", ".join(
                    f"{'primário' if m.get('is_primary') else 'secundário'} "
                    f"({m['left']},{m['top']} {m['width']}x{m['height']})"
                    for m in mons[:4]
                )
                add("OK", "monitores", f"{len(mons)} — {desc}" if desc else "nenhum monitor detectado")
            except Exception as exc:
                add("WARN", "monitores", str(exc)[:80])
            iso = bool(cfg.get("desktop.monitor_isolation", True))
            scope = cfg.get("safety.input_scope", "monitor")
            bg_type = bool(cfg.get("desktop.background_typing", True))
            restore = bool(cfg.get("desktop.focus_restore", True))
            add(
                "OK",
                "isolamento de monitor",
                ("ligado" if iso else "desligado (clássico)")
                + f" · escopo de entrada: {scope} · digitação background: {'sim' if bg_type else 'não'}"
                + f" · restaurar foco: {'sim' if restore else 'não'}",
            )
        except Exception as exc:
            add("WARN", "captura + UIA", f"{type(exc).__name__}: {exc}")

    own = bool(cfg.get("desktop.own_cursor", True))
    bg = bool(cfg.get("desktop.background", False))
    borrowed = str(cfg.get("desktop.own_cursor_fallback", "")).strip().lower() == "always"
    physical = sys.platform != "win32" and (
        cfg.get("desktop.background_fallback") is True if bg else borrowed or not own
    )
    add(
        "WARN" if physical else "OK",
        "mouse e teclado",
        "uso físico habilitado na configuração" if physical else "entrada física automática desativada",
    )
    if sys.platform == "win32":
        from .core.monitor_pen import monitor_pen_capability

        pen = monitor_pen_capability()
        add("OK", "caneta por monitor",
            "API experimental disponível; entrada independente ainda não qualificada"
            if pen.available else "API experimental indisponível")
    add("OK", "pasta de configuração", str(config_dir()))
    add("OK", "config.toml", str(config_path()) if config_path().exists() else "não existe ainda (usando padrões)")

    planner = args.spec or active_model(cfg)
    client = planner.partition(":")[0]
    decider = cfg.role("decider")
    if client in CLIENT_MODELS:
        cli = CLIENT_MODELS[client][0]
        add("OK" if shutil.which(cli) else "FAIL", f"MCP · {planner}", f"CLI {cli} (login separado)")
    else:
        checks.extend(_check_provider_model(cfg, planner, "planner"))
    if decider and decider not in ("local", "off", "none") and not decider.startswith("local"):
        checks.extend(_check_provider_model(cfg, decider, "decider"))
    else:
        add("OK", "decider", "local (heurísticas offline)")

    # consent
    from .core.consent import load_consents, provider_host

    try:
        pid, _ = (client, "") if client in CLIENT_MODELS else split_spec(planner)
        if pid == "fake":
            add("OK", "consentimento", "demo offline não envia nada")
        else:
            key = f"{pid}@mcp" if pid in CLIENT_MODELS else f"{pid}@{provider_host(planner, cfg)}"
            accepted = key in load_consents().get("accepted", [])
            add("OK" if accepted else "WARN", "consentimento do provedor", "aceito" if accepted else "ainda não aceito — rode `bemtevi consent --yes`")
    except Exception:
        pass

    from .integrations import integration_status

    st = integration_status()
    add(
        "OK" if st.get("hermes_ready", st["hermes_skill"] and (st["hermes_config"] or st.get("hermes_native"))) else "WARN",
        "Hermes Agent",
        f"skill={'ok' if st['hermes_skill'] else 'ausente'}, plugin_nativo={'ok' if st.get('hermes_native') else 'ausente'}, habilitado={'sim' if st.get('hermes_enabled') else 'não'}, mcp={'ok' if st['hermes_config'] else 'ausente'} — `bemtevi setup hermes --write`",
    )
    add(
        "OK" if st.get("opencode_ready", st["opencode_skill"] and (st["opencode_config"] or st.get("opencode_native"))) else "WARN",
        "OpenCode",
        f"skill={'ok' if st['opencode_skill'] else 'ausente'}, plugin_nativo={'ok' if st.get('opencode_native') else 'ausente'}, mcp={'ok' if st['opencode_config'] else 'ausente'} — `bemtevi setup opencode --write`",
    )
    add("OK" if st["claude_skill"] and st["claude_config"] else "WARN", "Claude Code", f"skill={'ok' if st['claude_skill'] else 'ausente'}, mcp={'ok' if st['claude_config'] else 'ausente'} — `bemtevi setup claude-code --write`")

    ping_result: dict[str, Any] | None = None
    if args.ping and client in CLIENT_MODELS:
        add("WARN", "ping", "A sessão MCP usa o login da CLI. Verifique com codex login status ou claude auth status.")
    elif args.ping:
        from .brain.providers.registry import create_provider

        spec = args.spec or planner
        t0 = time.perf_counter()
        try:
            prov = create_provider(spec, cfg)
            text = prov.chat(
                [
                    {"role": "system", "content": "Responda apenas: ok"},
                    {"role": "user", "content": "ping"},
                ],
                max_tokens=200,
                timeout_s=45,
            ).strip()
            ms = int((time.perf_counter() - t0) * 1000)
            ping_result = {"spec": spec, "ok": True, "ms": ms, "reply": text[:80]}
            add("OK", "ping", f"{spec} respondeu em {ms} ms: {text[:60]!r}")
        except Exception as exc:
            ping_result = {"spec": spec, "ok": False, "error": str(exc)[:200]}
            add("FAIL", "ping", f"{spec}: {str(exc)[:160]}")

    if args.json:
        _out(json.dumps({"checks": [{"level": l, "title": t, "detail": d} for l, t, d in checks], "ping": ping_result, "native": native_info}, ensure_ascii=False, indent=2))
    else:
        icon = {"OK": "[ok]  ", "WARN": "[aviso] ", "FAIL": "[falha] "}
        for level, title, detail in checks:
            _out(f"{icon.get(level, level)} {title}" + (f" — {detail}" if detail else ""))
    return 1 if any(l == "FAIL" for l, _, _ in checks) else 0


# ---------------------------------------------------------------------------
# models / choose
# ---------------------------------------------------------------------------

def _print_models(cfg: Config, pids: list[str], refresh: bool, vision_only: bool) -> int:
    from .brain.providers.registry import list_all_models

    data = list_all_models(cfg, pids, refresh=refresh)
    for pid, entry in data.items():
        _out(f"\n[{pid}]" + (" (cache)" if entry.get("cached") else ""))
        if entry.get("error"):
            _out(f"  erro: {entry['error']}")
        models = entry.get("models", [])
        shown = 0
        for c in models:
            if vision_only and not c.vision:
                continue
            flags = []
            if c.vision:
                flags.append("visão")
            if c.tools:
                flags.append("tools")
            if c.structured:
                flags.append("json")
            if c.featured:
                flags.append("destaque")
            extra = f"  go_mensal={c.usage_str()}" if pid == "opencode-go" else ""
            _out(f"  {c.spec:<46} {'/'.join(flags) or '-':<26} preço={c.price_str()}{extra}")
            shown += 1
        local_only = [c for c in models if not c.vision and pid in ("opencode-go", "ollama")]
        if vision_only and local_only:
            _out("  (modelos só-texto omitidos: " + ", ".join(c.id for c in local_only[:12]) + ")")
        if not models and not entry.get("error"):
            _out("  (nenhum modelo)")
        if not vision_only and shown == 0 and models:
            pass
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    from .brain.providers.registry import configured_catalogs

    cfg = Config.load()
    pids = [args.provider] if args.provider else configured_catalogs(cfg)
    if not args.provider:
        pids.extend(pid for pid, (exe, _, _) in CLIENT_MODELS.items() if shutil.which(exe))
    return _print_models(cfg, pids, bool(args.refresh), bool(args.vision_only))


def cmd_choose(args: argparse.Namespace) -> int:
    from .brain.providers.registry import list_all_models

    cfg = Config.load()
    role = (args.role or "planner").strip()
    if role not in ("planner", "decider", "stt"):
        _err("papel inválido (use planner, decider ou stt)")
        return 2
    if args.set:
        spec = args.set.strip()
        if role == "planner" and spec.partition(":")[0] in CLIENT_MODELS:
            spec = select_model(cfg, spec)
            cfg.save()
            _out(f"MCP · {spec}")
            return 0
        if role in ("planner", "decider"):
            try:
                split_spec(spec)
            except Exception as exc:
                _err(f"spec inválida: {exc}")
                return 2
            if role == "planner":
                pid, model = split_spec(spec)
                if pid != "fake":
                    data = list_all_models(cfg, [pid], refresh=False)
                    cards = data.get(pid, {}).get("models", [])
                    card = next((c for c in cards if c.id == model), None)
                    if card is not None and card.extra.get("vision_known", True) and not card.vision:
                        _err(f"{spec} é só texto e não serve de planner (precisa enxergar a tela).")
                        return 2
                    if card is None and pid == "opencode-go":
                        _err(f"aviso: {model!r} não apareceu no catálogo do OpenCode Go; salvando mesmo assim.")
        if role == "planner":
            spec = select_model(cfg, spec)
        else:
            cfg.set(f"roles.{role}", spec)
        p = cfg.save()
        _out(f"{role} = {spec}  (salvo em {p})")
        return 0

    # interactive picker
    data = list_all_models(cfg, refresh=bool(args.refresh))
    options: list[str] = []
    for pid, entry in data.items():
        for c in entry.get("models", []):
            if role == "planner" and not c.vision:
                continue
            opts = f"{c.spec}  [{('visão' if c.vision else 'texto')}; preço {c.price_str()}" + (f"; go_mensal {c.usage_str()}" if pid == "opencode-go" else "") + "]"
            options.append((opts, c.spec))  # type: ignore[arg-type]
        if entry.get("error"):
            _err(f"[{pid}] {entry['error']}")
    if role == "planner":
        for client, (exe, _, default) in CLIENT_MODELS.items():
            if shutil.which(exe):
                catalog = list_all_models(cfg, [client]).get(client, {})
                models = [card.id for card in catalog.get("models", []) if card.vision]
                for model in models or [default]:
                    options.append((f"{client}:{model}  [MCP · login da CLI]", f"{client}:{model}"))
        options.append(("fake:demo  [offline, sem chave]", "fake:demo"))
    elif role == "decider":
        options.insert(0, ("local  [heurísticas offline, padrão]", "local"))
    if not options:
        _err("nenhum modelo disponível para escolher (configure OPENCODE_API_KEY ou rode `ollama serve`)")
        return 1
    _out(f"Escolha o modelo para {role}:")
    for i, (label, _spec) in enumerate(options, 1):
        _out(f"  {i:2d}. {label}")
    try:
        raw = input("Número (ou Enter para cancelar): ").strip()
    except (EOFError, KeyboardInterrupt):
        _out()
        return 1
    if not raw:
        return 1
    try:
        idx = int(raw)
        spec = options[idx - 1][1]
    except Exception:
        _err("escolha inválida")
        return 1
    if role == "planner":
        spec = select_model(cfg, spec)
    else:
        cfg.set(f"roles.{role}", spec)
    p = cfg.save()
    _out(f"{role} = {spec}  (salvo em {p})")
    return 0


# ---------------------------------------------------------------------------
# consent / config
# ---------------------------------------------------------------------------

def cmd_consent(args: argparse.Namespace) -> int:
    from .core.consent import (
        client_consent,
        ensure_consent,
        load_consents,
        revoke_consents,
    )

    cfg = Config.load()
    if args.revoke:
        revoke_consents()
        _out("consentimentos revogados.")
        return 0
    if args.show or not args.yes:
        data = load_consents()
        _out("Consentimentos aceitos: " + (", ".join(data.get("accepted", [])) or "(nenhum)"))
        if not args.yes:
            return 0
    spec = args.spec or active_model(cfg)
    client = spec.partition(":")[0]
    ok = client_consent(client, grant=True) if client in CLIENT_MODELS else ensure_consent(spec, config=cfg, assume_yes=True)
    _out(f"{spec}: {'aceito' if ok else 'não aceito'}")
    return 0 if ok else 1


def cmd_config(args: argparse.Namespace) -> int:
    cfg = Config.load()
    action = args.action
    if action == "show":
        _out(dumps_toml(cfg.data).rstrip())
        return 0
    if action == "get":
        if not args.key:
            _err("uso: bemtevi config get chave.da.config")
            return 2
        _out(json.dumps(cfg.get(args.key), ensure_ascii=False))
        return 0
    if action == "set":
        if not args.key or args.value is None:
            _err("uso: bemtevi config set chave valor")
            return 2
        cfg.set(args.key, _parse_value(args.value))
        p = cfg.save()
        _out(f"{args.key} = {json.dumps(cfg.get(args.key), ensure_ascii=False)}  (salvo em {p})")
        return 0
    if action == "edit":
        p = cfg.save()
        _out(f"Abra e edite: {p}")
        return 0
    return 2


# ---------------------------------------------------------------------------
# observe / act / run / voice / mcp
# ---------------------------------------------------------------------------

def cmd_workspaces(args: argparse.Namespace) -> int:
    from .core.workspace import workspace_windows

    found = workspace_windows()
    if args.json:
        _out(json.dumps([w.to_dict() for w in found], ensure_ascii=False))
    elif not found:
        _out("Nenhuma janela acessível.")
    else:
        for w in found:
            _out(f"hwnd:{w.hwnd}   {w.process}   {w.title}")
    return 0


def cmd_browser(args: argparse.Namespace) -> int:
    """Open and bind a disposable, locally controlled browser profile."""
    from .config import data_dir
    from .core.browser_cdp import launch_managed_browser
    from .workspace_setup_ui import apply_workspace_setup, preferred_managed_rect

    if os.name != "nt":
        _err("Managed browser workspace setup currently requires Windows.")
        return 2
    try:
        binding = launch_managed_browser(data_dir() / "managed-browsers", args.url, window_rect=preferred_managed_rect())
        selector = f"hwnd:{binding.hwnd}:pid:{binding.pid}"
        apply_workspace_setup(selector, authorized=True)
    except (RuntimeError, OSError, ValueError) as exc:
        _err(str(exc))
        return 1
    _out(f"Navegador do agente vinculado ({selector}); transporte automático. Reconecte o cliente MCP.")
    return 0


def cmd_blender(args: argparse.Namespace) -> int:
    """Open and bind a locally approved Blender application instance."""
    from .config import data_dir
    from .core.blender_events import find_blender, launch_managed_blender
    from .workspace_setup_ui import apply_workspace_setup, preferred_managed_rect

    if os.name != "nt":
        _err("Managed Blender workspace setup currently requires Windows.")
        return 2
    try:
        configured = args.executable or Config.load().get("desktop.blender_executable")
        exe = find_blender(Path(configured) if configured else None)
        binding = launch_managed_blender(data_dir() / "managed-blenders", blender=exe,
                                         project=args.project, window_rect=preferred_managed_rect(),
                                         **({"allow_scene": True} if getattr(args, "allow_scene", False) else {}))
        selector = f"hwnd:{binding.hwnd}:pid:{binding.pid}"
        apply_workspace_setup(selector, authorized=True, blender_executable=exe)
    except (RuntimeError, OSError, ValueError) as exc:
        _err(str(exc))
        return 1
    _out(f"Blender vinculado ({selector}); transporte automático. Reconecte o cliente MCP.")
    return 0


def cmd_parallel(args: argparse.Namespace) -> int:
    from .parallel import run_parallel

    batches = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
    counts = run_parallel(args.hwnd, batches)
    _out(json.dumps({"completed": counts}))
    return 0


def cmd_observe(args: argparse.Namespace) -> int:
    cfg = Config.load()
    _workspace_args(cfg, args)
    from .runtime import Runtime

    rt = Runtime(cfg, fake=bool(args.fake), headless=True, no_hooks=True)
    try:
        rt.refresh_workspace()
        obs = rt.desktop.observe(
            private=bool(args.private),
            include_image=not args.no_image,
            include_elements=not args.no_elements,
            max_width=int(cfg.get("capture.max_width", 1280)),
            max_elements=int(cfg.get("capture.max_elements", 120)),
        )
        _out(obs.text_summary())
        if args.out and obs.image:
            Path(args.out).write_bytes(obs.image)
            _out(f"\nimagem salva em {args.out} ({len(obs.image)} bytes)")
        if args.json:
            _out(json.dumps({"capture": obs.capture, "image_size": obs.image_size, "elements": [e.to_dict() for e in obs.elements], "foreground": obs.foreground.to_dict() if obs.foreground else None}, ensure_ascii=False))
        return 0
    finally:
        rt.stop()


def cmd_act(args: argparse.Namespace) -> int:
    cfg = Config.load()
    from .core.grammar import parse_line
    from .core.types import CommandParseError

    rt = _runtime_from_args(args)
    rt.start()
    try:
        lines: list[str] = []
        for chunk in args.commands or []:
            lines.extend(str(chunk).splitlines())
        if args.file:
            lines.extend(Path(args.file).read_text(encoding="utf-8").splitlines())
        lines = [ln.strip() for ln in lines if ln.strip()]
        if not lines:
            _err("nenhum comando (ex.: bemtevi act 'click #2' 'type \"oi\"')")
            return 2
        mode = mode_from_str(args.mode or cfg.get("safety.mode"), Mode.REVIEW)
        obs = rt.desktop.observe(private=bool(args.private), include_image=False)
        all_ok = True
        for raw in lines:
            try:
                cmd = parse_line(raw)
            except CommandParseError as exc:
                _out(f"- {raw!r} -> INVÁLIDO: {exc}")
                all_ok = False
                continue
            decision, result = rt.executor.execute(cmd, obs, mode, allow_confirm=True)
            if result.dry_run:
                state = f"dry-run ({result.detail})"
            elif result.denied:
                state = f"DENY ({result.detail})"
                all_ok = False
            elif result.ok:
                state = f"ok {result.ms}ms" + (f" ({result.detail})" if result.detail else "")
            else:
                state = f"FALHOU ({result.detail})"
                all_ok = False
            _out(f"- {raw} -> {state}  [{decision.verdict.value}]")
            if rt.isolated and not result.ok:
                break
            if cmd.kind in ("click", "double", "right", "type", "press", "focus", "open", "drag"):
                obs = rt.desktop.observe(private=bool(args.private), include_image=False)
        return 0 if all_ok else 2
    finally:
        rt.stop()


def _run_mcp_client(args, cfg: Config, spec: str, goal: str) -> int:
    from .core.consent import client_consent
    from .core.refinement import RefinementBudget, refinement_prompt
    from .engines import ClaudeCodeStreamParser, EngineRun, bemtevi_mode_prompt, find_exe
    from .mcp_clients import (
        CodexStreamParser,
        claude_command,
        codex_command,
        codex_desktop_prompt,
        desktop_command,
    )

    client, _, model = spec.partition(":")
    name, _, default = CLIENT_MODELS[client]
    exe = find_exe(name)
    if not exe:
        _err(f"Instale {name} e faça login para usar MCP.")
        return 2
    if not client_consent(client) and not args.yes:
        _err(f"Autorize o envio do pedido e das observações ao {client} com bemtevi consent --spec {spec} --yes.")
        return 2
    mode = mode_from_str(args.mode or cfg.get("safety.mode"), Mode.REVIEW)
    _workspace_args(cfg, args)
    server = desktop_command(mode, fake=args.fake, private=bool(cfg.get("safety.private", False)))
    if cfg.get("desktop.workspace"):
        server.extend(["--workspace", cfg.get("desktop.workspace"), "--workspace-input", cfg.get("desktop.workspace_input")])
    for attr, flag in (("private", "--private"), ("no_hud", "--headless"), ("no_hooks", "--no-hooks")):
        if getattr(args, attr, False) and flag not in server:
            server.append(flag)
    if args.background is not None:
        server.append("--background" if args.background else "--foreground")
    build, parser_type = (codex_command, CodexStreamParser) if client == "codex" else (claude_command, ClaudeCodeStreamParser)
    preset = cfg.get("safety.visual_verification")
    binding = cfg.get("desktop.workspace") or cfg.get("desktop.isolated_session_target")
    verify = (client == "codex" and isinstance(preset, dict) and bool(binding)
              and cfg.get("safety.require_visual_verification", False) and mode in (Mode.REVIEW, Mode.AUTO))
    budget = RefinementBudget(max_seconds=min(600.0, max(1.0, float(cfg.get("safety.max_runtime_s", 600))))) if verify else None
    started = time.monotonic()
    current_goal = goal
    while True:
        parser = parser_type()
        events = []
        prompt = (codex_desktop_prompt(current_goal, mode) if client == "codex" else
                  bemtevi_mode_prompt(current_goal) + f" Modo {mode.value}. Use apenas o MCP bemtevi.")
        run = EngineRun(build(exe, model or default, server), parser, on_event=events.append,
                        require_client_consent=not (args.fake or args.yes), prompt_stdin=prompt)
        run.start()
        try:
            timeout = max(0, budget.max_seconds - (time.monotonic() - started)) if budget else None
            if not run.wait(timeout):
                run.stop()
                run.wait(10)
        except KeyboardInterrupt:
            run.stop()
            raise
        errors = [e["text"] for e in events if e["type"] == "error"]
        text = "".join(e["text"] for e in events if e["type"] == "text_delta")
        ok = bool(events and events[-1].get("code") == 0 and not events[-1].get("cancelled") and not errors and text)
        if not budget:
            break
        stored = Config.load()
        receipt = parser.visual_receipt
        current_binding = stored.get("desktop.workspace") or stored.get("desktop.isolated_session_target")
        safe = (ok and receipt.safe and current_binding == binding
                and stored.get("safety.visual_verification") == preset
                and stored.get("safety.require_visual_verification", False))
        state = budget.next(receipt.metrics, elapsed=time.monotonic() - started, safe=safe)
        if state == "continue":
            current_goal = refinement_prompt(goal)
            continue
        if state != "passed":
            ok = False
            errors.append(f"Verificação visual inconclusiva ({state}). Confira o resultado na janela vinculada.")
        break
    result = {"status": "done" if ok else "failed", "provider": spec,
              "summary": text if ok else next(iter(errors), f"Confira o login de {name}.")}
    _out(json.dumps(result, ensure_ascii=False) if args.json else result["summary"])
    return 0 if ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    goal = " ".join(args.goal or []).strip() or (args.text or "").strip()
    if args.voice and not goal:
        # Delegate to the voice daemon.
        ns = argparse.Namespace(**vars(args))
        return cmd_voice(ns)
    if not goal and not sys.stdin.isatty():
        goal = sys.stdin.read().strip()
    if not goal:
        _err('uso: bemtevi run "abra o bloco de notas e escreva olá"')
        return 2
    cfg = Config.load()
    chosen = args.model or active_model(cfg)
    if chosen.partition(":")[0] in CLIENT_MODELS:
        return _run_mcp_client(args, cfg, chosen, goal)
    rt = _runtime_from_args(args)
    rt.start()
    try:
        res = rt.run_goal(
            goal,
            mode=args.mode,
            planner=args.model,
            decider=args.decider,
            private=True if args.private else None,
            use_instant=not args.no_instant,
            background=False,
            interactive=None if sys.stdin.isatty() and not args.yes else False,
            label=args.label,
            max_turns=args.max_turns,
        )
        run_dir = res.get("run_dir")
        if args.json:
            _out(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            if run_dir and Path(run_dir).exists():
                _out(format_replay(load_events(Path(run_dir))))
            else:
                _out(f"status={res.get('status')} resumo={res.get('summary')}")
            _out(f"\nrun: {run_dir}")
        status = res.get("status", "failed")
        return 0 if status == "done" else (130 if status == "stopped" else 2)
    finally:
        rt.stop()


def cmd_voice(args: argparse.Namespace) -> int:
    rt = _runtime_from_args(args)
    try:
        from .voice.daemon import VoiceDaemon

        daemon = VoiceDaemon(
            rt,
            target=getattr(args, "target", None),
            planner=getattr(args, "model", None) or getattr(args, "provider", None),
            decider=getattr(args, "decider", None),
            mode=getattr(args, "mode", None),
            cwd=getattr(args, "dir", None) or os.getcwd(),
        )
        return daemon.run()
    finally:
        rt.stop()


def cmd_popup(args: argparse.Namespace) -> int:
    from .popup import PopupChat, ensure_popup, popup_control

    if args.quit:
        ok, reply = popup_control("quit")
        _out("popup fechado" if ok else "popup não está rodando")
        return 0
    if args.hide:
        ok, _reply = popup_control("hide")
        _out("popup escondido" if ok else "popup não está rodando")
        return 0
    if getattr(args, "transcript", False):
        ok, reply = popup_control("transcript")
        if not ok:
            _err("popup não está rodando")
            return 1
        try:
            _out(json.loads(reply[3:].strip()))
        except Exception:
            _out(reply)
        return 0
    if args.ask and not getattr(args, "ask_here", None):
        ok, _reply = popup_control("ask " + args.ask)
        if ok:
            if not args.quiet:
                _out("bemtevi: enviado ao popup")
            return 0
        args.show = True
    if (args.show or args.toggle) and (args.engine or args.cwd or getattr(args, "hermes_home", None)):
        import base64 as _b64

        payload = {
            "engine": args.engine or "", "cwd": args.cwd or "",
            "hermes_home": getattr(args, "hermes_home", "") or "",
        }
        if args.engine in CLIENT_MODELS:
            payload.update(expanded=bool(args.expanded), client_model=args.model or "")
        tok = _b64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii").rstrip("=")
        ok_open, _reply_open = popup_control("open " + tok, timeout=2.0)
        if ok_open:
            if not args.quiet:
                _out("bemtevi: aberto neste contexto")
            return 0
    if args.show or args.toggle:
        if args.show and getattr(args, "expanded", False):
            # App icon / shortcut: if a mini/orb popup is already running, open the expanded Conversation in it.
            ok_exp, _reply_exp = popup_control("expand", timeout=2.0)
            if ok_exp:
                if not args.quiet:
                    _out("bemtevi: popup aberto")
                return 0
        extra: list[str] = []
        if args.engine:
            extra += ["--engine", args.engine]
        if getattr(args, "hermes_home", None):
            extra += ["--hermes-home", args.hermes_home]
        if args.model:
            extra += ["--model", args.model]
        if args.decider:
            extra += ["--decider", args.decider]
        if args.mode:
            extra += ["--mode", args.mode]
        if args.cwd:
            extra += ["--cwd", args.cwd]
        if getattr(args, "yes", False):
            extra += ["--yes"]
        if getattr(args, "fake", False):
            extra += ["--fake"]
        if args.ask:
            extra += ["--ask-here", args.ask]
        if getattr(args, "no_hooks", False):
            extra += ["--no-hooks"]
        if getattr(args, "no_listen", False):
            extra += ["--no-listen"]
        if getattr(args, "mute", False):
            extra += ["--mute"]
        if getattr(args, "expanded", False):
            extra += ["--expanded"]
        if getattr(args, "orb", False):
            extra += ["--orb"]
        if getattr(args, "background", None) is True:
            extra += ["--background"]
        elif getattr(args, "background", None) is False:
            extra += ["--foreground"]
        ok, msg = ensure_popup(show=True, quiet=bool(args.quiet), extra_args=extra)
        if ok:
            _out(msg)
            return 0
        _err(msg)
        return 1
    cfg = Config.load()
    popup = PopupChat(
        cfg,
        engine=args.engine,
        planner=args.model,
        decider=args.decider,
        mode=args.mode,
        cwd=args.cwd,
        hermes_home=getattr(args, "hermes_home", None),
        no_hooks=bool(args.no_hooks),
        fake=bool(args.fake),
        assume_yes=bool(getattr(args, "yes", False)),
        initial_ask=getattr(args, "ask_here", None) or args.ask,
        expanded=bool(getattr(args, "expanded", False)),
        mute=bool(getattr(args, "mute", False)),
        no_listen=bool(getattr(args, "no_listen", False)),
        background=getattr(args, "background", None),
        orb=bool(getattr(args, "orb", False)),
        no_activate=bool(getattr(args, "no_activate", False)),
    )
    return popup.run()


def cmd_shortcut(args: argparse.Namespace) -> int:
    """Create a Start Menu (and optionally Desktop) shortcut that launches the graphic bemtevi app."""
    if sys.platform != "win32":
        _err("shortcut disponível apenas no Windows")
        return 2
    from .bar_ui import app_icon
    from .config import Config, data_dir
    from .ui import palette

    cfg = Config.load()
    pal = palette(str(cfg.get("ui.theme", "midnight") or "midnight"))
    ico = data_dir() / "bemtevi.ico"
    try:
        ico.parent.mkdir(parents=True, exist_ok=True)
        app_icon(256, pal).save(
            str(ico), format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    except Exception as exc:
        _err(f"não consegui gerar o ícone do app: {exc}")
        return 1
    from .integrations import bundled_launcher

    target = bundled_launcher(gui=True) or shutil.which("bemteviw") or shutil.which("bemteviw.exe")
    if target:
        target = str(target)
        arguments = "popup --show --expanded"
    else:
        from .popup import _gui_python

        target = _gui_python()
        arguments = "-m bemtevi popup --show --expanded"
    try:
        import win32com.client

        shell = win32com.client.Dispatch("WScript.Shell")
        links: list[Path] = []
        programs = shell.SpecialFolders("Programs")
        if programs:
            links.append(Path(programs) / "bemtevi.lnk")
        if getattr(args, "desktop", False):
            desktop = shell.SpecialFolders("Desktop")
            if desktop:
                links.append(Path(desktop) / "bemtevi.lnk")
        for link_path in links:
            link_path.parent.mkdir(parents=True, exist_ok=True)
            lnk = shell.CreateShortcut(str(link_path))
            lnk.TargetPath = target
            lnk.Arguments = arguments
            lnk.WorkingDirectory = str(Path.home())
            lnk.IconLocation = f"{ico},0"
            lnk.Description = "bemtevi — app flutuante de computer use (estilo Skydive)"
            lnk.WindowStyle = 1
            lnk.Save()
            _out(f"atalho criado em: {link_path}")
    except Exception as exc:
        _err(f"não consegui criar o atalho: {exc}")
        return 1
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .config import Config
    from .mcp_server import run_mcp

    cfg = Config.load()
    _workspace_args(cfg, args)
    if getattr(args, "private", False):
        cfg.set("safety.private", True)
    if getattr(args, "background", None) is not None:
        cfg.set("desktop.background", args.background)
        # This local CLI flag is an operator choice for this server process.
        # Remote tool arguments cannot enable the system pointer.
        if args.background:
            cfg.set("desktop.background_fallback", False)
        else:
            cfg.set("desktop.own_cursor", False)
    client_mode = Mode(args.client_mode) if getattr(args, "client_mode", "") else None
    if client_mode is not None:
        local = mode_from_str(cfg.get("safety.mode"), Mode.REVIEW)
        if local in (Mode.DRY_RUN, Mode.GUIDE) or (client_mode == Mode.AUTO and local == Mode.REVIEW):
            client_mode = local
    session_mode = os.environ.get("BEMTEVI_SESSION_MODE")
    if session_mode in ("guide", "dry-run", "review") and client_mode not in (Mode.GUIDE, Mode.DRY_RUN):
        local = mode_from_str(cfg.get("safety.mode"), Mode.REVIEW)
        client_mode = local if local in (Mode.GUIDE, Mode.DRY_RUN) else Mode(session_mode)
    return run_mcp(
        client_mode=client_mode,
        fake=bool(args.fake),
        headless=bool(args.headless or args.no_hud),
        no_hooks=bool(args.no_hooks),
        assume_yes=bool(args.yes),
        config=cfg,
    )


# ---------------------------------------------------------------------------
# replay / bench / demo / setup / selftest
# ---------------------------------------------------------------------------

def cmd_replay(args: argparse.Namespace) -> int:
    run_dir = _resolve_run_dir(args.run)
    if run_dir is None:
        _err("nenhuma execução encontrada em " + str(runs_dir()))
        return 1
    events = load_events(run_dir)
    if args.json:
        _out(json.dumps({"run_dir": str(run_dir), "metrics": summarize_events(events)}, ensure_ascii=False, indent=2))
    else:
        _out(f"# {run_dir}")
        _out(format_replay(events))
    return 0


def cmd_console(args: argparse.Namespace) -> int:
    from .core.history import find_run_history, format_run_text, list_run_history

    runs = list_run_history()
    if getattr(args, "list", False):
        if not runs:
            _err("nenhuma execução salva em " + str(runs_dir()))
            return 1
        for r in runs:
            _out(f"{r['id']}  [{r.get('status', '?')}]  {str(r.get('goal', ''))[:70]}  ({r.get('planner', '?')})")
        return 0
    if getattr(args, "print_mode", False) or getattr(args, "json", False):
        run = find_run_history(runs, args.run)
        if run is None:
            _err("execução não encontrada: " + str(args.run or "(nenhuma salva)"))
            return 1
        if getattr(args, "json", False):
            payload = {k: v for k, v in run.items() if k != "events"}
            _out(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _out(format_run_text(run))
        return 0
    try:
        from .console import ConsoleApp

        return ConsoleApp(initial_run=args.run, initial_search=getattr(args, "search", None) or "").run()
    except Exception as exc:
        _err(
            f"não consegui abrir a Console ({type(exc).__name__}: {exc}). "
            "Use `bemtevi console --print` ou `bemtevi console --list`."
        )
        return 1


def cmd_onboard(args: argparse.Namespace) -> int:
    try:
        from .onboard import run_setup_app

        return run_setup_app(mode="onboard", initial_step=int(getattr(args, "step", 0) or 0))
    except Exception as exc:
        _err(
            f"não consegui abrir o assistente ({type(exc).__name__}: {exc}). "
            "Use `bemtevi setup opencode --write`, `bemtevi run --model ... --yes` ou `bemtevi config set ...`."
        )
        return 1


def cmd_settings(args: argparse.Namespace) -> int:
    # Settings are part of the bemtevi app: if the popup is running, open the in-app screen (gear button).
    try:
        from .popup import popup_control

        ok, _reply = popup_control("settings", timeout=1.5)
        if ok:
            _out("bemtevi: configurações abertas no app")
            return 0
    except Exception:
        pass
    try:
        from .onboard import run_setup_app

        return run_setup_app(mode="settings")
    except Exception as exc:
        _err(
            f"não consegui abrir as configurações ({type(exc).__name__}: {exc}). "
            "Use `bemtevi config show|set` ou `bemtevi onboard`."
        )
        return 1


def _bench_observe(fake: bool, n: int) -> dict[str, Any]:
    from .core.journal import percentile
    from .runtime import Runtime

    rt = Runtime(Config.load(), fake=fake, headless=True, no_hooks=True)
    caps: list[float] = []
    uias: list[float] = []
    tots: list[float] = []
    try:
        for _ in range(max(1, n)):
            t0 = time.perf_counter()
            obs = rt.desktop.observe(include_image=True, include_elements=True)
            tots.append((time.perf_counter() - t0) * 1000.0)
            caps.append(obs.capture_ms)
            uias.append(obs.uia_ms)
        return {
            "n": len(caps), "fake": fake,
            "capture_ms": {"p50": round(percentile(caps, 0.5), 1), "p95": round(percentile(caps, 0.95), 1)},
            "uia_ms": {"p50": round(percentile(uias, 0.5), 1), "p95": round(percentile(uias, 0.95), 1)},
            "total_ms": {"p50": round(percentile(tots, 0.5), 1), "p95": round(percentile(tots, 0.95), 1)},
        }
    finally:
        rt.stop()


def _bench_native_stream(core, seconds: float = 2.0, fps: float = 15.0) -> dict[str, Any]:
    events: list[tuple[dict[str, Any], bytes]] = []
    stopped = threading.Event()

    def listener(header: dict[str, Any], blob: bytes) -> None:
        if header.get("event") == "frame":
            events.append((header, blob))
        elif header.get("event") == "stream_stopped":
            stopped.set()

    core.add_listener(listener)
    t0 = time.perf_counter()
    try:
        core.stream_start(
            fps=fps, max_width=1280, quality=72, mode="all", threshold=0.0, keepalive_ms=0,
            cursor=bool(Config.load().get("capture.cursor", True)),
        )
        time.sleep(seconds)
        core.stream_stop()
        stopped.wait(timeout=2.0)
    finally:
        core.remove_listener(listener)
    elapsed = max(0.001, time.perf_counter() - t0)
    tots = sorted(float(h.get("total_ms", 0.0) or 0.0) for h, _ in events)
    caps = sorted(float(h.get("capture_ms", 0.0) or 0.0) for h, _ in events)
    encs = sorted(float(h.get("encode_ms", 0.0) or 0.0) for h, _ in events)

    def _pct(arr: list[float], p: float) -> float:
        if not arr:
            return 0.0
        return round(arr[min(len(arr) - 1, int(round((len(arr) - 1) * p)))], 1)

    return {
        "target_fps": fps, "seconds": round(elapsed, 2), "frames": len(events),
        "fps": round(len(events) / elapsed, 1),
        "frame_total_ms": {"p50": _pct(tots, 0.5), "p95": _pct(tots, 0.95)},
        "capture_ms": {"p50": _pct(caps, 0.5), "p95": _pct(caps, 0.95)},
        "encode_ms": {"p50": _pct(encs, 0.5), "p95": _pct(encs, 0.95)},
        "jpeg_bytes_avg": int(sum(len(b) for _, b in events) / max(1, len(events))),
        "size": (events[0][0].get("image_w"), events[0][0].get("image_h")) if events else None,
    }


def cmd_bench(args: argparse.Namespace) -> int:
    import os

    from .core import native

    n = max(1, int(args.n))
    engine = str(getattr(args, "engine", "auto") or "auto")
    fake = bool(args.fake)
    result: dict[str, Any] = {"engine": engine, "n": n, "fake": fake}
    want_observe = engine in ("auto", "python") or bool(getattr(args, "compare", False))
    if want_observe:
        old_env = os.environ.get("BEMTEVI_NATIVE")
        force_python = bool(getattr(args, "compare", False)) or engine == "python" or fake
        if force_python:
            os.environ["BEMTEVI_NATIVE"] = "0"
            native.reset_native_for_tests()
        try:
            result["observe"] = _bench_observe(fake, n)
            result["observe"]["backend"] = "python" if force_python else "auto"
        finally:
            if old_env is None:
                os.environ.pop("BEMTEVI_NATIVE", None)
            else:
                os.environ["BEMTEVI_NATIVE"] = old_env
            native.reset_native_for_tests()
    core = None
    if not fake and engine in ("auto", "native"):
        try:
            core = native.get_native()
        except Exception as exc:
            result["native"] = {"error": str(exc)[:160]}
            core = None
        if core is not None:
            try:
                nb = core.bench(n=n, max_width=1280, quality=72, uia=True)
                result["native"] = {
                    k: nb.get(k) for k in (
                        "n", "image", "capture_ms", "encode_ms", "total_ms", "uia_ms",
                        "uia_elements_avg", "jpeg_bytes_avg",
                    )
                }
                if bool(getattr(args, "stream", False)) or bool(getattr(args, "compare", False)):
                    result["stream"] = _bench_native_stream(
                        core, seconds=float(getattr(args, "stream_seconds", 2.0) or 2.0)
                    )
            except Exception as exc:
                result["native"] = {"error": f"{type(exc).__name__}: {exc}"[:160]}
    if bool(getattr(args, "json", False)):
        _out(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    ob = result.get("observe")
    if ob:
        _out(f"observações: {ob['n']} (fake={fake}, backend={ob.get('backend', 'auto')})")
        _out(f"captura: p50={ob['capture_ms']['p50']:.0f} ms  p95={ob['capture_ms']['p95']:.0f} ms")
        _out(f"UIA:     p50={ob['uia_ms']['p50']:.1f} ms  p95={ob['uia_ms']['p95']:.1f} ms")
        _out(f"total:   p50={ob['total_ms']['p50']:.0f} ms  p95={ob['total_ms']['p95']:.0f} ms  (observe: captura + UIA + janelas)")
    nat = result.get("native")
    if nat:
        if "error" in nat:
            _out(f"núcleo nativo: indisponível ({nat['error']})")
        else:
            _out(
                f"núcleo nativo (Rust) {nat.get('image')}: captura p50={nat['capture_ms']['p50']} ms  "
                f"encode JPEG p50={nat['encode_ms']['p50']} ms  total p50={nat['total_ms']['p50']} ms  p95={nat['total_ms']['p95']} ms  "
                f"({nat.get('jpeg_bytes_avg')} B)"
            )
            if nat.get("uia_ms"):
                _out(
                    f"núcleo nativo UIA: p50={nat['uia_ms']['p50']} ms  p95={nat['uia_ms']['p95']} ms  "
                    f"(~{nat.get('uia_elements_avg')} elementos)"
                )
    st = result.get("stream")
    if st:
        _out(
            f"stream nativo (alvo {st['target_fps']:.0f} fps, {st['seconds']}s): {st['fps']} fps reais  "
            f"{st['frames']} quadros  frame p50={st['frame_total_ms']['p50']} ms  p95={st['frame_total_ms']['p95']} ms  "
            f"captura p50={st['capture_ms']['p50']} ms  encode p50={st['encode_ms']['p50']} ms"
        )
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    cfg = Config.load()
    from .brain.decider import LocalDecider
    from .brain.loop import DiveRunner
    from .brain.providers.registry import create_provider
    from .core.consent import ensure_consent
    from .core.fake import FakeDesktop
    from .core.journal import new_run
    from .core.overlay import NullHUD
    from .runtime import Runtime

    type_ = args.type
    desktop = FakeDesktop()
    rt = Runtime(cfg, desktop=desktop, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    spec = f"fake:{type_}"
    ensure_consent(spec, config=cfg, assume_yes=True)
    journal = new_run(runs_dir(), f"demo-{type_}", {"goal": f"(demo fake:{type_})", "mode": args.mode or "review", "planner": spec, "decider": "local", "demo": True})
    runner = DiveRunner(
        "demo",
        desktop=desktop,
        executor=rt.executor,
        config=cfg,
        mode=mode_from_str(args.mode or "review", Mode.REVIEW),
        provider=create_provider(spec, cfg),
        decider=LocalDecider(),
        journal=journal,
        hud=rt.hud,
        max_turns=4,
    )
    res = runner.run()
    _out(format_replay(load_events(Path(journal.run_dir))))
    _out("\nchamadas no desktop falso: " + json.dumps(desktop.calls, ensure_ascii=False))
    _out(f"status={res.get('status')} resumo={res.get('summary')}")
    return 0 if res.get("status") == "done" else 2


def cmd_setup(args: argparse.Namespace) -> int:
    from . import integrations as integ

    target = str(args.target).strip().lower().replace("_", "-")
    if target == "mcp":
        _out(integ.snippet_mcp_json())
        return 0
    if target == "claude":
        target = "claude-code"
    use_mcp = bool(getattr(args, "mcp", False))
    if target == "hermes":
        res = integ.setup_hermes(write=bool(args.write), mcp=use_mcp)
    elif target == "opencode":
        res = integ.setup_opencode(
            write=bool(args.write), project_dir=args.project if args.project else None, mcp=use_mcp,
        )
    elif target == "claude-code":
        res = integ.setup_claude_code(write=bool(args.write))
    else:
        _err(f"alvo desconhecido: {args.target}")
        return 2
    _out(f"skill instalada em: {res['skill']}")
    if res.get("command"):
        _out(f"comando /bemtevi instalado em: {res['command']}")
    for c in res.get("commands") or []:
        _out(f"comando instalado em: {c}")
    if res.get("plugin"):
        label = "plugin nativo instalado em" if res.get("native") else "plugin /bemtevi-popup instalado em"
        _out(f"{label}: {res['plugin']}")
        if res.get("plugin_note"):
            _out(res["plugin_note"])
    _out(res["note"])
    if not res["wrote_config"]:
        _out("\n" + res["snippet"])
    return 0 if res.get("config_ok", True) else 1


def cmd_selftest(args: argparse.Namespace) -> int:
    if not args.input:
        _out("selftest sem --input: nada a fazer (use --input para testar digitação real numa janela própria)")
        return 0
    if sys.platform != "win32":
        _err("selftest --input requer Windows")
        return 2
    import tkinter as tk

    from .core import act
    from .core.winapi import enable_dpi_awareness

    enable_dpi_awareness()
    root = tk.Tk()
    root.title("bemtevi selftest")
    root.geometry("520x120+200+200")
    root.attributes("-topmost", True)
    var = tk.StringVar()
    entry = tk.Entry(root, textvariable=var, font=("Segoe UI", 14))
    entry.pack(fill="x", padx=16, pady=24)
    root.update()
    root.lift()
    root.focus_force()
    entry.focus_set()
    root.update()
    ok = False
    try:
        # Windows may refuse SetForegroundWindow from a background process; a physical click
        # inside the window both focuses it and exercises the mouse path.
        cx = entry.winfo_rootx() + 40
        cy = entry.winfo_rooty() + entry.winfo_height() // 2
        act.click_at(cx, cy, "left", 1, duration_ms=40)
        time.sleep(0.25)
        root.update()
        act.type_text("bemtevi 123 çãé")
        time.sleep(0.4)
        root.update()
        ok = var.get() == "bemtevi 123 çãé"
        detail = repr(var.get())
    except Exception as exc:
        detail = f"erro: {exc}"
    try:
        root.destroy()
    except Exception:
        pass
    _out(f"selftest digitação: {'ok' if ok else 'FALHOU'} ({detail})")
    return 0 if ok else 2


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def cmd_agents(args: argparse.Namespace) -> int:
    if args.agents_action is None:
        from .agents_ui import open_agents_window

        open_agents_window()
        return 0
    from .agent_hub import AgentHub

    hub = AgentHub()
    if args.agents_action == "cancel":
        cancelled = hub.cancel(args.agent_id)
        _out(json.dumps({"cancel_requested": cancelled}))
        return 0 if cancelled else 1
    _out(json.dumps(hub.list_agents(), ensure_ascii=False, indent=2))
    return 0


def cmd_routines(args: argparse.Namespace) -> int:
    if args.routine_action is None:
        from .agents_ui import open_agents_window

        open_agents_window(tab="demonstrations")
        return 0
    from .demonstrations import load_routine, preview_routine, replay_routine
    from .trace_io import local_path

    routine = load_routine(local_path(args.file))
    _out(json.dumps(preview_routine(routine), ensure_ascii=False, indent=2))
    if args.routine_action == "preview":
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        _err("Revise e aprove a execução em um terminal interativo ou na Central de agentes.")
        return 2
    if input(f"Reproduzir na janela {args.hwnd}? Digite REPRODUZIR para confirmar. ").strip() != "REPRODUZIR":
        return 1
    completed = replay_routine(routine, args.hwnd, approved=True)
    _out(f"{completed} ação(ões) concluída(s).")
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    """Local GUI, non-interactive conversion, or a dedicated stdio session."""
    from .trace_io import local_path, read_source

    if args.out is None and not args.mcp and args.mode is None:
        from .trace_ui import open_trace_window

        open_trace_window(initial=args.image)
        return 0
    if args.image is None or args.out is None:
        _err("Para exportar ou usar MCP, indique um PNG e --out PASTA_NOVA.")
        return 2
    try:
        output = local_path(args.out, new=True)
        source = read_source(args.image)
        if args.mcp:
            from .trace_mcp import run_trace_mcp

            return run_trace_mcp(source, output)
        from .trace import save_trace, trace_image

        result = trace_image(source, mode=args.mode or "spline")
        save_trace(result, output)
    except FileExistsError:
        _err("O destino já existe. Escolha uma pasta nova.")
        return 2
    except OSError:
        _err("Não foi possível ler o PNG ou gravar o decalque. Verifique o caminho e as permissões.")
        return 2
    except ValueError as exc:
        _err(str(exc))
        return 2
    _out(json.dumps({"mode": result.mode, "width": result.width, "height": result.height,
                     "paths": result.paths, **result.metrics}, allow_nan=False))
    return 0


def cmd_focus_mode(args: argparse.Namespace) -> int:
    """Permit focus only from a local operator command, never an MCP argument."""
    from .core import focus_mode
    from .core.winapi import enable_dpi_awareness, window_pid
    from .core.workspace import _display_stamp, _process_created, select_window, workspace_windows

    try:
        if args.focus_mode == "cooperative":
            focus_mode.revoke()
            _out("cooperative")
        elif not args.workspace:
            if args.focus_mode == "exclusive":
                _err("Exclusive focus requires --workspace with a visible secondary window.")
                return 2
            _out("exclusive window configured" if focus_mode.authorized_identity() else "cooperative")
        else:
            enable_dpi_awareness()
            target = select_window(args.workspace, workspace_windows())
            pid = window_pid(target.hwnd)
            if args.focus_mode == "exclusive":
                focus_mode.authorize_window(target, pid)
            allowed = focus_mode.matches(target, pid, _process_created(pid), _display_stamp(target.hwnd))
            _out("exclusive" if allowed else "cooperative")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        _err(str(exc))
        return 2


def cmd_sync_hermes(args: argparse.Namespace) -> int:
    from .integrations import sync_hermes_plugins

    try:
        result = sync_hermes_plugins(args.home, write=args.write)
    except (OSError, RuntimeError, ValueError) as exc:
        _err(str(exc))
        return 2
    _out(json.dumps(result, ensure_ascii=False))
    return 1 if result["failed"] else 0


def cmd_workspace_setup(args: argparse.Namespace) -> int:
    from .workspace_setup_ui import open_workspace_setup_window

    open_workspace_setup_window()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bemtevi",
        description="Bemtevi — open-source voice and desktop control for MCP clients on Windows.",
    )
    p.add_argument("--version", action="version", version=f"bemtevi {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_workspace(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--workspace", metavar="WINDOW", help="Bind a window by process, exact title or hwnd:N")
        sp.add_argument("--workspace-input", choices=("auto", "touch", "messages", "cdp", "blender"),
                        help="Bound-window input (auto by default; CDP and Blender require a managed window)")

    def add_common_run(sp: argparse.ArgumentParser) -> None:
        add_workspace(sp)
        sp.add_argument("--model", "-m", "--provider", dest="model", metavar="PROVIDER:MODEL", help="e.g. openai:gpt-6.1-terra, anthropic:claude-sonnet-5-6, codex:gpt-6.1-terra or claude-code:sonnet")
        sp.add_argument("--decider", metavar="SPEC", help="Fast decider: local | opencode-go:jev-1.16 | chat:...")
        sp.add_argument("--mode", choices=[m.value for m in Mode], help="dry-run | review | auto | guide")
        sp.add_argument("--private", action="store_true", help="Restrict capture to the target window")
        sp.add_argument("--yes", "-y", action="store_true", help="Accept provider consent without prompting")
        sp.add_argument("--no-hud", action="store_true", help="Disable HUD (confirmations are denied)")
        sp.add_argument("--no-hooks", action="store_true", help="Disable global hooks (Esc twice / voice shortcut)")
        sp.add_argument("--fake", action="store_true", help="Simulated desktop for offline demos and tests")
        sp.add_argument(
            "--background", dest="background", action="store_true", default=None,
            help="Use supported background input without moving the physical pointer",
        )
        sp.add_argument(
            "--foreground", dest="background", action="store_false",
            help="Allow physical mouse and keyboard input for this local invocation",
        )

    focus = sub.add_parser("focus-mode", help="Allow focus on one secondary window or restore cooperative mode")
    focus.add_argument("focus_mode", choices=("status", "cooperative", "exclusive"), nargs="?", default="status")
    focus.add_argument("--workspace", metavar="WINDOW", help="Exact title, process or hwnd:N:pid:M")
    focus.set_defaults(func=cmd_focus_mode)
    sync = sub.add_parser("sync-hermes", help="Check or update existing native Bemtevi plugins across Hermes profiles")
    sync.add_argument("--home", type=Path, help="Root Hermes home containing profiles/")
    sync.add_argument("--write", action="store_true", help="Update installed copies without changing enabled tools")
    sync.set_defaults(func=cmd_sync_hermes)

    d = sub.add_parser("doctor", help="Check environment, dependencies, provider, permissions and integrations")
    d.add_argument("--ping", action="store_true", help="Make a short planner request")
    d.add_argument("--spec", metavar="PROVIDER:MODEL", help="Test another model instead of the configured planner")
    d.add_argument("--json", action="store_true")
    d.add_argument("--offline", action="store_true", help="Skip real screen capture")
    d.set_defaults(func=cmd_doctor)

    m = sub.add_parser("models", help="List models from OpenAI, Anthropic, OpenCode Go, Ollama and others")
    m.add_argument("--provider", help="codex | claude-code | openai | anthropic | opencode-go | ollama | openrouter | deepseek | lmstudio | vllm | openai-compatible | fake")
    m.add_argument("--refresh", action="store_true", help="Refresh the model catalog")
    m.add_argument("--vision-only", action="store_true", help="List vision-enabled models only")
    m.set_defaults(func=cmd_models)

    c = sub.add_parser("choose", help="Choose a model for a role (planner/decider/stt)")
    c.add_argument("role", nargs="?", default="planner")
    c.add_argument("--set", metavar="PROVIDER:MODEL", help="Set without prompting")
    c.add_argument("--refresh", action="store_true")
    c.set_defaults(func=cmd_choose)

    cs = sub.add_parser("consent", help="Show, grant or revoke consent for screen sharing")
    cs.add_argument("--yes", action="store_true", help="Grant consent for the current planner (or --spec)")
    cs.add_argument("--spec", metavar="PROVIDER:MODEL")
    cs.add_argument("--show", action="store_true")
    cs.add_argument("--revoke", action="store_true")
    cs.set_defaults(func=cmd_consent)

    cf = sub.add_parser("config", help="View or edit configuration")
    cf.add_argument("action", choices=["show", "get", "set", "edit"])
    cf.add_argument("key", nargs="?")
    cf.add_argument("value", nargs="?")
    cf.set_defaults(func=cmd_config)

    ws = sub.add_parser("workspaces", help="List available agent windows on Windows")
    ws.add_argument("--json", action="store_true")
    ws.set_defaults(func=cmd_workspaces)
    browser = sub.add_parser("browser", help="Open and authorize a managed browser window with independent CDP input")
    browser.add_argument("url", help="Initial HTTP(S) page for the managed browser")
    browser.set_defaults(func=cmd_browser)
    blender = sub.add_parser("blender", help="Open and authorize a managed Blender window with independent app events")
    blender.add_argument("--project", type=Path, help="Existing local .blend project (default: new project)")
    blender.add_argument("--executable", type=Path, help="Local Blender executable (default: automatic discovery)")
    blender.add_argument("--allow-scene", action="store_true",
                         help="Authorize additive geometry in a new empty managed scene only. Cannot be combined with --project.")
    blender.set_defaults(func=cmd_blender)
    parallel = sub.add_parser("parallel", help="Execute concurrent batches in secondary-monitor windows (Windows)")
    parallel.add_argument("--hwnd", type=int, action="append", required=True, help="Repeat for each window")
    parallel.add_argument("--file", required=True, help="JSON containing one command list per window, in order")
    parallel.set_defaults(func=cmd_parallel)
    o = sub.add_parser("observe", help="Capture screen and elements and print a summary without input")
    add_workspace(o)
    o.add_argument("--private", action="store_true")
    o.add_argument("--no-image", action="store_true")
    o.add_argument("--no-elements", action="store_true")
    o.add_argument("--out", metavar="FILE.jpg", help="Save captured JPEG")
    o.add_argument("--json", action="store_true")
    o.add_argument("--fake", action="store_true")
    o.set_defaults(func=cmd_observe)

    a = sub.add_parser("act", help="Execute command lines through the safety policy (e.g. click #3)")
    a.add_argument("commands", nargs="*", help="Commands (each argument may contain several lines)")
    a.add_argument("--file", "-f", help="Read commands from a file")
    add_common_run(a)
    a.set_defaults(func=cmd_act)

    r = sub.add_parser("run", help="Run a task through Dive, Codex MCP or Claude Code MCP")
    r.add_argument("goal", nargs="*", help="Natural-language goal")
    r.add_argument("--text", "-t", help="Goal (alternative to positional arguments)")
    r.add_argument("--voice", action="store_true", help="Start the voice daemon instead of a task goal")
    r.add_argument("--instant", dest="no_instant", action="store_false", help="Enable instant commands without a model (default)")
    r.add_argument("--no-instant", dest="no_instant", action="store_true")
    r.add_argument("--max-turns", type=int, default=0)
    r.add_argument("--label", help="Run label")
    r.add_argument("--json", action="store_true")
    add_common_run(r)
    r.set_defaults(func=cmd_run, no_instant=False)

    v = sub.add_parser("voice", help="Voice daemon: push-to-talk -> STT -> Dive/OpenCode/Hermes/Claude Code/clipboard")
    v.add_argument(
        "--target",
        choices=["dive", "opencode", "hermes", "claude-code", "claude", "clipboard"],
        help="Voice routing target (default: config voice.target = dive)",
    )
    v.add_argument("--dir", help="Working directory for OpenCode or Hermes")
    add_common_run(v)
    v.set_defaults(func=cmd_voice)

    agents = sub.add_parser("agents", help="Agent center and per-window queues")
    actions = agents.add_subparsers(dest="agents_action")
    actions.add_parser("list", help="List MCP connections and batches as JSON")
    cancel = actions.add_parser("cancel", help="Stop the selected session's batch")
    cancel.add_argument("agent_id", help="Full ID from agents list")
    agents.set_defaults(func=cmd_agents)

    routines = sub.add_parser("routines", help="Record and replay local demonstrations")
    operations = routines.add_subparsers(dest="routine_action")
    for verb in ("preview", "play"):
        operation = operations.add_parser(verb)
        operation.add_argument("file", type=Path, metavar="FILE.json")
        if verb == "play":
            operation.add_argument("--hwnd", type=int, required=True)
    routines.set_defaults(func=cmd_routines)

    tr = sub.add_parser("trace", help="Open local Trace or convert a PNG to SVG and PNG")
    tr.add_argument("image", nargs="?", type=Path, metavar="PNG", help="Local reference image")
    tr.add_argument("--out", type=Path, metavar="NEW_FOLDER", help="Export without opening the UI")
    trace_mode = tr.add_mutually_exclusive_group()
    trace_mode.add_argument("--mode", choices=("spline", "polygon", "exact"),
                            help="Curves (default), polygons or exact color runs")
    trace_mode.add_argument("--mcp", action="store_true", help="Dedicated stdio MCP server for the chosen PNG and output")
    tr.set_defaults(func=cmd_trace)

    workspace_setup = sub.add_parser("workspace-setup", help="Choose the local independent agent window")
    workspace_setup.set_defaults(func=cmd_workspace_setup)

    mc = sub.add_parser("mcp", help="Start the stdio MCP server for desktop clients")
    add_workspace(mc)
    mc.add_argument("--private", action="store_true", help="Restrict observation to the target window")
    mc.add_argument("--background", dest="background", action="store_true", default=None)
    mc.add_argument("--foreground", dest="background", action="store_false")
    mc.add_argument("--client-mode", choices=[m.value for m in Mode],
                    help="Expose only observe and act, with no safety-mode elevation")
    mc.add_argument("--fake", action="store_true")
    mc.add_argument("--no-hud", action="store_true")
    mc.add_argument("--headless", action="store_true")
    mc.add_argument("--no-hooks", action="store_true")
    mc.add_argument("--yes", action="store_true", help="Allow background tasks to send screen content to the provider without prompting")
    mc.set_defaults(func=cmd_mcp)

    rp = sub.add_parser("replay", help="Show a recorded run (actions, timing and metrics)")
    rp.add_argument("run", nargs="?", help="Run folder or ID (default: latest)")
    rp.add_argument("--json", action="store_true")
    rp.set_defaults(func=cmd_replay)

    ob = sub.add_parser("onboard", help="First-run wizard (model/key, safety, theme, integrations)")
    ob.add_argument("--step", type=int, default=0, help="Initial step (0=welcome)")
    ob.set_defaults(func=cmd_onboard)

    stg = sub.add_parser("settings", help="Open settings in the floating app or a separate window")
    stg.set_defaults(func=cmd_settings)

    co = sub.add_parser("console", help="Visual console with searchable history and read-only replay")
    co.add_argument("run", nargs="?", help="Run ID or folder to open")
    co.add_argument("--print", dest="print_mode", action="store_true", help="Print run steps as text without opening a window")
    co.add_argument("--json", action="store_true", help="Print the run and steps as JSON without opening a window")
    co.add_argument("--list", action="store_true", help="List saved runs")
    co.add_argument("--search", "-s", metavar="TEXT", help="Initial search filter")
    co.set_defaults(func=cmd_console)

    b = sub.add_parser("bench", help="Measure local capture, UIA, native core and streaming latency")
    b.add_argument("-n", type=int, default=5)
    b.add_argument("--fake", action="store_true")
    b.add_argument("--engine", choices=["auto", "python", "native"], default="auto", help="Observe/bench backend")
    b.add_argument("--compare", action="store_true", help="Measure the Python and native paths side by side")
    b.add_argument("--stream", action="store_true", help="Measure native streaming FPS")
    b.add_argument("--stream-seconds", type=float, default=2.0)
    b.add_argument("--json", action="store_true", help="JSON output for benchmark records")
    b.set_defaults(func=cmd_bench)

    dm = sub.add_parser("demo", help="Offline fake-desktop demo without keys or network")
    dm.add_argument("--type", default="demo", choices=["demo", "enviar", "annotate", "password"])
    dm.add_argument("--mode", default="review")
    dm.set_defaults(func=cmd_demo)

    s = sub.add_parser("setup", help="Install skill and preview or write client integration")
    s.add_argument("target", choices=["hermes", "opencode", "claude-code", "claude", "mcp"],
                   help="Print stdio connection JSON without editing the client")
    s.add_argument("--write", action="store_true", help="Write MCP configuration with backup when supported")
    s.add_argument("--project", help="For OpenCode: install in this project directory instead of globally")
    s.add_argument("--mcp", action="store_true", help="For Hermes/OpenCode: use legacy MCP setup")
    s.set_defaults(func=cmd_setup)

    sc = sub.add_parser("shortcut", help="Create a Start menu shortcut (use --desktop for an additional desktop shortcut)")
    sc.add_argument("--desktop", action="store_true", help="Create the desktop shortcut too")
    sc.set_defaults(func=cmd_shortcut)

    st = sub.add_parser("selftest", help="Quick self-tests; --input opens a test window and exercises typing")
    st.add_argument("--input", action="store_true")
    st.set_defaults(func=cmd_selftest)

    pp = sub.add_parser("popup", aliases=["chat"], help="Floating bar with Dive, Hermes, OpenCode, Codex and Claude Code")
    pp.add_argument("--engine", choices=["dive", "opencode", "hermes", "codex", "claude-code"], help="Floating-bar engine (default: config popup.engine)")
    pp.add_argument("--model", "-m", "--provider", dest="model", metavar="PROVIDER:MODEL", help="Dive planner or client model")
    pp.add_argument("--decider", metavar="SPEC", help="Fast Dive decider")
    pp.add_argument("--mode", choices=[m.value for m in Mode], help="Dive safety mode")
    pp.add_argument("--cwd", "--dir", dest="cwd", help="Working directory for Hermes/OpenCode")
    pp.add_argument("--hermes-home", dest="hermes_home", help="Hermes profile (HERMES_HOME); empty detects the active profile")
    pp.add_argument("--yes", "-y", action="store_true", help="Accept provider consent without prompting")
    pp.add_argument("--no-hooks", action="store_true", help="Disable global shortcuts (Ctrl+Alt+Space / Ctrl+Alt+B / Esc twice)")
    pp.add_argument("--no-listen", action="store_true", help="Disable wake-word listening; push-to-talk remains available")
    pp.add_argument("--mute", action="store_true", help="Disable speech output")
    pp.add_argument("--background", dest="background", action="store_true", default=None, help="Dive uses background input without moving the physical pointer")
    pp.add_argument("--foreground", dest="background", action="store_false", help="Allow Dive to use the physical pointer")
    pp.add_argument("--expanded", action="store_true", help="Open the expanded task panel")
    pp.add_argument("--orb", action="store_true", help="Use the corner orb (popup.compact_style = orb)")
    pp.add_argument("--no-activate", dest="no_activate", action="store_true", help=argparse.SUPPRESS)
    pp.add_argument("--fake", action="store_true")
    pp.add_argument("--ask", metavar="TEXT", help="Send a message to the popup, opening it if needed")
    pp.add_argument("--ask-here", dest="ask_here", metavar="TEXT", help=argparse.SUPPRESS)
    pp.add_argument("--transcript", action="store_true", help="Print the running popup conversation")
    pp.add_argument("--show", action="store_true", help="Show the running popup or launch a detached instance")
    pp.add_argument("--toggle", action="store_true", help="Toggle the running popup or open one")
    pp.add_argument("--hide", action="store_true", help="Hide the running popup")
    pp.add_argument("--quit", action="store_true", help="Close the running popup")
    pp.add_argument("--quiet", "-q", action="store_true", help="With --show or --toggle, print one short line")
    pp.set_defaults(func=cmd_popup)

    return p


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    if not raw_args or raw_args[0] not in ("trace", "agents", "routines"):
        try:
            from .core.secrets import apply_secrets_to_env

            apply_secrets_to_env()
        except Exception:
            pass
    # Windows consoles may use a legacy code page (cp1252): never crash while printing help.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
        if not argv:
            argv = ["popup"]
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        _err("\ninterrompido.")
        return 130
    except BrokenPipeError:
        return 0
    except Exception as exc:
        if os.environ.get("BEMTEVI_DEBUG"):
            raise
        _err(f"[bemtevi] erro: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
