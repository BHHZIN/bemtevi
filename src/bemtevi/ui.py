"""UI theme, small i18n catalog and Windows polish helpers shared by the bemtevi apps."""

from __future__ import annotations

from typing import Any


def create_root():
    """Recover a transient Windows Tcl theme read error after another root closes."""
    import sys
    import time
    import tkinter as tk

    for attempt in range(5):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            transient = any(hint in str(exc) for hint in ("couldn't read file", "tcl_findLibrary", "usable init.tcl"))
            if sys.platform != "win32" or not transient or attempt == 4:
                raise
            time.sleep(0.025 * (attempt + 1))


# Shared desktop theme. Backgrounds and borders stay neutral; the accent is
# reserved for the primary action and selected controls. Status colors retain
# their own meaning across themes.
PALETTES: dict[str, dict[str, str]] = {
    "midnight": {
        "BG": "#15171b", "PANEL": "#1c1f24", "PANEL2": "#252930", "BORDER": "#373d46", "FG": "#f2f4f6",
        "DIM": "#aeb7c3", "ACCENT": "#ffbf36", "USER_BG": "#303b49", "OK": "#7ed9b1", "ERR": "#ff898f",
        "WARN": "#f5bd57", "GREEN": "#7ed9b1", "GREEN_FG": "#102c20",
        "BAR": "#1c1f24", "BAR_INPUT": "#252930", "BAR_HOVER": "#30353e", "BAR_SHADOW": "#08090b",
        "ACCENT_FG": "#241b0d", "MUTED": "#a1acba",
    },
    "aurora": {
        "BG": "#111918", "PANEL": "#192322", "PANEL2": "#23302e", "BORDER": "#354744", "FG": "#edf6f3",
        "DIM": "#aec4be", "ACCENT": "#73e0c2", "USER_BG": "#28443e", "OK": "#7edcaa", "ERR": "#ff9090",
        "WARN": "#f7c36a", "GREEN": "#7edcaa", "GREEN_FG": "#102b20",
        "BAR": "#192322", "BAR_INPUT": "#23302e", "BAR_HOVER": "#2d3d39", "BAR_SHADOW": "#080d0c",
        "ACCENT_FG": "#09291e", "MUTED": "#a1b8b2",
    },
    "daylight": {
        "BG": "#f3f4f6", "PANEL": "#ffffff", "PANEL2": "#eef0f3", "BORDER": "#ccd1d9", "FG": "#1b222c",
        "DIM": "#556171", "ACCENT": "#8a5409", "USER_BG": "#e5ebf1", "OK": "#126345", "ERR": "#a5233b",
        "WARN": "#92540a", "GREEN": "#16764f", "GREEN_FG": "#ffffff",
        "BAR": "#ffffff", "BAR_INPUT": "#f2f3f5", "BAR_HOVER": "#e8ebef", "BAR_SHADOW": "#dfe3e8",
        "ACCENT_FG": "#ffffff", "MUTED": "#5c6878",
    },
}
THEMES = tuple(PALETTES)
LANGUAGES = ("pt", "en", "es")

_LANG = "pt"

_STRINGS: dict[str, dict[str, str]] = {
    "app.subtitle": {
        "pt": "copiloto de desktop · escolha o modelo, o agente cuida do resto",
        "en": "desktop copilot · pick the model, your agent does the rest",
        "es": "copiloto de escritorio · elige el modelo, el agente hace el resto",
    },
    "onboard.title": {"pt": "Primeiro uso", "en": "First run", "es": "Primer uso"},
    "settings.title": {"pt": "Configurações", "en": "Settings", "es": "Configuración"},
    "settings.in_app_hint": {
        "pt": "tema e idioma valem ao reabrir o app",
        "en": "theme and language apply after reopening the app",
        "es": "tema e idioma se aplican al reabrir la app",
    },
    "step.welcome": {"pt": "Boas-vindas", "en": "Welcome", "es": "Bienvenida"},
    "step.model": {"pt": "Modelo", "en": "Model", "es": "Modelo"},
    "step.safety": {"pt": "Segurança & visual", "en": "Safety & look", "es": "Seguridad & visual"},
    "step.integrations": {"pt": "Integrações", "en": "Integrations", "es": "Integraciones"},
    "step.done": {"pt": "Pronto", "en": "Done", "es": "Listo"},
    "btn.next": {"pt": "Avançar →", "en": "Next →", "es": "Siguiente →"},
    "btn.back": {"pt": "← Voltar", "en": "← Back", "es": "← Atrás"},
    "btn.finish": {"pt": "Concluir", "en": "Finish", "es": "Finalizar"},
    "btn.save": {"pt": "Salvar", "en": "Save", "es": "Guardar"},
    "btn.cancel": {"pt": "Fechar", "en": "Close", "es": "Cerrar"},
    "btn.back_chat": {"pt": "← Voltar para a conversa", "en": "← Back to chat", "es": "← Volver al chat"},
    "btn.test": {"pt": "Testar demo offline", "en": "Test offline demo", "es": "Probar demo offline"},
    "welcome.head": {
        "pt": "O bemtevi dá olhos, mãos e voz ao seu agente.",
        "en": "bemtevi gives your agent eyes, hands and a voice.",
        "es": "bemtevi le da ojos, manos y voz a tu agente.",
    },
    "welcome.body": {
        "pt": (
            "• Funciona dentro do OpenCode, Hermes e Claude Code (MCP + skill).\n"
            "• Você escolhe o modelo — OpenCode Go, Ollama local, OpenAI-compatible ou demo offline.\n"
            "• O app flutuante (pílula ou orbe + bandeja) mostra status, legenda de resposta, balões numerados e confirmações.\n"
            "• Modo review: ações de risco pedem o seu OK físico (Enter/Esc, botão ou voz).\n"
            "• Nada é enviado ao provedor sem o seu consentimento."
        ),
        "en": (
            "• Runs inside OpenCode, Hermes and Claude Code (MCP + skill).\n"
            "• You pick the model — OpenCode Go, local Ollama, OpenAI-compatible or offline demo.\n"
            "• The floating app (pill or orb + tray) shows status, a response caption, numbered callouts and confirmations.\n"
            "• Review mode: risky actions ask for your physical OK (Enter/Esc, button or voice).\n"
            "• Nothing is sent to a provider without your consent."
        ),
        "es": (
            "• Funciona dentro de OpenCode, Hermes y Claude Code (MCP + skill).\n"
            "• Tú eliges el modelo — OpenCode Go, Ollama local, OpenAI-compatible o demo offline.\n"
            "• La app flotante (píldora u orbe + bandeja) muestra estado, globos verdes y confirmaciones.\n"
            "• Modo review: acciones de riesgo piden tu OK físico (Enter/Esc, botón o voz).\n"
            "• Nada se envía al proveedor sin tu consentimiento."
        ),
    },
    "model.head": {"pt": "Qual modelo o agente deve usar?", "en": "Which model should the agent use?", "es": "¿Qué modelo debe usar el agente?"},
    "model.key": {"pt": "Chave de API (opcional se já estiver no ambiente)", "en": "API key (optional if already in the environment)", "es": "Clave de API (opcional si ya está en el entorno)"},
    "model.key_saved": {"pt": "chave salva com criptografia do Windows (DPAPI)", "en": "key stored with Windows encryption (DPAPI)", "es": "clave guardada con cifrado de Windows (DPAPI)"},
    "model.key_env": {"pt": "variável de ambiente detectada", "en": "environment variable detected", "es": "variable de entorno detectada"},
    "model.key_missing": {"pt": "sem chave ainda — cole acima ou defina a variável", "en": "no key yet — paste above or set the variable", "es": "sin clave aún — pégala arriba o define la variable"},
    "model.realtime": {"pt": "Modelo realtime (motor Live, opcional)", "en": "Realtime model (Live engine, optional)", "es": "Modelo realtime (motor Live, opcional)"},
    "safety.head": {"pt": "Segurança, privacidade e aparência", "en": "Safety, privacy and appearance", "es": "Seguridad, privacidad y apariencia"},
    "safety.mode": {"pt": "Modo de segurança padrão", "en": "Default safety mode", "es": "Modo de seguridad predeterminado"},
    "safety.consent": {"pt": "Autorizo enviar tela/texto ao provedor escolhido (consentimento)", "en": "I allow screen/text to be sent to the chosen provider (consent)", "es": "Autorizo enviar pantalla/texto al proveedor elegido (consentimiento)"},
    "safety.theme": {"pt": "Tema", "en": "Theme", "es": "Tema"},
    "safety.lang": {"pt": "Idioma", "en": "Language", "es": "Idioma"},
    "safety.compact": {"pt": "Estilo da pílula", "en": "Compact style", "es": "Estilo de píldora"},
    "safety.bg": {"pt": "Background mode (agir sem mover o cursor, quando o app suportar)", "en": "Background mode (act without moving the cursor when supported)", "es": "Modo background (actuar sin mover el cursor si se admite)"},
    "safety.listen": {"pt": "Mãos livres (microfone + palavra \"oi bemtevi\")", "en": "Hands-free (microphone + wake word)", "es": "Manos libres (micrófono + palabra de activación)"},
    "integrations.head": {"pt": "Onde instalar o bemtevi?", "en": "Where should bemtevi be installed?", "es": "¿Dónde instalar bemtevi?"},
    "integrations.note": {"pt": "Skill + comandos + entrada MCP (com backup do config).", "en": "Skill + commands + MCP entry (config backed up).", "es": "Skill + comandos + entrada MCP (con copia de config)."},
    "done.head": {"pt": "Tudo pronto!", "en": "All set!", "es": "¡Todo listo!"},
    "done.body": {"pt": "Configuração salva. Use /bemtevi no seu agente ou abra o app flutuante.", "en": "Settings saved. Use /bemtevi in your agent or open the floating app.", "es": "Configuración guardada. Usa /bemtevi en tu agente o abre la app flotante."},
    "tray.show": {"pt": "Mostrar/ocultar bemtevi", "en": "Show/hide bemtevi", "es": "Mostrar/ocultar bemtevi"},
    "tray.listen": {"pt": "Ligar/desligar escuta", "en": "Toggle listening", "es": "Activar/desactivar escucha"},
    "tray.console": {"pt": "Abrir Console", "en": "Open Console", "es": "Abrir Consola"},
    "tray.settings": {"pt": "Configurações…", "en": "Settings…", "es": "Configuración…"},
    "tray.onboard": {"pt": "Primeiro uso…", "en": "First run…", "es": "Primer uso…"},
    "tray.stop": {"pt": "Parar tudo", "en": "Stop everything", "es": "Detener todo"},
    "tray.quit": {"pt": "Sair", "en": "Quit", "es": "Salir"},
    "bar.placeholder": {
        "pt": "O que fazer na tela?",
        "en": "What should I do on screen?",
        "es": "¿Qué hago en la pantalla?",
    },
    "bar.conversation": {"pt": "Painel", "en": "Panel", "es": "Panel"},
    "speed.menu": {"pt": "Velocidade", "en": "Speed", "es": "Velocidad"},
    "speed.fast": {"pt": "Fast (rápido)", "en": "Fast", "es": "Rápido"},
    "speed.normal": {"pt": "Normal", "en": "Normal", "es": "Normal"},
    "speed.slow": {"pt": "Slow (lento)", "en": "Slow", "es": "Lento"},
    "bar.collapse": {"pt": "Recolher", "en": "Collapse", "es": "Cerrar"},
    "bar.ready": {"pt": "Pronta — digite o que fazer", "en": "Ready — type what to do", "es": "Lista — escribe qué hacer"},
    "bar.ready_voice": {
        "pt": 'Pronta — diga "oi bemtevi" ou digite',
        "en": 'Ready — say "oi bemtevi" or type',
        "es": 'Lista — di "oi bemtevi" o escribe',
    },
    "bar.new": {"pt": "＋ Nova", "en": "＋ New", "es": "＋ Nueva"},
    "bar.stop": {"pt": "■ Parar", "en": "■ Stop", "es": "■ Parar"},
    "bar.hide": {"pt": "Ocultar", "en": "Hide", "es": "Ocultar"},
    "console.copy_log": {"pt": "Copiar log", "en": "Copy log", "es": "Copiar log"},
    "console.copy_jsonl": {"pt": "Copiar JSONL", "en": "Copy JSONL", "es": "Copiar JSONL"},
    "console.open_folder": {"pt": "Abrir pasta", "en": "Open folder", "es": "Abrir carpeta"},
    "console.play": {"pt": "▶ Reproduzir", "en": "▶ Play", "es": "▶ Reproducir"},
    "console.pause": {"pt": "Pausar", "en": "Pause", "es": "Pausar"},
}


def set_language(lang: str | None) -> str:
    global _LANG
    raw = str(lang or "pt").strip().lower()
    if raw.startswith("en"):
        _LANG = "en"
    elif raw.startswith("es"):
        _LANG = "es"
    else:
        _LANG = "pt"
    return _LANG


def language() -> str:
    return _LANG


def tr3(pt: str, en: str, es: str = "") -> str:
    """Inline trilingual string (pt/en/es) following the current UI language."""
    if _LANG == "en":
        return en
    if _LANG == "es":
        return es or en or pt
    return pt


def tr(key: str, lang: str | None = None, **kwargs: Any) -> str:
    table = _STRINGS.get(key)
    if not table:
        return key
    code = set_language(lang) if lang else _LANG
    text = table.get(code) or table.get("pt") or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def palette(name: str | None) -> dict[str, str]:
    return dict(PALETTES.get(str(name or "midnight"), PALETTES["midnight"]))


def apply_theme(module: Any, theme: str | None = None) -> dict[str, str]:
    """Override module-level color constants (BG/PANEL/...) so existing Tk code follows the chosen theme."""
    pal = palette(theme)
    for key, value in pal.items():
        if hasattr(module, key):
            setattr(module, key, value)
    return pal


def rounded_window(win: Any, *, dark_titlebar: bool = True) -> None:
    """Windows 11 rounded corners (DWM) + dark titlebar when the window has a native frame."""
    try:
        import ctypes
        import sys

        if sys.platform != "win32":
            return
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        dwm = ctypes.windll.dwmapi
        corner = ctypes.c_int(2)  # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        dark = ctypes.c_int(int(dark_titlebar))
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
    except Exception:
        pass


__all__ = [
    "PALETTES", "THEMES", "LANGUAGES", "set_language", "language", "tr", "tr3", "palette", "apply_theme",
    "rounded_window",
]
