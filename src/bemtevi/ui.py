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


PALETTES: dict[str, dict[str, str]] = {
    "midnight": {
        "BG": "#0d1119", "PANEL": "#141b27", "PANEL2": "#1b2535", "BORDER": "#303e52", "FG": "#f2f5fa",
        "DIM": "#a9b5c9", "ACCENT": "#ffbf36", "USER_BG": "#213552", "OK": "#64e5b1", "ERR": "#ff8589",
        "WARN": "#ffcf69", "GREEN": "#61dfac", "GREEN_FG": "#07291e",
        "BAR": "#101721", "BAR_INPUT": "#1b2535", "BAR_HOVER": "#202d40", "BAR_SHADOW": "#04060a",
        "ACCENT_FG": "#201504", "MUTED": "#95a5bd",
    },
    "aurora": {
        "BG": "#07110f", "PANEL": "#0d1d1a", "PANEL2": "#132b26", "BORDER": "#1f4a40", "FG": "#e6fff8",
        "DIM": "#a0c4ba", "ACCENT": "#37e6b0", "USER_BG": "#173f4a", "OK": "#4ade80", "ERR": "#ff7b72",
        "WARN": "#ffd166", "GREEN": "#35d07f", "GREEN_FG": "#04210f",
        "BAR": "#0a1a16", "BAR_INPUT": "#06110f", "BAR_HOVER": "#123029", "BAR_SHADOW": "#020706",
        "ACCENT_FG": "#022019", "MUTED": "#6e948a",
    },
    "daylight": {
        "BG": "#f1f4f9", "PANEL": "#ffffff", "PANEL2": "#e6ecf5", "BORDER": "#c4cfdd", "FG": "#0f172a",
        "DIM": "#5b6578", "ACCENT": "#1d4ed8", "USER_BG": "#dbeafe", "OK": "#15803d", "ERR": "#b91c1c",
        "WARN": "#b45309", "GREEN": "#16a34a", "GREEN_FG": "#f0fff4",
        "BAR": "#ffffff", "BAR_INPUT": "#f3f6fb", "BAR_HOVER": "#e9eff8", "BAR_SHADOW": "#eef2f8",
        "ACCENT_FG": "#ffffff", "MUTED": "#596982",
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
        "pt": "Pergunte ou diga o que fazer no computador…",
        "en": "Ask or tell what to do on your computer…",
        "es": "Pregunta o di qué hacer en la computadora…",
    },
    "bar.conversation": {"pt": "Conversa", "en": "Chat", "es": "Charla"},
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
        if dark_titlebar:
            dark = ctypes.c_int(1)
            dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
    except Exception:
        pass


__all__ = [
    "PALETTES", "THEMES", "LANGUAGES", "set_language", "language", "tr", "tr3", "palette", "apply_theme",
    "rounded_window",
]
