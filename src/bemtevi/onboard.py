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
from .config import Config
from .core.consent import ensure_consent, load_consents
from .core.policy import mode_from_str
from .core.secrets import load_secrets, save_secret
from .core.types import Mode
from .ui import LANGUAGES, THEMES, palette, rounded_window, set_language, tr
from .ui import tr3 as T

PRESETS: list[dict[str, Any]] = [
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
        "id": "openai", "prefix": "openai", "title": "OpenAI / compatível",
        "subtitle": "OpenAI, OpenRouter, LM Studio, vLLM…",
        "models": ["gpt-4o", "gpt-4.1", "gpt-5"], "model": "gpt-4o", "env": "OPENAI_API_KEY",
        "hint": "para outro provedor digite o spec completo, ex.: openrouter:modelo ou lmstudio:modelo",
    },
    {
        "id": "fake", "prefix": "fake", "title": "Demo offline",
        "subtitle": "Sem chave e sem rede — só para conhecer",
        "models": ["demo", "callout", "enviar"], "model": "demo", "env": "",
        "hint": "testa a interface e a trava de segurança sem gastar nada",
    },
]
REALTIME_SUGGESTIONS = [
    "gemini:gemini-live-2.5-flash-native-audio",
    "openai:gpt-realtime",
    "qwen:qwen3.8-omni-flash-realtime",
    "fake:demo",
]
INTEGRATION_TARGETS = ("opencode", "hermes", "claude-code")
INTEGRATION_LABELS = {
    "opencode": "OpenCode", "hermes": "Hermes Agent", "claude-code": "Claude Code",
}
INTEGRATION_BINS = {
    "opencode": ("opencode",), "hermes": ("hermes",), "claude-code": ("claude",),
}
INTEGRATION_STATUS_KEYS = {"opencode": "opencode", "hermes": "hermes", "claude-code": "claude"}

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
        "openai": T("OpenAI / compatível", "OpenAI / compatible", "OpenAI / compatible"),
        "fake": T("Demo offline", "Offline demo", "Demo offline"),
    }.get(str(p.get("id")), str(p.get("title", "")))


def _preset_subtitle(p: dict[str, Any]) -> str:
    return {
        "opencode-go": T("DeepSeek / GLM / Qwen pelo OpenCode Go", "DeepSeek / GLM / Qwen via OpenCode Go", "DeepSeek / GLM / Qwen por OpenCode Go"),
        "ollama": T("Grátis, offline, roda na sua máquina", "Free, offline, runs on your machine", "Gratis, offline, corre en tu máquina"),
        "openai": "OpenAI, OpenRouter, LM Studio, vLLM…",
        "fake": T("Sem chave e sem rede — só para conhecer", "No key and no network — just to try it", "Sin clave y sin red — solo para conocer"),
    }.get(str(p.get("id")), str(p.get("subtitle", "")))


def _preset_hint(p: dict[str, Any]) -> str:
    return {
        "opencode-go": T("usa a mesma OPENCODE_API_KEY do OpenCode (cota mensal Go)", "uses the same OPENCODE_API_KEY as OpenCode (Go monthly quota)", "usa la misma OPENCODE_API_KEY de OpenCode (cuota mensual Go)"),
        "ollama": T("precisa de `ollama serve` em 127.0.0.1:11434 (use um modelo com visão)", "needs `ollama serve` at 127.0.0.1:11434 (use a vision model)", "necesita `ollama serve` en 127.0.0.1:11434 (usa un modelo con visión)"),
        "openai": T("para outro provedor digite o spec completo, ex.: openrouter:modelo ou lmstudio:modelo", "for another provider type the full spec, e.g. openrouter:model or lmstudio:model", "para otro proveedor escribe el spec completo, p. ej. openrouter:modelo o lmstudio:modelo"),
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
    return {
        "midnight": T("Midnight (escuro quente)", "Midnight (warm dark)", "Midnight (oscuro cálido)"),
        "aurora": T("Aurora (verde/ciano)", "Aurora (green/cyan)", "Aurora (verde/cian)"),
        "daylight": T("Daylight (claro)", "Daylight (light)", "Daylight (claro)"),
    }


def _compact_labels() -> dict[str, str]:
    return {
        "bar": T("Barra flutuante (estilo Skydive)", "Floating bar (Skydive style)", "Barra flotante (estilo Skydive)"),
        "orb": T("Orbe no canto", "Corner orb", "Orbe en la esquina"),
    }


def preset_for_spec(spec: str) -> dict[str, Any]:
    pid = str(spec or "").split(":", 1)[0].strip().lower()
    for p in PRESETS:
        if p["id"] == pid or p["prefix"] == pid:
            return p
    return PRESETS[0]


def compose_planner(prefix: str, model: str) -> str:
    model = str(model or "").strip()
    if ":" in model:
        return model
    return f"{str(prefix).strip()}:{model}" if str(prefix).strip() else model


def env_key_status(env_name: str) -> tuple[str, str]:
    """Return (state, label): state in ('env', 'secret', 'missing', 'not_needed')."""
    if not env_name:
        return "not_needed", T("não precisa de chave", "no key needed", "no necesita clave")
    if os.environ.get(env_name):
        return "env", T(f"{env_name} detectada no ambiente", f"{env_name} detected in the environment", f"{env_name} detectada en el entorno")
    if env_name in load_secrets():
        return "secret", T(f"{env_name} salva com DPAPI (Windows)", f"{env_name} saved with DPAPI (Windows)", f"{env_name} guardada con DPAPI (Windows)")
    return "missing", T(f"{env_name} ausente — cole a chave abaixo ou defina a variável", f"{env_name} missing — paste the key below or set the variable", f"{env_name} ausente — pega la clave abajo o define la variable")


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
    realtime_spec: str = "",
    env_key_name: str = "",
    env_key_value: str = "",
    integrations: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Persist the wizard choices (headless-testable): config, DPAPI secret, consent, agent setups."""
    planner = str(planner_spec or "").strip()
    if not planner:
        raise ValueError("planner vazio")
    mode_obj = mode_from_str(safety_mode, None) or Mode.REVIEW
    notes: list[str] = []
    consents: list[str] = []
    cfg.set("roles.planner", planner)
    cfg.set("safety.mode", mode_obj.value)
    cfg.set("ui.theme", theme if theme in THEMES else "midnight")
    cfg.set("ui.language", language if language in LANGUAGES else "pt")
    cfg.set("popup.compact_style", compact_style if compact_style in ("bar", "orb") else "bar")
    cfg.set("desktop.background", bool(background))
    cfg.set("voice.always_listen", bool(listen))
    if hermes_profile is not None:
        cfg.set("popup.hermes_profile", str(hermes_profile or "").strip())
    if realtime_spec:
        cfg.set("realtime.model", str(realtime_spec).strip())
    if env_key_name and env_key_value:
        save_secret(env_key_name, env_key_value)
        os.environ[env_key_name] = env_key_value.strip()
        notes.append(T(f"chave {env_key_name} salva com DPAPI", f"key {env_key_name} saved with DPAPI", f"clave {env_key_name} guardada con DPAPI"))
    cfg_path = cfg.save()
    set_language(str(cfg.get("ui.language", "pt")))
    if consent:
        for spec in [planner] + ([realtime_spec] if realtime_spec and not realtime_spec.startswith("fake") else []):
            if spec.startswith("fake"):
                continue
            try:
                if ensure_consent(spec, config=cfg, assume_yes=True, interactive=False, quiet=True):
                    consents.append(spec)
            except Exception:
                pass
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
            installed[t] = {
                "skill": res.get("skill"), "config": res.get("config"), "wrote_config": res.get("wrote_config"),
                "note": res.get("note"), "native": bool(res.get("native")), "plugin": res.get("plugin", ""),
            }
        except Exception as exc:
            installed[t] = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "config_path": str(cfg_path), "planner": planner, "safety_mode": mode_obj.value,
        "theme": str(cfg.get("ui.theme", "midnight")), "language": str(cfg.get("ui.language", "pt")),
        "compact_style": str(cfg.get("popup.compact_style", "bar")),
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
        self._preset_id = preset_for_spec(self.cfg.role("planner"))["id"]
        self._integ_vars: dict[str, Any] = {}
        self._build()
        self._show_step(self.step_idx)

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
            self.root = tk.Tk()
            self.root.title("🐦 bemtevi — " + tr("onboard.title" if self.mode == "onboard" else "settings.title"))
            self.root.geometry("1000x700")
            self.root.minsize(900, 620)
            self.root.configure(bg=c("BG"))
            rounded_window(self.root)
            try:
                self.root.attributes("-topmost", True)
                self.root.after(500, lambda: self.root.attributes("-topmost", False))
            except Exception:
                pass

        header = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 22, pady=10 if emb else 16)
        header.pack(fill="x")
        tk.Label(
            header, text="🐦 bemtevi", bg=c("BG"), fg=c("ACCENT"), font=("Segoe UI", 14 if emb else 17, "bold"),
        ).pack(side="left")
        titles = tk.Frame(header, bg=c("BG"))
        titles.pack(side="left", padx=(12 if emb else 14, 0))
        tk.Label(
            titles, text=tr("onboard.title" if self.mode == "onboard" else "settings.title"), bg=c("BG"), fg=c("FG"),
            font=("Segoe UI", 11 if emb else 12, "bold"), anchor="w",
        ).pack(anchor="w")
        tk.Label(
            titles, text=tr("app.subtitle"), bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 8 if emb else 9), anchor="w",
        ).pack(anchor="w")
        if emb:
            tk.Label(
                header, text=tr("settings.in_app_hint"), bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 8), anchor="e",
            ).pack(side="right")

        body = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 22)
        body.pack(fill="both", expand=True)
        sidebar = tk.Frame(
            body, bg=c("PANEL"), highlightthickness=1, highlightbackground=c("BORDER"),
            padx=8 if emb else 10, pady=8 if emb else 12,
        )
        sidebar.pack(side="left", fill="y", padx=(0, 10 if emb else 14))
        self.content = tk.Frame(body, bg=c("PANEL"), highlightthickness=1, highlightbackground=c("BORDER"))
        self.content.pack(side="left", fill="both", expand=True)
        for i, key in enumerate(self.steps):
            b = tk.Label(
                sidebar, text=f"{i + 1}. {tr('step.' + key)}", bg=c("PANEL"), fg=c("DIM"),
                font=("Segoe UI", 9 if emb else 10), anchor="w", padx=8 if emb else 10, pady=6 if emb else 8,
                cursor="hand2",
            )
            b.pack(fill="x", pady=2)
            b.bind("<Button-1>", lambda _e, idx=i: self._show_step(idx))
            self._step_buttons[key] = b

        footer = tk.Frame(self.root, bg=c("BG"), padx=16 if emb else 22, pady=9 if emb else 14)
        footer.pack(fill="x")
        self.status_lbl = tk.Label(
            footer, text="", bg=c("BG"), fg=c("DIM"), font=("Segoe UI", 8 if emb else 9), anchor="w", justify="left",
            wraplength=460 if emb else 520,
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.btn_close = self._button(footer, tr("btn.cancel"), self._close, primary=False, small=emb)
        self.btn_close.pack(side="right", padx=(8, 0))
        self.btn_next = self._button(footer, tr("btn.next"), self._next, primary=True, small=emb)
        self.btn_next.pack(side="right", padx=(8, 0))
        self.btn_back = self._button(footer, tr("btn.back"), self._back, primary=False, small=emb)
        self.btn_back.pack(side="right")

    def _button(self, parent, text: str, command, *, primary: bool = False, small: bool = False):
        tk = self.tk
        c = self._c
        bg = c("ACCENT") if primary else c("PANEL2")
        fg = c("GREEN_FG") if primary else c("FG")
        return tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg, activebackground=c("ACCENT") if primary else c("BORDER"),
            activeforeground=fg, relief="flat", bd=0, padx=12 if not small else 8, pady=5 if not small else 3,
            font=("Segoe UI", 9 if small else 10, "bold" if primary else "normal"), cursor="hand2",
        )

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
        self._step_frames[key] = f
        return f

    def _heading(self, parent, title: str, sub: str = "") -> None:
        c = self._c
        self.tk.Label(parent, text=title, bg=c("PANEL"), fg=c("FG"), font=("Segoe UI", 14, "bold"), anchor="w").pack(fill="x")
        if sub:
            self.tk.Label(parent, text=sub, bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9), anchor="w", justify="left").pack(fill="x", pady=(4, 12))

    def _build_welcome(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("welcome.head"))
        tk.Label(
            f, text=tr("welcome.body"), bg=c("PANEL"), fg=c("FG"), font=("Segoe UI", 10), justify="left", anchor="nw", wraplength=620,
        ).pack(fill="x", pady=(0, 14))
        info = detection_summary()
        box = tk.Frame(f, bg=c("PANEL2"), padx=12, pady=10)
        box.pack(fill="x")
        tk.Label(box, text=T("Ambiente detectado", "Detected environment", "Entorno detectado"), bg=c("PANEL2"), fg=c("ACCENT"), font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        lines = [T(f"Python {info['python']} · {info['platform']} · tema {self.theme_name}", f"Python {info['python']} · {info['platform']} · theme {self.theme_name}", f"Python {info['python']} · {info['platform']} · tema {self.theme_name}")]
        ready = [INTEGRATION_LABELS[t] for t in INTEGRATION_TARGETS if info["integrations"].get(integration_status_prefix(t) + "_skill")]
        lines.append(T("Integrações prontas: ", "Integrations ready: ", "Integraciones listas: ") + (", ".join(ready) if ready else T("nenhuma ainda — instale no passo Integrações", "none yet — install in the Integrations step", "ninguna aún — instala en el paso Integraciones")))
        lines.append(T("Consentimentos registrados: ", "Registered consents: ", "Consentimientos registrados: ") + (", ".join(info["consents"]) if info["consents"] else T("nenhum ainda", "none yet", "ninguno aún")))
        tk.Label(box, text="\n".join(lines), bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 9), justify="left", anchor="w").pack(fill="x", pady=(4, 0))

    def _build_model(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("model.head"), T("Você escolhe o modelo; o bemtevi só usa as credenciais que você fornecer.", "You pick the model; bemtevi only uses the credentials you provide.", "Tú eliges el modelo; bemtevi solo usa las credenciales que tú proporciones."))
        planner = self.cfg.role("planner")
        prefix = planner.split(":", 1)[0] if ":" in planner else "opencode-go"
        model = planner.split(":", 1)[1] if ":" in planner else planner
        self.prefix_var = tk.StringVar(value=prefix)
        self.model_var = tk.StringVar(value=model)
        self.realtime_var = tk.StringVar(value=str(self.cfg.get("realtime.model", REALTIME_SUGGESTIONS[0]) or REALTIME_SUGGESTIONS[0]))
        self.key_var = tk.StringVar(value="")
        self.key_status_lbl = None
        self._cards: dict[str, Any] = {}

        cards = tk.Frame(f, bg=c("PANEL"))
        cards.pack(fill="x")
        for i, p in enumerate(PRESETS):
            card = tk.Frame(cards, bg=c("PANEL2"), highlightthickness=2, highlightbackground=c("PANEL2"), padx=10, pady=7, cursor="hand2")
            card.grid(row=i // 2, column=i % 2, sticky="ew", padx=5, pady=4)
            cards.grid_columnconfigure(i % 2, weight=1)
            tk.Label(card, text=_preset_title(p), bg=c("PANEL2"), fg=c("FG"), font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x")
            tk.Label(card, text=_preset_subtitle(p), bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w").pack(fill="x")
            for w in (card,) + tuple(card.winfo_children()):
                w.bind("<Button-1>", lambda _e, pid=p["id"]: self._select_preset(pid))
            self._cards[p["id"]] = card

        row = tk.Frame(f, bg=c("PANEL"))
        row.pack(fill="x", pady=(12, 4))
        tk.Label(row, text=T("Modelo:", "Model:", "Modelo:"), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).pack(side="left")
        self.prefix_lbl = tk.Label(row, text=f"{prefix}:", bg=c("PANEL"), fg=c("ACCENT"), font=("Segoe UI", 10, "bold"))
        self.prefix_lbl.pack(side="left", padx=(6, 2))
        tk.Entry(
            row, textvariable=self.model_var, bg=c("PANEL2"), fg=c("FG"), insertbackground=c("ACCENT"), relief="flat",
            font=("Segoe UI", 10), highlightthickness=1, highlightbackground=c("BORDER"), highlightcolor=c("ACCENT"),
        ).pack(side="left", fill="x", expand=True, ipady=4)
        self.preset_models_frame = tk.Frame(f, bg=c("PANEL"))
        self.preset_models_frame.pack(fill="x", pady=(2, 8))
        self.preset_hint = tk.Label(f, text="", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w", justify="left")
        self.preset_hint.pack(fill="x")

        key_box = tk.Frame(f, bg=c("PANEL"))
        key_box.pack(fill="x", pady=(10, 4))
        tk.Label(key_box, text=tr("model.key") + ":", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).pack(anchor="w")
        key_row = tk.Frame(key_box, bg=c("PANEL"))
        key_row.pack(fill="x", pady=(3, 0))
        self.key_entry = tk.Entry(
            key_row, textvariable=self.key_var, show="•", bg=c("PANEL2"), fg=c("FG"), insertbackground=c("ACCENT"),
            relief="flat", font=("Segoe UI", 10), highlightthickness=1, highlightbackground=c("BORDER"), highlightcolor=c("ACCENT"),
        )
        self.key_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.key_status_lbl = tk.Label(f, text="", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w")
        self.key_status_lbl.pack(fill="x", pady=(2, 0))

        rt_row = tk.Frame(f, bg=c("PANEL"))
        rt_row.pack(fill="x", pady=(10, 2))
        tk.Label(rt_row, text=tr("model.realtime") + ":", bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).pack(anchor="w")
        tk.Entry(
            rt_row, textvariable=self.realtime_var, bg=c("PANEL2"), fg=c("FG"), insertbackground=c("ACCENT"), relief="flat",
            font=("Segoe UI", 9), highlightthickness=1, highlightbackground=c("BORDER"), highlightcolor=c("ACCENT"),
        ).pack(fill="x", ipady=4, pady=(3, 0))
        sug = tk.Frame(f, bg=c("PANEL"))
        sug.pack(fill="x", pady=(3, 0))
        for s in REALTIME_SUGGESTIONS:
            b = tk.Label(sug, text=s.split(":", 1)[0], bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), padx=6, pady=2, cursor="hand2")
            b.pack(side="left", padx=(0, 5))
            b.bind("<Button-1>", lambda _e, spec=s: self.realtime_var.set(spec))
        self._select_preset(preset_for_spec(planner)["id"], keep_model=(planner == compose_planner(prefix, model)))

    def _select_preset(self, pid: str, *, keep_model: bool = False) -> None:
        c = self._c
        p = next((x for x in PRESETS if x["id"] == pid), PRESETS[0])
        self._preset_id = p["id"]
        for k, card in self._cards.items():
            try:
                card.configure(highlightbackground=c("ACCENT") if k == p["id"] else c("PANEL2"))
            except Exception:
                pass
        if hasattr(self, "prefix_lbl"):
            self.prefix_lbl.configure(text=f"{p['prefix']}:")
            if not keep_model:
                self.model_var.set(p["model"])
            self.preset_hint.configure(text=_preset_hint(p))
            for w in self.preset_models_frame.winfo_children():
                w.destroy()
            for m in p["models"]:
                b = self.tk.Label(
                    self.preset_models_frame, text=m, bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), padx=6, pady=2, cursor="hand2",
                )
                b.pack(side="left", padx=(0, 5))
                b.bind("<Button-1>", lambda _e, mm=m: self.model_var.set(mm))
            self._update_key_status()

    def _update_key_status(self) -> None:
        if not hasattr(self, "key_status_lbl"):
            return
        p = next((x for x in PRESETS if x["id"] == self._preset_id), PRESETS[0])
        env = str(p.get("env", ""))
        state, label = env_key_status(env)
        color = {"env": self._c("OK"), "secret": self._c("OK"), "missing": self._c("WARN")}.get(state, self._c("DIM"))
        try:
            self.key_status_lbl.configure(text=label, fg=color)
            self.key_entry.configure(state="normal" if env else "disabled")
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
        for m in ("review", "auto", "dry-run", "guide"):
            row = tk.Frame(f, bg=c("PANEL"))
            row.pack(fill="x", pady=2)
            tk.Radiobutton(
                row, text=m, variable=self.mode_var, value=m, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
                activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9, "bold"), anchor="w",
            ).pack(side="left")
            tk.Label(row, text=_safety_desc(m), bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 8)).pack(side="left", padx=(8, 0))

        tk.Checkbutton(
            f, text=tr("safety.consent"), variable=self.consent_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w", wraplength=620, justify="left",
        ).pack(fill="x", pady=(10, 4))
        tk.Checkbutton(
            f, text=tr("safety.bg"), variable=self.bg_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=3)
        tk.Checkbutton(
            f, text=tr("safety.listen"), variable=self.listen_var, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
            activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=3)

        grid = tk.Frame(f, bg=c("PANEL"))
        grid.pack(fill="x", pady=(12, 0))
        for i, (label, var, labels) in enumerate((
            (tr("safety.theme"), self.theme_var, _theme_labels()),
            (tr("safety.lang"), self.lang_var, {"pt": "Português (BR)", "en": "English", "es": "Español"}),
            (tr("safety.compact"), self.compact_var, _compact_labels()),
        )):
            tk.Label(grid, text=label, bg=c("PANEL"), fg=c("DIM"), font=("Segoe UI", 9)).grid(row=i, column=0, sticky="w", pady=5, padx=(0, 12))
            for j, (val, text) in enumerate(labels.items()):
                tk.Radiobutton(
                    grid, text=text, variable=var, value=val, bg=c("PANEL"), fg=c("FG"), selectcolor=c("PANEL2"),
                    activebackground=c("PANEL"), activeforeground=c("FG"), font=("Segoe UI", 9),
                ).grid(row=i, column=1 + j, sticky="w", padx=(0, 10))

    def _build_integrations(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("integrations.head"), tr("integrations.note"))
        st = integ.integration_status()
        for target in INTEGRATION_TARGETS:
            key = integration_status_prefix(target)
            ok_skill, ok_cfg = bool(st.get(f"{key}_skill")), bool(st.get(f"{key}_config"))
            row = tk.Frame(f, bg=c("PANEL2"), padx=12, pady=8)
            row.pack(fill="x", pady=4)
            ok_native = bool(st.get(f"{key}_native"))
            var = tk.BooleanVar(value=integration_detected(target) or ok_skill or ok_cfg or ok_native)
            self._integ_vars[target] = var
            tk.Checkbutton(
                row, text=INTEGRATION_LABELS[target], variable=var, bg=c("PANEL2"), fg=c("FG"), selectcolor=c("PANEL"),
                activebackground=c("PANEL2"), activeforeground=c("FG"), font=("Segoe UI", 10, "bold"), anchor="w",
            ).pack(side="left")
            state_code = integration_state(st, target)
            state_txt = {
                "installed": T("instalado", "installed", "instalado"),
                "partial": T("parcial", "partial", "parcial"),
                "missing": T("não configurado", "not configured", "no configurado"),
            }[state_code]
            color = c("OK") if state_code == "installed" else (c("WARN") if state_code == "partial" else c("DIM"))
            tk.Label(row, text=state_txt, bg=c("PANEL2"), fg=color, font=("Segoe UI", 9)).pack(side="right")
        self._build_hermes_profile_picker(f)

    def _build_hermes_profile_picker(self, f) -> None:
        tk, c = self.tk, self._c
        try:
            from .core import hermes_profile

            info = hermes_profile.profile_choices(self.cfg)
        except Exception:
            info = {"profiles": [], "active": "", "configured": ""}
        profiles = list(info.get("profiles") or [])
        active = str(info.get("active") or "")
        configured = str(info.get("configured") or "")
        active_txt = T(f"ativa agora: {active}", f"active now: {active}", f"activo ahora: {active}") if active else T("nenhum perfil ativo detectado", "no active profile detected", "ningún perfil activo detectado")
        auto_lbl = T(f"Automático — seguir o Hermes ({active_txt})", f"Automatic — follow Hermes ({active_txt})", f"Automático — seguir a Hermes ({active_txt})")
        self._hermes_profile_map: dict[str, str] = {auto_lbl: ""}
        choices = [auto_lbl]
        for name in profiles:
            lbl = f"{name}" + (T("  • ativo agora", "  • active now", "  • activo ahora") if name == active else "")
            if lbl in self._hermes_profile_map:
                continue
            self._hermes_profile_map[lbl] = name
            choices.append(lbl)
        default_lbl = auto_lbl
        if configured:
            for lbl, nm in self._hermes_profile_map.items():
                if nm == configured:
                    default_lbl = lbl
                    break
        self.hermes_profile_var = tk.StringVar(value=default_lbl)
        box = tk.Frame(f, bg=c("PANEL2"), padx=12, pady=8)
        box.pack(fill="x", pady=(10, 2))
        top = tk.Frame(box, bg=c("PANEL2"))
        top.pack(fill="x")
        tk.Label(
            top, text=T("Perfil do Hermes (motor Hermes):", "Hermes profile (Hermes engine):", "Perfil de Hermes (motor Hermes):"), bg=c("PANEL2"), fg=c("FG"), font=("Segoe UI", 10, "bold"),
        ).pack(side="left")
        om = tk.OptionMenu(top, self.hermes_profile_var, *choices)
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
        om.pack(side="left", padx=(10, 0))
        tk.Label(
            box,
            text=T(
                "O bemtevi usa este perfil quando o motor escolhido é Hermes. Em Automático ele segue o perfil ativo "
                "do Hermes Desktop; escolher um perfil aqui fixa a escolha e vale já no próximo turno do popup.",
                "bemtevi uses this profile when the selected engine is Hermes. On Automatic it follows the active profile "
                "of Hermes Desktop; picking a profile here pins the choice and applies on the popup's next turn.",
                "bemtevi usa este perfil cuando el motor elegido es Hermes. En Automático sigue el perfil activo "
                "de Hermes Desktop; elegir un perfil aquí fija la elección y vale ya en el próximo turno del popup.",
            ),
            bg=c("PANEL2"), fg=c("DIM"), font=("Segoe UI", 8), anchor="w", justify="left", wraplength=640,
        ).pack(fill="x", pady=(6, 0))

    def _build_done(self, f) -> None:
        tk, c = self.tk, self._c
        self._heading(f, tr("done.head"), tr("done.body"))
        self.summary_lbl = tk.Label(
            f, text="", bg=c("PANEL2"), fg=c("FG"), font=("Consolas", 9), justify="left", anchor="nw", padx=12, pady=10,
            wraplength=640, height=10,
        )
        self.summary_lbl.pack(fill="x")
        self.summary_lbl.configure(text=T("Clique em ", "Click ", "Haz clic en ") + (tr("btn.finish") if self.mode == "onboard" else tr("btn.save")) + T(" para salvar.", " to save.", " para guardar."))
        btns = tk.Frame(f, bg=c("PANEL"))
        btns.pack(fill="x", pady=(14, 0))
        self._button(btns, tr("btn.test"), self._test_demo, primary=False).pack(side="left")
        if not self._embedded:
            self._button(btns, T("Abrir app flutuante (bemtevi popup)", "Open floating app (bemtevi popup)", "Abrir app flotante (bemtevi popup)"), self._open_popup, primary=False).pack(side="left", padx=(8, 0))
            self._button(btns, T("Abrir Console", "Open Console", "Abrir Consola"), self._open_console, primary=False).pack(side="left", padx=(8, 0))
        else:
            self._button(btns, tr("btn.back_chat"), self._close, primary=False).pack(side="left", padx=(8, 0))

    # ------------------------------------------------------------------ navigation / actions
    def _show_step(self, idx: int) -> None:
        self.step_idx = max(0, min(len(self.steps) - 1, idx))
        c = self._c
        for f in self._step_frames.values():
            f.pack_forget()
        key = self.steps[self.step_idx]
        frame = self._frame(key)
        frame.pack(fill="both", expand=True)
        for k, b in self._step_buttons.items():
            try:
                b.configure(bg=c("PANEL2") if k == key else c("PANEL"), fg=c("ACCENT") if k == key else c("DIM"), font=("Segoe UI", 10, "bold" if k == key else "normal"))
            except Exception:
                pass
        if key == "model":
            self._update_key_status()
        last = self.step_idx == len(self.steps) - 1
        self.btn_back.configure(state="normal" if self.step_idx > 0 else "disabled", fg=c("FG") if self.step_idx > 0 else c("DIM"))
        self.btn_next.configure(text=(tr("btn.finish") if self.mode == "onboard" else tr("btn.save")) if last else tr("btn.next"))
        if key == "done":
            self._refresh_summary()

    def _next(self) -> None:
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
        p = next((x for x in PRESETS if x["id"] == self._preset_id), PRESETS[0])
        env_name = str(p.get("env", ""))
        key_line = f"{env_name}: " + (T("vou salvar a chave digitada (DPAPI)", "will save the typed key (DPAPI)", "guardaré la clave escrita (DPAPI)") if (self.key_var.get().strip() and env_name) else env_key_status(env_name)[1])
        integs = [t for t, v in self._integ_vars.items() if v.get()]
        def onoff(on):
            return T("ligado", "on", "activado") if on else T("desligado", "off", "desactivado")
        text = "\n".join([
            T("Modelo (planner): ", "Model (planner): ", "Modelo (planner): ") + self._chosen_planner(),
            T("Chave: ", "Key: ", "Clave: ") + key_line,
            T("Modelo realtime (Live): ", "Realtime model (Live): ", "Modelo realtime (Live): ") + (self.realtime_var.get().strip() or T("(padrão)", "(default)", "(predeterminado)")),
            T("Modo de segurança: ", "Safety mode: ", "Modo de seguridad: ") + self.mode_var.get(),
            T("Consentimento ao provedor: ", "Provider consent: ", "Consentimiento al proveedor: ") + (T("sim", "yes", "sí") if self.consent_var.get() else T("não (marque no passo Segurança se quiser)", "no (tick it in the Safety step if you want)", "no (márcalo en el paso Seguridad si quieres)")),
            T("Aparência: tema ", "Look: theme ", "Apariencia: tema ") + f"{self.theme_var.get()} · " + T("pílula ", "pill ", "píldora ") + f"{self.compact_var.get()} · " + T("idioma ", "language ", "idioma ") + self.lang_var.get(),
            "Background mode: " + onoff(bool(self.bg_var.get())) + T(" · mãos livres: ", " · hands-free: ", " · manos libres: ") + onoff(bool(self.listen_var.get())),
            T("Integrações a instalar: ", "Integrations to install: ", "Integraciones a instalar: ") + (", ".join(INTEGRATION_LABELS.get(t, t) for t in integs) if integs else T("nenhuma", "none", "ninguna")),
            T("Perfil Hermes: ", "Hermes profile: ", "Perfil Hermes: ") + self._hermes_profile_label(),
        ])
        try:
            self.summary_lbl.configure(text=text)
        except Exception:
            pass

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
        p = next((x for x in PRESETS if x["id"] == self._preset_id), PRESETS[0])
        env_name = str(p.get("env", ""))
        key_val = self.key_var.get().strip()
        hp_lbl = self.hermes_profile_var.get() if hasattr(self, "hermes_profile_var") else ""
        hp_name = getattr(self, "_hermes_profile_map", {}).get(hp_lbl, "")
        integs = [t for t, v in self._integ_vars.items() if v.get()]
        args = dict(
            planner_spec=self._chosen_planner(), safety_mode=self.mode_var.get(), theme=self.theme_var.get(),
            language=self.lang_var.get(), compact_style=self.compact_var.get(),
            background=bool(self.bg_var.get()), listen=bool(self.listen_var.get()),
            consent=bool(self.consent_var.get()), realtime_spec=self.realtime_var.get().strip(),
            env_key_name=env_name if (env_name and key_val) else "", env_key_value=key_val,
            integrations=integs, hermes_profile=hp_name,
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
                self.root.after(40, poll)
            except Exception:
                pass

        threading.Thread(target=work, name="bemtevi-settings-save", daemon=True).start()
        try:
            self.root.after(40, poll)
        except Exception:
            pass

    def _finish_done(self, res: Any, exc: BaseException | None) -> None:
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
        if hasattr(self, "summary_lbl"):
            try:
                self.summary_lbl.configure(text=T("Rodando demo offline no desktop falso…", "Running offline demo on the fake desktop…", "Ejecutando demo offline en el escritorio falso…"))
            except Exception:
                pass

        def work():
            msg = ""
            try:
                from .runtime import Runtime

                rt = Runtime(Config(), fake=True, headless=True, no_hooks=True)
                res = rt.run_goal("mostra uma anotação de teste", planner="fake:callout", interactive=False)
                msg = T(f"Demo offline: status={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run salvo para você ver no Console)", f"Offline demo: status={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run saved so you can inspect it in the Console)", f"Demo offline: estado={res.get('status')} — {str(res.get('summary', ''))[:120]}\n(run guardado para que lo veas en la Consola)")
            except Exception as exc:
                msg = T(f"Demo falhou: {type(exc).__name__}: {exc}", f"Demo failed: {type(exc).__name__}: {exc}", f"La demo falló: {type(exc).__name__}: {exc}")
            try:
                self.root.after(0, lambda: self.summary_lbl.configure(text=msg) if hasattr(self, "summary_lbl") else None)
            except Exception:
                pass

        threading.Thread(target=work, name="bemtevi-onboard-demo", daemon=True).start()

    def _open_popup(self) -> None:
        try:
            from .popup import ensure_popup

            ensure_popup(show=True, quiet=True)
        except Exception as exc:
            try:
                self.status_lbl.configure(text=T(f"não abri o popup: {exc}", f"could not open the popup: {exc}", f"no pude abrir el popup: {exc}"), fg=self._c("ERR"))
            except Exception:
                pass

    def _open_console(self) -> None:
        try:
            subprocess.Popen([sys.executable, "-m", "bemtevi", "console"])
        except Exception:
            pass

    def _close(self) -> None:
        if self._embedded:
            if self._closed:
                return
            self._closed = True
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
    "PRESETS", "SetupApp", "apply_onboarding", "compose_planner", "preset_for_spec", "env_key_status",
    "detection_summary", "integration_detected", "integration_status_prefix", "run_setup_app",
]
