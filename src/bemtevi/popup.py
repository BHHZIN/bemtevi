"""bemtevi popup — the floating, always-on-top chat (Dive Bar) that turns the agent into an on-screen copilot.

Engines:
  dive     — bemtevi's own Dive loop (planner + decider + streaming line commands)
  hermes   — Hermes Agent CLI in stream-json mode (new session, then --resume)
  opencode — OpenCode CLI `run --format json` (new session, then --session)

Run `bemtevi popup` to open it. `bemtevi popup --show` signals a running instance (or spawns one).
"""

from __future__ import annotations

import base64
import json
import math
import ntpath
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from . import bar_ui
from .bar_ui import mix
from .config import Config, data_dir
from .conversation_memory import ClientConversation
from .core import hermes_profile as hermes_profile_mod
from .core import speed as speed_mod
from .core.overlay import BaseHUD
from .core.policy import mode_from_str
from .core.types import Mode
from .core.winapi import IS_WINDOWS, enable_dpi_awareness
from .engines import (
    ClaudeCodeStreamParser,
    EngineRun,
    HermesStreamParser,
    OpenCodeStreamParser,
    bemtevi_mode_prompt,
    bemtevi_mode_prompt_with_observation,
    build_hermes_command,
    build_opencode_command,
    find_exe,
    prepare_opencode_engine,
)
from .local_actions import LocalActionRun, LocalResult, classify_local, local_intent
from .mcp_clients import CodexStreamParser, claude_command, codex_command, desktop_command
from .runtime import Runtime
from .task_agenda import Goal, Intent, TaskAgenda, classify, reported_failure
from .ui import palette, tr
from .ui import tr3 as T
from .voice.continuous import ContinuousListener, SegmenterConfig, fold, is_stop, split_wake
from .voice.steering import SpeechRevision, SpeechSteerer, speech_intent

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_DETACHED = 0x00000008 if sys.platform == "win32" else 0
_NEW_GROUP = 0x00000200 if sys.platform == "win32" else 0

BG = "#0e1014"
PANEL = "#141821"
PANEL2 = "#1c2230"
BORDER = "#2a3142"
FG = "#e9edf5"
DIM = "#8b93a7"
ACCENT = "#ffb000"
USER_BG = "#22314d"
OK = "#5ad67d"
ERR = "#ff6b6b"
WARN = "#ffd166"
KEY = "#010203"
_KEY = KEY  # legacy transparent-color key (subtitle capsule)
BAR = "#11151f"
BAR_INPUT = "#0b0f17"
BAR_HOVER = "#1a2130"
BAR_SHADOW = "#04060a"
ACCENT_FG = "#1c1300"
MUTED = "#6d788e"

ENGINES = ("dive", "codex", "claude-code", "opencode", "hermes")
ENGINE_LABEL = {
    "dive": "Dive", "opencode": "OpenCode", "hermes": "Hermes", "codex": "Codex", "claude-code": "Claude Code",
}

_REQUEST_VERBS = {
    "abra", "abre", "abrir", "open", "clique", "clica", "clicar", "click", "feche", "fecha", "fechar", "close",
    "digite", "digita", "digitar", "escreva", "escreve", "escrever", "type", "press", "pressione", "pressionar",
    "role", "rolar", "scroll", "procure", "procurar", "pesquise", "pesquisar", "leia", "ler", "selecione",
    "selecionar", "copie", "copiar", "cole", "colar", "mova", "mover", "arraste", "arrastar", "salve", "salvar",
    "maximize", "minimize", "coloque", "ponha", "crie", "criar", "faca", "va", "entre", "instale", "baixe",
    "envie", "responda", "toque", "aumente", "diminua", "volte", "continue", "desligue", "ligue", "renomeie",
    "apague", "delete", "pause", "retome", "comece", "inicie",
}
_DANGLING = {
    "e", "ou", "de", "do", "da", "dos", "das", "para", "pra", "com", "no", "na", "nos", "nas", "que", "the",
    "and", "or", "to", "with", "of", "in", "a", "o", "um", "uma", "em",
}


def _looks_like_request(text: str) -> bool:
    """Heuristic: partial transcript plausibly contains a command to start acting on before speech ends."""
    words = fold(text).strip(" ,.!?;:-").split()
    if len(words) < 4 or words[-1] in _DANGLING:
        return False
    toks = set(words)
    return any(v in toks for v in _REQUEST_VERBS)


PREOBS_KEEP = 4


def _prune_preobs_files(cache: Path, keep: int = PREOBS_KEEP, current: Path | None = None) -> None:
    """Keep only the newest ``keep`` pre-observation screenshots (never deletes ``current``)."""
    try:
        keep = max(1, int(keep))
        files = [p for p in cache.glob("preobs_*.jpg") if p.is_file()]
        if len(files) <= keep:
            return
        files.sort(key=lambda p: (p.stat().st_mtime_ns, p.name))
        removable = [p for p in files if current is None or p != current]
        for old in removable[: max(0, len(files) - keep)]:
            try:
                old.unlink()
            except Exception:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------------------
# single-instance control channel
# ---------------------------------------------------------------------------

def _state_file() -> Path:
    return data_dir() / "popup.json"


def _ui_file() -> Path:
    return data_dir() / "popup_ui.json"


def popup_control(command: str, timeout: float = 2.0) -> tuple[bool, str]:
    """Send a control command to a running popup.

    Verbs: 'show', 'reveal', 'hide', 'toggle', 'quit', 'expand', 'mini', 'speed [fast|normal|slow]',
    'settings', 'open <payload>', 'ask <text>', 'transcript', 'status'.
    """
    p = _state_file()
    if not p.exists():
        return False, T("não está rodando", "not running", "no está en ejecución")
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
        port, token = int(info["port"]), str(info["token"])
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(f"{token} {command}\n".encode())
            data = s.recv(4096).decode("utf-8", "replace").strip()
            return data.startswith("ok"), data
    except Exception as exc:
        return False, f"sem resposta ({type(exc).__name__})"


def _gui_python() -> str:
    """Prefer ``pythonw.exe`` so spawning the Tk app never opens a console / Windows Terminal window."""
    exe = Path(sys.executable)
    if IS_WINDOWS:
        try:
            cand = exe.with_name("pythonw.exe")
            if cand.exists():
                return str(cand)
        except Exception:
            pass
    return str(exe)


def ensure_popup(show: bool = True, quiet: bool = False, extra_args: list[str] | None = None) -> tuple[bool, str]:
    """Show a running popup or spawn a detached, console-less one (pythonw)."""
    ok, reply = popup_control("show" if show else "toggle")
    if ok:
        msg = "bemtevi: popup aberto"
        return True, msg
    cmd = [_gui_python(), "-m", "bemtevi", "popup", *(extra_args or [])]
    try:
        subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_DETACHED | _NEW_GROUP | _CREATE_NO_WINDOW, close_fds=True, cwd=os.getcwd(),
        )
        _ = reply, quiet
        # Wait until the new instance answers on its control channel (avoids double-spawn races).
        for _ in range(50):
            time.sleep(0.2)
            ok2, _reply2 = popup_control("status", timeout=0.4)
            if ok2:
                return True, "bemtevi: popup aberto"
        return False, T("bemtevi: o popup não respondeu a tempo (veja se há outro processo travado)", "bemtevi: the popup did not answer in time (check for another stuck process)", "bemtevi: el popup no respondió a tiempo (mira si hay otro proceso colgado)")
    except Exception as exc:
        return False, T(f"bemtevi: não consegui abrir o popup ({exc})", f"bemtevi: could not open the popup ({exc})", f"bemtevi: no pude abrir el popup ({exc})")


def stage_popup_draft(text: str) -> tuple[bool, str]:
    """Open an editable draft locally, without putting history on the command line or clipboard."""
    text = text.strip()
    if not text or len(text) > 6000 or "\x00" in text:
        return False, "O rascunho deve ter entre 1 e 6.000 caracteres válidos."
    if not _state_file().exists() or not popup_control("status", timeout=0.5)[0]:
        ok, detail = ensure_popup(extra_args=["--expanded", "--no-listen"])
        if not ok:
            return False, detail
    payload = base64.urlsafe_b64encode(json.dumps(text, ensure_ascii=False).encode()).decode("ascii")
    if len(payload) > 64000:
        return False, "Encurte o rascunho antes de abrir no bemtevi."
    ok, reply = popup_control(f"draft {payload}", timeout=3.0)
    if ok:
        return True, "Revise o rascunho no bemtevi. O envio inicia uma nova conversa."
    if reply == "err busy":
        return False, "Termine a tarefa ou confirmação atual antes de retomar."
    if reply == "err occupied":
        return False, "Já há texto na barra. Guarde ou limpe esse texto e tente novamente."
    return False, "Não foi possível preparar a retomada. Confira se a barra aberta está atualizada."


def _add_taskbar_tab(hwnd: int) -> bool:
    """Force a taskbar button for the borderless bar via ITaskbarList.AddTab (Windows)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import POINTER, WINFUNCTYPE, Structure, byref, c_ulong, c_void_p, wintypes

        class _GUID(Structure):
            _fields_ = [
                ("Data1", c_ulong), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

            def __init__(self, text: str):
                text = text.strip("{}").replace("-", "")
                super().__init__()
                self.Data1 = int(text[0:8], 16)
                self.Data2 = int(text[8:12], 16)
                self.Data3 = int(text[12:16], 16)
                for i in range(8):
                    self.Data4[i] = int(text[16 + i * 2:18 + i * 2], 16)

        clsid = _GUID("{56FDF344-FD6D-11D0-958A-006097C9A090}")  # CLSID_TaskbarList
        iid = _GUID("{56FDF342-FD6D-11D0-958A-006097C9A090}")  # IID_ITaskbarList
        obj = c_void_p()
        if ctypes.windll.ole32.CoCreateInstance(byref(clsid), None, 1, byref(iid), byref(obj)) != 0 or not obj:
            return False
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
        hr_init = WINFUNCTYPE(ctypes.c_long, c_void_p)(vtable[3])
        add_tab = WINFUNCTYPE(ctypes.c_long, c_void_p, wintypes.HWND)(vtable[4])
        if hr_init(obj) != 0:
            return False
        return add_tab(obj, hwnd) == 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# PopupChat
# ---------------------------------------------------------------------------

MINI_ORB_SIZE = 40
MINI_ORB_GAP = 8          # air between the orb badge and the chat pill (no "stacked PNG" look)
MINI_PILL_H = 40          # slim chat pill (was 46)
MINI_MIN_HEIGHT = MINI_ORB_SIZE + MINI_ORB_GAP + MINI_PILL_H  # 88
MINI_CHROME_W = 148       # pill padding + mic(26) + send(26) + conversation(26) + settings gear(26) icon buttons
MINI_MIN_INPUT_PX = 80.0  # the empty pill starts ~200 px wide (a bit longer than the old 184)


def mini_width_for_px(text_px: float, max_w: int = 420, *, voice: bool = False) -> int:
    """Window width for the tiny mini pill: starts small, grows with the input text (4px steps) up to max_w."""
    need = 54.0 if voice else max(MINI_MIN_INPUT_PX, float(text_px) + 14.0)
    cap = max(MINI_MIN_INPUT_PX, float(max_w) - MINI_CHROME_W)
    need = min(cap, need)
    return int(MINI_CHROME_W + math.ceil(need / 4.0) * 4)


class PopupChat(BaseHUD):
    def __init__(
        self,
        config: Config | None = None,
        *,
        engine: str | None = None,
        planner: str | None = None,
        decider: str | None = None,
        mode: str | None = None,
        cwd: str | None = None,
        hermes_home: str | None = None,
        no_hooks: bool = False,
        fake: bool = False,
        expanded: bool = False,
        assume_yes: bool = False,
        initial_ask: str | None = None,
        mute: bool = False,
        no_listen: bool = False,
        background: bool | None = None,
        orb: bool = False,
        no_activate: bool = False,
    ):
        self.cfg = config or Config.load()
        self.background_override = background
        self.no_activate = bool(no_activate)
        from .ui import apply_theme, set_language

        set_language(str(self.cfg.get('ui.language', 'pt') or 'pt'))
        self.theme_name = str(self.cfg.get('ui.theme', 'midnight') or 'midnight')
        apply_theme(sys.modules[__name__], self.theme_name)
        self._pal = palette(self.theme_name)
        self._stop_epoch = 0
        self._stopping = False
        self.compact_style = 'orb' if orb else str(self.cfg.get('popup.compact_style', 'bar') or 'bar')
        if self.compact_style not in ('bar', 'orb'):
            self.compact_style = 'bar'
        self.speed_profile = speed_mod.normalize(self.cfg.get("speed.profile", "fast"))
        speed_mod.set_active(speed_mod.get(self.speed_profile))
        # Two-mode bar UI: no intermediate compact bar anymore — either the mini orb/chat or the expanded Conversa.
        self.mini = bool(self.cfg.get('popup.mini', True)) and self.compact_style == 'bar' and not expanded
        # mini unit: tiny capsule that hugs the input text, orb badge on top, caption below
        self._mini_max_w = max(320, int(self.cfg.get('popup.mini_width', 420) or 420))
        self._mini_w = mini_width_for_px(MINI_MIN_INPUT_PX - 14.0, self._mini_max_w)
        self._mini_h = max(MINI_MIN_HEIGHT, int(self.cfg.get('popup.mini_height', MINI_MIN_HEIGHT) or MINI_MIN_HEIGHT))
        self._mini_orb_size = MINI_ORB_SIZE
        self._mini_pill_h = max(MINI_PILL_H, self._mini_h - MINI_ORB_SIZE - MINI_ORB_GAP)
        self._mini_measure_font = None
        self._mini_widgets_ready = False
        # hover-to-reveal chat: collapsed to just the orb unless hovered/clicked (or typing/voice)
        self._mini_open = False
        self._mini_hover = False
        self._mini_pinned = False
        self._mini_last_inside = 0.0
        self.q: queue.Queue = queue.Queue()
        self.engine = (engine or str(self.cfg.get("popup.engine", "dive")) or "dive").lower()
        if self.engine not in ENGINES:
            self.engine = "dive"
        if engine in ("codex", "claude-code"):
            self.cfg.set("popup.engine", self.engine)
        if planner and self.engine in ("codex", "claude-code"):
            key = "codex_model" if self.engine == "codex" else "claude_model"
            self.cfg.set("popup." + key, planner)
            planner = None
        self.planner = planner or self.cfg.role("planner")
        self.decider = decider or self.cfg.role("decider")
        self.mode: Mode = mode_from_str(mode or self.cfg.get("safety.mode"), Mode.REVIEW)
        self.cwd = cwd or str(self.cfg.get("popup.cwd", "") or "") or os.getcwd()
        self.hermes_home = (hermes_home or "").strip()
        self._hermes_home_explicit = bool(self.hermes_home)
        self.hermes_profile = ""
        self.fake = fake
        self.no_hooks = no_hooks
        self.assume_yes = assume_yes
        self.expanded = False
        self._want_expanded = bool(expanded) or (self.compact_style == 'bar' and not self.mini)
        self._pre_mini_expanded = False
        self._mini_anchor: tuple[int, int] | None = None
        self._bar_placed_pos: tuple[int, int] | None = None
        self.initial_ask = (initial_ask or "").strip() or None
        self._pill_w = 380
        self.speak_enabled = bool(self.cfg.get("popup.speak", True)) and not mute
        self._no_listen = bool(no_listen)
        self.listen_enabled = bool(self.cfg.get("voice.always_listen", True)) and not no_listen
        self._voice_unavailable = False
        self.continuous = None
        self._followup_until = 0.0
        self._voice_steerer = SpeechSteerer()
        self._voice_runner = None
        self._voice_provisional = False
        self._voice_addressed = False
        self._voice_confirmation = None
        self._tts_pause_until = 0.0
        self._subtitle_win = None
        self._subtitle_job = None
        self._last_engine_text = ""
        self._engine_caption_ts = 0.0
        self._ann_layer = None
        self._caption = None
        self._presence = None
        self._speaking_until = 0.0
        self._dive_memory: list[str] = []
        self._dive_goal_text = ""
        self._anim_job = None
        self._anim_base = ""
        self._anim_i = 0

        # Sessions (popup-owned conversations).
        self.hermes_session: str | None = None
        self.oc_session: str | None = None
        self.oc_continue = bool(self.cfg.get("popup.opencode_continue_latest", False))
        self.hermes_continue = bool(self.cfg.get("popup.hermes_continue_latest", False))
        self._client_context: dict[str, ClientConversation] = {}
        self._engine_input_text = ""
        try:
            self._refresh_hermes_profile()
        except Exception:
            pass

        # Runtime state
        self.busy = False
        self._agenda = TaskAgenda()
        self._local_run: LocalActionRun | None = None
        self._agenda_blocked = False
        self._agenda_emergency_stop = threading.Event()
        self._dive_run_id = None
        self._engine_run: EngineRun | None = None
        self._engine_run_id = None
        self._active_runner = None
        self._active_task_id: str | None = None
        self._turn_text = ""
        self._turn_error = False
        self._stream_open = False
        self._last_say = ""
        self._confirm_fut: Future | None = None
        self._review_draft = False
        self._confirm_timer = None
        self._confirm_text = ""
        self._ann_windows: list[Any] = []
        self._ann_jobs: list[str] = []
        self._hide_job = None
        self._listening = False
        self._transcribing = False
        self._recorder = None
        self._closed = False
        self._ctl_server: socket.socket | None = None
        self._single_mutex = None
        self._token = uuid.uuid4().hex[:16]
        self._stt_lock = threading.Lock()
        self._confirm_win = None
        self._confirm_lbl2 = None
        self._confirm_anchor = None
        # Remote HUD bridge (MCP servers of OpenCode/Hermes/Claude Code -> this app)
        self._remote_status_seq = 0
        self._remote_reset_job = None
        # Orb compact style / tray state
        self._orb_frame = None
        self._orb_canvas = None
        self._orb_pos: tuple[int, int] | None = None
        self._orb_job = None
        self._orb_phase = 0
        self._orb_drag = {'x': 0, 'y': 0, 'moved': False}
        self._orb_menu_obj = None
        self._status_state = 'info'
        self._status_text = ''
        self._status_seq = 0
        self._tray_icon = None
        self._confirm_ring = None
        self._confirm_total = 1.0
        self._confirm_deadline = 0.0
        self._confirm_paused = False
        self._confirm_remaining = 0.0
        self._confirm_tick_job = None

        # Tk refs
        self.root = None
        self.entry = None
        self.text = None
        self.status_lbl = None
        self.confirm_bar = None
        self.confirm_lbl = None
        self.engine_btns: dict[str, Any] = {}
        self.btn_new = None
        self.btn_stop = None
        self.btn_mic = None
        self.btn_expand = None
        self.btn_settings = None
        self._settings_open = False
        self._settings_host = None
        self._settings_app = None
        self._dot = None

        self.rt: Runtime | None = None
        self.monitor = None
        self._started = threading.Event()
        self._drag = {"x": 0, "y": 0}

    # ------------------------------------------------------------------ HUD interface (thread-safe)
    def status(self, text: str, state: str = "info") -> None:
        self.q.put(("hud_status", (str(text), state)))

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:
        if self._closed:
            return False
        fut: Future = Future()
        self.q.put(("hud_confirm", (str(text), fut, float(timeout_s), anchor)))
        try:
            return bool(fut.result(timeout=timeout_s + 4.0))
        except Exception:
            self.q.put(("hud_resolve", False))
            return False

    def resolve_confirm(self, answer: bool) -> None:
        self.q.put(("hud_resolve", bool(answer)))

    def confirm_pending(self) -> bool:
        fut = getattr(self, "_confirm_fut", None)
        return fut is not None and not fut.done()

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        self.q.put(("hud_annotate", (items, ttl_s)))

    def log(self, text: str, kind: str = "chip") -> None:
        self.q.put(("remote_log", (str(text), str(kind))))

    # ------------------------------------------------------------------ setup
    def _setup_tk(self) -> None:
        import tkinter as tk

        from . import bar_ui
        from .ui import create_root

        self._tk = tk
        self._bar_ui = bar_ui
        self._images: dict[str, Any] = {}
        self._focus_in = False
        self._mic_hover = False
        self._send_hover = False
        self._input_h = 106
        self._input_key: tuple[int, int, bool] | None = None
        self._composer_job = None
        self._place_job = None
        self._last_size: tuple[int, int] | None = None
        self._last_mode: str | None = None
        self._bg_photo = None
        self._bg_key: tuple[int, int, str] | None = None
        self._input_photo = None
        enable_dpi_awareness()
        root = create_root()
        self.root = root
        root.title("bemtevi")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=BAR_SHADOW)
        if IS_WINDOWS:
            try:
                import ctypes

                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BHHZIN.bemtevi")
            except Exception:
                pass
        try:
            from PIL import ImageTk

            self._app_icon_photo = ImageTk.PhotoImage(bar_ui.app_icon(64, self._pal))
            root.iconphoto(True, self._app_icon_photo)
        except Exception:
            self._app_icon_photo = None
        try:
            # The color key already masks the corners. Keep the window opaque
            # so Windows does not blend a second, full-window alpha layer.
            root.attributes("-transparentcolor", BAR_SHADOW)
        except Exception:
            pass
        scale = max(1.0, min(1.5, float(root.tk.call("tk", "scaling")) * .75))
        self._ui_scale = scale
        width, height = int(self.cfg.get("popup.bar_width", 460)), int(self.cfg.get("popup.bar_height", 462))
        # Profiles created before the desktop panel used a 780×640 chat window.
        if (width, height) == (780, 640):
            width, height = 460, 462
        self._w = max(round(435 * scale), width)
        self._h = max(round(456 * scale), height)
        # A stable viewport avoids expensive Tk geometry and layered-window
        # repaints when a draft gains or loses a line. Retain room on short
        # displays; the Text widget wraps and scrolls longer drafts.
        screen_h = root.winfo_screenheight() / scale
        self._composer_capacity = 4 if screen_h >= 720 else 3 if screen_h >= 600 else 2 if screen_h >= 480 else 1

        self._canvas = tk.Canvas(root, bg=BAR_SHADOW, highlightthickness=0, bd=0)
        self._bg_item = self._canvas.create_image(0, 0, anchor="nw")
        self._main = tk.Frame(self._canvas, bg=BAR, padx=0, pady=0)
        self._main.place(x=10, y=10, width=self._w - 20, height=110)

        # ---------------- composer (always visible: collapsed bar, or at the bottom of the drawer)
        composer = tk.Frame(self._main, bg=BAR)
        self._composer = composer
        composer.pack(side="top", fill="x")
        composer.bind("<Configure>", self._on_composer_configure)

        top = tk.Frame(composer, bg=BAR)
        top.pack(fill="x", padx=12, pady=(8, 10))
        self._route = tk.Frame(composer, bg=BAR)
        brand = tk.Label(top, image=self._photo("brand-mark", lambda: bar_ui.app_icon(round(28 * scale), self._pal)), bg=BAR, bd=0)
        brand.pack(side="left", padx=(0, 6))
        title = tk.Label(top, text="bemtevi", bg=BAR, fg=FG, bd=0, font=("Segoe UI", -round(17 * scale), "bold"))
        title.pack(side="left")
        self._header = top  # legacy alias

        self._dot = tk.Canvas(top, width=10, height=10, bg=BAR, highlightthickness=0, bd=0)

        self._dot_id = self._dot.create_oval(2, 2, 8, 8, fill=DIM, outline="")
        self.pill_lbl = tk.Label(
            top, text="", bg=BAR, fg=MUTED, font=("Segoe UI", 9), anchor="w", cursor="fleur",
        )

        # right controls (packed right-to-left)
        self._menu_btn = tk.Label(
            top, text="⋯", bg=BAR_HOVER, fg=DIM, font=("Segoe UI", 11, "bold"), padx=8, pady=0, cursor="hand2",
        )
        self._menu_btn.pack(side="right", padx=(6, 0))
        self._menu_btn.bind("<Button-1>", lambda _e: self._show_main_menu())
        self._menu_btn.bind("<Enter>", lambda _e: self._hover_label(self._menu_btn, True))
        self._menu_btn.bind("<Leave>", lambda _e: self._hover_label(self._menu_btn, False))
        self._set_pill(self._menu_btn, "⋯", kind="normal", height=26, font_size=10, pad_x=8)
        self.btn_settings = tk.Label(top, bg=BAR, fg=FG, bd=0, cursor="hand2")
        self.btn_settings.pack(side="right", padx=(6, 0))
        self.btn_settings.bind("<Button-1>", lambda _e: self._open_settings())
        self.btn_settings.bind("<Enter>", lambda _e: self._hover_label(self.btn_settings, True))
        self.btn_settings.bind("<Leave>", lambda _e: self._hover_label(self.btn_settings, False))
        self._set_pill(self.btn_settings, "⚙", kind="normal", height=28, font_size=10, pad_x=8)
        self.btn_expand = tk.Label(
            top, bg=BAR, fg=FG, bd=0, cursor="hand2",
        )
        self.btn_expand.pack(side="right", padx=(6, 0))
        self.btn_expand.bind("<Button-1>", lambda _e: self._set_expanded(not self.expanded))
        self.btn_expand.bind("<Enter>", lambda _e: self._hover_label(self.btn_expand, True))
        self.btn_expand.bind("<Leave>", lambda _e: self._hover_label(self.btn_expand, False))
        self.engine_btn = tk.Label(
            self._route, bg=BAR, fg=FG, bd=0, cursor="hand2",
        )
        self.engine_btn.pack(side="right", padx=(6, 0))
        self.engine_btn.bind("<Button-1>", lambda _e: self._show_engine_menu())
        self.engine_btn.bind("<Enter>", lambda _e: self._hover_label(self.engine_btn, True))
        self.engine_btn.bind("<Leave>", lambda _e: self._hover_label(self.engine_btn, False))
        self._set_pill(self.engine_btn, ENGINE_LABEL.get(self.engine, "Dive"), kind="normal", height=30, font_size=9, chevron=True)
        self._speed_var = tk.StringVar(master=root, value=self.speed_profile)
        self.btn_speed = tk.Label(self._route, bg=BAR, fg=FG, bd=0, cursor="hand2")
        self.btn_speed.pack(side="right", padx=(6, 0))
        self.btn_speed.bind("<Button-1>", lambda _e: self._cycle_speed())
        self.btn_speed.bind("<Enter>", lambda _e: self._hover_label(self.btn_speed, True))
        self.btn_speed.bind("<Leave>", lambda _e: self._hover_label(self.btn_speed, False))
        self._set_pill(self.btn_speed, self._speed_label(), kind="normal", height=30, font_size=9, pad_x=9)
        self._set_pill(self.btn_expand, tr("bar.conversation"), kind="normal", height=28, font_size=8)
        self.pill_lbl.pack(side="right", padx=(4, 3))
        self._dot.pack(side="right")
        self.pill_lbl.configure(font=("Segoe UI", -round(13 * scale), "bold"))
        self.btn_mini = None  # legacy: the mini unit is the only compact mode now (Recolher collapses to it)

        # legacy hidden refs kept for older helpers/scripts
        self._engine_bar = tk.Frame(composer, bg=BAR)
        self.status_lbl = self.pill_lbl

        # Message composer: a fixed multiline viewport above the voice/send controls.
        row = tk.Frame(composer, bg=BAR)
        row.pack(fill="x", padx=8, pady=(1, 8))
        self._input_row = row
        self._input_canvas = tk.Canvas(row, bg=BAR, highlightthickness=0, bd=0, height=self._input_h, cursor="xterm")
        self._input_canvas.pack(side="left", fill="x", expand=True)
        self._input_bg_item = self._input_canvas.create_image(0, 0, anchor="nw")
        self._input_canvas.bind("<Configure>", self._on_input_configure)
        self._input_canvas.bind("<Button-1>", lambda _e: self._focus_entry())

        self.entry = tk.Text(
            self._input_canvas, height=1, bg=BAR_INPUT, fg=FG, insertbackground=ACCENT,
            selectbackground=BAR_HOVER, selectforeground=FG,
            relief="flat", bd=0, highlightthickness=0, wrap="word", undo=True,
            font=("Segoe UI", 11), padx=0, pady=0, spacing1=0, spacing2=0, spacing3=0,
        )
        self.entry.bind("<Return>", self._on_entry_return)
        self.entry.bind("<KP_Enter>", self._on_entry_return)
        self.entry.bind("<Escape>", self._on_escape)
        self.entry.bind("<<Modified>>", self._on_draft_changed)
        self.entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.entry.bind("<FocusOut>", self._on_entry_focus_out)
        self._entry_win = self._input_canvas.create_window(15, 12, anchor="nw", window=self.entry, width=420, height=28)
        self._placeholder_lbl = tk.Label(
            self._input_canvas, text=tr("bar.placeholder"), bg=BAR_INPUT, fg=MUTED,
            font=("Segoe UI", 11), anchor="w", cursor="xterm",
        )
        self._placeholder_lbl.bind("<Button-1>", lambda _e: self._focus_entry())
        self._placeholder_win = self._input_canvas.create_window(15, 12, anchor="nw", window=self._placeholder_lbl)
        self._submit_hint_item = self._input_canvas.create_text(
            0, 0, anchor="e", font=("Segoe UI", -round(11 * scale)), fill=MUTED, text="",
        )
        self._entry_frame = self._input_canvas  # legacy alias

        self.btn_send = tk.Label(self._input_canvas, bg=BAR_INPUT, bd=0, cursor="hand2")
        self._send_win = self._input_canvas.create_window(0, 0, window=self.btn_send)
        self.btn_send.bind("<Button-1>", lambda _e: self._on_send_click())
        self.btn_send.bind("<Enter>", lambda _e: self._set_hover("send", True))
        self.btn_send.bind("<Leave>", lambda _e: self._set_hover("send", False))
        self.btn_mic = tk.Label(self._input_canvas, bg=BAR_INPUT, bd=0, cursor="hand2")
        self._mic_win = self._input_canvas.create_window(0, 0, window=self.btn_mic)
        self.btn_mic.bind("<Button-1>", lambda _e: self._toggle_listen())
        self.btn_mic.bind("<Enter>", lambda _e: self._set_hover("mic", True))
        self.btn_mic.bind("<Leave>", lambda _e: self._set_hover("mic", False))

        for w in (self.pill_lbl, self._dot, top, brand, title):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
        for w in (self._dot, self.pill_lbl):
            try:
                w.bind("<Double-Button-1>", lambda _e: self._set_expanded(not self.expanded))
            except Exception:
                pass
        composer.bind("<Button-1>", lambda _e: self._focus_entry())

        # ---------------- drawer (conversation above the composer when expanded)
        drawer = tk.Frame(self._main, bg=BAR)
        self._drawer = drawer
        self._body = drawer  # legacy alias
        from .conversation_ui import ConversationView

        self._conversation = ConversationView(self, drawer)
        self._bar = tk.Frame(drawer, bg=BAR)
        self._configure_text_tags()

        # inline confirmation bar (legacy, hidden; confirmations use the floating capsule)
        self.confirm_bar = tk.Frame(drawer, bg="#3a2a00", padx=10, pady=8)
        self.confirm_lbl = tk.Label(self.confirm_bar, text="", bg="#3a2a00", fg="#fff4d6", font=("Segoe UI", 9, "bold"))

        # optional orb compact style (popup.compact_style = orb)
        self._orb_frame = tk.Frame(self._canvas, bg=BAR_SHADOW)
        self._orb_canvas = tk.Canvas(
            self._orb_frame, width=76, height=76, bg=BAR_SHADOW, highlightthickness=0, bd=0, cursor="hand2",
        )
        self._orb_canvas.pack()
        self._orb_outer = self._orb_canvas.create_oval(5, 5, 71, 71, fill=PANEL, outline=ACCENT, width=3)
        self._orb_inner = self._orb_canvas.create_oval(14, 14, 62, 62, fill=PANEL2, outline="")
        self._orb_glyph = self._orb_canvas.create_image(38, 38, image=self._photo("orb-mark", lambda: bar_ui.app_icon(58, self._pal)))
        self._orb_dot = self._orb_canvas.create_oval(51, 53, 65, 67, fill=ACCENT, outline=BAR_SHADOW, width=2)
        self._orb_canvas.bind("<ButtonPress-1>", self._orb_drag_start)
        self._orb_canvas.bind("<B1-Motion>", self._orb_drag_move)
        self._orb_canvas.bind("<ButtonRelease-1>", self._orb_drag_end)
        self._orb_canvas.bind("<Button-3>", self._orb_menu)
        self._orb_menu_obj = tk.Menu(
            self.root, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=ACCENT_FG,
            font=("Segoe UI", 9),
        )
        self._orb_menu_obj.add_command(label=tr("bar.conversation"), command=lambda: self._set_expanded(True))
        self._orb_menu_obj.add_cascade(label=tr("speed.menu"), menu=self._make_speed_menu(self._orb_menu_obj))
        self._orb_menu_obj.add_separator()
        self._orb_menu_obj.add_command(label=tr("tray.console"), command=lambda: self._spawn_cli("console"))
        self._orb_menu_obj.add_command(label=tr("tray.settings"), command=lambda: self._open_settings())
        self._orb_menu_obj.add_command(label=tr("tray.onboard"), command=lambda: self._spawn_cli("onboard"))
        self._orb_menu_obj.add_command(label=T("Decalque…", "Trace…", "Calco…"), command=self._open_trace)
        self._orb_menu_obj.add_separator()
        self._orb_menu_obj.add_command(label=tr("tray.listen"), command=self._on_listen_hotkey)
        self._orb_menu_obj.add_command(label=tr("tray.stop"), command=lambda: self._stop_current(T("Parado (orbe)", "Stopped (orb)", "Detenido (orbe)")))
        self._agent_menu_entries = []
        self._add_agent_entries(self._orb_menu_obj)
        self._orb_menu_obj.add_separator()
        self._orb_menu_obj.add_command(label=tr("tray.quit"), command=self._quit)

        # engine picker + main menu
        self._engine_menu_obj = tk.Menu(
            self.root, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=ACCENT_FG,
            font=("Segoe UI", 9),
        )
        for eng in ENGINES:
            self._engine_menu_obj.add_command(label=ENGINE_LABEL[eng], command=lambda e=eng: self._set_engine(e))
        self._main_menu_obj = tk.Menu(
            self.root, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=ACCENT_FG,
            font=("Segoe UI", 9),
        )
        self._main_menu_obj.add_command(
            label=tr("bar.conversation") + " / " + tr("bar.collapse"),
            command=lambda: self._set_expanded(not self.expanded),
        )
        self._main_menu_obj.add_cascade(label=tr("speed.menu"), menu=self._make_speed_menu(self._main_menu_obj))
        self._main_menu_obj.add_separator()
        self._main_menu_obj.add_command(label=tr("tray.console"), command=lambda: self._spawn_cli("console"))
        self._main_menu_obj.add_command(label=tr("tray.settings"), command=lambda: self._open_settings())
        self._main_menu_obj.add_command(label=tr("tray.onboard"), command=lambda: self._spawn_cli("onboard"))
        if IS_WINDOWS:
            self._workspace_menu = tk.Menu(
                self._main_menu_obj, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT,
                activeforeground=ACCENT_FG, font=("Segoe UI", 9), postcommand=self._load_workspace_choices,
            )
            self._main_menu_obj.add_cascade(
                label=T("Janela do agente", "Agent window", "Ventana del agente"), menu=self._workspace_menu,
            )
        self._main_menu_obj.add_command(label=T("Decalque…", "Trace…", "Calco…"), command=self._open_trace)
        self._add_agent_entries(self._main_menu_obj)
        self._main_menu_obj.add_separator()
        self._main_menu_obj.add_command(label=tr("bar.hide"), command=self._hide)
        self._main_menu_obj.add_command(label=tr("tray.quit"), command=self._quit)

        # ---------------- mini chat (Skydive style): orb badge on top, tiny chat pill below that grows with the input
        self.mini_orb_canvas = tk.Canvas(
            self._canvas, width=40, height=40, bg=BAR_SHADOW, highlightthickness=0, bd=0, cursor="fleur",
        )
        self._mini_orb_item = self.mini_orb_canvas.create_image(20, 20, anchor="center")
        self._mini_badge = tk.Canvas(self._canvas, bg=BAR_SHADOW, highlightthickness=0, bd=0, cursor="hand2")
        self._mini_badge.bind("<Button-1>", self._on_mini_badge)
        self._badge_key = None
        self._mini_orb_frames: dict[str, list[Any]] = {}
        self._mini_orb_phase = 0
        self._mini_orb_job = None
        self._mini_orb_bg = BAR_SHADOW
        self._mini_frame = tk.Frame(self._main, bg=BAR)
        self.mini_settings_btn = tk.Label(self._mini_frame, bg=BAR, bd=0, cursor="hand2")
        self.mini_settings_btn.pack(side="right", padx=(2, 6))
        self.mini_settings_btn.bind("<Button-1>", lambda _e: self._on_mini_settings_click())
        self.mini_settings_btn.bind("<Enter>", lambda _e: self._set_mini_hover("settings", True))
        self.mini_settings_btn.bind("<Leave>", lambda _e: self._set_mini_hover("settings", False))
        self._mini_chat_btn = tk.Label(self._mini_frame, bg=BAR, bd=0, cursor="hand2")
        self._mini_chat_btn.pack(side="right", padx=(2, 0))
        self._mini_chat_btn.bind("<Button-1>", lambda _e: self._mini_open_chat())
        self._mini_chat_btn.bind("<Enter>", lambda _e: self._set_mini_hover("chat", True))
        self._mini_chat_btn.bind("<Leave>", lambda _e: self._set_mini_hover("chat", False))
        self.mini_send_btn = tk.Label(self._mini_frame, bg=BAR, bd=0, cursor="hand2")
        self.mini_send_btn.pack(side="right", padx=(2, 0))
        self.mini_send_btn.bind("<Button-1>", lambda _e: self._on_mini_send_click())
        self.mini_send_btn.bind("<Enter>", lambda _e: self._set_mini_hover("send", True))
        self.mini_send_btn.bind("<Leave>", lambda _e: self._set_mini_hover("send", False))
        self.mini_mic_btn = tk.Label(self._mini_frame, bg=BAR, bd=0, cursor="hand2")
        self.mini_mic_btn.pack(side="right", padx=(2, 0))
        self.mini_mic_btn.bind("<Button-1>", lambda _e: self._toggle_listen())
        self.mini_mic_btn.bind("<Enter>", lambda _e: self._set_mini_hover("mic", True))
        self.mini_mic_btn.bind("<Leave>", lambda _e: self._set_mini_hover("mic", False))
        self._mini_mic_hover = False
        self._mini_send_hover = False
        self._mini_chat_hover = False
        self._mini_settings_hover = False
        self.mini_input_canvas = tk.Canvas(
            self._mini_frame, bg=BAR, highlightthickness=0, bd=0, height=28, cursor="xterm",
        )
        self.mini_input_canvas.pack(side="left", fill="x", expand=True, padx=(12, 2), pady=0)
        self._mini_focus_line = self.mini_input_canvas.create_line(
            0, 0, 0, 0, fill=ACCENT, width=2, state="hidden",
        )
        self._mini_wave_items = [
            self.mini_input_canvas.create_line(0, 0, 0, 0, fill=ACCENT, width=3, capstyle="round", state="hidden")
            for _ in range(6)
        ]
        self._mini_wave_phase = 0.0
        self.mini_entry = tk.Text(
            self.mini_input_canvas, height=1, bg=BAR, fg=FG, insertbackground=ACCENT,
            selectbackground=BAR_HOVER, selectforeground=FG, relief="flat", bd=0, highlightthickness=0,
            wrap="none", undo=True, font=("Segoe UI", 10), padx=0, pady=0,
        )
        self.mini_entry.bind("<Return>", self._on_mini_return)
        self.mini_entry.bind("<KP_Enter>", self._on_mini_return)
        self.mini_entry.bind("<KeyRelease>", lambda _e: self._sync_mini_composer())
        self.mini_entry.bind("<FocusIn>", lambda _e: self._layout_mini_input())
        self.mini_entry.bind("<FocusOut>", self._on_mini_focus_out)
        self._mini_entry_win = self.mini_input_canvas.create_window(
            2, 4, anchor="nw", window=self.mini_entry, width=180, height=20,
        )
        self.mini_placeholder = tk.Label(
            self.mini_input_canvas, text=T("Digite…", "Type…", "Escribe…"), bg=BAR, fg=MUTED,
            font=("Segoe UI", 9), anchor="w", cursor="xterm",
        )
        self.mini_placeholder.bind("<Button-1>", lambda _e: self._focus_mini_entry())
        self._mini_placeholder_win = self.mini_input_canvas.create_window(
            3, 5, anchor="nw", window=self.mini_placeholder,
        )
        self.mini_input_canvas.bind("<Configure>", lambda _e: self._layout_mini_input())
        self.mini_input_canvas.bind("<Button-1>", lambda _e: self._focus_mini_entry())
        for _mw in (self._mini_frame, self.mini_orb_canvas):
            _mw.bind("<ButtonPress-1>", self._mini_press)
            _mw.bind("<B1-Motion>", self._mini_motion)
            _mw.bind("<ButtonRelease-1>", self._mini_release)
        self.mini_orb_canvas.bind("<Enter>", lambda _e: self._mini_on_pointer_enter())
        self._mini_frame.bind("<Enter>", lambda _e: self._mini_note_hover())
        self._mini_drag: dict[str, Any] | None = None
        self._mini_status_state = "info"
        self._mini_widgets_ready = True
        root.bind("<Escape>", self._on_escape)
        if IS_WINDOWS:
            root.bind("<Alt-Key-2>", self._show_workspace_menu)
        from .core.annotations import AnnotationLayer

        self._ann_layer = AnnotationLayer(root, tk)
        try:
            from .core.skydive_ui import CaptionOverlay, PresenceOrb

            root._bemtevi_pal = self._pal
            self._caption = CaptionOverlay(
                root, tk, cfg=self.cfg, bounds_fn=self._overlay_bounds, anchor_fn=self._caption_anchor,
            )
            self._presence = PresenceOrb(
                root, tk, cfg=self.cfg, bounds_fn=self._overlay_bounds, pal=self._pal,
            )
        except Exception:
            self._caption = None
            self._presence = None
        self._restore_position()
        self._paint_controls()
        self._refresh_engine_ui()
        self._sync_composer()
        self._set_expanded(self._want_expanded, first=True)
        self._apply_mini_layout()
        self._update_mini_ui()

    def _configure_text_tags(self) -> None:
        dark = self.theme_name != "daylight"
        user_fg = "#f2f6ff" if dark else FG
        mono = self._conversation.font(12)
        self.text.tag_configure(
            "user", background=USER_BG, foreground=user_fg, font=self._conversation.font(15), justify="left",
            lmargin1=22, lmargin2=22, rmargin=12, spacing1=12, spacing2=4, spacing3=12,
        )
        self.text.tag_configure(
            "assistant", foreground=FG, font=self._conversation.font(14), lmargin1=6, lmargin2=6, rmargin=12,
            spacing1=12, spacing2=4, spacing3=12,
        )
        self.text.tag_configure("chip", foreground=MUTED, font=mono, lmargin1=10, lmargin2=10, rmargin=6, spacing1=2, spacing3=2)
        self.text.tag_configure(
            "chip_ok", foreground=mix(OK, DIM, 0.35), font=mono, lmargin1=10, lmargin2=10, rmargin=6, spacing1=2, spacing3=2,
        )
        self.text.tag_configure("chip_warn", foreground=WARN, font=mono, lmargin1=10, lmargin2=10, rmargin=6, spacing1=2, spacing3=2)
        self.text.tag_configure("chip_err", foreground=ERR, font=mono, lmargin1=10, lmargin2=10, rmargin=6, spacing1=2, spacing3=2)
        self.text.tag_configure(
            "error", foreground=ERR, font=("Segoe UI", 10), lmargin1=6, lmargin2=6, rmargin=80, spacing1=12, spacing2=4, spacing3=12,
        )
        self.text.tag_configure(
            "note", foreground=MUTED, font=("Segoe UI", 9), lmargin1=6, lmargin2=6, rmargin=80, spacing1=6, spacing3=4,
        )

    # ------------------------------------------------------------------ composer / painter helpers
    def _photo(self, key: str, maker) -> Any:
        photo = self._images.get(key)
        if photo is None:
            from PIL import ImageTk

            photo = ImageTk.PhotoImage(maker())
            self._images[key] = photo
        return photo

    @staticmethod
    def _show_photo(widget, photo) -> None:
        if getattr(widget, "image", None) is not photo:
            widget.configure(image=photo)
            widget.image = photo

    def _set_pill(self, widget, text: str, *, kind: str = "normal", height: int = 28, font_size: int = 8,
                  chevron: bool = False, pad_x: int = 11, bg: str | None = None, transient: bool = False) -> None:
        """Render an antialiased Pillow pill as the widget face (keeps hover/recolor working)."""
        if widget is None:
            return
        try:
            pal = getattr(self, "_pal", None) or palette(self.theme_name)
            scale = getattr(self, "_ui_scale", 1.0)
            face = next((name for name, field in
                         (("collapse", "btn_expand"), ("settings", "btn_settings"), ("menu", "_menu_btn"))
                         if getattr(self, field, None) is widget), None)
            if face:
                tone = pal["FG"] if kind == "hover" else pal["DIM"]
                photo = self._photo(f"head-{face}-{tone}", lambda: bar_ui.line_icon(face, tone, round(20 * scale)))
                face_bg = BAR_HOVER if kind == "hover" else BAR
                if getattr(widget, "image", None) is not photo or getattr(widget, "_face_bg", None) != face_bg:
                    widget.configure(image=photo, text="", bg=face_bg, bd=0, padx=0, pady=0,
                                     width=round(27 * scale), height=round(27 * scale))
                    widget.image = photo
                    widget._face_bg = face_bg
                widget._pill_text, widget._pill_base_kind = text, "normal"
                return
            key = f"pill:{kind}:{height}:{font_size}:{int(chevron)}:{pad_x}:{bg or ''}:{text}"
            photo = self._photo(
                key,
                lambda: bar_ui.pill_surface(
                    text, pal, kind=kind, height=round(height * scale), font_size=round(max(font_size, 11) * scale),
                    chevron=chevron, pad_x=round(pad_x * scale), bg=bg,
                ),
            )
            if getattr(widget, "image", None) is not photo:
                widget.configure(image=photo, text="", bg=bg or BAR, bd=0, padx=0, pady=0)
                widget.image = photo
            widget._pill_text = text
            if not transient:
                widget._pill_base_kind = kind
            widget._pill_h = height
            widget._pill_fs = font_size
            widget._pill_chev = chevron
            widget._pill_pad = pad_x
            widget._pill_bg = bg
        except Exception:
            try:
                widget.configure(text=text)
            except Exception:
                pass

    def _hover_label(self, widget, inside: bool) -> None:
        try:
            text = getattr(widget, "_pill_text", None)
            if text is not None:
                base = getattr(widget, "_pill_base_kind", "normal")
                if base in ("normal", "ghost"):
                    kind = "hover" if inside else base
                else:
                    kind = base
                self._set_pill(
                    widget, text, kind=kind, height=getattr(widget, "_pill_h", 28),
                    font_size=getattr(widget, "_pill_fs", 8), chevron=getattr(widget, "_pill_chev", False),
                    pad_x=getattr(widget, "_pill_pad", 11), bg=getattr(widget, "_pill_bg", None), transient=True,
                )
                return
            widget.configure(bg=mix(BAR_HOVER, FG, 0.10) if inside else BAR_HOVER)
        except Exception:
            pass

    def _set_hover(self, which: str, on: bool) -> None:
        if which == "mic":
            self._mic_hover = bool(on)
        elif which == "send":
            self._send_hover = bool(on)
        self._paint_controls()

    def _paint_controls(self) -> None:
        if getattr(self, "root", None) is None or getattr(self, "entry", None) is None:
            return
        try:
            pal = getattr(self, "_pal", None) or palette(self.theme_name)
            scale = getattr(self, "_ui_scale", 1.0)
            if getattr(self, "_conversation", None):
                self._conversation.sync()
            try:
                content = self.entry.get("1.0", "end-1c").strip()
            except Exception:
                content = ""
            listening = bool(self._listening or self._transcribing or (self.continuous and self.listen_enabled))
            recording = bool(self._listening)
            mkey = f"mic:{int(listening)}:{int(recording)}:{int(self._mic_hover)}"
            mimg = self._photo(
                mkey, lambda: bar_ui.mic_icon(round(36 * scale), {**pal, "BAR": pal["BAR_INPUT"]},
                                              listening=listening, recording=recording, hover=self._mic_hover),
            )
            self._show_photo(self.btn_mic, mimg)
            stop_mode = bool(self.busy and not content)
            enabled = bool(content) or stop_mode
            hint = (
                T("Parar tarefa", "Stop task", "Detener tarea") if stop_mode
                else T("Enter para enviar", "Enter to send", "Enter para enviar")
            )
            if getattr(self, "_submit_hint", None) != hint:
                self._input_canvas.itemconfigure(self._submit_hint_item, text=hint)
                self._submit_hint = hint
            mode = "stop" if stop_mode else "send"
            skey = f"send:{mode}:{int(enabled)}:{int(self._send_hover)}"
            simg = self._photo(
                skey, lambda: bar_ui.send_icon(round(34 * scale), {**pal, "BAR": pal["BAR_INPUT"]},
                                               mode=mode, enabled=enabled, hover=self._send_hover),
            )
            self._show_photo(self.btn_send, simg)
            if getattr(self, "mini_mic_btn", None) is not None:
                try:
                    mcontent = self.mini_entry.get("1.0", "end-1c").strip()
                except Exception:
                    mcontent = ""
                mlistening = bool(self._listening or self._transcribing)
                mrecording = bool(self._listening)
                mmkey = f"minimic:{int(mlistening)}:{int(mrecording)}:{int(self._mini_mic_hover)}"
                mmimg = self._photo(
                    mmkey, lambda: bar_ui.mic_icon(26, pal, listening=mlistening, recording=mrecording, hover=self._mini_mic_hover),
                )
                self._show_photo(self.mini_mic_btn, mmimg)
                mstop = bool(self.busy and not mcontent)
                menabled = bool(mcontent) or mstop
                mmode = "stop" if mstop else "send"
                msimg = self._photo(
                    f"minisend:{mmode}:{int(menabled)}:{int(self._mini_send_hover)}",
                    lambda: bar_ui.send_icon(26, pal, mode=mmode, enabled=menabled, hover=self._mini_send_hover),
                )
                self._show_photo(self.mini_send_btn, msimg)
                mcimg = self._photo(
                    f"minichat:{int(self._mini_chat_hover)}",
                    lambda: bar_ui.line_icon("log", pal["ACCENT"] if self._mini_chat_hover else pal["DIM"], 23),
                )
                self._show_photo(self._mini_chat_btn, mcimg)
                if getattr(self, "mini_settings_btn", None) is not None:
                    mgimg = self._photo(
                        f"minigear:{int(getattr(self, '_mini_settings_hover', False))}",
                        lambda: bar_ui.gear_icon(26, pal, hover=bool(getattr(self, "_mini_settings_hover", False))),
                    )
                    self._show_photo(self.mini_settings_btn, mgimg)
        except Exception:
            pass
        if getattr(self, "mini", False):
            try:
                self._update_mini_width()
                self._layout_mini_input()
            except Exception:
                pass
        self._sync_presence()

    def _make_speed_menu(self, parent):
        tk = self._tk
        menu = tk.Menu(
            parent, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=ACCENT_FG,
            font=("Segoe UI", 9),
        )
        for name in speed_mod.ORDER:
            menu.add_radiobutton(
                label=tr(f"speed.{name}"), variable=self._speed_var, value=name,
                command=lambda n=name: self._set_speed_profile(n),
            )
        return menu

    def _speed_label(self) -> str:
        return {
            "fast": T("Rápido", "Fast", "Rápido"),
            "normal": "Normal", "slow": T("Lento", "Slow", "Lento"),
        }.get(self.speed_profile, speed_mod.short_label(self.speed_profile))

    def _refresh_speed_ui(self) -> None:
        try:
            if getattr(self, "btn_speed", None) is not None:
                self._set_pill(
                    self.btn_speed, self._speed_label(),
                    kind="normal", height=30, font_size=9, pad_x=9,
                )
        except Exception:
            pass
        try:
            if getattr(self, "_speed_var", None) is not None:
                self._speed_var.set(self.speed_profile)
        except Exception:
            pass
        try:
            tray = getattr(self, "_tray_icon", None)
            if tray is not None:
                tray.update_menu()
        except Exception:
            pass

    def _cycle_speed(self) -> None:
        order = list(speed_mod.ORDER)
        try:
            idx = order.index(self.speed_profile)
        except ValueError:
            idx = -1
        self._set_speed_profile(order[(idx + 1) % len(order)])

    def _set_speed_profile(self, name: Any, *, save: bool = True, announce: bool = True) -> None:
        """Switch fast / normal / slow (live for popup actions, captions and MCP tools)."""
        name = speed_mod.normalize(name)
        self.speed_profile = name
        try:
            self.cfg.set("speed.profile", name)
            if save:
                self.cfg.save()
        except Exception:
            pass
        speed_mod.set_active(speed_mod.get(name))
        self._refresh_speed_ui()
        try:
            cap = getattr(self, "_caption", None)
            if cap is not None:
                cap.reload_speed()
        except Exception:
            pass
        label = speed_mod.display_name(name)
        if announce:
            try:
                self._set_status(f"velocidade: {label}", "info")
            except Exception:
                pass
            try:
                self._add_chip(f"velocidade: {label}", "chip")
            except Exception:
                pass
            try:
                if not self.busy and not self.expanded:
                    self._show_subtitle(f"Velocidade: {label}", ttl_s=2.5)
            except Exception:
                pass
            try:
                self._schedule_idle_status(1800)
            except Exception:
                pass

    def _show_engine_menu(self) -> None:
        try:
            self._engine_menu_obj.tk_popup(
                self.engine_btn.winfo_rootx(), self.engine_btn.winfo_rooty() + self.engine_btn.winfo_height() + 2,
            )
        except Exception:
            pass

    def _load_workspace_choices(self) -> None:
        from .core.winapi import window_pid
        from .core.workspace import workspace_windows

        menu = self._workspace_menu
        menu.delete(0, "end")
        if self.busy or self._confirm_fut is not None:
            menu.add_command(label=T("Pare a tarefa antes de trocar", "Stop the task before switching",
                                     "Detén la tarea antes de cambiar"), state="disabled")
            return
        current = getattr(getattr(getattr(self, "rt", None), "desktop", None), "bind", None)
        menu.add_command(
            label=T("Seleção automática de aplicativos", "Automatic application selection", "Selección automática de aplicaciones"),
            state="normal" if current else "disabled", command=lambda: self._choose_workspace(""),
        )
        menu.add_separator()
        available = [] if self.fake else workspace_windows()
        if not available:
            menu.add_command(label=T("Nenhuma janela disponível", "No window available",
                                     "No hay ninguna ventana disponible"), state="disabled")
        for win in available:
            owner = window_pid(win.hwnd)
            if not owner:
                continue
            chosen = current and current.hwnd == win.hwnd and current.pid == owner
            selector = f"hwnd:{win.hwnd}:pid:{owner}"
            title = " ".join(win.title.split())
            menu.add_command(
                label=("✓ " if chosen else "") + win.process + "  ·  " + title[:46],
                command=lambda key=selector: self._choose_workspace(key),
            )

        if not self.fake and os.name == "nt":
            import tkinter as tk

            from .core.focus_mode import authorized_identity, secondary_surface

            menu.add_separator()
            menu.add_command(
                label=T("Modo cooperativo", "Cooperative mode", "Modo cooperativo"),
                state="normal" if authorized_identity() else "disabled", command=self._set_focus_mode,
            )
            previous = getattr(self, "_focus_menu", None)
            if previous is not None:
                previous.destroy()
            exclusive = self._focus_menu = tk.Menu(
                menu, tearoff=0, bg=menu.cget("background"), fg=menu.cget("foreground"),
                activebackground=menu.cget("activebackground"), activeforeground=menu.cget("activeforeground"),
                font=menu.cget("font"),
            )
            for w in available:
                try:
                    pid = window_pid(w.hwnd)
                    if not pid or not secondary_surface(w):
                        continue
                except Exception:
                    continue
                exclusive.add_command(label=w.process + "  ·  " + " ".join(w.title.split())[:46],
                                      command=lambda win=w, owner=pid: self._set_focus_mode(win, owner))
            menu.add_cascade(label=T("Foco exclusivo na segunda tela", "Exclusive focus on secondary display",
                                     "Foco exclusivo en segunda pantalla"), menu=exclusive,
                             state="normal" if exclusive.index("end") is not None else "disabled")

    def _set_focus_mode(self, window=None, pid=0):
        from .core.focus_mode import authorize_window, revoke

        if self.busy or self._confirm_fut is not None:
            return
        try:
            if window is None:
                revoke()
                self._set_status(T("Modo cooperativo", "Cooperative mode", "Modo cooperativo"))
            else:
                authorize_window(window, pid)
                self._set_status(T("Foco exclusivo. Digitar interrompe o lote.",
                                   "Exclusive focus. Typing stops the batch.",
                                   "Foco exclusivo. Escribir interrumpe el lote."))
        except (RuntimeError, ValueError, OSError) as exc:
            self._set_status(str(exc), "error")

    def _choose_workspace(self, selector: str) -> None:
        if self.busy or self._confirm_fut is not None:
            return
        try:
            self.rt.select_workspace(selector, "auto")
        except (RuntimeError, OSError, ValueError) as exc:
            self._set_status(str(exc), "error")
            return
        agenda = getattr(self, "_agenda", None)
        if agenda is not None:
            agenda.stop()
        if not selector and self.cfg.get("desktop.workspace"):
            stored = Config.load()
            stored.set("desktop.workspace", "")
            stored.set("desktop.workspace_input", "auto")
            stored.save()
            self.cfg.set("desktop.workspace", "")
            self.cfg.set("desktop.workspace_input", "auto")
        self._set_status(self._idle_hint(), "ok")
        self._prepare_codex()

    def _show_workspace_menu(self, _event=None):
        if not getattr(self, "_workspace_menu", None):
            self._set_status(T("Vinculação disponível no Windows", "Binding is available on Windows",
                               "Vinculación disponible en Windows"), "error")
            return "break"
        anchor = getattr(getattr(self, "_conversation", None), "target", self._menu_btn)
        self._workspace_menu.tk_popup(
            anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height() + 2,
        )
        return "break"

    def _add_agent_entries(self, menu):
        entries = [
            (("Central de agentes…", "Agent center…", "Central de agentes…"), self._open_agents),
            (("Demonstrações…", "Demonstrations…", "Demostraciones…"), lambda: self._open_agents("demonstrations")),

            (("Configurar janela do agente…", "Set up agent window…", "Configurar ventana del agente…"), self._open_workspace_setup),
        ]
        for labels, callback in entries:
            menu.add_command(label=T(*labels), command=callback)
            self._agent_menu_entries.append((menu, menu.index("end"), labels))

    def _open_workspace_setup(self):
        from .workspace_setup_ui import open_workspace_setup_window

        if self.busy or self._confirm_fut is not None:
            return
        window = getattr(self, "_workspace_setup_window", None)
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            return

        def saved(config):
            for path in ("desktop.workspace", "desktop.workspace_input", "stream.mcp_continuous"):
                self.cfg.set(path, config.get(path))
            self._choose_workspace(config.get("desktop.workspace"))

        self._workspace_setup_window = open_workspace_setup_window(self.root, on_saved=saved)

    def _open_agents(self, tab="agents"):
        from .agents_ui import open_agents_window

        window = getattr(self, "_agents_window", None)
        if window is not None and window.winfo_exists():
            window.studio.select_tab(tab)
            window.deiconify()
            window.lift()
            return
        self._agents_window = open_agents_window(self.root, tab=tab)

    def _open_trace(self) -> None:
        from .trace_ui import open_trace_window

        window = getattr(self, "_trace_window", None)
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            return
        self._trace_window = open_trace_window(self.root)

    def _show_main_menu(self) -> None:
        try:
            self._main_menu_obj.tk_popup(
                self._menu_btn.winfo_rootx(), self._menu_btn.winfo_rooty() + self._menu_btn.winfo_height() + 2,
            )
        except Exception:
            pass

    def _focus_entry(self) -> None:
        try:
            self.entry.focus_set()
        except Exception:
            pass

    def _on_send_click(self) -> None:
        try:
            empty = not self.entry.get("1.0", "end-1c").strip()
        except Exception:
            empty = True
        if self.busy and empty:
            self._stop_current(T("parado por você", "stopped by you", "detenido por ti"))
        else:
            self._send_from_entry()

    def _on_entry_focus_in(self, _event=None) -> None:
        self._focus_in = True
        self._layout_input()
        self._prepare_codex()

    def _on_entry_focus_out(self, _event=None) -> None:
        self._focus_in = False
        self._layout_input()

    def _on_draft_changed(self, _event=None) -> None:
        # React to actual edits, including key repeats, undo, paste and IME.
        if self.entry.edit_modified():
            self.entry.edit_modified(False)
            self._sync_composer_soon()

    def _sync_composer_soon(self) -> None:
        if getattr(self, "_composer_job", None) is None:
            try:
                self._composer_job = self.root.after_idle(self._sync_composer)
            except Exception:
                pass

    def _queue_place(self) -> None:
        if getattr(self, "_place_job", None) is None:
            try:
                self._place_job = self.root.after_idle(self._flush_place)
            except Exception:
                pass

    def _flush_place(self) -> None:
        self._place_job = None
        if not self._closed:
            self._place()

    def _sync_composer(self, _event=None) -> None:
        if getattr(self, "entry", None) is None or getattr(self, "root", None) is None:
            return
        job = getattr(self, "_composer_job", None)
        self._composer_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        try:
            text = self.entry.get("1.0", "end-1c")
            width = self.entry.winfo_width()
        except Exception:
            text, width = "", 0
        empty = not text.strip()
        if empty:
            self._review_draft = False
        try:
            state = "normal" if empty else "hidden"
            if self._input_canvas.itemcget(self._placeholder_win, "state") != state:
                self._input_canvas.itemconfigure(self._placeholder_win, state=state)
        except Exception:
            pass
        content_key = (text, width)
        if getattr(self, "_composer_content_key", None) != content_key:
            self._composer_content_key = content_key
            try:
                self.entry.see("insert")
            except Exception:
                pass
        entry_h = self._entry_height()
        previous_height = self._input_h
        self._input_h = entry_h + round(49 * getattr(self, "_ui_scale", 1.0))
        try:
            if int(float(self._input_canvas.cget("height"))) != self._input_h:
                self._input_canvas.configure(height=self._input_h)
        except Exception:
            pass
        self._layout_input(entry_h=entry_h)
        if getattr(self, "_composer_empty", None) != empty:
            self._composer_empty = empty
            self._paint_controls()
        if self._input_h != previous_height and not self._closed:
            self._queue_place()

    def _entry_height(self) -> int:
        try:
            line_height = int(self.entry.tk.call("font", "metrics", self.entry.cget("font"), "-linespace"))
        except (AttributeError, ValueError, TypeError):
            line_height = 21
        return max(28, getattr(self, "_composer_capacity", 4) * line_height + round(6 * getattr(self, "_ui_scale", 1.0)))

    def _layout_input(self, entry_h: int | None = None) -> None:
        if getattr(self, "_input_canvas", None) is None:
            return
        entry_h = int(entry_h or self._entry_height())
        scale = getattr(self, "_ui_scale", 1.0)
        canvas_h = int(getattr(self, "_input_h", entry_h + round(49 * scale)))
        try:
            w = int(self._input_canvas.winfo_width())
        except Exception:
            w = 0
        if w <= 4:
            w = max(200, int(self._w) - 28 - 38 * 2 - 16 - 20)
        key = (w, canvas_h, bool(self._focus_in))
        try:
            if getattr(self, "_input_key", None) != key:
                from PIL import ImageTk

                pal = getattr(self, "_pal", None) or palette(self.theme_name)
                img = bar_ui.input_surface(w, canvas_h, pal, focus=bool(self._focus_in))
                self._input_photo = ImageTk.PhotoImage(img)
                self._input_canvas.itemconfigure(self._input_bg_item, image=self._input_photo)
                self._input_canvas.coords(self._input_bg_item, 0, 0)
                self._input_key = key
            layout_key = (w, canvas_h, entry_h, tr("bar.placeholder"))
            if getattr(self, "_input_layout_key", None) == layout_key:
                return
            self._input_layout_key = layout_key
            inset, top = round(15 * scale), round(12 * scale)
            bottom, side = canvas_h - round(22 * scale), round(26 * scale)
            self._input_canvas.coords(self._mic_win, side, bottom)
            self._input_canvas.coords(self._send_win, w - side, bottom)
            self._input_canvas.coords(self._submit_hint_item, w - round(51 * scale), bottom)
            self._input_canvas.coords(self._entry_win, inset, top)
            self._input_canvas.itemconfigure(self._entry_win, width=max(64, w - 2 * inset), height=entry_h)
            self._placeholder_lbl.configure(text=tr("bar.placeholder"))
            self._input_canvas.coords(self._placeholder_win, inset, top)
            self._input_canvas.itemconfigure(self._placeholder_win, width=max(64, w - 2 * inset))
        except Exception:
            pass

    def _on_input_configure(self, event) -> None:
        self._layout_input()
        if event.width != getattr(self, "_input_width", None):
            self._input_width = event.width
            self._sync_composer_soon()

    def _is_harness_engine(self, engine: str | None = None) -> bool:
        return (engine or self.engine) in ("opencode", "hermes", "codex", "claude-code")

    def _short_session(self, sid: str | None) -> str:
        s = str(sid or "").strip()
        if not s:
            return T("sessão nova", "new session", "sesión nueva")
        return s if len(s) <= 16 else s[:12] + "…"

    def _context_detail(self, *, full: bool = False) -> str:
        where = str(self.cwd or "")
        # The harness may report a Windows workspace to a popup running under WSL.
        label = where if full else (ntpath.basename(where.rstrip("/\\")) or where)
        if self.engine == "opencode":
            return f"{label} · {self._short_session(self.oc_session)}"
        if self.engine == "hermes":
            prof = getattr(self, "hermes_profile", "") or ntpath.basename((self.hermes_home or "").rstrip("/\\")) or T("perfil padrão", "default profile", "perfil predeterminado")
            return f"{label} · {prof} · {self._short_session(self.hermes_session)}"
        if self.engine in ("codex", "claude-code"):
            return f"{self._client_model(self.engine)} · MCP"
        return f"Dive · {self.planner}"

    def _context_summary(self, *, full: bool = False) -> str:
        if self.engine in ("opencode", "hermes", "codex", "claude-code"):
            return f"{ENGINE_LABEL.get(self.engine, self.engine)} · {self._context_detail(full=full)}"
        return self._context_detail(full=full)

    def _should_expand_on_send(self) -> bool:
        """Harness engines keep the bar compact and stream the answer as an on-screen caption."""
        if getattr(self, "mini", False):
            return False
        if self._is_harness_engine() and bool(self.cfg.get("popup.harness_compact", True)):
            return False
        return True

    def _schedule_idle_status(self, delay_ms: int = 6000) -> None:
        seq = getattr(self, "_status_seq", 0)

        def _reset() -> None:
            if seq != getattr(self, "_status_seq", 0):
                return
            if self.busy:
                return
            if self._confirm_fut is not None and not self._confirm_fut.done():
                return
            self._set_status(self._idle_hint(), "info")

        try:
            self.root.after(int(delay_ms), _reset)
        except Exception:
            pass

    def _overlay_bounds(self) -> tuple[int, int, int, int]:
        """Work-area bounds of the monitor where the floating app lives (for caption/orb positioning)."""
        try:
            from .core.annotations import _monitor_bounds_for_point

            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
            rw = max(1, int(self.root.winfo_width() or 1))
            rh = max(1, int(self.root.winfo_height() or 1))
            cx = int(self.root.winfo_x()) + rw // 2
            cy = int(self.root.winfo_y()) + rh // 2
            return _monitor_bounds_for_point(cx, cy, (sw, sh))
        except Exception:
            return 0, 0, 1920, 1080

    def _caption_begin(self) -> None:
        cap = getattr(self, "_caption", None)
        if cap is not None:
            try:
                cap.begin()
            except Exception:
                pass

    def _sync_presence(self, state_hint: str | None = None) -> None:
        pres = getattr(self, "_presence", None)
        if pres is None:
            return
        try:
            mode = str(self.cfg.get("overlay.presence", "auto") or "auto").strip().lower()
            if mode in ("off", "0", "false", "no", "none"):
                self._set_presence_state(pres, False, "idle")
                return
            busy = bool(getattr(self, "busy", False))
            listening = bool(getattr(self, "_listening", False) or getattr(self, "_transcribing", False))
            confirming = self._confirm_fut is not None and not self._confirm_fut.done()
            paused = False
            rt = getattr(self, "rt", None)
            try:
                paused = bool(rt is not None and getattr(rt, "human_paused", None) is not None and rt.human_paused.is_set())
            except Exception:
                paused = False
            active = (mode == "always") or busy or listening or confirming or paused
            if not active:
                self._set_presence_state(pres, False, "idle")
                return
            if confirming:
                state = "confirm"
            elif paused:
                state = "paused"
            elif listening:
                state = "listening"
            elif busy:
                # Keep the orb amber while the agent works; only the small status dot reflects hints.
                state = "working"
            else:
                state = "idle"
            self._set_presence_state(pres, True, state)
        except Exception:
            pass

    def _set_presence_state(self, presence, active: bool, state: str) -> None:
        key = (id(presence), active, state)
        if getattr(self, "_presence_key", None) != key:
            presence.set_active(active, state)
            self._presence_key = key

    def _engine_caption_stream(self, chunk: str | None = None) -> None:
        """Stream the harness answer into the on-screen response caption (Skydive-style)."""
        if getattr(self, "expanded", False) and not getattr(self, "mini", False):
            return  # the expanded drawer already streams the transcript
        cap = getattr(self, "_caption", None)
        if cap is not None and chunk:
            try:
                cap.append_stream(chunk)
                return
            except Exception:
                pass
        txt = " ".join((self._turn_text or "").split())
        if not txt:
            return
        now = time.monotonic()
        if now - getattr(self, "_engine_caption_ts", 0.0) >= 0.25 or txt.endswith((".", "!", "?", ":")):
            self._engine_caption_ts = now
            tail = txt if len(txt) <= 150 else "…" + txt[-146:]
            self._show_subtitle(tail, ttl_s=5.0)

    def _update_drawer_header(self) -> None:
        if getattr(self, "_drawer_title", None) is None:
            return
        detail = self._context_detail() if self._is_harness_engine() else str(self.planner or "")
        self._drawer_title.configure(text=f"{ENGINE_LABEL.get(self.engine, self.engine)}  ·  {detail}")
        if getattr(self, "_conversation", None):
            self._conversation.sync()

    def _on_text_wheel(self, event) -> str:
        delta = getattr(event, "delta", 0)
        if delta:
            # Tk reports multiples of 120 per Windows notch, but precision
            # touchpads can send much smaller deltas. Scroll by pixels.
            scale = getattr(self, "_ui_scale", 1.0)
            pixels = max(1, round(abs(delta) * scale * (0.4 if IS_WINDOWS else 8)))
            self.text.yview_scroll(-pixels if delta > 0 else pixels, "pixels")
        return "break"

    # ------------------------------------------------------------------ drag / position
    def _drag_start(self, event) -> None:
        self._drag["x"] = event.x_root - self.root.winfo_x()
        self._drag["y"] = event.y_root - self.root.winfo_y()

    def _drag_move(self, event) -> None:
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        ww, hh = max(80, self.root.winfo_width()), max(40, self.root.winfo_height())
        nx = max(0, min(event.x_root - self._drag["x"], max(0, sw - ww)))
        ny = max(0, min(event.y_root - self._drag["y"], max(0, sh - hh)))
        self.root.geometry(f"+{int(nx)}+{int(ny)}")
        if not self._use_orb():
            self._pos = (int(nx), int(ny))

    def _drag_end(self, _event) -> None:
        try:
            self._pos = (int(self.root.winfo_x()), int(self.root.winfo_y()))
        except Exception:
            pass
        self._save_position()

    def _lang(self) -> str:
        return str(self.cfg.get("ui.language", "pt") or "pt")

    def _use_orb(self) -> bool:
        return self.compact_style == "orb" and not self.expanded and self._orb_frame is not None

    def _save_position(self) -> None:
        try:
            data: dict[str, Any] = {}
            try:
                loaded = json.loads(_ui_file().read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
            if self._use_orb():
                data["orb_x"], data["orb_y"] = int(self.root.winfo_x()), int(self.root.winfo_y())
            elif getattr(self, "_last_mode", None) in ("bar", "mini"):
                x, y = getattr(self, "_pos", (self.root.winfo_x(), self.root.winfo_y()))
                data["bar_x"], data["bar_y"] = int(x), int(y)
                data["bar_style"] = "skydive"
                data.pop("bar_center", None)
                if getattr(self, "_last_mode", None) == "mini":
                    # orb stays fixed at the top-center of the unit while the pill opens/grows
                    ww = int((getattr(self, "_last_size", None) or (self._mini_w, self._mini_h))[0])
                    data["bar_x"] = int(x) + ww // 2
                    data["bar_y"] = int(y)
                    data["bar_center"] = True
            _ui_file().write_text(json.dumps(data), encoding="utf-8")
        except Exception:
            pass

    def _restore_position(self) -> None:
        d: dict[str, Any] = {}
        try:
            loaded = json.loads(_ui_file().read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                d = loaded
        except Exception:
            d = {}
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if getattr(self, "mini", False):
            w, h = self._mini_visible_size()
        else:
            w = int(self._w)
            h = max(112, int(self._composer_height()))
        x, y = d.get("bar_x"), d.get("bar_y")
        if d.get("bar_style") == "skydive" and x is not None and y is not None:
            try:
                x, y = int(x), int(y)
                if d.get("bar_center"):
                    x, y = x - w // 2, y
                x = max(6, min(x, max(6, sw - w - 6)))
                y = max(6, min(y, max(6, sh - h - 6)))
            except Exception:
                x = y = None
        else:
            x = y = None
        if x is None or y is None:
            # Skydive-style default: bottom-center, floating just above the taskbar.
            x = max(6, (sw - w) // 2)
            if getattr(self, "mini", False):
                y = max(6, sh - int(getattr(self, "_mini_h", 90)) - 54)
            else:
                y = max(6, sh - h - 54)
        self._pos = (int(x), int(y))
        ox, oy = d.get("orb_x"), d.get("orb_y")
        try:
            if ox is not None and oy is not None:
                self._orb_pos = (int(ox), int(oy))
            else:
                raise ValueError
        except Exception:
            self._orb_pos = (max(8, sw - 104), max(8, sh - 156))

    def _composer_height(self) -> int:
        try:
            return int(self._composer.winfo_reqheight()) + 20
        except Exception:
            return 112

    def _on_composer_configure(self, event) -> None:
        size = (event.width, event.height)
        if size != getattr(self, "_composer_size", None):
            self._composer_size = size
            if not self.mini and not self._settings_open:
                self._queue_place()

    def _estimated_height(self) -> int:
        comp = self._composer_height()
        if self.expanded:
            view = getattr(self, "_conversation", None)
            scale = getattr(view, "scale", 1.0)
            # The timeline and draft controls retain the same space at startup
            # and during execution, including at increased display scales.
            return max(int(self._h), comp + round(215 * scale))
        return comp

    def _layout_card(self, w: int, h: int) -> None:
        layout_key = (w, h, self._use_orb(), self.mini, self._mini_open, self._badge_phase(), self.theme_name)
        if getattr(self, "_card_layout_key", None) == layout_key:
            return
        self._card_layout_key = layout_key
        if getattr(self, "_mini_badge", None) is not None:
            self._mini_badge.place_forget()
        if self._use_orb():
            try:
                self._canvas.itemconfigure(self._bg_item, state="hidden")
            except Exception:
                pass
            for wid in (self._main, getattr(self, "mini_orb_canvas", None)):
                try:
                    if wid is not None:
                        wid.place_forget()
                except Exception:
                    pass
            self._orb_frame.place(x=0, y=0, width=76, height=76)
            self._orb_frame.lift()
            return
        try:
            self._orb_frame.place_forget()
        except Exception:
            pass
        if getattr(self, "mini", False):
            if not getattr(self, "_mini_open", False):
                try:
                    self._canvas.itemconfigure(self._bg_item, state="hidden")
                    self._main.place_forget()
                    sz = int(getattr(self, "_mini_orb_size", 40))
                    self.mini_orb_canvas.place(x=(w-sz)//2, y=0, width=sz, height=sz)
                    self.mini_orb_canvas.tk.call("raise", self.mini_orb_canvas)
                    if self._badge_phase():
                        self._paint_mini_badge(w, sz)
                except Exception:
                    pass
                return
            try:
                from PIL import ImageTk

                w, h = int(w), int(h)
                pill_h = max(MINI_PILL_H, int(getattr(self, "_mini_pill_h", MINI_PILL_H)))
                pill_y = max(0, h - pill_h)
                key = ("mini", w, pill_h, str(self.theme_name))
                if getattr(self, "_bg_key", None) != key:
                    pal = getattr(self, "_pal", None) or palette(self.theme_name)
                    img = bar_ui.card_surface(w, pill_h, pill_h // 2, pal)
                    self._bg_photo = ImageTk.PhotoImage(img)
                    self._canvas.itemconfigure(self._bg_item, image=self._bg_photo)
                    self._bg_key = key
                self._canvas.itemconfigure(self._bg_item, state="normal")
                self._canvas.coords(self._bg_item, 0, pill_y)
                self._main.place(x=8, y=pill_y + 6, width=max(80, w - 16), height=max(28, pill_h - 12))
                self._main.lift()
                sz = int(getattr(self, "_mini_orb_size", 40))
                self.mini_orb_canvas.place(x=max(0, (w - sz) // 2), y=0, width=sz, height=sz)
                self.mini_orb_canvas.tk.call("raise", self.mini_orb_canvas)
            except Exception:
                pass
            return
        try:
            self.mini_orb_canvas.place_forget()
        except Exception:
            pass
        key = (int(w), int(h), str(self.theme_name), 24)
        try:
            if getattr(self, "_bg_key", None) != key:
                from PIL import ImageTk

                pal = getattr(self, "_pal", None) or palette(self.theme_name)
                img = bar_ui.card_surface(int(w), int(h), 24, pal)
                self._bg_photo = ImageTk.PhotoImage(img)
                self._canvas.itemconfigure(self._bg_item, image=self._bg_photo)
                self._bg_key = key
            self._canvas.itemconfigure(self._bg_item, state="normal")
            self._canvas.coords(self._bg_item, 0, 0)
            self._main.place(x=10, y=10, width=max(80, int(w) - 20), height=max(40, int(h) - 20))
            self._main.lift()
        except Exception:
            pass

    def _place(self) -> None:
        if self.root is None:
            return
        try:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        except Exception:
            return
        if self._use_orb():
            ox, oy = getattr(self, "_orb_pos", None) or (max(8, sw - 104), max(8, sh - 156))
            ox = max(0, min(int(ox), max(0, sw - 76)))
            oy = max(0, min(int(oy), max(0, sh - 76)))
            self._orb_pos = (ox, oy)
            self._last_size = (76, 76)
            self._last_mode = "orb"
            self._layout_card(76, 76)
            self._place_geometry(76, 76, ox, oy)
            return
        if getattr(self, "mini", False):
            w, h = self._mini_visible_size()
            prev = getattr(self, "_last_size", None)
            prev_mode = getattr(self, "_last_mode", None)
            x, y = getattr(self, "_pos", (max(6, (sw - w) // 2), max(6, sh - getattr(self, "_mini_h", 90) - 54)))
            x, y = int(x), int(y)
            if prev and prev_mode == "mini":
                # orb is the anchor: keep its center x and top y fixed while the pill opens/grows/shrinks
                x = x + int(prev[0]) // 2 - w // 2
            elif prev and prev_mode == "bar" and (prev[0] != w or prev[1] != h):
                cx = int(x) + int(prev[0]) // 2
                bottom = int(y) + int(prev[1])
                x, y = cx - w // 2, bottom - h
            x = max(6, min(x, max(6, sw - w - 6)))
            y = max(6, min(y, max(6, sh - h - 6)))
            self._pos = (x, y)
            self._mini_anchor = (x + w // 2, y)
            self._last_size = (w, h)
            self._last_mode = "mini"
            self._layout_card(w, h)
            self._place_geometry(w, h, x, y)
            self._queue_reanchor()
            return
        w = min(int(self._w), max(360, sw - 24))
        try:
            h = int(self._estimated_height())
        except Exception:
            h = int(getattr(self, "_h", 640) if self.expanded else 116)
        h = max(100, min(h, max(160, sh - 70)))
        if getattr(self, "_settings_open", False):
            # Settings look like a real app screen inside the floating bemtevi window.
            w = min(max(w, 960), max(640, sw - 24))
            h = min(max(h, 660), max(460, sh - 96))
        x, y = getattr(self, "_pos", (max(6, (sw - w) // 2), max(6, sh - h - 54)))
        prev = getattr(self, "_last_size", None)
        prev_mode = getattr(self, "_last_mode", None)
        if prev and prev_mode == "mini" and (prev[0] != w or prev[1] != h):
            # Expanded Conversa opens upward from the orb's bottom edge (there is no compact bar in between).
            cx = int(x) + int(prev[0]) // 2
            orb_bottom = int(y) + int(getattr(self, "_mini_orb_size", 40))
            x, y = cx - w // 2, orb_bottom - h
        elif prev and prev_mode == "bar" and (prev[0] != w or prev[1] != h):
            cx = int(x) + int(prev[0]) // 2
            bottom = int(y) + int(prev[1])
            x, y = cx - w // 2, bottom - h
        x = max(6, min(int(x), max(6, sw - w - 6)))
        y = max(6, min(int(y), max(6, sh - h - 6)))
        self._pos = (x, y)
        self._bar_placed_pos = (x, y)
        self._last_size = (w, h)
        self._last_mode = "bar"
        self._layout_card(w, h)
        self._place_geometry(w, h, x, y)
        self._queue_reanchor()

    def _place_geometry(self, w: int, h: int, x: int, y: int) -> None:
        key = (w, h, x, y)
        previous = getattr(self, "_geometry_key", None)
        if previous == key:
            return
        # The native window can grow before pack receives Configure. Size
        # the child surface in the same layout pass, before exposing new pixels.
        self._canvas.place(x=0, y=0, width=w, height=h)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self._geometry_key = key
        if (not IS_WINDOWS or not previous or previous[:2] == key[:2]
                or (self.mini and previous[1] == h)
                or not self.root.winfo_viewable() or getattr(self, "_settling", False)):
            return
        # Flush geometry/paint only, never drain keyboard, timer or mouse
        # events here. Width-only changes while typing skip this work.
        self._settling = True
        try:
            self.root.update_idletasks()
            if self.mini and not self._mini_open:
                for widget in (self._mini_badge, self.mini_orb_canvas):
                    if widget.winfo_ismapped():
                        widget.event_generate("<Expose>", width=widget.winfo_width(), height=widget.winfo_height())
                self.root.update_idletasks()
        finally:
            self._settling = False

    def _queue_reanchor(self) -> None:
        if getattr(self, "_reanchor_job", None) is None:
            try:
                self._reanchor_job = self.root.after_idle(self._reanchor)
            except Exception:
                pass

    def _reanchor(self) -> None:
        self._reanchor_job = None
        if self._closed:
            return
        self._position_subtitle()
        self._refresh_caption_anchor()

    def _header_h(self) -> int:
        return 40

    # ------------------------------------------------------------------ visibility / expand + mini
    def _mini_visible_size(self) -> tuple[int, int]:
        """Visible mini unit size: just the orb when collapsed, orb + tiny chat pill when revealed."""
        if getattr(self, "_mini_open", False):
            return int(getattr(self, "_mini_w", 184)), int(getattr(self, "_mini_h", 90))
        orb = int(getattr(self, "_mini_orb_size", 40))
        if self._badge_phase():
            return 188, orb + 40
        return orb, orb

    def _badge_phase(self):
        if not getattr(self, "_mini_badge", None) or not getattr(self, "mini", False) or self._mini_open:
            return ""
        phase = self._panel_phase()
        return "" if phase == "idle" else phase

    def _on_mini_badge(self, event):
        if self._badge_phase() not in ("done", "failed", "") and event.x >= 148:
            self._conversation._stop()
        else:
            self._set_expanded(True)

    def _paint_mini_badge(self, w, sz):
        from PIL import ImageTk

        badge = self._mini_badge
        phase = self._badge_phase()
        fg = {"done": OK, "failed": ERR, "paused": WARN, "confirming": WARN}.get(phase, ACCENT)
        badge.delete("all")
        self._badge_back = ImageTk.PhotoImage(bar_ui.card_surface(w, 36, 18, self._pal))
        badge.create_image(0, 0, anchor="nw", image=self._badge_back)
        badge.create_oval(14, 14, 22, 22, fill=fg, outline="")
        badge.create_text(32, 18, anchor="w", text=self._conversation.phase_label(),
                          fill=FG, font=("Segoe UI", -13, "bold"))
        if phase not in ("done", "failed"):
            badge.create_oval(w-35, 5, w-9, 31, fill=BAR_HOVER, outline="")
            badge.create_rectangle(w-26, 14, w-18, 22, fill=ERR, outline="")
        badge.place(x=0, y=sz+3, width=w, height=36)
        badge.tk.call("raise", badge)
        self._badge_key = phase

    def _mini_has_text(self) -> bool:
        try:
            return bool(self.mini_entry.get("1.0", "end-1c").strip())
        except Exception:
            return False

    def _mini_note_hover(self) -> None:
        self._mini_hover = True
        self._mini_last_inside = time.monotonic()

    def _mini_on_pointer_enter(self) -> None:
        if not getattr(self, "mini", False) or self._badge_phase():
            return
        self._mini_note_hover()
        if not getattr(self, "_mini_open", False):
            self._set_mini_open(True)

    def _mini_poll_pointer(self) -> None:
        """Hover-to-reveal: chat pill shows while the pointer is on the orb/chat and hides after leaving."""
        if not getattr(self, "mini", False) or self._badge_phase():
            return
        try:
            r = self.root
            if not r.winfo_viewable():
                return
            px, py = r.winfo_pointerxy()
            x, y = int(r.winfo_x()), int(r.winfo_y())
            w, h = int(r.winfo_width()), int(r.winfo_height())
            inside = (x <= px < x + w) and (y <= py < y + h)
        except Exception:
            inside = False
        now = time.monotonic()
        if inside:
            self._mini_hover = True
            self._mini_last_inside = now
            if not getattr(self, "_mini_open", False):
                self._set_mini_open(True)
        elif getattr(self, "_mini_hover", False) and (now - float(getattr(self, "_mini_last_inside", 0.0))) > 0.24:
            self._mini_hover = False
            self._mini_after_leave()

    def _mini_after_leave(self) -> None:
        if not getattr(self, "mini", False):
            return
        if getattr(self, "_mini_pinned", False) and not self._mini_entry_focused() and not self._mini_has_text():
            self._mini_pinned = False
        self._mini_eval_open()

    def _mini_eval_open(self) -> None:
        if not getattr(self, "mini", False):
            return
        want = bool(
            getattr(self, "_mini_hover", False) or getattr(self, "_mini_pinned", False)
            or self._mini_voice_on() or self._mini_has_text()
        )
        if want != bool(getattr(self, "_mini_open", False)):
            self._set_mini_open(want)

    def _on_mini_focus_out(self, _event=None) -> None:
        self._layout_mini_input()
        try:
            self.root.after(180, self._mini_after_focus_out)
        except Exception:
            pass

    def _mini_after_focus_out(self) -> None:
        if not getattr(self, "mini", False):
            return
        if self._mini_entry_focused() or self._mini_has_text() or getattr(self, "_mini_hover", False):
            return
        self._mini_pinned = False
        self._mini_eval_open()

    def _mini_orb_click(self) -> None:
        self._mini_pinned = True
        self._mini_note_hover()
        if not getattr(self, "_mini_open", False):
            self._set_mini_open(True)
        self._focus_mini_entry()

    def _set_mini_open(self, flag: bool) -> None:
        if not getattr(self, "mini", False):
            return
        flag = bool(flag)
        if flag == bool(getattr(self, "_mini_open", False)):
            return
        if flag:
            try:
                text = self.mini_entry.get("1.0", "end-1c")
            except Exception:
                text = ""
            voice = self._mini_voice_on()
            if voice:
                px = 0.0
            elif text.strip():
                px = self._mini_measure(text.rstrip()) + 4.0
            else:
                px = self._mini_measure(self._mini_placeholder_text())
            self._mini_w = mini_width_for_px(px, getattr(self, "_mini_max_w", 420), voice=voice)
        self._mini_open = flag
        self._apply_mini_layout()
        self._place()
        if flag:
            self._update_mini_ui()
            try:
                self.root.after_idle(self._layout_mini_input)
                self.root.after_idle(self._update_mini_orb)
            except Exception:
                pass

    def _caption_anchor(self) -> tuple[int, int] | None:
        """Below the movable mini unit while in mini mode (None -> caption stays top-center)."""
        if not getattr(self, "mini", False):
            return None
        r = getattr(self, "root", None)
        if r is None:
            return None
        try:
            w, h = self._mini_visible_size()
            # _pos is updated synchronously while dragging (winfo_x/y lag behind during motion events)
            pos = getattr(self, "_pos", None)
            if pos is None:
                pos = (int(r.winfo_x()), int(r.winfo_y()))
            x, y = int(pos[0]), int(pos[1])
            return x + w // 2, y + h + 6
        except Exception:
            return None

    def _refresh_caption_anchor(self) -> None:
        cap = getattr(self, "_caption", None)
        if cap is not None:
            try:
                cap.refresh_anchor()
            except Exception:
                pass

    def _apply_mini_layout(self) -> None:
        try:
            if getattr(self, "_mini_frame", None) is None:
                return
            if getattr(self, "mini", False):
                if self._drawer.winfo_manager() == "pack":
                    self._drawer.pack_forget()
                if self._composer.winfo_manager() == "pack":
                    self._composer.pack_forget()
                if self._mini_frame.winfo_manager() != "pack":
                    self._mini_frame.pack(fill="both", expand=True)
                try:
                    self.root.after_idle(self._layout_mini_input)
                    self.root.after_idle(self._sync_mini_composer)
                    self.root.after_idle(self._update_mini_orb)
                except Exception:
                    pass
            else:
                if self._mini_frame.winfo_manager() == "pack":
                    self._mini_frame.pack_forget()
                self._stop_mini_orb()
                if self._composer.winfo_manager() != "pack":
                    self._composer.pack(side="top", fill="x")
                if self.expanded:
                    if self._drawer.winfo_manager() != "pack":
                        self._drawer.pack(side="top", fill="both", expand=True, after=self._composer)
                elif self._drawer.winfo_manager() == "pack":
                    self._drawer.pack_forget()
        except Exception:
            pass

    def _mini_placeholder_text(self) -> str:
        if (
            getattr(self, "busy", False) or getattr(self, "_listening", False)
            or getattr(self, "_transcribing", False)
            or (self._confirm_fut is not None and not self._confirm_fut.done())
        ):
            txt = str(getattr(self, "_status_text", "") or "").strip()
            for pre in ("bemtevi: ", "bemtevi está ", "bemtevi "):
                if txt.startswith(pre):
                    txt = txt[len(pre):]
            if len(txt) > 34:
                txt = txt[:33].rstrip("… ") + "…"
            if txt:
                return txt
        return T("Digite…", "Type…", "Escribe…")

    def _mini_orb_visual_state(self) -> str:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return "confirm"
        paused = False
        try:
            rt = getattr(self, "rt", None)
            paused = bool(rt is not None and getattr(rt, "human_paused", None) is not None and rt.human_paused.is_set())
        except Exception:
            paused = False
        if paused:
            return "paused"
        if getattr(self, "_listening", False) or getattr(self, "_transcribing", False):
            return "listening"
        if getattr(self, "busy", False) or getattr(self, "_status_state", "") == "working":
            return "working"
        if getattr(self, "_status_state", "info") == "error":
            return "error"
        if getattr(self, "_status_state", "info") == "ok":
            return "ok"
        return "idle"

    def _mini_orb_image(self, state: str, phase: int):
        from PIL import ImageTk

        from .core.skydive_ui import orb_badge_frame

        pal = getattr(self, "_pal", None) or palette(self.theme_name)
        count = 1 if state == "idle" else 12
        index = phase % count
        if self._mini_orb_bg != BAR_SHADOW:
            self._mini_orb_frames.clear()
            self._mini_orb_bg = BAR_SHADOW
        frames = self._mini_orb_frames.setdefault(state, [None] * count)
        if frames[index] is None:
            # Create at most one animation frame instead of twelve on the
            # first click/status change. Tk images remain on the UI thread.
            frames[index] = ImageTk.PhotoImage(
                orb_badge_frame(40, pal, phase=index / count, state=state, bg=BAR_SHADOW),
            )
        return frames[index]

    def _paint_mini_orb_frame(self, state: str) -> None:
        image = self._mini_orb_image(state, self._mini_orb_phase)
        if getattr(self, "_mini_last_frame", None) is not image:
            self.mini_orb_canvas.itemconfigure(self._mini_orb_item, image=image)
            self._mini_last_frame = image
        self._mini_status_state = state

    def _update_mini_orb(self) -> None:
        cv = getattr(self, "mini_orb_canvas", None)
        if cv is None:
            return
        try:
            self._paint_mini_orb_frame(self._mini_orb_visual_state())
            self._schedule_mini_orb()
        except Exception:
            pass

    def _schedule_mini_orb(self) -> None:
        if self._mini_orb_job is not None or getattr(self, "_closed", False):
            return
        try:
            self._mini_orb_job = self.root.after(90, self._mini_orb_tick)
        except Exception:
            self._mini_orb_job = None

    def _stop_mini_orb(self) -> None:
        job = getattr(self, "_mini_orb_job", None)
        self._mini_orb_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _mini_orb_tick(self) -> None:
        self._mini_orb_job = None
        if getattr(self, "_closed", False):
            return
        if not getattr(self, "mini", False):
            return
        try:
            state = self._mini_orb_visual_state()
            speed = 3 if state in ("listening", "confirm") else (2 if state == "working" else 1)
            self._mini_orb_phase = (self._mini_orb_phase + speed) % 12
            self._paint_mini_orb_frame(state)
            if self._mini_voice_on():
                self._mini_wave_phase = getattr(self, "_mini_wave_phase", 0.0) + 0.9
                self._update_mini_wave()
            self._mini_poll_pointer()
        except Exception:
            pass
        self._schedule_mini_orb()

    def _mini_entry_focused(self) -> bool:
        try:
            return self.root.focus_get() is getattr(self, "mini_entry", None)
        except Exception:
            return False

    def _mini_voice_on(self) -> bool:
        return bool(getattr(self, "_listening", False) or getattr(self, "_transcribing", False))

    def _mini_measure(self, text: str) -> float:
        f = getattr(self, "_mini_measure_font", None)
        if f is None:
            try:
                from tkinter import font as tkfont

                f = tkfont.Font(root=self.root, family="Segoe UI", size=10)
            except Exception:
                f = False
            self._mini_measure_font = f
        if f:
            try:
                return float(f.measure(text))
            except Exception:
                pass
        return len(text) * 7.2

    def _update_mini_width(self) -> None:
        """Tiny pill hugs its content: shrinks when empty, grows with the text typed (up to popup.mini_width)."""
        if not getattr(self, "mini", False) or not getattr(self, "_mini_open", False):
            return
        if not getattr(self, "_mini_widgets_ready", False):
            return
        try:
            text = self.mini_entry.get("1.0", "end-1c")
        except Exception:
            text = ""
        voice = self._mini_voice_on()
        if voice:
            px = 0.0
        elif text.strip():
            px = self._mini_measure(text.rstrip()) + 4.0
        else:
            px = self._mini_measure(self._mini_placeholder_text())
        new_w = mini_width_for_px(px, getattr(self, "_mini_max_w", 420), voice=voice)
        if new_w == int(getattr(self, "_mini_w", 0)):
            return
        self._mini_w = new_w
        self._place()

    def _update_mini_wave(self) -> None:
        cv = getattr(self, "mini_input_canvas", None)
        if cv is None:
            return
        try:
            w = max(40, int(cv.winfo_width()))
            h = max(24, int(cv.winfo_height()))
            cy = h / 2.0 - 0.5
            cx = w / 2.0
            ph = float(getattr(self, "_mini_wave_phase", 0.0))
            for i, it in enumerate(getattr(self, "_mini_wave_items", [])):
                env = 0.55 + 0.45 * abs(math.sin(ph * 0.55 + i * 0.35))
                amp = 1.2 + (h * 0.36) * env * abs(math.sin(ph * 1.7 + i * 1.05))
                x = cx + (i - 2.5) * 7.0
                cv.coords(it, x, cy - amp, x, cy + amp)
        except Exception:
            pass

    def _layout_mini_input(self) -> None:
        cv = getattr(self, "mini_input_canvas", None)
        if cv is None:
            return
        try:
            w = max(40, int(cv.winfo_width()))
            h = max(24, int(cv.winfo_height()))
            focus = self._mini_entry_focused()
            voice = self._mini_voice_on()
            empty = not self.mini_entry.get("1.0", "end-1c").strip()
            placeholder = self._mini_placeholder_text() if not voice else ""
            key = (w, h, focus, voice, empty, placeholder)
            if getattr(self, "_mini_input_layout_key", None) == key:
                return
            self._mini_input_layout_key = key
            if voice:
                cv.itemconfigure(self._mini_entry_win, state="hidden")
                cv.itemconfigure(self._mini_placeholder_win, state="hidden")
                for it in self._mini_wave_items:
                    cv.itemconfigure(it, state="normal")
                self._update_mini_wave()
            else:
                cv.itemconfigure(self._mini_entry_win, state="normal")
                cv.coords(self._mini_entry_win, 2, max(2, (h - 20) // 2))
                cv.itemconfigure(self._mini_entry_win, width=max(30, w - 4))
                self.mini_placeholder.configure(text=placeholder, fg=MUTED)
                cv.coords(self._mini_placeholder_win, 3, max(2, (h - 17) // 2))
                for it in self._mini_wave_items:
                    cv.itemconfigure(it, state="hidden")
                cv.itemconfigure(self._mini_placeholder_win, state="normal" if empty else "hidden")
            if focus and not voice:
                cv.coords(self._mini_focus_line, 2, h - 1, w - 2, h - 1)
                cv.itemconfigure(self._mini_focus_line, state="normal")
            else:
                cv.itemconfigure(self._mini_focus_line, state="hidden")
        except Exception:
            pass

    def _sync_mini_composer(self) -> None:
        try:
            self._update_mini_width()
            self._layout_mini_input()
        except Exception:
            pass
        self._paint_controls()

    def _update_mini_ui(self) -> None:
        if not getattr(self, "mini", False):
            return
        try:
            phase = self._badge_phase()
            if phase != getattr(self, "_badge_key", None):
                self._badge_key = phase
                self._place()
            self._update_mini_width()
            if getattr(self, "mini_placeholder", None) is not None:
                self._layout_mini_input()
            self._update_mini_orb()
        except Exception:
            pass

    def _focus_mini_entry(self) -> None:
        if getattr(self, "mini", False) and not getattr(self, "_mini_open", False):
            self._mini_orb_click()
            return
        try:
            self.mini_entry.focus_set()
        except Exception:
            pass

    def _on_mini_send_click(self) -> None:
        try:
            empty = not self.mini_entry.get("1.0", "end-1c").strip()
        except Exception:
            empty = True
        if self.busy and empty:
            self._stop_current(T("parado por você", "stopped by you", "detenido por ti"))
            self._paint_controls()
            return
        self._mini_send_from_entry()

    def _mini_send_from_entry(self) -> None:
        try:
            text = self.mini_entry.get("1.0", "end-1c").strip()
        except Exception:
            text = ""
        if not text:
            return
        try:
            self.mini_entry.delete("1.0", "end")
        except Exception:
            pass
        self._sync_mini_composer()
        self._send(text, allow_local=True)
        self._paint_controls()
        self._yield_focus_to_app()

    def _on_mini_return(self, _event=None):
        self._mini_send_from_entry()
        return "break"

    def _set_mini_hover(self, which: str, on: bool) -> None:
        if which == "mic":
            self._mini_mic_hover = bool(on)
        elif which == "chat":
            self._mini_chat_hover = bool(on)
        elif which == "settings":
            self._mini_settings_hover = bool(on)
        else:
            self._mini_send_hover = bool(on)
        self._paint_controls()

    def _on_mini_settings_click(self) -> None:
        """Gear in the tiny chat pill opens the in-app Settings screen (mini switches to expanded)."""
        self._mini_settings_hover = False
        self._open_settings()

    def _status_fg(self) -> str:
        return {
            "info": MUTED, "working": ACCENT, "listening": "#ff6b6b", "ok": OK, "error": ERR, "confirm": WARN,
        }.get(getattr(self, "_status_state", "info"), MUTED)

    def _enter_mini(self, *, first: bool = False) -> None:
        """Collapse to the mini unit (orb only; hover/click reveals the tiny chat pill). There is no compact bar."""
        if self.compact_style != "bar":
            return
        if getattr(self, "_settings_open", False):
            self._close_settings(restore=False)
        was_expanded = bool(getattr(self, "expanded", False))
        self.expanded = False
        self.mini = True
        self._mini_open = False
        self._mini_hover = False
        self._mini_pinned = False
        self._mini_last_inside = 0.0
        if was_expanded:
            # If the expanded chat was not dragged, put the orb back exactly where it was before expanding.
            anchor = getattr(self, "_mini_anchor", None)
            cur = getattr(self, "_pos", None)
            placed = getattr(self, "_bar_placed_pos", None)
            if anchor is not None and cur is not None and placed is not None and tuple(cur) == tuple(placed):
                self._pos = (int(anchor[0]) - int(getattr(self, "_mini_orb_size", 40)) // 2, int(anchor[1]))
                self._last_mode = None  # use _pos verbatim, do not re-anchor from the old bar rectangle
        self._apply_mini_layout()
        try:
            self._set_pill(self.btn_expand, tr("bar.conversation"), kind="normal", height=28, font_size=8)
        except Exception:
            pass
        self._update_drawer_header()
        self._update_mini_ui()
        self._place()
        if not first:
            try:
                self.root.after_idle(self._layout_mini_input)
                self.root.after_idle(self._update_mini_orb)
            except Exception:
                pass

    def _leave_compact(self) -> None:
        self.expanded = True
        self.mini = self._mini_open = self._mini_hover = self._mini_pinned = False
        self._stop_mini_orb()
        self._set_pill(self.btn_expand, tr("bar.collapse"), kind="normal", height=28, font_size=8)

    def _set_expanded(self, flag: bool, first: bool = False, *, show: bool = True) -> None:
        flag = bool(flag)
        if getattr(self, "_settings_open", False):
            self._close_settings(restore=False)
        if not flag:
            if self.compact_style == "bar":
                # No intermediate compact bar: collapsing the conversation returns to the mini unit.
                if getattr(self, "mini", False) and not getattr(self, "expanded", False):
                    self._update_drawer_header()
                    self._update_mini_ui()
                    self._place()
                    return
                self._enter_mini(first=first)
                return
            self.expanded = False
            try:
                if self._drawer.winfo_manager() == "pack":
                    self._drawer.pack_forget()
                if self._composer.winfo_manager() != "pack":
                    self._composer.pack(side="top", fill="x")
            except Exception:
                pass
            try:
                self._set_pill(self.btn_expand, tr("bar.conversation"), kind="normal", height=28, font_size=8)
            except Exception:
                pass
            self._update_drawer_header()
            self._place()
            if not first:
                self._hide_subtitle()
            return
        self._leave_compact()
        self._apply_mini_layout()
        self._update_drawer_header()
        self._place()
        if not first:
            cap = getattr(self, "_caption", None)
            if cap is not None:
                try:
                    cap.hide_now()
                except Exception:
                    pass
            if show:
                self._show(expand=False, focus=True)

    def _set_mini(self, flag: bool, *, save: bool = True) -> None:
        """Control verb: true collapses to the mini orb; false opens the expanded Conversa chat."""
        if self.compact_style != "bar":
            return
        if flag:
            if getattr(self, "mini", False) and not getattr(self, "expanded", False):
                return
            self._enter_mini(first=False)
        else:
            if getattr(self, "expanded", False) and not getattr(self, "mini", False):
                return
            self._set_expanded(True)
        _ = save  # popup.mini only selects the startup mode; switching mini <-> expanded is transient

    # ------------------------------------------------------------------ in-app Settings screen
    def _open_settings(self) -> None:
        """Show Settings inside the bemtevi app itself (gear in the chat bar, menus, tray, `bemtevi settings`)."""
        if getattr(self, "_closed", False):
            return
        if getattr(self, "_settings_open", False):
            try:
                self.root.deiconify()
                self.root.lift()
            except Exception:
                pass
            return
        # Build the next page off-screen while the old one is still mapped.
        # Opening from the orb must not first display and activate the chat.
        try:
            cap = getattr(self, "_caption", None)
            if cap is not None:
                cap.hide_now()
        except Exception:
            pass
        try:
            self._hide_subtitle()
        except Exception:
            pass
        try:
            host = self._tk.Frame(self._main, bg=BAR)
        except Exception:
            return
        self._settings_lang = self._lang()
        from .onboard import SetupApp

        try:
            app = SetupApp(
                mode="settings", config=self.cfg, parent=host, embedded=True,
                on_close=self._close_settings, on_saved=self._on_settings_saved,
            )
        except Exception as exc:
            host.destroy()
            if not self.expanded or not self._composer.winfo_manager():
                self._set_expanded(True)
            try:
                self._add_chip(T(f"não consegui abrir as configurações: {exc}", f"could not open Settings: {exc}", f"no pude abrir la Configuración: {exc}"), "chip_err")
            except Exception:
                pass
            return
        self._settings_app = app
        self._settings_host = host
        self._settings_open = True
        if not self.expanded or self.mini:
            self._leave_compact()
        for widget in (self._drawer, self._composer, self._mini_frame):
            if widget.winfo_manager() == "pack":
                widget.pack_forget()
        host.pack(fill="both", expand=True)
        self._place()
        if not self.root.winfo_viewable():
            self._show(expand=False, focus=False)
        else:
            self.root.lift()
        app._step_buttons[app.steps[app.step_idx]].focus_set()

    def _close_settings(self, restore: bool = True) -> None:
        if not getattr(self, "_settings_open", False):
            return
        self._settings_open = False
        app = getattr(self, "_settings_app", None)
        host = getattr(self, "_settings_host", None)
        self._settings_app = None
        self._settings_host = None
        if app is not None:
            try:
                app._closed = True
            except Exception:
                pass
        if host is not None:
            try:
                host.destroy()
            except Exception:
                pass
        if restore:
            try:
                self._apply_mini_layout()
            except Exception:
                pass
            try:
                self._place()
            except Exception:
                pass
            try:
                if getattr(self, "expanded", False) and not getattr(self, "mini", False):
                    self.entry.focus_set()
                elif getattr(self, "mini", False):
                    self.mini_entry.focus_set()
            except Exception:
                pass

    def _on_settings_saved(self, result: Any) -> None:
        """Apply what the popup can use right away after saving inside the in-app Settings screen."""
        agenda = getattr(self, "_agenda", None)
        if agenda is not None:
            agenda.clear_pending()
        if isinstance(result, dict) and result.get("engine") in ENGINES and not self.busy:
            self.engine = result["engine"]
        try:
            self.mode = mode_from_str(self.cfg.get("safety.mode"), self.mode)
        except Exception:
            pass
        try:
            self.planner = self.cfg.role("planner")
            self.decider = self.cfg.role("decider")
        except Exception:
            pass
        try:
            new_speed = speed_mod.normalize(self.cfg.get("speed.profile", "fast"))
            self.speed_profile = new_speed
            speed_mod.set_active(speed_mod.get(new_speed))
            self._refresh_speed_ui()
        except Exception:
            pass
        try:
            self._refresh_hermes_profile()
        except Exception:
            pass
        try:
            self._refresh_engine_ui()
        except Exception:
            pass
        try:
            self._update_drawer_header()
        except Exception:
            pass
        try:
            self._set_status(T("Configuração salva · vale já no próximo turno", "Settings saved · applies on the next turn", "Configuración guardada · vale en el próximo turno"), "ok")
            self._schedule_idle_status(6000)
        except Exception:
            pass
        try:
            self._sync_presence()
        except Exception:
            pass
        self._prepare_codex()
        lang_now = self._lang()
        if getattr(self, "_settings_lang", lang_now) != lang_now:
            # Language changed: refresh the popup chrome right away and rebuild Settings in the new language.
            self._settings_lang = lang_now
            try:
                self._apply_language_live()
            except Exception:
                pass
            try:
                self.root.after(40, self._reopen_settings_in_new_language)
            except Exception:
                pass

    def _apply_language_live(self) -> None:
        """Refresh the popup's own labels/menus after the UI language changed in Settings (no restart)."""
        try:
            self._set_pill(
                self.btn_expand, tr("bar.collapse") if self.expanded else tr("bar.conversation"),
                kind="normal", height=28, font_size=8,
            )
        except Exception:
            pass
        try:
            self._sync_buttons()
        except Exception:
            pass
        try:
            self._update_drawer_header()
        except Exception:
            pass
        try:
            self._conversation.translate()
            self._refresh_speed_ui()
            self.mini_placeholder.configure(text=T("Digite…", "Type…", "Escribe…"))
        except Exception:
            pass
        try:
            self._orb_menu_obj.entryconfigure(0, label=tr("bar.conversation"))
            self._orb_menu_obj.entryconfigure(1, label=tr("speed.menu"))
            self._orb_menu_obj.entryconfigure(3, label=tr("tray.console"))
            self._orb_menu_obj.entryconfigure(4, label=tr("tray.settings"))
            self._orb_menu_obj.entryconfigure(5, label=tr("tray.onboard"))
            self._orb_menu_obj.entryconfigure(6, label=T("Decalque…", "Trace…", "Calco…"))
            self._orb_menu_obj.entryconfigure(8, label=tr("tray.listen"))
            self._orb_menu_obj.entryconfigure(9, label=tr("tray.stop"))
            self._orb_menu_obj.entryconfigure("end", label=tr("tray.quit"))
            self._main_menu_obj.entryconfigure(0, label=tr("bar.conversation") + " / " + tr("bar.collapse"))
            self._main_menu_obj.entryconfigure(1, label=tr("speed.menu"))
            self._main_menu_obj.entryconfigure(3, label=tr("tray.console"))
            self._main_menu_obj.entryconfigure(4, label=tr("tray.settings"))
            self._main_menu_obj.entryconfigure(5, label=tr("tray.onboard"))
            if IS_WINDOWS:
                self._main_menu_obj.entryconfigure(6, label=T("Janela do agente", "Agent window", "Ventana del agente"))
            self._main_menu_obj.entryconfigure(6 + int(IS_WINDOWS), label=T("Decalque…", "Trace…", "Calco…"))
            self._main_menu_obj.entryconfigure(self._main_menu_obj.index("end") - 1, label=tr("bar.hide"))
            self._main_menu_obj.entryconfigure("end", label=tr("tray.quit"))
            for menu, index, labels in self._agent_menu_entries:
                menu.entryconfigure(index, label=T(*labels))
        except Exception:
            pass
        try:
            if not self.busy and self._confirm_fut is None:
                self._set_status(self._idle_hint(), "info")
        except Exception:
            pass
        self._sync_presence()

    def _reopen_settings_in_new_language(self) -> None:
        if not getattr(self, "_settings_open", False):
            return
        try:
            self._close_settings(restore=False)
            self._open_settings()
        except Exception:
            pass

    def _mini_open_bar(self) -> None:
        self._set_expanded(True)

    def _mini_open_chat(self) -> None:
        self._set_expanded(True)

    def _mini_press(self, event) -> None:
        self._mini_note_hover()
        if getattr(self, "mini", False) and not getattr(self, "_mini_open", False):
            self._set_mini_open(True)
        self._mini_drag = {
            "x": event.x_root - self.root.winfo_x(),
            "y": event.y_root - self.root.winfo_y(),
            "moved": False,
        }

    def _mini_motion(self, event) -> None:
        d = getattr(self, "_mini_drag", None)
        if not d:
            return
        nx = event.x_root - d["x"]
        ny = event.y_root - d["y"]
        if abs(nx - self.root.winfo_x()) > 3 or abs(ny - self.root.winfo_y()) > 3:
            d["moved"] = True
        if d["moved"]:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            w, h = self._mini_visible_size()
            nx = max(6, min(int(nx), max(6, sw - w - 6)))
            ny = max(6, min(int(ny), max(6, sh - h - 6)))
            self._pos = (nx, ny)
            self.root.geometry(f"+{nx}+{ny}")
            self._refresh_caption_anchor()

    def _mini_release(self, _event) -> None:
        d = getattr(self, "_mini_drag", None)
        self._mini_drag = None
        if d and d.get("moved"):
            self._mini_note_hover()
            self._save_position()
        else:
            self._mini_orb_click()

    # ------------------------------------------------------------------ orb style / tray / shortcuts
    def _orb_menu(self, event) -> None:
        try:
            self._orb_menu_obj.tk_popup(event.x_root, event.y_root)
        except Exception:
            pass

    def _orb_drag_start(self, event) -> None:
        self._orb_drag = {"x": event.x_root - self.root.winfo_x(), "y": event.y_root - self.root.winfo_y(), "moved": False}

    def _orb_drag_move(self, event) -> None:
        d = getattr(self, "_orb_drag", None)
        if not d:
            return
        nx = event.x_root - d["x"]
        ny = event.y_root - d["y"]
        if abs(nx - self.root.winfo_x()) > 2 or abs(ny - self.root.winfo_y()) > 2:
            d["moved"] = True
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        nx = max(0, min(nx, max(0, sw - 76)))
        ny = max(0, min(ny, max(0, sh - 76)))
        self.root.geometry(f"+{int(nx)}+{int(ny)}")

    def _orb_drag_end(self, _event) -> None:
        if self._orb_drag.get("moved"):
            self._orb_pos = (self.root.winfo_x(), self.root.winfo_y())
            self._save_position()
        else:
            self._set_expanded(True)

    def _update_orb(self) -> None:
        canvas = getattr(self, "_orb_canvas", None)
        if canvas is None:
            return
        try:
            from .ui import palette

            pal = palette(self.theme_name)
            state = getattr(self, "_status_state", "info")
            color = {
                "info": pal["DIM"], "working": pal["ACCENT"], "confirm": pal["ACCENT"],
                "listening": pal["ERR"], "ok": pal["OK"], "error": pal["ERR"],
            }.get(state, pal["ACCENT"])
            pulse = state in ("working", "confirm", "listening")
            if pulse:
                self._orb_phase = (self._orb_phase + 1) % 2
                width = 5 if self._orb_phase == 0 else 3
            else:
                width = 3
            canvas.itemconfigure(self._orb_outer, outline=color, width=width, fill=pal["PANEL"])
            canvas.itemconfigure(self._orb_inner, fill=pal["PANEL2"])
            canvas.itemconfigure(self._orb_dot, fill=color, outline=pal["BG"])
            if pulse and self._orb_job is None:
                self._orb_job = self.root.after(260, self._orb_tick)
            elif not pulse and self._orb_job is not None:
                try:
                    self.root.after_cancel(self._orb_job)
                except Exception:
                    pass
                self._orb_job = None
        except Exception:
            pass

    def _orb_tick(self) -> None:
        self._orb_job = None
        if self._use_orb():
            self._update_orb()

    def _on_listen_hotkey(self) -> None:
        self._toggle_listen()

    def _spawn_cli(self, *args: str) -> None:
        try:
            subprocess.Popen(
                [_gui_python(), "-m", "bemtevi", *args],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, creationflags=(_DETACHED | _NEW_GROUP | _CREATE_NO_WINDOW) if IS_WINDOWS else 0,
            )
        except Exception as exc:
            self._add_chip(T(f"não consegui abrir `bemtevi {' '.join(args)}`: {exc}", f"could not open `bemtevi {' '.join(args)}`: {exc}", f"no pude abrir `bemtevi {' '.join(args)}`: {exc}"), "chip_err")

    def _tray_lang(self) -> str:
        from .ui import tr

        return tr

    def _start_tray(self) -> None:
        if not bool(self.cfg.get("popup.tray", True)) or os.environ.get("BEMTEVI_NO_TRAY"):
            return
        try:
            import pystray
        except Exception:
            return
        trf = self._tray_lang()
        lang = self._lang()

        def _img():
            return bar_ui.app_icon(64, palette(self.theme_name))

        def _item(label_key: str, action: str, default: bool = False):
            return pystray.MenuItem(trf(label_key, lang), lambda _icon, _item: self.q.put((action, None)), default=default)

        def _speed_item(name: str):
            def _action(_icon, _item):
                self.q.put(("ctl_speed", name))

            def _checked(_item):
                return self.speed_profile == name

            return pystray.MenuItem(trf(f"speed.{name}", lang), _action, checked=_checked)

        menu = pystray.Menu(
            _item("tray.show", "toggle", True),
            _item("tray.listen", "listen_toggle"),
            pystray.MenuItem(trf("speed.menu", lang), pystray.Menu(*[_speed_item(n) for n in speed_mod.ORDER])),
            pystray.Menu.SEPARATOR,
            _item("tray.console", "tray_console"),
            _item("tray.settings", "tray_settings"),
            _item("tray.onboard", "tray_onboard"),
            pystray.Menu.SEPARATOR,
            _item("tray.stop", "tray_stop"),
            _item("tray.quit", "quit"),
        )
        icon = pystray.Icon("bemtevi", _img(), "bemtevi", menu)
        self._tray_icon = icon
        threading.Thread(target=icon.run, name="bemtevi-tray", daemon=True).start()

    def _exclude_capture(self, win) -> None:
        if not IS_WINDOWS or os.environ.get("BEMTEVI_CAPTURE_DEBUG"):
            return
        try:
            import ctypes

            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
        except Exception:
            pass

    def _show(self, expand: bool = True, focus: bool = True, activate: bool = True) -> None:
        if expand and getattr(self, "_settings_open", False):
            # `expand` (app shortcut / show --expanded) leaves the Settings screen and returns to the chat.
            self._close_settings(restore=True)
        if expand and not self.expanded:
            self._set_expanded(True, show=False)
        if not self.root.winfo_viewable():
            self.root.update_idletasks()
            self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        self._ensure_taskbar_button()
        self._exclude_capture(self.root)
        if activate and IS_WINDOWS:
            try:
                from .core.windows import bring_to_front

                hwnd = int(self.root.winfo_id())
                import ctypes

                hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd
                bring_to_front(hwnd, wait_s=0.25)
            except Exception:
                pass
        if focus:
            try:
                is_mini = bool(getattr(self, "mini", False))
                if is_mini and not getattr(self, "_mini_open", False):
                    self._mini_pinned = True
                    self._mini_note_hover()
                    self._set_mini_open(True)
                target = getattr(self, "mini_entry", None) if is_mini else self.entry
                if target is not None:
                    target.focus_set()
            except Exception:
                pass

    def _ensure_taskbar_button(self) -> None:
        """Give the borderless bar a real taskbar button + icon (Windows), like a regular app window."""
        if not IS_WINDOWS:
            return
        try:
            import ctypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            new_ex = (ex & ~0x00000080) | 0x00040000  # drop WS_EX_TOOLWINDOW, add WS_EX_APPWINDOW
            if new_ex != ex:
                ctypes.windll.user32.SetWindowLongW(hwnd, -20, new_ex)
                ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0037)
            if getattr(self, "_taskbar_hwnd", None) != hwnd or getattr(self, "_taskbar_tab_ok", False) is False:
                self._taskbar_hwnd = hwnd
                self._taskbar_tab_ok = _add_taskbar_tab(hwnd)
        except Exception:
            pass

    def _hide(self) -> None:
        try:
            if getattr(self, "mini", False):
                self._mini_hover = False
                self._mini_pinned = False
                self._mini_last_inside = 0.0
                if getattr(self, "_mini_open", False):
                    self._set_mini_open(False)
            self._save_position()
            self.root.withdraw()
        except Exception:
            pass

    # ------------------------------------------------------------------ transcript helpers
    def _append_raw(self, text: str, tag: str) -> None:
        view = getattr(self, "_conversation", None)
        if view is not None:
            view.append(text, tag)
        t = self.text
        # A hidden Text has no reliable viewport. Preserve the last reading
        # position until Details is reopened, even while more tokens arrive.
        visible = view is None or (view.detail and t.winfo_viewable())
        follow = visible and (tag == "user" or t.yview()[1] >= 0.9999)
        t.configure(state="normal")
        t.insert("end", text, (tag,))
        # cap transcript size
        try:
            last_line = int(str(t.index("end-1c")).split(".")[0])
            if last_line > 700:
                t.delete("1.0", "150.0")
        except Exception:
            pass
        t.configure(state="disabled")
        if follow:
            t.see("end")

    def _add_user(self, text: str) -> None:
        self._stream_open = False
        self._append_raw(f"{text}\n", "user")

    def _add_assistant(self, text: str, tag: str = "assistant") -> None:
        self._stream_open = False
        txt = (text or "").strip()
        if not txt:
            return
        self._append_raw(f"{txt}\n", tag)

    def _add_stream(self, chunk: str) -> None:
        if not chunk:
            return
        if not self._stream_open:
            self._append_raw("\n", "assistant")
            self._stream_open = True
        self._turn_text += chunk
        self._append_raw(chunk, "assistant")

    def _end_stream(self) -> None:
        if self._stream_open:
            self._append_raw("\n", "assistant")
            self._stream_open = False

    def _add_chip(self, text: str, kind: str = "chip") -> None:
        txt = (text or "").strip()
        if not txt:
            return
        self._end_stream()
        self._append_raw(f"{txt}\n", kind)

    def _clear_transcript(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self._stream_open = False

    # ------------------------------------------------------------------ header/status/engine UI
    def _panel_target(self) -> str:
        rt = getattr(self, "rt", None)
        if getattr(rt, "isolated", False):
            return "secondary"
        return "window" if getattr(getattr(rt, "affinity", None), "pin", None) else "desktop"

    def _panel_phase(self) -> str:
        if self.confirm_pending():
            return "confirming"
        if getattr(self, "_stopping", False):
            return "stopping"
        paused = getattr(getattr(self, "rt", None), "human_paused", None)
        if paused and paused.is_set():
            return "paused"
        if self._listening:
            return "listening"
        if self._transcribing:
            return "transcribing"
        state = getattr(self, "_status_state", "info")
        if state == "error":
            return "failed"
        if self.busy or state == "working":
            return "running"
        return "done" if state == "ok" else "idle"

    def _idle_hint(self) -> str:
        rt = getattr(self, "rt", None)
        if getattr(rt, "isolated", False):
            return T("Janela do agente", "Agent window", "Ventana del agente") + " · " + rt.desktop.bind.process
        if self.listen_enabled and self.continuous is not None:
            return tr("bar.ready_voice")
        return T("Pronto  ·  Enter para enviar", "Ready  ·  Enter to send", "Listo  ·  Enter para enviar")

    def _start_listen_anim(self, base: str) -> None:
        self._anim_base = base or T("Ouvindo", "Listening", "Escuchando")
        if getattr(self, "_anim_job", None) is None:
            self._anim_i = 0
            try:
                self._anim_job = self.root.after(320, self._anim_tick)
            except Exception:
                self._anim_job = None

    def _stop_listen_anim(self) -> None:
        if getattr(self, "_anim_job", None) is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        self._anim_base = ""

    def _anim_tick(self) -> None:
        self._anim_job = None
        if not self._anim_base:
            return
        self._anim_i = (self._anim_i + 1) % 3
        try:
            self.pill_lbl.configure(text=f"{self._anim_base}{'.' * (self._anim_i + 1)}")
        except Exception:
            pass
        try:
            self._anim_job = self.root.after(320, self._anim_tick)
        except Exception:
            self._anim_job = None

    def _set_status(self, text: str, state: str = "info") -> None:
        self._status_seq = getattr(self, "_status_seq", 0) + 1
        color = {"info": MUTED, "working": ACCENT, "listening": "#ff6b6b", "ok": OK, "error": ERR, "confirm": WARN}.get(state, MUTED)
        if state == "listening":
            self._start_listen_anim(str(text).split("(")[0].strip().rstrip("… .") or T("Ouvindo", "Listening", "Escuchando"))
        else:
            self._stop_listen_anim()
        t = str(text)
        short = t
        for pre in ("bemtevi: ", "bemtevi está ", "bemtevi "):
            if short.startswith(pre):
                short = short[len(pre):]
        short = short.strip("… ")
        if len(short) > 66:
            cut = None
            for sep in (" — ", " · "):
                if sep in short:
                    head, tail = short.split(sep, 1)
                    tail = tail.strip()
                    if tail and len(tail) <= 30:
                        room = 66 - len(sep) - len(tail)
                        if room >= 8:
                            cut = head[: room - 1].rstrip("… ") + "…" + sep + tail
                            break
            short = cut or (short[:65] + "…")
        self._status_state = state
        self._status_text = t
        if getattr(self, "_conversation", None):
            self._conversation.sync()
            if self.busy and not self.cfg.get("safety.private", False):
                pin = getattr(getattr(getattr(self, "rt", None), "affinity", None), "pin", None)
                if pin and pin.title:
                    self._drawer_title.configure(text=f"{ENGINE_LABEL.get(self.engine, self.engine)}  ·  {pin.title[:48]}")
        if state == "info" and t == self._idle_hint():
            color = OK
        try:
            label = self._conversation.phase_label() if getattr(self, "_conversation", None) else short
            self.pill_lbl.configure(text=label, fg=color if state != "info" else DIM)
            if self._dot is not None and getattr(self, "_dot_id", None) is not None:
                self._dot.itemconfigure(self._dot_id, fill=color)
        except Exception:
            pass
        self._update_orb()
        self._sync_presence(state)
        self._update_mini_ui()

    def _refresh_engine_ui(self) -> None:
        try:
            self._set_pill(
                self.engine_btn, ENGINE_LABEL.get(self.engine, self.engine), kind="normal", height=30, font_size=9, chevron=True,
            )
        except Exception:
            pass
        self._update_drawer_header()
        self._paint_controls()
        self._set_status(self._idle_hint(), "info")
        self._sync_presence()

    def _refresh_hermes_profile(self) -> tuple[str, str]:
        """Pick the Hermes profile: explicit --hermes-home → Settings choice → auto-detected active profile.

        Auto detection reads HERMES_HOME (concrete profile), Hermes Desktop's active-profile.json, the sticky
        active_profile file and the profiles folder; switching profile starts a fresh internal Hermes session.
        """
        old = getattr(self, "hermes_home", "") or ""
        old_name = getattr(self, "hermes_profile", "") or ""
        explicit = bool(getattr(self, "_hermes_home_explicit", False))
        source = "explicit" if explicit else "auto"
        try:
            if explicit and old:
                hh = old
                nm = hermes_profile_mod.profile_name_for_home(hh) or old_name
            else:
                pref = ""
                try:
                    if self.cfg is not None:
                        pref = hermes_profile_mod.sync_preference_from_disk(self.cfg)
                except Exception:
                    pref = ""
                if pref:
                    hh, nm = hermes_profile_mod.home_for_profile(pref)
                    if hh:
                        hh = os.path.normpath(hh)
                        source = "config"
                if source != "config":
                    hh, nm = hermes_profile_mod.detect_hermes_home(None)
                    if hh:
                        hh = os.path.normpath(hh)
                    else:
                        hh, nm = old, old_name
        except Exception:
            hh, nm = old, old_name
        self._hermes_profile_source = source
        old_key = os.path.normcase(os.path.normpath(old)) if old else ""
        new_key = os.path.normcase(os.path.normpath(hh)) if hh else ""
        changed = old_key != new_key
        self.hermes_home = hh
        self.hermes_profile = nm
        if changed and hasattr(self, "hermes_session"):
            self.hermes_session = None
            self.hermes_continue = False
        return hh, nm

    def _apply_open_context(self, payload: dict[str, Any]) -> None:
        """Button handoff (OpenCode project / Hermes profile): bind engine+context and open the bar."""
        if getattr(self, "_settings_open", False):
            self._close_settings(restore=False)
        eng = str(payload.get("engine") or "").strip().lower()
        cwd_in = str(payload.get("cwd") or "").strip()
        hh_in = str(payload.get("hermes_home") or "").strip()
        changed = False
        if cwd_in and os.path.isdir(cwd_in):
            try:
                same = os.path.normcase(os.path.abspath(cwd_in)) == os.path.normcase(os.path.abspath(self.cwd))
            except Exception:
                same = False
            if not same:
                self.cwd = cwd_in
                changed = True
        if hh_in:
            self._hermes_home_explicit = True
            self.hermes_profile = hermes_profile_mod.profile_name_for_home(hh_in) or self.hermes_profile
            try:
                same_h = os.path.normcase(os.path.abspath(hh_in)) == os.path.normcase(
                    os.path.abspath(self.hermes_home or "")
                )
            except Exception:
                same_h = False
            if not same_h:
                self.hermes_home = hh_in
                changed = True
        elif not getattr(self, "_hermes_home_explicit", False):
            self._refresh_hermes_profile()
        if changed:
            # Fresh internal harness session in the newly bound project/profile.
            self.oc_session = None
            self.hermes_session = None
            self.oc_continue = False
            self.hermes_continue = False
            self._client_context = {}
            agenda = getattr(self, "_agenda", None)
            if agenda is not None:
                agenda.stop()
            self._forget_routines()
        if eng in ENGINES and eng != self.engine and not self.busy:
            self.engine = eng
        if eng in ("codex", "claude-code") and not self.busy:
            self.cfg.set("popup.engine", eng)
            if payload.get("client_model"):
                key = "codex_model" if eng == "codex" else "claude_model"
                self.cfg.set("popup." + key, str(payload["client_model"]))
        try:
            self._refresh_engine_ui()
        except Exception:
            pass
        compact = not payload.get("expanded") and self._is_harness_engine() and bool(self.cfg.get("popup.harness_compact", True))
        if compact and self.compact_style == "bar" and (getattr(self, "expanded", False) or not getattr(self, "mini", False)):
            self._enter_mini(first=False)
        self._show(expand=not compact, focus=True)
        ctx = self._context_summary()
        self._set_status(f"bemtevi conectado · {ctx}", "info")
        if compact:
            self._show_subtitle(f"bemtevi · {ctx}", ttl_s=5.0)
        self._schedule_idle_status(6000)
        extra = ""
        if self.engine == "hermes" and (self.hermes_home or self.hermes_profile):
            prof = self.hermes_profile or ntpath.basename(self.hermes_home.rstrip("/\\"))
            extra = T(f" · perfil {prof}", f" · profile {prof}", f" · perfil {prof}")
        lb = T("bemtevi aberto neste contexto", "bemtevi opened in this context", "bemtevi abierto en este contexto")
        self._add_assistant(
            f"— {lb}: {ENGINE_LABEL.get(self.engine, self.engine)} · {self.cwd}{extra} —",
            tag="note",
        )
        self._sync_presence()

    def _yield_focus_to_app(self) -> None:
        """After the user sends from the popup, hand keyboard/focus back to the app underneath it."""
        rt = getattr(self, "rt", None)
        if (not IS_WINDOWS or getattr(rt, "isolated", False)
                or getattr(getattr(rt, "desktop", None), "shared_input_locked", False)):
            return
        try:
            from .core import windows as windows_mod

            hwnd = windows_mod.app_window_below_popup()
            if hwnd:
                windows_mod.bring_to_front(int(hwnd), wait_s=0.10)
        except Exception:
            pass

    def _set_engine(self, eng: str) -> None:
        if eng == self.engine:
            return
        if self.busy:
            self._add_chip(T("pare a tarefa atual antes de trocar de motor (■ parar ou Esc×2)", "stop the current task before switching engines (■ stop or Esc×2)", "detén la tarea actual antes de cambiar de motor (■ parar o Esc×2)"), "chip_warn")
            return
        profile_note = ""
        if eng == "hermes":
            try:
                _hh, nm = self._refresh_hermes_profile()
                if nm:
                    src = getattr(self, "_hermes_profile_source", "auto")
                    suffix = "" if src == "explicit" else (T(" (escolhido)", " (chosen)", " (elegido)") if src == "config" else " (auto)")
                    profile_note = T(f" · perfil {nm}{suffix}", f" · profile {nm}{suffix}", f" · perfil {nm}{suffix}")
            except Exception:
                pass
        agenda = getattr(self, "_agenda", None)
        if agenda is not None:
            agenda.stop()
        self.engine = eng
        self._prepare_codex()
        try:
            self.cfg.set("popup.engine", eng)
            self.cfg.save()
        except Exception:
            pass
        self._refresh_engine_ui()
        self._add_assistant(T(f"— motor: {ENGINE_LABEL.get(eng, eng)}{profile_note} —", f"— engine: {ENGINE_LABEL.get(eng, eng)}{profile_note} —", f"— motor: {ENGINE_LABEL.get(eng, eng)}{profile_note} —"), tag="note")
        if self.continuous is None:
            self._start_continuous()
        try:
            self.entry.focus_set()
        except Exception:
            pass

    # ------------------------------------------------------------------ sending
    def _on_entry_return(self, event=None):
        if event is not None:
            try:
                if int(getattr(event, "state", 0)) & 0x0001:  # Shift+Enter inserts a new line
                    return None
            except Exception:
                pass
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(True)
            return "break"
        self._send_from_entry()
        return "break"

    def _on_escape(self, _event=None):
        if getattr(self, "_settings_open", False):
            try:
                self._close_settings(restore=True)
            except Exception:
                pass
            return "break"
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(False)
        elif self._listening:
            self.q.put(("cancel_record", None))
        elif self.busy:
            self._stop_current(T("parado por você (Esc)", "stopped by you (Esc)", "detenido por ti (Esc)"))
        elif getattr(self, "mini", False) and getattr(self, "_mini_open", False):
            self._mini_pinned = False
            self._mini_hover = False
            self._mini_last_inside = 0.0
            try:
                self.root.focus_set()
            except Exception:
                pass
            self._set_mini_open(False)
        else:
            self._hide()
        return "break"

    def _accept_draft(self, text: str) -> str:
        """Run only on the Tk thread. Never replace typed text or send the draft."""
        if self.busy or self._listening or self._transcribing or (
            self._confirm_fut is not None and not self._confirm_fut.done()
        ):
            return "err busy"
        for box in (self.entry, getattr(self, "mini_entry", None)):
            if box is not None and box.get("1.0", "end-1c"):
                return "err occupied"
        self._show(expand=True)
        self.entry.insert("1.0", text)
        self._review_draft = True
        self._sync_composer()
        self._set_status(T(
            "Revise antes de enviar em uma nova conversa",
            "Review before sending in a new chat",
            "Revisa antes de enviar en una conversación nueva",
        ), "info")
        return "ok"

    def _send_from_entry(self) -> None:
        try:
            text = self.entry.get("1.0", "end-1c").strip()
        except Exception:
            return
        if not text:
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._add_chip(T("responda a confirmação primeiro (Enter = sim, Esc = não)", "answer the confirmation first (Enter = yes, Esc = no)", "responde primero a la confirmación (Enter = sí, Esc = no)"), "chip_warn")
            return
        review_draft = getattr(self, "_review_draft", False)
        if review_draft:
            if self.busy or self._listening or self._transcribing:
                return
            self._new_chat()
            self._review_draft = False
        try:
            self.entry.delete("1.0", "end")
            self.entry.edit_modified(False)
        except Exception:
            pass
        self._sync_composer()
        if review_draft:
            self._send(text)
        else:
            self._send(text, allow_local=True)
        self._yield_focus_to_app()

    def _send(self, text: str, *, allow_local: bool = False) -> None:
        text = (text or "").strip()
        if not text:
            return
        if is_stop(text):
            self._stop_current(T("Parado", "Stopped", "Detenido"))
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._add_chip(T("responda a confirmação primeiro (Enter = sim, Esc = não)", "answer the confirmation first (Enter = yes, Esc = no)", "responde primero a la confirmación (Enter = sí, Esc = no)"), "chip_warn")
            return
        rt = getattr(self, "rt", None)
        if rt is not None and rt.human_paused.is_set():
            from .voice.intents import resume_intent

            if resume_intent(text):
                self._add_user(text)
                rt.resume()
                return
            self._add_chip(T("Você está no controle. Diga “continuar” para retomar ou pare a tarefa.",
                             "You are in control. Say “continue” to resume or stop the task.",
                             "Tienes el control. Di “continuar” para retomar o detén la tarea."), "chip_warn")
            return
        if not self.expanded and self._should_expand_on_send():
            self._set_expanded(True)
        agenda = self._agenda
        if self.engine in ("codex", "dive"):
            intent, body = classify(text)
            if intent == Intent.HOLD:
                self._add_user(text)
                if self.busy and self.engine == "dive" and rt is not None and rt.request_takeover("user_hold"):
                    return
                if self.busy:
                    self._stop_current()
                return
            if intent == Intent.CLEAR:
                agenda.clear_pending()
                self._add_user(text)
                self._add_chip(T("Tarefas pendentes descartadas", "Pending tasks discarded", "Tareas pendientes descartadas"), "chip")
                return
            if intent == Intent.ACK and not self.busy and agenda.pending:
                self._add_user(text)
                return
            if self.busy:
                if agenda.switching or getattr(self, "_stopping", False):
                    self._add_chip(T("Aguarde a tarefa encerrar", "Wait for the task to stop", "Espera a que se detenga la tarea"), "chip_warn")
                    return
                if agenda.active is None:  # an older or externally launched runner
                    self._add_chip(T("ocupado — aguarde terminar ou clique em ■ parar", "busy — wait for it to finish or click ■ stop", "ocupado — espera a que termine o pulsa ■ parar"), "chip_warn")
                    return
                self._add_user(text)
                if intent == Intent.ACK or agenda.active.repeats(text):
                    return
                if intent == Intent.RESUME:
                    self._add_chip(T("Há uma tarefa em execução", "A task is running", "Hay una tarea en curso"), "chip")
                    return
                # An independent, final app launch during another task is
                # a detour. Corrections ("instead", "use ...") keep their
                # explicit meaning. No speculative action from speech.
                if intent == Intent.UPDATE:
                    launch = classify_local(text)
                    if (launch and launch.kind == "open"
                            and len(launch.target.split()) <= 4
                            and launch.target.casefold() not in agenda.active.text.casefold()):
                        intent = Intent.DETOUR
                agenda.switch(intent, body)
                self._add_chip(T("Interrompendo para atualizar a tarefa…", "Interrupting to update the task…", "Interrumpiendo para actualizar la tarea…"), "chip_warn")
                self._stop_current(preserve_agenda=True)
                return
            if intent in (Intent.RESUME, Intent.RETURN):
                self._add_user(text)
                goal = agenda.resume_pending()
                if goal is not None:
                    self._launch_goal(goal)
                else:
                    self._add_chip(T("Nenhuma tarefa pendente", "No pending task", "Ninguna tarea pendiente"), "chip")
                return
        elif self.busy:
            self._add_chip(T("ocupado — aguarde terminar ou clique em ■ parar", "busy — wait for it to finish or click ■ stop", "ocupado — espera a que termine o pulsa ■ parar"), "chip_warn")
            return
        agenda.clear_pending()
        self._agenda_emergency_stop.clear()
        self._add_user(text)
        self._launch_goal(Goal(text), allow_local=allow_local)

    def _launch_goal(self, goal: Goal, *, allow_local: bool = False) -> None:
        if self.engine in ("codex", "dive"):
            self._agenda.start(goal)
        self._agenda_blocked = False
        self.busy = True
        self._turn_text = ""
        self._turn_error = False
        self._stream_open = False
        if (allow_local and self.engine in ("codex", "dive") and not goal.continued
                and self._agenda.active is goal and not self._agenda.pending):
            intent = local_intent(getattr(self, "rt", None), self.mode, goal.text)
            if intent is not None:
                self._start_local_action(goal, intent)
                return
        self._start_planned_goal(goal)

    def _start_planned_goal(self, goal: Goal) -> None:
        text = goal.prompt()
        if self.engine in ("codex", "dive") and self._agenda.pending:
            text += "\nTrabalhe apenas na tarefa atual. As tarefas anteriores estão pausadas e serão retomadas pela agenda."
        if self.engine == "dive":
            self._start_dive(text)
        elif self.engine in ("hermes", "opencode", "codex", "claude-code"):
            self._start_engine(self.engine, text)
        else:
            self._start_engine("opencode", text)

    def _start_local_action(self, goal, intent):
        rt, mode, engine = self.rt, self.mode, self.engine
        run = LocalActionRun(
            rt, mode, intent, lambda action, result: self.q.put(("local_action", (action, goal, result))),
            allowed=lambda: (not self._closed and self.rt is rt and self.mode == mode and self.engine == engine
                             and self._agenda.active is goal
                             and not self.confirm_pending() and not self._agenda_emergency_stop.is_set()),
        )
        self._local_run = run
        self._set_status(T("Executando comando local…", "Executing local command…", "Ejecutando comando local…"), "working")
        self._sync_buttons()
        try:
            run.start()
        except Exception:
            self._on_local_action(run, goal, LocalResult("blocked"))

    def _on_local_action(self, run, goal, result):
        if run is not getattr(self, "_local_run", None):
            return
        self._local_run = None
        if result.outcome == "fallback" and not (run.stop_event.is_set() or self._closed
                or self._agenda_emergency_stop.is_set() or self.confirm_pending()
                or self._agenda.active is not goal or self.rt.human_paused.is_set()):
            self._start_planned_goal(goal)
            return
        if self._closed:
            return
        stopped = run.stop_event.is_set() or self._agenda_emergency_stop.is_set()
        outcome = "cancelled" if stopped and result.outcome in ("fallback", "cancelled", "blocked") else result.outcome
        if outcome == "done":
            if result.detail == "already_open":
                message = T("O aplicativo já está aberto.", "The application is already open.", "La aplicación ya está abierta.")
            elif result.detail == "opened":
                message = T("Aplicativo aberto.", "Application opened.", "Aplicación abierta.")
            else:
                message = T("Comando local executado com efeito observado.", "Local command completed with an observed effect.", "Comando local ejecutado con efecto observado.")
        elif outcome == "uncertain":
            message = T("Comando solicitado, resultado não confirmado. Confira o aplicativo antes de tentar novamente.",
                        "Command requested, result unconfirmed. Check the application before trying again.",
                        "Comando solicitado, resultado sin confirmar. Revisa la aplicación antes de reintentar.")
        elif outcome == "cancelled":
            message = T("Comando local cancelado.", "Local command cancelled.", "Comando local cancelado.")
        else:
            message = T("Comando local bloqueado. Confira o alvo e a política antes de continuar.",
                        "Local command blocked. Check the target and policy before continuing.",
                        "Comando local bloqueado. Revisa el objetivo y la política antes de continuar.")
        if self.engine == "codex":
            conversation = self._client_context.setdefault("codex", ClientConversation())
            conversation.begin(goal.text)
            conversation.finish("local command " + outcome, message)
        elif self.engine == "dive":
            self._dive_memory.append(f'- User request: "{goal.text[:160]}" → {outcome}: {message[:160]}')
            self._dive_memory = self._dive_memory[-6:]
        self._add_assistant(message)
        self._set_status(message, "ok" if outcome == "done" else "info" if outcome == "cancelled" else "error")
        self._arm_followup()
        self._finish_busy(outcome=outcome if outcome in ("done", "cancelled") else "failed")

    # ------------------------------------------------------------------ dive engine
    def _start_dive(self, text: str, *, voice_revision: SpeechRevision | None = None) -> None:
        active = getattr(getattr(self, "_agenda", None), "active", None)
        self._dive_goal_text = "" if voice_revision is not None else active.text if active is not None else text
        self._set_status(T("bemtevi pensando…", "bemtevi thinking…", "bemtevi pensando…"), "working")

        run_id = uuid.uuid4().hex
        self._dive_run_id = run_id

        def cb(ev: dict[str, Any]) -> None:
            self.q.put(("dive_event", {**ev, "_run_id": run_id}))

        try:
            res = self.rt.run_goal(
                text, background=True, mode=self.mode, planner=self.planner, decider=self.decider,
                use_instant=not (active and active.continued), interactive=False, on_event=cb, label=text[:40],
                context=self._dive_memory[-6:],
                **({"voice_revision": voice_revision} if voice_revision is not None else {}),
            )
        except Exception as exc:
            self._finish_busy()
            self._set_status(T("falhou ao iniciar", "failed to start", "falló al iniciar"), "error")
            self._add_assistant(T(f"erro ao iniciar a tarefa: {type(exc).__name__}: {exc}", f"error starting the task: {type(exc).__name__}: {exc}", f"error al iniciar la tarea: {type(exc).__name__}: {exc}"), "error")
            return
        if res.get("status") == "failed" and not res.get("task_id"):
            self._finish_busy()
            msg = str(res.get("summary", T("falha ao iniciar", "failed to start", "falló al iniciar")))
            self._set_status(T("falhou ao iniciar", "failed to start", "falló al iniciar"), "error")
            self._add_assistant(T("não consegui iniciar: ", "could not start: ", "no pude iniciar: ") + msg, "error")
            if "consent" in msg.lower() or "consentimento" in msg.lower():
                self._add_chip(T("dica: rode `bemtevi consent --yes` uma vez (ou inicie o popup com --yes)", "tip: run `bemtevi consent --yes` once (or start the popup with --yes)", "consejo: ejecuta `bemtevi consent --yes` una vez (o inicia el popup con --yes)"), "chip_warn")
            return
        tid = res.get("task_id")
        self._active_task_id = tid
        task = self.rt.tasks.get(tid) if tid else None
        self._active_runner = task.runner if task else None
        self._add_chip(T(f"tarefa {tid} · {self.planner}", f"task {tid} · {self.planner}", f"tarea {tid} · {self.planner}"), "chip")
        self._sync_buttons()

    def _on_dive_event(self, ev: dict[str, Any]) -> None:
        if ev.get("_run_id") and ev["_run_id"] != getattr(self, "_dive_run_id", None):
            return
        t = ev.get("type")
        if t == "say":
            txt = str(ev.get("text", ""))
            if txt:
                self._last_say = txt.strip()
                self._add_assistant(txt)
                self._show_subtitle(txt)
                self._speak(txt)
        elif t == "action":
            raw = str(ev.get("raw", ""))[:90]
            if ev.get("dry_run"):
                self._add_chip(f"dry-run · {raw}")
            elif ev.get("denied"):
                self._agenda_blocked = True
                detail = str(ev.get("detail", ""))
                if "confirmação" in detail.lower() or "confirmation" in detail.lower():
                    self._add_chip(T(f"não confirmado · {raw}", f"not confirmed · {raw}", f"no confirmado · {raw}"), "chip_warn")
                else:
                    self._add_chip(T(f"negado · {raw} — {detail[:70]}", f"denied · {raw} — {detail[:70]}", f"negado · {raw} — {detail[:70]}"), "chip_warn")
            elif ev.get("ok"):
                self._add_chip(f"› {raw} · ok {int(ev.get('ms', 0))}ms", "chip_ok")
            else:
                self._agenda_blocked = True
                self._add_chip(T(f"falhou · {raw} — {str(ev.get('detail', ''))[:80]}", f"failed · {raw} — {str(ev.get('detail', ''))[:80]}", f"falló · {raw} — {str(ev.get('detail', ''))[:80]}"), "chip_err")
        elif t == "note":
            self._add_chip(str(ev.get("text", ""))[:160], "chip")
        elif t == "error":
            txt = str(ev.get("text", ""))
            if txt:
                self._turn_error = True
                self._end_stream()
                self._add_assistant(txt, "error")
        elif t == "done":
            self._end_stream()
            status = ev.get("status")
            summary = str(ev.get("summary", "")).strip()
            if status == "done":
                if summary and summary != self._last_say:
                    self._add_chip(f"✓ {summary[:160]}", "chip_ok")
                    if summary:
                        try:
                            self._show_subtitle(summary[:240])
                        except Exception:
                            pass
                elif summary:
                    self._add_chip(T("✓ concluído", "✓ done", "✓ completado"), "chip_ok")
                self._set_status(T("concluído", "done", "completado"), "ok")
            elif status == "failed":
                if summary and not self._turn_error:
                    self._add_assistant(summary, "error")
                self._set_status(T("falhou", "failed", "falló"), "error")
            else:
                self._add_chip(summary or T("parado", "stopped", "detenido"), "chip_warn")
                self._set_status(T("parado", "stopped", "detenido"), "info")
            self._last_say = ""
            if status in ("done", "failed", "stopped") and self._dive_goal_text:
                goal_txt = self._dive_goal_text[:160].replace('"', "'")
                summ = (summary or status)[:160].replace('"', "'")
                self._dive_memory.append(f'- Usuário pediu: "{goal_txt}" → {status}: {summ}')
                self._dive_memory = self._dive_memory[-6:]
            self._dive_goal_text = ""
            self._arm_followup()
            outcome = "done" if status == "done" and not self._turn_error else "cancelled" if status == "stopped" else "failed"
            self._finish_busy(outcome=outcome)

    # ------------------------------------------------------------------ hermes / opencode engines
    def _preobserve_screen(self) -> tuple[str, str] | None:
        """Capture the current screen once before launching the OpenCode engine.

        The JPEG is attached to the prompt (`opencode run -f`) together with the one-line
        observation summary, so the model can call ``bemtevi_act`` immediately instead of spending
        a full tool round trip on ``bemtevi_observe`` first. Any failure returns None and the
        engine falls back to the old prompt/flow.
        """
        # OpenCode's file attachment and prompt summary would be retained on
        # disk/in process arguments. Private sessions fetch via MCP instead.
        if bool(self.cfg.get("safety.private", False)):
            return None
        try:
            rt = getattr(self, "rt", None)
            desktop = getattr(rt, "desktop", None) if rt is not None else None
            if desktop is None:
                return None
            try:
                max_width = int(self.cfg.get("capture.max_width", 1280) or 1280)
            except Exception:
                max_width = 1280
            try:
                max_elements = int(self.cfg.get("capture.max_elements", 120) or 120)
            except Exception:
                max_elements = 120
            kw = dict(
                private=False,
                include_image=True,
                include_elements=True,
                max_width=max_width,
                max_elements=max_elements,
            )
            rebind = getattr(rt, "rebind_affinity", None)
            if callable(rebind):
                rebind("preobserve")
            observe_fn = getattr(rt, "observe", None)
            obs = observe_fn(task_active=False, **kw) if callable(observe_fn) else desktop.observe(**kw)
            image = getattr(obs, "image", None)
            if not image:
                return None
            summary = str(obs.text_summary() or "").strip()
            if not summary:
                return None
            cache = data_dir() / "cache"
            cache.mkdir(parents=True, exist_ok=True)
            path = cache / f"preobs_{uuid.uuid4().hex}.jpg"
            path.write_bytes(image)
            _prune_preobs_files(cache, keep=PREOBS_KEEP, current=path)
            return str(path), summary
        except Exception:
            return None

    def _client_model(self, kind: str) -> str:
        if kind == "codex":
            return str(self.cfg.get("popup.codex_model", "") or "gpt-6.1-terra").strip().removeprefix("openai:")
        return str(self.cfg.get("popup.claude_model", "") or "sonnet").strip().removeprefix("anthropic:")

    def _codex_effort(self):
        return "low" if getattr(self, "speed_profile", None) == "fast" else "medium"

    def _can_preobserve(self):
        return (
            self.engine == "codex" and not self.fake and getattr(getattr(self, "rt", None), "isolated", False)
            and not self.cfg.get("safety.private", False)
            and os.environ.get("BEMTEVI_CODEX_WARM", "1") == "1"
        )

    def _forget_routines(self):
        previous = getattr(self, "_conversation_routines", None)
        if previous is not None:
            self._conversation_routines = None
            previous.close()

    def _codex_launch(self, exe):
        runtime = getattr(self, "rt", None)
        server = desktop_command(self.mode, fake=bool(self.fake), private=bool(self.cfg.get("safety.private")))
        env = {"BEMTEVI_NO_AUTOSTART": "1", "BEMTEVI_NO_VOICE": "1",
               "BEMTEVI_CODEX_WARM": os.environ.get("BEMTEVI_CODEX_WARM", "1"),
               "BEMTEVI_AGENT_CURSOR": "1", "BEMTEVI_NO_POPUP": "1", "BEMTEVI_MCP_UI": "1"}
        if getattr(runtime, "isolated", False):
            selector, transport = runtime.desktop.bind.selector, runtime.desktop.transport
            server.extend(["--workspace", selector, "--workspace-input", transport])
            env.update(BEMTEVI_WORKSPACE=selector, BEMTEVI_WORKSPACE_INPUT=transport)
        if os.name == "nt" and not self.fake:
            from .core.routine_session import ENV, ConversationRoutines

            try:
                if getattr(self, "_conversation_routines", None) is None:
                    self._conversation_routines = ConversationRoutines()
                env[ENV] = self._conversation_routines.token
            except OSError:
                # The ordinary in-connection notebook remains available.
                pass
        cmd = codex_command(exe, self._client_model("codex"), server, effort=self._codex_effort())
        return cmd, env

    def _prepare_codex(self):
        """Prepare an empty thread independently of pre-observation."""
        from .core.consent import client_consent

        if self.busy or getattr(self, "_closed", False):
            return
        if (self.engine != "codex" or self.fake or not client_consent("codex")
                or os.environ.get("BEMTEVI_CODEX_WARM", "1") != "1"):
            from .codex_warm import discard_idle

            discard_idle()
            return
        if getattr(self, "rt", None) is None:
            return
        exe = find_exe("codex")
        if not exe:
            return
        try:
            cmd, env = self._codex_launch(exe)
        except ValueError:
            return
        desktop = self.rt.desktop

        def prepare():
            from .codex_warm import prewarm

            if (getattr(self, "_closed", False) or self.busy or self.engine != "codex"
                    or self.rt.desktop is not desktop or not client_consent("codex")):
                return
            try:
                current_cmd, current_env = self._codex_launch(exe)
                if cmd == current_cmd and env == current_env:
                    prewarm(cmd, env_extra=env)
            except (ValueError, AttributeError):
                pass

        threading.Thread(target=prepare, daemon=True, name="bemtevi-codex-prepare").start()

    def _start_engine(self, kind: str, text: str, *, continuation: bool = False) -> None:
        if not continuation:
            self._visual_refinement = None
            preset = self.cfg.get("safety.visual_verification")
            binding = self.cfg.get("desktop.workspace") or self.cfg.get("desktop.isolated_session_target")
            if (kind == "codex" and isinstance(preset, dict) and binding
                    and self.cfg.get("safety.require_visual_verification", False)
                    and self.mode in (Mode.REVIEW, Mode.AUTO)):
                from .core.refinement import RefinementBudget

                self._visual_refinement = (RefinementBudget(), time.monotonic(), text, preset, binding)
        self._engine_input_text = text
        mode_env: dict[str, str] = {}
        if kind == "hermes":
            exe = find_exe("hermes")
            if not exe:
                self._finish_busy()
                self._add_assistant(T("não encontrei o comando `hermes` no PATH. Instale/abra o Hermes ou use o motor Dive.", "I could not find the `hermes` command in PATH. Install/open Hermes or use the Dive engine.", "no encontré el comando `hermes` en el PATH. Instala/abre Hermes o usa el motor Dive."), "error")
                return
            try:
                self._refresh_hermes_profile()
            except Exception:
                pass
            sid = self.hermes_session
            prompt = bemtevi_mode_prompt(text) + (
                " Se o Hermes listar apenas tool_search, tool_describe e tool_call, "
                "use tool_call com uma entrada por vez em calls para acessar as ferramentas bemtevi_*."
            )
            toolsets = str(self.cfg.get("popup.hermes_toolsets", "bemtevi") or "").strip() or None
            cmd = build_hermes_command(
                exe, prompt, session_id=sid, cwd=None if sid else self.cwd, toolsets=toolsets,
            )
            parser = HermesStreamParser()
            label = "Hermes"
            run_cwd = None
        elif kind in ("codex", "claude-code"):
            label = ENGINE_LABEL[kind]
            executable = "codex" if kind == "codex" else "claude"
            exe = find_exe(executable)
            if not exe:
                self._finish_busy()
                self._add_assistant(T(
                    f"Instale {label} e faça login para usar o MCP. Para usar uma chave, selecione a API em Configurações.",
                    f"Install {label} and sign in to use MCP. For an API key, choose the API in Settings.",
                    f"Instala {label} e inicia sesión para usar MCP. Para usar una clave, elige la API en Configuración.",
                ), "error")
                return
            if not self.fake and not self.assume_yes:
                from tkinter import messagebox

                from .core.consent import client_consent

                if not client_consent(kind):
                    allow = messagebox.askyesno(
                        "bemtevi · MCP",
                        T(f"Permitir enviar seus pedidos, imagens da tela e elementos da janela para {label} via MCP?",
                          f"Allow sending your requests, screenshots and window elements to {label} via MCP?",
                          f"¿Permitir enviar solicitudes, capturas y elementos de ventana a {label} por MCP?"),
                        parent=self.root, default=messagebox.NO,
                    )
                    if not allow:
                        self._finish_busy()
                        self._set_status(T("Envio cancelado", "Sending cancelled", "Envío cancelado"))
                        return
                    client_consent(kind, grant=True)
            runtime = getattr(self, "rt", None)
            try:
                if kind == "codex":
                    if getattr(runtime, "isolated", False) and not self.fake:
                        # Validate the bound HWND, PID and monitor after the request, without capturing pixels.
                        runtime.desktop.foreground()
                    cmd, codex_env = self._codex_launch(exe)
                else:
                    server = desktop_command(self.mode, fake=bool(self.fake), private=bool(self.cfg.get("safety.private")))
                    if getattr(runtime, "isolated", False):
                        server.extend(["--workspace", runtime.desktop.bind.selector, "--workspace-input", runtime.desktop.transport])
                    cmd = claude_command(exe, self._client_model(kind), server)
            except (ValueError, RuntimeError, OSError) as exc:
                self._finish_busy()
                self._add_assistant(str(exc), "error")
                return
            parser = CodexStreamParser() if kind == "codex" else ClaudeCodeStreamParser()
            run_cwd = None
            conversation = self._client_context.setdefault(kind, ClientConversation())
            previous = conversation.prompt_context(include_active=continuation)
            if not continuation:
                conversation.begin(text)
            if kind == "codex":
                from .mcp_clients import codex_desktop_prompt

                prompt = codex_desktop_prompt(text, self.mode)
            else:
                prompt = bemtevi_mode_prompt(text) + f" Use apenas o MCP bemtevi. Modo {self.mode.value}."
            if previous:
                prompt += previous
        else:
            exe = find_exe("opencode")
            if not exe:
                self._finish_busy()
                self._add_assistant(T("não encontrei o comando `opencode` no PATH. Use o motor Dive ou o chat do OpenCode com @bemtevi.", "I could not find the `opencode` command in PATH. Use the Dive engine or the OpenCode chat with @bemtevi.", "no encontré el comando `opencode` en el PATH. Usa el motor Dive o el chat de OpenCode con @bemtevi."), "error")
                return
            prompt = bemtevi_mode_prompt(text)
            files: list[str] = []
            pure = bool(self.cfg.get("popup.opencode_pure", True))
            bemtevi_mode = False
            if bool(self.cfg.get("popup.opencode_mode_bemtevi", True)):
                try:
                    mode_env = prepare_opencode_engine(self.cfg, planner=self.planner)
                    pure = False
                    bemtevi_mode = True
                except Exception as exc:
                    self._add_chip(T(f"modo bemtevi do OpenCode indisponível ({type(exc).__name__}); usando --pure", f"OpenCode bemtevi mode unavailable ({type(exc).__name__}); using --pure", f"modo bemtevi de OpenCode no disponible ({type(exc).__name__}); usando --pure"), "chip_warn")
                    mode_env = {}
                    pure = bool(self.cfg.get("popup.opencode_pure", True))
            if bemtevi_mode and bool(self.cfg.get("popup.opencode_preobserve", True)):
                # Attach the current screen at prompt time so the first model turn can act right away
                # instead of calling bemtevi_observe first (saves a full round trip on first action).
                pre = self._preobserve_screen()
                if pre is not None:
                    obs_path, obs_text = pre
                    prompt = bemtevi_mode_prompt_with_observation(text, obs_text)
                    files = [obs_path]
            variant = str(self.cfg.get("popup.opencode_variant", "low") or "").strip() or None
            cmd = build_opencode_command(
                exe, prompt, session_id=self.oc_session, continue_last=(self.oc_continue and not self.oc_session),
                cwd=self.cwd, agent=str(self.cfg.get("popup.opencode_agent", "") or "") or None,
                pure=pure, variant=variant, files=files or None,
            )
            parser = OpenCodeStreamParser()
            label = "OpenCode"
            run_cwd = self.cwd
        self._turn_text = ""
        self._last_engine_text = ""
        self._engine_caption_ts = 0.0
        self._turn_error = False
        self._stream_open = False
        self._caption_begin()
        self._set_status(f"{self._context_summary()} — respondendo…", "working")
        run_id = uuid.uuid4().hex
        self._engine_run_id = run_id

        def on_ev(ev: dict[str, Any]) -> None:
            self.q.put(("engine_event", (kind, {**ev, "_run_id": run_id})))

        env_extra: dict[str, str] = dict(mode_env) if kind == "opencode" else {}
        env_extra["BEMTEVI_MCP_UI"] = "1"
        env_extra["BEMTEVI_NO_AUTOSTART"] = "1"
        if kind == "codex":
            env_extra.update(codex_env)
        if kind in ("hermes", "opencode") and isinstance(getattr(self, "mode", None), Mode):
            env_extra["BEMTEVI_SESSION_MODE"] = self.mode.value
        runtime = getattr(self, "rt", None)
        if getattr(runtime, "isolated", False):
            env_extra["BEMTEVI_WORKSPACE"] = runtime.desktop.bind.selector
            env_extra["BEMTEVI_WORKSPACE_INPUT"] = runtime.desktop.transport
        if kind == "opencode":
            # Keep the model context bounded during long computer-use runs: the plugin compacts old
            # tool outputs/screenshots in `experimental.chat.messages.transform` (faster steps).
            slim = self.cfg.get("popup.opencode_context_slim", True)
            env_extra.setdefault("BEMTEVI_CONTEXT_SLIM", "0" if str(slim).strip().lower() in ("0", "false", "no", "off") else "1")
            try:
                keep = max(1, int(self.cfg.get("popup.opencode_context_keep_tools", 2) or 2))
            except Exception:
                keep = 2
            try:
                old_chars = max(80, int(self.cfg.get("popup.opencode_context_old_chars", 700) or 700))
            except Exception:
                old_chars = 700
            env_extra.setdefault("BEMTEVI_CONTEXT_KEEP_TOOLS", str(keep))
            env_extra.setdefault("BEMTEVI_CONTEXT_OLD_CHARS", str(old_chars))
        if kind == "hermes" and self.hermes_home:
            env_extra["HERMES_HOME"] = self.hermes_home
        options = {}
        active = getattr(getattr(self, "_agenda", None), "active", None)
        if kind == "codex":
            if active and active.continued:
                # A unique environment value prevents reuse of a warm server
                # from a previous task; both transports pass the gate to MCP.
                env_extra["BEMTEVI_FRESH_TURN"] = uuid.uuid4().hex
            elif self._can_preobserve():
                options["initial_observe"] = True
        if kind in ("codex", "claude-code"):
            options["prompt_stdin"] = prompt
            options["require_client_consent"] = not (self.fake or self.assume_yes)
            env_extra["BEMTEVI_NO_AUTOSTART"] = "1"
        run = EngineRun(cmd, parser, cwd=run_cwd, on_event=on_ev, env_extra=env_extra or None, **options)
        self._engine_run = run
        sid_txt = ""
        if kind == "hermes" and self.hermes_session:
            sid_txt = T("sessão ", "session ", "sesión ") + self.hermes_session
        elif kind == "opencode" and self.oc_session:
            sid_txt = T("sessão ", "session ", "sesión ") + self.oc_session
        mode_txt = sid_txt or T("nova sessão", "new session", "sesión nueva")
        ctx_note = T(f"{label} · {mode_txt} · projeto {self.cwd}", f"{label} · {mode_txt} · project {self.cwd}", f"{label} · {mode_txt} · proyecto {self.cwd}")
        if kind in ("codex", "claude-code"):
            ctx_note = f"{label} · {self._client_model(kind)} · MCP"
        if kind == "hermes" and (self.hermes_profile or self.hermes_home):
            prof = self.hermes_profile or ntpath.basename(self.hermes_home.rstrip("/\\"))
            ctx_note += T(f" · perfil {prof}", f" · profile {prof}", f" · perfil {prof}")
        self._add_chip(ctx_note, "chip")
        run.start()
        self._sync_buttons()

    def _on_engine_event(self, kind: str, ev: dict[str, Any]) -> None:
        if ev.get("_run_id") and ev["_run_id"] != getattr(self, "_engine_run_id", None):
            return
        t = ev.get("type")
        if t == "progress":
            conversation = getattr(self, "_client_context", {}).get(kind)
            if conversation is not None:
                conversation.progress(str(ev.get("text", "")))
            self._set_status(str(ev.get("text", "")), "working")
        elif t == "text_delta":
            chunk = str(ev.get("text", ""))
            self._add_stream(chunk)
            self._engine_caption_stream(chunk)
        elif t == "tool":
            name = str(ev.get("name", "tool"))
            status = str(ev.get("status", ""))
            if "tool_result" not in name.lower():
                self._add_chip(f"⚙ {name} {status}".strip(), "chip")
        elif t == "result":
            sid = ev.get("session_id")
            if kind == "hermes" and sid:
                self.hermes_session = str(sid)
                self._update_drawer_header()
            txt = str(ev.get("text", ""))
            if txt.strip():
                self._last_engine_text = txt.strip()
            if kind == "hermes" and self._turn_text.strip() == "" and txt.strip():
                self._add_assistant(txt)
                self._show_subtitle(txt.strip(), ttl_s=8.0)
                self._turn_text = txt.strip()
            dur = ev.get("duration_ms")
            toks = (ev.get("tokens") or {}).get("total") if isinstance(ev.get("tokens"), dict) else None
            bits = [ENGINE_LABEL.get(kind, kind).lower()]
            if dur is not None:
                bits.append(f"{int(dur)} ms")
            if toks:
                bits.append(f"{int(toks)} tokens")
            self._add_chip(" · ".join(bits), "chip")
        elif t == "error":
            self._turn_error = True
            self._end_stream()
            msg = str(ev.get("text", T("erro", "error", "error")))[:500]
            self._add_assistant(msg, "error")
            self._set_status(T("erro do motor — veja a conversa", "engine error — see the conversation", "error del motor — mira la conversación"), "error")
            cap = getattr(self, "_caption", None)
            if cap is not None:
                try:
                    cap.say(T("erro: ", "error: ", "error: ") + msg[:140])
                except Exception:
                    pass
            low = msg.lower()
            if any(k in low for k in ("api key", "api_key", "unauthorized", "expired", "invalid key", "401")):
                self._add_chip(
                    T("dica: renove/atualize a chave do provedor no harness (ex.: OpenCode Console) ou troque de motor na barra (ex.: Hermes)", "tip: renew/update the provider key in the harness (e.g. OpenCode Console) or switch engines in the bar (e.g. Hermes)", "consejo: renueva/actualiza la clave del proveedor en el harness (p. ej. OpenCode Console) o cambia de motor en la barra (p. ej. Hermes)"),
                    "chip_warn",
                )
            elif "unexpected server error" in low:
                self._add_chip(
                    T("dica: o motor OpenCode isolado falhou; tente de novo ou troque de motor (Dive/Hermes)", "tip: the isolated OpenCode engine failed; try again or switch engines (Dive/Hermes)", "consejo: el motor OpenCode aislado falló; inténtalo de nuevo o cambia de motor (Dive/Hermes)"),
                    "chip_warn",
                )
        elif t == "exit":
            cancelled = bool(ev.get("cancelled"))
            if cancelled and not self.busy and getattr(self, "_engine_run", None) is None:
                return  # already finalized by the stop watchdog
            self._end_stream()
            sid = ev.get("session_id")
            new_sid = False
            if sid:
                if kind == "hermes":
                    new_sid = str(sid) != self.hermes_session
                    self.hermes_session = str(sid)
                elif kind == "opencode":
                    new_sid = str(sid) != self.oc_session
                    self.oc_session = str(sid)
                if new_sid:
                    self._update_drawer_header()
                    self._add_chip(T(f"sessão {sid} · {self.cwd}", f"session {sid} · {self.cwd}", f"sesión {sid} · {self.cwd}"), "chip")
            code = int(ev.get("code", 0))
            refinement = getattr(self, "_visual_refinement", None)
            if refinement is not None and kind == "codex":
                from .core.refinement import refinement_prompt

                budget, started, goal, preset, binding = refinement
                parser = getattr(getattr(self, "_engine_run", None), "parser", None)
                receipt = getattr(parser, "visual_receipt", None)
                stored = Config.load()
                current_binding = stored.get("desktop.workspace") or stored.get("desktop.isolated_session_target")
                safe = (code == 0 and not cancelled and not self._turn_error and receipt is not None and receipt.safe
                        and current_binding == binding and stored.get("safety.visual_verification") == preset
                        and stored.get("safety.require_visual_verification", False))
                status = budget.next(receipt.metrics if receipt else {}, elapsed=time.monotonic() - started, safe=safe)
                if status == "continue" and self.busy:
                    conversation = getattr(self, "_client_context", {}).get(kind)
                    if conversation is not None:
                        conversation.trace(getattr(parser, "desktop_trace", None))
                        conversation.progress(self._last_engine_text or self._turn_text)
                    self._add_chip(T("Refinando resultado visual", "Refining visual result", "Refinando resultado visual"), "chip")
                    self._engine_run = None
                    self._start_engine(kind, refinement_prompt(goal), continuation=True)
                    return
                self._visual_refinement = None
                if status != "passed" and not cancelled and code == 0 and not self._turn_error:
                    self._turn_error = True
                    self._add_chip(T("Verificação visual inconclusiva", "Visual verification incomplete", "Verificación visual incompleta"), "chip_warn")
                    self._set_status(T("verificação visual inconclusiva", "visual verification incomplete", "verificación visual incompleta"), "error")
            if cancelled:
                self._add_chip(T("parado", "stopped", "detenido"), "chip_warn")
                self._set_status(T("parado", "stopped", "detenido"), "info")
            elif code != 0 and not self._turn_error:
                tail = " | ".join(ev.get("tail") or [])[:220]
                msg = T(f"{ENGINE_LABEL[kind]} saiu com código {code}", f"{ENGINE_LABEL[kind]} exited with code {code}", f"{ENGINE_LABEL[kind]} salió con código {code}") + (f": {tail}" if tail else "")
                if kind == "opencode":
                    msg += T(" — se o CLI do OpenCode estiver com problema, use o motor Hermes ou o botão do bemtevi.", " — if the OpenCode CLI is having trouble, use the Hermes engine or the bemtevi button.", " — si el CLI de OpenCode tiene problemas, usa el motor Hermes o el botón de bemtevi.")
                self._add_assistant(msg, "error")
                self._set_status(T("falhou — veja a conversa", "failed — see the conversation", "falló — mira la conversación"), "error")
            elif kind in ("opencode", "codex", "claude-code") and not self._turn_text.strip() and not self._turn_error:
                self._add_chip(T(f"{ENGINE_LABEL[kind]} terminou sem texto de resposta", f"{ENGINE_LABEL[kind]} finished without a text reply", f"{ENGINE_LABEL[kind]} terminó sin texto de respuesta"), "chip")
            cap = getattr(self, "_caption", None)
            final_text = (self._last_engine_text or self._turn_text or "").strip()
            trace = getattr(getattr(getattr(self, "_engine_run", None), "parser", None), "desktop_trace", None)
            if trace is not None and (trace.blocked_actions or getattr(trace, "unconfirmed_results", 0) or
                    trace.last_result in ("denied, failed or requires fresh observation", "tool failed or returned no confirmed result")):
                self._agenda_blocked = True
            if trace is not None and not cancelled and any(trace.pending.values()):
                self._agenda_blocked = True
            if not cancelled and reported_failure(final_text):
                self._agenda_blocked = True
            conversation = getattr(self, "_client_context", {}).get(kind)
            if conversation is not None:
                parser = getattr(getattr(self, "_engine_run", None), "parser", None)
                conversation.trace(getattr(parser, "desktop_trace", None))
                outcome = ("cancelled or interrupted" if cancelled else "engine error or incomplete" if code or self._turn_error else
                           "turn ended with a reply" if final_text else "turn ended without a final reply")
                conversation.finish(outcome, final_text)
            if code == 0 and not cancelled and not self._turn_error:
                self._set_status(T(f"concluído · {self._context_summary()}", f"done · {self._context_summary()}", f"completado · {self._context_summary()}"), "ok")
                if cap is not None:
                    try:
                        cap.finish(final_text or None)
                    except Exception:
                        pass
                elif final_text:
                    self._show_subtitle(final_text, ttl_s=8.0)
                if final_text:
                    self._speak(final_text)
            elif cap is not None:
                try:
                    cap.finish()
                except Exception:
                    pass
            self._last_engine_text = ""
            self._engine_run = None
            self._engine_run_id = None
            self._arm_followup()
            outcome = ("cancelled" if cancelled and not self._turn_error else
                       "done" if code == 0 and final_text and not self._turn_error else "failed")
            self._finish_busy(outcome=outcome)
            if kind == "codex" and code == 0:
                self._prepare_codex()
            self._schedule_idle_status(7000)

    def _on_remote_status(self, text: str, state: str = "info") -> None:
        """Status sent by an MCP server (OpenCode/Hermes/Claude Code) bridged through RemoteHud."""
        if self.busy and not (self._is_harness_engine() and self._engine_run is not None):
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return
        self._remote_status_seq += 1
        seq = self._remote_status_seq
        if state == "confirm":
            state = "working"
        self._set_status(text or "bemtevi", state)
        self._sync_presence(state)
        if self._remote_reset_job is not None:
            try:
                self.root.after_cancel(self._remote_reset_job)
            except Exception:
                pass
            self._remote_reset_job = None
        if state in ("ok", "info", "error"):
            def _reset() -> None:
                self._remote_reset_job = None
                if seq != self._remote_status_seq:
                    return
                if self._confirm_fut is not None and not self._confirm_fut.done():
                    return
                if self.busy:
                    if self._is_harness_engine() and self._engine_run is not None:
                        self._set_status(f"{self._context_summary()} — respondendo…", "working")
                    return
                self._set_status(self._idle_hint(), "info")
                self._sync_presence()

            try:
                self._remote_reset_job = self.root.after(3800, _reset)
            except Exception:
                self._remote_reset_job = None

    def _on_takeover_event(self, paused: bool, reason: str = "") -> None:
        """Called from hook/worker threads: marshal takeover state changes to the Tk thread."""
        try:
            self.q.put(("takeover", (bool(paused), str(reason or ""))))
        except Exception:
            pass

    def _on_takeover(self, paused: bool, reason: str = "") -> None:
        if paused:
            local = getattr(self, "_local_run", None)
            if local is not None:
                local.stop()
            self._agenda_blocked = True
            agenda = getattr(self, "_agenda", None)
            if agenda is not None:
                agenda.clear_pending()
            self._add_chip(T("✋ você assumiu o controle — agente pausado (diga “continuar” ou ▶ para retomar)", "✋ you took over — agent paused (say “continue” or ▶ to resume)", "✋ tomaste el control — agente en pausa (di “continuar” o ▶ para retomar)"), "chip_warn")
            self._set_status(T("pausado — você está no controle (diga “continuar” ou ▶)", "paused — you are in control (say “continue” or ▶)", "en pausa — tienes el control (di “continuar” o ▶)"), "confirm")
        else:
            if reason == "stopped":
                return
            self._add_chip(T("▶ retomando…", "▶ resuming…", "▶ retomando…"), "chip_ok")
            self._set_status(T("retomando…", "resuming…", "retomando…"), "working")
        try:
            self._sync_buttons()
        except Exception:
            pass
        self._sync_presence()

    # ------------------------------------------------------------------ busy / buttons / stop
    def _sync_buttons(self) -> None:
        self._paint_controls()

    def _finish_busy(self, *, outcome: str = "failed") -> None:
        conversation = getattr(self, "_client_context", {}).get(getattr(self, "engine", ""))
        if conversation is not None and conversation.active is not None:
            parser = getattr(getattr(self, "_engine_run", None), "parser", None)
            conversation.trace(getattr(parser, "desktop_trace", None))
            conversation.finish("interrupted or unable to start", self._last_engine_text or self._turn_text)
        self._stopping = False
        self.busy = False
        self._active_runner = None
        self._active_task_id = None
        self._dive_run_id = None
        self._update_drawer_header()
        self._turn_text = ""
        self._sync_buttons()
        self._sync_listen_pause()
        self._sync_presence()
        agenda = getattr(self, "_agenda", None)
        if agenda is not None:
            paused = getattr(getattr(self, "rt", None), "human_paused", None)
            emergency = getattr(self, "_agenda_emergency_stop", None)
            blocked = (getattr(self, "_agenda_blocked", False) or bool(paused and paused.is_set())
                       or bool(emergency and emergency.is_set()))
            next_goal = agenda.finish("failed" if blocked else outcome)
            if next_goal is not None and not getattr(self, "_closed", False):
                self._add_chip(T("Retomando a agenda · nova observação", "Resuming agenda · fresh observation", "Retomando la agenda · nueva observación"), "chip")
                self._launch_goal(next_goal)
            elif agenda.pending:
                self._add_chip(T("Há tarefas pendentes. Diga “retome a tarefa anterior” para continuar.",
                                 "Tasks are pending. Say “resume previous task” to continue.",
                                 "Hay tareas pendientes. Di “retoma la tarea anterior” para continuar."), "chip_warn")

    def _stop_current(self, reason: str | None = None, *, preserve_agenda: bool = False) -> None:
        agenda = getattr(self, "_agenda", None)
        if agenda is not None and not preserve_agenda:
            agenda.stop()
        self._stop_epoch = getattr(self, "_stop_epoch", 0) + 1
        self._cancel_voice_utterance(stop=True)
        if getattr(self, "continuous", None) is not None:
            self.continuous.cancel_pending()
        self._stopping = bool(self.busy)
        if reason is None:
            reason = T("parado", "stopped", "detenido")
        rt = getattr(self, "rt", None)
        if rt is not None and not preserve_agenda:
            try:
                rt.clear_takeover()
            except Exception:
                pass
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(False)
        self._interrupt_speech()
        self._hide_subtitle()
        if self._listening or self._transcribing:
            self.q.put(("cancel_record", None))
        if self._active_runner is not None:
            try:
                self._active_runner.stop()
            except Exception:
                pass
        local = getattr(self, "_local_run", None)
        if local is not None:
            local.stop()
            self._set_status(T("Parando…", "Stopping…", "Deteniendo…"), "info")
            self._sync_buttons()
            return
        run = self._engine_run
        if run is not None:
            try:
                run.stop()
            except Exception:
                pass
            if self.busy:
                self._set_status("parando…", "info")
                try:
                    # Safety net: the tree kill should close stdout and emit the cancelled exit event in
                    # milliseconds; if a pipe stays open, never leave the UI stuck in "busy" after Parar.
                    self.root.after(1500, lambda r=run: self._force_stop_engine(r))
                except Exception:
                    pass
                self._sync_buttons()
        elif self.busy:
            self._set_status(reason, "info")
            if self.engine != "dive":
                self._finish_busy()

    def _force_stop_engine(self, run) -> None:
        """Watchdog after Parar: finalize the run if its exit event never arrived."""
        if self._closed or getattr(self, "_engine_run", None) is not run:
            return
        try:
            run.stop()
        except Exception:
            pass
        if not self.busy:
            return
        self._end_stream()
        self._add_chip(T("parado", "stopped", "detenido"), "chip_warn")
        self._set_status(T("parado", "stopped", "detenido"), "info")
        conversation = getattr(self, "_client_context", {}).get(getattr(self, "engine", ""))
        if conversation is not None:
            conversation.trace(getattr(getattr(run, "parser", None), "desktop_trace", None))
            conversation.finish("cancelled or interrupted", self._last_engine_text or self._turn_text)
        self._engine_run = None
        self._engine_run_id = None
        self._last_engine_text = ""
        try:
            self._arm_followup()
        except Exception:
            pass
        self._finish_busy()
        try:
            self._schedule_idle_status(7000)
        except Exception:
            pass

    def _new_chat(self) -> None:
        if self.busy:
            self._add_chip(T("pare a tarefa atual antes de iniciar uma nova conversa", "stop the current task before starting a new chat", "detén la tarea actual antes de iniciar una conversa nueva"), "chip_warn")
            return
        if getattr(self, "_settings_open", False):
            self._close_settings(restore=True)
        self.hermes_session = None
        self.oc_session = None
        self._client_context = {}
        agenda = getattr(self, "_agenda", None)
        if agenda is not None:
            agenda.stop()
        self._forget_routines()
        self._engine_input_text = ""
        self.oc_continue = False
        self.hermes_continue = False
        self._cancel_voice_utterance()
        if getattr(self, "continuous", None) is not None:
            self.continuous.cancel_pending()
        self._dive_memory = []
        self._dive_goal_text = ""
        self._clear_transcript()
        if getattr(self, "_conversation", None):
            self._conversation.set_idle(True)
        self._refresh_engine_ui()
        try:
            self.entry.focus_set()
        except Exception:
            pass

    # ------------------------------------------------------------------ confirmations (floating capsule)
    def _ensure_confirm_win(self):
        if getattr(self, "_confirm_win", None) is not None:
            return self._confirm_win
        tk = self._tk
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=WARN)
        box = tk.Frame(win, bg=BAR, padx=16, pady=14)
        box.pack(fill="both", expand=True, padx=2, pady=2)
        header = tk.Frame(box, bg=BAR)
        header.pack(fill="x")
        self._confirm_ring = tk.Canvas(header, width=32, height=32, bg=BAR, highlightthickness=0, bd=0)
        self._confirm_ring.pack(side="left", padx=(0, 8))
        heading = tk.Label(header, bg=BAR, fg=FG, font=("Segoe UI", 11, "bold"),
                           text=T("Permitir esta ação?", "Allow this action?", "¿Permitir esta acción?"))
        heading.pack(side="left")
        self._confirm_clock = tk.Label(header, bg=BAR, fg=WARN, font=("Segoe UI", 10, "bold"))
        self._confirm_clock.pack(side="right", padx=(12, 0))
        self._confirm_lbl2 = tk.Label(
            box, text="", bg=BAR, fg=FG, font=("Segoe UI", 10), justify="left", anchor="w",
            wraplength=max(260, min(460, self.root.winfo_screenwidth() - 72)),
        )
        self._confirm_lbl2.pack(fill="x", pady=(9, 16))
        controls = tk.Frame(box, bg=BAR)
        controls.pack(fill="x")

        def confirm_button(label, yes):
            bg, fg = (ACCENT, ACCENT_FG) if yes else (BAR_HOVER, FG)
            button = tk.Button(
                controls, text=label, command=lambda: self._resolve_confirm(yes), bg=bg, fg=fg,
                activebackground=mix(bg, fg, 0.1), activeforeground=fg, cursor="hand2",
                font=("Segoe UI", 9, "bold"), bd=0, relief="flat", padx=12, pady=7,
                highlightthickness=1, highlightbackground=BAR, highlightcolor=ACCENT, takefocus=1,
            )
            button.bind("<Return>", lambda _: (button.invoke(), "break")[1])
            button.pack(side="right", padx=(8, 0))

        confirm_button(T("Permitir  ·  Enter", "Allow  ·  Enter", "Permitir  ·  Enter"), True)
        confirm_button(T("Recusar  ·  Esc", "Deny  ·  Esc", "Rechazar  ·  Esc"), False)
        win.bind("<Escape>", lambda _: self._resolve_confirm(False))
        win.bind("<Enter>", lambda _: self._set_confirm_hover(True))
        win.bind("<Leave>", lambda _: self._set_confirm_hover(False))
        self._confirm_win = win
        win.withdraw()
        return win

    def _position_confirm_win(self) -> None:
        win = getattr(self, "_confirm_win", None)
        if win is None:
            return
        try:
            win.update_idletasks()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            w = min(sw - 16, max(420, win.winfo_reqwidth()))
            h = max(44, win.winfo_reqheight())
            anchor = getattr(self, "_confirm_anchor", None)
            if anchor is not None:
                from .core.annotations import _monitor_bounds_for_point, anchored_pill_position

                bounds = _monitor_bounds_for_point(int(anchor[0]), int(anchor[1]), (sw, sh))
                x, y = anchored_pill_position((int(anchor[0]), int(anchor[1])), bounds, w, h, gap=18)
            else:
                try:
                    x = self.root.winfo_x() + self.root.winfo_width() // 2 - w // 2
                    if getattr(self, "_last_mode", None) == "bar":
                        y = self.root.winfo_y() - h - 12
                    else:
                        y = self.root.winfo_y() + self.root.winfo_height() + 10
                except Exception:
                    x, y = (sw - w) // 2, 80
                x = max(8, min(x, sw - w - 8))
                y = max(8, min(y, sh - h - 8))
            win.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _render_confirm_countdown(self) -> None:
        if self._confirm_fut is None and self._confirm_ring is None:
            return
        try:
            if self._confirm_paused:
                rem_f = max(0.0, self._confirm_remaining)
                clock = T("Pausado", "Paused", "En pausa")
            else:
                rem_f = max(0.0, self._confirm_deadline - time.time())
                clock = f"{math.ceil(rem_f)} s"
            if self._confirm_lbl2 is not None:
                self._confirm_lbl2.configure(text=self._confirm_text)
                self._confirm_clock.configure(text=clock)
            cv = self._confirm_ring
            if cv is not None:
                cv.delete("all")
                cv.create_oval(5, 5, 27, 27, outline=BORDER, width=3)
                frac = max(0.0, min(1.0, rem_f / max(0.01, self._confirm_total)))
                if frac > 0:
                    cv.create_arc(
                        5, 5, 27, 27, start=90, extent=-359.9 * frac, style="arc",
                        outline=(WARN if self._confirm_paused else ACCENT), width=4,
                    )
        except Exception:
            pass

    def _set_confirm_hover(self, inside: bool) -> None:
        if self._confirm_fut is None or self._confirm_fut.done():
            return
        if inside and not self._confirm_paused:
            self._confirm_paused = True
            self._confirm_remaining = max(0.0, self._confirm_deadline - time.time())
        elif not inside and self._confirm_paused:
            self._confirm_paused = False
            self._confirm_deadline = time.time() + self._confirm_remaining
        self._render_confirm_countdown()

    def _confirm_tick(self) -> None:
        self._confirm_tick_job = None
        if self._confirm_fut is None or self._confirm_fut.done():
            return
        if not self._confirm_paused and time.time() >= self._confirm_deadline:
            self._resolve_confirm(False)
            return
        self._render_confirm_countdown()
        try:
            self._confirm_tick_job = self.root.after(150, self._confirm_tick)
        except Exception:
            self._confirm_tick_job = None

    def _begin_confirm(self, text: str, fut: Future, timeout_s: float, anchor: tuple[int, int] | None = None) -> None:
        if getattr(self, "_stopping", False):
            self._agenda_blocked = True
            if not fut.done():
                fut.set_result(False)
            return
        win = self._ensure_confirm_win()
        self._confirm_fut = fut
        self._confirm_anchor = anchor
        self._confirm_text = text
        self._confirm_paused = False
        self._confirm_total = max(0.5, float(timeout_s))
        self._confirm_remaining = float(timeout_s)
        self._confirm_deadline = time.time() + float(timeout_s)
        try:
            import winsound

            winsound.PlaySound(
                "SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
        except Exception:
            try:
                from winsound import MessageBeep

                MessageBeep(0x40)
            except Exception:
                pass
        try:
            win.deiconify()
            win.attributes("-topmost", True)
            win.lift()
            self._render_confirm_countdown()
            self._position_confirm_win()
            self._exclude_capture(win)
        except Exception:
            pass
        self._set_status(T("aguardando confirmação…", "waiting for confirmation…", "esperando confirmación…"), "confirm")
        if self._confirm_tick_job is not None:
            try:
                self.root.after_cancel(self._confirm_tick_job)
            except Exception:
                pass
            self._confirm_tick_job = None
        self._confirm_tick()

    def _resolve_confirm(self, answer: bool) -> None:
        fut = self._confirm_fut
        if not answer:
            self._agenda_blocked = True
            agenda = getattr(self, "_agenda", None)
            if agenda is not None:
                agenda.clear_pending()
        self._confirm_fut = None
        self._confirm_anchor = None
        self._confirm_paused = False
        if self._confirm_tick_job is not None:
            try:
                self.root.after_cancel(self._confirm_tick_job)
            except Exception:
                pass
            self._confirm_tick_job = None
        if self._confirm_timer is not None:
            try:
                self.root.after_cancel(self._confirm_timer)
            except Exception:
                pass
            self._confirm_timer = None
        win = getattr(self, "_confirm_win", None)
        if win is not None:
            try:
                win.withdraw()
            except Exception:
                pass
        if fut is not None and not fut.done():
            fut.set_result(bool(answer))
        self._sync_presence()

    # ------------------------------------------------------------------ voice (push-to-talk)
    def _ptt_down(self) -> None:
        if self._listening or self._transcribing:
            return
        if self._recorder is None:
            try:
                from .voice.listen import Recorder

                self._recorder = Recorder(
                    sample_rate=int(self.cfg.get("voice.sample_rate", 16000)),
                    max_seconds=float(self.cfg.get("voice.max_record_s", 30)),
                )
            except Exception as exc:
                self._set_status(T(f"microfone indisponível: {exc}", f"microphone unavailable: {exc}", f"micrófono no disponible: {exc}"), "error")
                return
        self._listening = True
        self._interrupt_speech()
        self._sync_listen_pause()
        self._show(expand=False)
        self._set_status(T("Ouvindo… solte para enviar (Esc cancela)", "Listening… release to send (Esc cancels)", "Escuchando… suelta para enviar (Esc cancela)"), "listening")
        try:
            self._paint_controls()
        except Exception:
            pass

        def _rec():
            try:
                self._recorder.start()
            except Exception as exc:
                self.q.put(("voice_error", f"microfone: {exc}"))

        threading.Thread(target=_rec, name="bemtevi-rec", daemon=True).start()

    def _ptt_up(self) -> None:
        if not self._listening:
            return
        self._listening = False
        self._transcribing = True
        self._set_status("Transcrevendo…", "working")
        try:
            self._paint_controls()
        except Exception:
            pass

        def _fin():
            try:
                audio = self._recorder.stop() if self._recorder else None
                if audio is None or len(audio) < int(0.25 * (self._recorder.sample_rate if self._recorder else 16000)):
                    self.q.put(("voice_text", ""))
                    return
                from .voice import stt as stt_mod

                text = stt_mod.transcribe(audio, self.cfg.role("stt"), str(self.cfg.get("voice.language", "pt") or "") or None, self.cfg)
                self.q.put(("voice_text", (text or "").strip()))
            except Exception as exc:
                self.q.put(("voice_error", str(exc)))

        threading.Thread(target=_fin, name="bemtevi-stt", daemon=True).start()

    def _cancel_record(self) -> None:
        self._listening = False
        self._transcribing = False
        if self._recorder is not None:
            try:
                self._recorder.cancel()
            except Exception:
                pass
        try:
            self._paint_controls()
        except Exception:
            pass
        self._set_status(T("gravação cancelada", "recording cancelled", "grabación cancelada"), "info")
        self._sync_listen_pause()
        self._refresh_engine_ui()

    # ------------------------------------------------------------------ control server
    def _start_control_server(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", 0))
            srv.listen(32)
            srv.settimeout(0.5)
        except Exception:
            return
        self._ctl_server = srv
        port = srv.getsockname()[1]
        try:
            _state_file().write_text(json.dumps({"pid": os.getpid(), "port": port, "token": self._token}), encoding="utf-8")
        except Exception:
            pass

        def _decode(token: str) -> Any:
            pad = "=" * (-len(token) % 4)
            return json.loads(base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8"))

        def _handle(conn: socket.socket) -> None:
            try:
                conn.settimeout(2.0)
                buf = b""
                while not buf.endswith(b"\n") and len(buf) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                line = buf.decode("utf-8", "replace").strip()
                tok, _, raw_cmd = line.partition(" ")
                raw_cmd = raw_cmd.strip()
                verb, _, arg = raw_cmd.partition(" ")
                verb = verb.lower().strip()
                if tok != self._token:
                    conn.sendall(b"err token\n")
                    return
                if verb in ("show", "reveal", "toggle", "hide", "quit", "expand", "settings"):
                    self.q.put(("ctl", verb))
                    conn.sendall(b"ok\n")
                elif verb in ("mini", "bar"):
                    self.q.put(("ctl_mini", verb == "mini"))
                    conn.sendall(b"ok\n")
                elif verb == "speed":
                    want = arg.strip().lower()
                    if not want:
                        conn.sendall(f"ok {self.speed_profile}\n".encode())
                    elif want in (
                        "fast", "normal", "slow", "rapido", "rápido", "medio", "médio", "medium", "lento", "devagar",
                        "1", "2", "3",
                    ):
                        self.q.put(("ctl_speed", speed_mod.normalize(want)))
                        conn.sendall(b"ok\n")
                    else:
                        conn.sendall(b"err speed\n")
                elif verb == "ask":
                    self.q.put(("ctl_ask", arg))
                    conn.sendall(b"ok\n")
                elif verb == "draft":
                    try:
                        draft = _decode(arg)
                        if not isinstance(draft, str) or not draft.strip() or len(draft) > 6000 or "\x00" in draft:
                            raise ValueError("invalid draft")
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    accepted = Future()
                    self.q.put(("ctl_draft", (draft, accepted)))
                    try:
                        reply = accepted.result(timeout=2.0)
                    except TimeoutError:
                        accepted.cancel()
                        reply = "err timeout"
                    conn.sendall((reply + "\n").encode())
                elif verb == "open":
                    try:
                        pad = "=" * (-len(arg) % 4)
                        payload = json.loads(base64.urlsafe_b64decode((arg + pad).encode("ascii")).decode("utf-8"))
                        if not isinstance(payload, dict):
                            raise ValueError(T("payload inválido", "invalid payload", "payload inválido"))
                    except Exception as exc:
                        conn.sendall(f"err payload ({type(exc).__name__})\n".encode())
                        return
                    self.q.put(("ctl_open", payload))
                    conn.sendall(b"ok\n")
                elif verb == "stop_epoch":
                    conn.sendall(f"ok epoch={os.getpid()}-{getattr(self, '_stop_epoch', 0)}\n".encode())
                elif verb == "status":
                    phase = self._panel_phase()
                    active = self.busy or phase in ("running", "listening", "transcribing", "confirming", "paused", "stopping")
                    conn.sendall(
                        f"ok pid={os.getpid()} engine={self.engine} busy={active} "
                        f"expanded={int(bool(self.expanded))} mini={int(bool(self.mini))} speed={self.speed_profile} "
                        f"target={self._panel_target()} phase={phase} "
                        f"mode={self.mode.value} cwd={self.cwd} hermes_home={self.hermes_home} "
                        f"hermes_profile={self.hermes_profile}\n".encode()
                    )
                elif verb in ("new", "stop"):
                    acknowledged = Future()
                    self.q.put(("ctl_session", (verb, acknowledged)))
                    try:
                        reply = acknowledged.result(timeout=1.5)
                    except TimeoutError:
                        acknowledged.cancel()
                        reply = "err timeout"
                    conn.sendall((reply + "\n").encode())
                elif verb == "transcript":
                    fut: Future = Future()
                    self.q.put(("ctl_transcript", fut))
                    try:
                        txt = fut.result(timeout=1.5)
                    except Exception:
                        txt = ""
                    conn.sendall(("ok " + json.dumps(txt[:6000], ensure_ascii=False) + "\n").encode())
                elif verb == "hud_status" and arg:
                    try:
                        payload = _decode(arg)
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    self.q.put(("remote_status", (str(payload.get("text", ""))[:160], str(payload.get("state", "info")))))
                    conn.sendall(b"ok\n")
                elif verb == "hud_annotate" and arg:
                    try:
                        payload = _decode(arg)
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    items = payload.get("items") if isinstance(payload.get("items"), list) else []
                    self.q.put(("remote_annotate", (items, float(payload.get("ttl_s", 2.5) or 2.5))))
                    conn.sendall(b"ok\n")
                elif verb == "hud_log" and arg:
                    try:
                        payload = _decode(arg)
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    self.q.put(("remote_log", (str(payload.get("text", ""))[:300], str(payload.get("kind", "chip")))))
                    conn.sendall(b"ok\n")
                elif verb == "hud_say" and arg:
                    try:
                        payload = _decode(arg)
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    self.q.put(("remote_say", (str(payload.get("text", ""))[:500], float(payload.get("ttl_s", 6.0) or 6.0))))
                    conn.sendall(b"ok\n")
                elif verb == "hud_confirm" and arg:
                    try:
                        payload = _decode(arg)
                    except Exception:
                        conn.sendall(b"err payload\n")
                        return
                    timeout_s = float(payload.get("timeout_s", 45) or 45)
                    anchor = payload.get("anchor")
                    anchor_t = (
                        (int(anchor[0]), int(anchor[1]))
                        if isinstance(anchor, (list, tuple)) and len(anchor) == 2
                        else None
                    )
                    conn.settimeout(timeout_s + 12.0)
                    answer = self.ask_confirm(str(payload.get("text", ""))[:160], timeout_s=timeout_s, anchor=anchor_t)
                    conn.sendall(b"ok 1\n" if answer else b"ok 0\n")
                else:
                    conn.sendall(b"err unknown\n")
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        def _loop():
            while not self._closed:
                try:
                    conn, _addr = srv.accept()
                except TimeoutError:
                    continue
                except Exception:
                    break
                threading.Thread(target=_handle, args=(conn,), name="bemtevi-popup-ctl-conn", daemon=True).start()

        threading.Thread(target=_loop, name="bemtevi-popup-ctl", daemon=True).start()

    # ------------------------------------------------------------------ event pump
    @staticmethod
    def _delta_engine(item):
        kind, payload = item
        if (kind == "engine_event" and isinstance(payload, tuple) and len(payload) == 2
                and isinstance(payload[1], dict) and payload[1].get("type") == "text_delta"):
            return payload[0], payload[1].get("_run_id")
        return None

    def _pump(self) -> None:
        if self._closed:
            return
        pending = getattr(self, "_pending_events", None)
        if pending is None:
            pending = self._pending_events = deque()
        deadline = time.perf_counter() + 0.008
        handled = 0
        try:
            # Retain FIFO order across slices, even when a callback takes longer
            # than the budget. A later event never overtakes an older one.
            while len(pending) < 64:
                try:
                    pending.append(self.q.get_nowait())
                except queue.Empty:
                    break
            while pending and not self._closed and handled < 24:
                if handled and time.perf_counter() >= deadline:
                    break
                item = pending.popleft()
                kind, payload = item
                engine = self._delta_engine(item)
                if engine is not None:
                    parts = [str(payload[1].get("text") or "")]
                    while pending and self._delta_engine(pending[0]) == engine:
                        parts.append(str(pending.popleft()[1][1].get("text") or ""))
                    if len(parts) > 1:
                        payload = (payload[0], {**payload[1], "text": "".join(parts)})
                try:
                    self._handle(kind, payload)
                except Exception as exc:  # keep UI alive on a single bad event
                    try:
                        self._add_chip(T(f"erro interno do popup: {exc}", f"internal popup error: {exc}", f"error interno del popup: {exc}"), "chip_err")
                    except Exception:
                        pass
                handled += 1
        except Exception as exc:
            try:
                self._add_assistant(T(f"erro interno do popup: {exc}", f"internal popup error: {exc}", f"error interno del popup: {exc}"), "error")
            except Exception:
                pass
        if not self._closed:
            try:
                # Yield to Tk's mouse, keyboard and paint events between slices.
                delay = 1 if pending or not self.q.empty() else 16 if (
                    self.busy or self._listening or self._transcribing
                ) else 32
                self.root.after(delay, self._pump)
            except Exception:
                pass

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "hud_status":
            text, state = payload
            self._set_status(text, state)
        elif kind == "hud_confirm":
            text, fut, timeout_s = payload[:3]
            anchor = payload[3] if len(payload) > 3 else None
            self._begin_confirm(text, fut, timeout_s, anchor)
        elif kind == "hud_resolve":
            self._resolve_confirm(bool(payload))
        elif kind == "hud_annotate":
            items, ttl_s = payload
            self._apply_annotate(items, ttl_s)
        elif kind == "dive_event":
            self._on_dive_event(payload)
        elif kind == "engine_event":
            eng, ev = payload
            self._on_engine_event(eng, ev)
        elif kind == "local_action":
            self._on_local_action(*payload)
        elif kind == "takeover":
            self._on_takeover(*payload)
        elif kind == "listen_toggle":
            self._on_listen_hotkey()
        elif kind == "tray_console":
            self._spawn_cli('console')
        elif kind == "tray_settings":
            self._open_settings()
        elif kind == "tray_onboard":
            self._spawn_cli('onboard')
        elif kind == "tray_stop":
            self._cancel_record()
            self._stop_current(T("Parado (tray)", "Stopped (tray)", "Detenido (bandeja)"))
        elif kind == "remote_status":
            self._on_remote_status(payload[0], payload[1])
        elif kind == "remote_annotate":
            self._apply_annotate(payload[0], payload[1])
        elif kind == "remote_log":
            text, tag = payload
            if tag not in ("chip", "chip_ok", "chip_warn", "chip_err"):
                tag = "chip"
            self._add_chip(str(text), tag)
        elif kind == "remote_say":
            text, ttl = payload
            if text:
                self._show_subtitle(str(text), ttl_s=float(ttl or 6.0))
                self._speak(str(text))
        elif kind == "ptt_down":
            self._ptt_down()
        elif kind == "ptt_up":
            self._ptt_up()
        elif kind == "cancel_record":
            self._cancel_record()
        elif kind == "voice_error":
            self._listening = False
            self._transcribing = False
            try:
                self._paint_controls()
            except Exception:
                pass
            self._set_status(str(payload)[:120], "error")
            self._add_assistant(T(f"voz: {payload}", f"voice: {payload}", f"voz: {payload}"), "error")
            self._sync_listen_pause()
        elif kind in ("speech_start", "continuous_text", "continuous_partial_text", "continuous_error"):
            if isinstance(payload, tuple):
                generation, payload = payload
                if self.continuous is None or not self.continuous.generation_is_current(generation):
                    return
            if kind == "speech_start":
                self._begin_voice_utterance()
                if self._interrupt_speech():
                    self._arm_followup()
                    self._voice_addressed = True
                    self._set_status(T("Ouvindo… (interrompeu a fala)", "Listening… (interrupted speech)", "Escuchando… (interrumpió el habla)"), "listening")
                else:
                    self._set_status(T("Ouvindo…", "Listening…", "Escuchando…"), "listening")
            elif kind == "continuous_text":
                self._on_continuous_text(str(payload or ""))
            elif kind == "continuous_partial_text":
                self._on_continuous_partial(str(payload or ""))
            else:
                self._cancel_voice_utterance()
                self._hide_subtitle()
                self._set_status(str(payload)[:120], "error")
        elif kind == "voice_text":
            self._transcribing = False
            try:
                self._paint_controls()
            except Exception:
                pass
            text = str(payload or "").strip()
            self._sync_listen_pause()
            if not text:
                self._set_status(T("não entendi — tente de novo", "I did not catch that — try again", "no entendí — inténtalo de nuevo"), "error")
                return
            self._set_status(f'🎤 "{text[:70]}"', "info")
            self._send(text, allow_local=True)
        elif kind == "ctl_session":
            action, acknowledged = payload
            if acknowledged.set_running_or_notify_cancel():
                try:
                    active = self.busy or self._listening or self._transcribing or self.confirm_pending() or getattr(self, "_status_state", "") == "working"
                    if action == "stop" and active:
                        self._stop_current(T("Parada solicitada", "Stop requested", "Parada solicitada"))
                        acknowledged.set_result("ok")
                    elif action == "new" and not active:
                        self._new_chat()
                        self._show(expand=True)
                        acknowledged.set_result("ok")
                    else:
                        acknowledged.set_result("err busy" if active else "err idle")
                except Exception:
                    acknowledged.set_result("err session")
        elif kind == "ctl_draft":
            draft, accepted = payload
            if accepted.set_running_or_notify_cancel():
                try:
                    accepted.set_result(self._accept_draft(draft))
                except Exception:
                    accepted.set_result("err draft")
        elif kind == "ctl_ask":
            text = str(payload or "").strip()
            if text:
                self._show(expand=False, focus=False)
                self._send(text, allow_local=True)
        elif kind == "ctl_open":
            try:
                self._apply_open_context(dict(payload or {}))
            except Exception as exc:
                try:
                    self._set_status(T(f"bemtevi: falha ao abrir contexto ({exc})", f"bemtevi: failed to open context ({exc})", f"bemtevi: fallo al abrir el contexto ({exc})"), "error")
                except Exception:
                    pass
        elif kind == "ctl_mini":
            try:
                self._set_mini(bool(payload))
            except Exception:
                pass
        elif kind == "ctl_speed":
            try:
                self._set_speed_profile(str(payload))
            except Exception:
                pass
        elif kind == "new_chat":
            self._new_chat()
        elif kind == "ctl_transcript":
            try:
                payload.set_result(self.text.get("1.0", "end"))
            except Exception:
                pass
        elif kind == "ctl":
            if payload == "show":
                self._show(expand=False, focus=True)
            elif payload == "expand":
                self._show(expand=True, focus=True)
            elif payload == "settings":
                self._open_settings()
            elif payload == "reveal":
                self._show(expand=False, focus=False, activate=False)
            elif payload == "hide":
                self._hide()
            elif payload == "toggle":
                self._toggle_key()
            elif payload == "quit":
                self._quit()
        elif kind == "toggle":
            self._toggle_key()
        elif kind == "kill":
            self._stop_current(T("Parado (Esc×2)", "Stopped (Esc×2)", "Detenido (Esc×2)"))
            self._cancel_record()

    def _toggle_key(self) -> None:
        try:
            if not self.root.winfo_viewable():
                self._show(expand=False)
            else:
                self._hide()
        except Exception:
            pass

    def _hook_kill(self) -> None:
        emergency = getattr(self, "_agenda_emergency_stop", None)
        if emergency is not None:
            emergency.set()
        local = getattr(self, "_local_run", None)
        if local is not None:
            local.stop()
        self.q.put(("kill", None))

    # ------------------------------------------------------------------ annotations (AnnotationLayer)
    def _clear_annotations(self) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is not None:
            layer.clear()

    def _pinned_annotations_enabled(self) -> bool:
        try:
            return str(self.cfg.get("overlay.annotations", "off") or "off").strip().lower() in (
                "on", "1", "true", "yes", "always",
            )
        except Exception:
            return False

    def _apply_annotate(self, items: list[dict[str, Any]], ttl_s: float) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is None:
            return
        if not self._pinned_annotations_enabled():
            keep: list[dict[str, Any]] = []
            texts: list[str] = []
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                k = str(it.get("kind") or "")
                if k == "callout":
                    t = str(it.get("text") or "").strip()
                    if t:
                        texts.append(t)
                if k in ("callout", "point", "rect"):
                    continue  # no pinned observation markers on screen
                keep.append(it)
            for t in texts:
                try:
                    self._show_subtitle(t)
                except Exception:
                    pass
            items = keep
            if not items:
                return
        layer.show(items, ttl_s)

    # ------------------------------------------------------------------ TTS / subtitle / continuous listening
    def _toggle_speak(self) -> None:
        self.speak_enabled = not self.speak_enabled
        self._sync_buttons()
        self._set_status(
            T("Respostas em voz alta", "Read replies aloud", "Respuestas en voz alta") if self.speak_enabled
            else T("Respostas silenciadas", "Replies muted", "Respuestas silenciadas")
        )

    def _speak(self, text: str) -> None:
        if not self.speak_enabled or not text:
            return
        t = str(text).strip()
        if not t:
            return
        try:
            from .voice.tts import estimate_duration, speak

            speak(t[:300], str(self.cfg.get("voice.tts_voice", "") or ""))
            dur = estimate_duration(t)
            self._speaking_until = time.time() + dur
            self._apply_listen_threshold()
            self.root.after(int(dur * 1000) + 150, self._after_speech_timer)
        except Exception:
            pass

    def _after_speech_timer(self) -> None:
        if time.time() >= self._speaking_until:
            self._speaking_until = 0.0
            self._apply_listen_threshold()

    def _interrupt_speech(self) -> bool:
        """Stop TTS immediately (barge-in). Returns True if the agent was speaking."""
        was = time.time() < getattr(self, "_speaking_until", 0.0)
        try:
            from .voice.tts import stop_speaking

            stop_speaking()
        except Exception:
            pass
        self._speaking_until = 0.0
        self._apply_listen_threshold()
        return was

    def _position_subtitle(self) -> None:
        win = getattr(self, "_subtitle_win", None)
        if win is None:
            return
        try:
            win.update_idletasks()
            w = int(getattr(self, "_subtitle_w", 440))
            h = int(getattr(self, "_subtitle_h", 44))
            try:
                cx = self.root.winfo_x() + self.root.winfo_width() // 2
                if getattr(self, "_last_mode", None) == "bar":
                    y = self.root.winfo_y() - h - 10
                else:
                    y = self.root.winfo_y() + self.root.winfo_height() + 8
            except Exception:
                cx, y = self.root.winfo_screenwidth() // 2, 70
            sw = self.root.winfo_screenwidth()
            x = max(8, min(cx - w // 2, sw - w - 8))
            win.geometry(f"{w}x{h}+{x}+{max(8, y)}")
        except Exception:
            pass

    def _hide_subtitle(self) -> None:
        cap = getattr(self, "_caption", None)
        if cap is not None:
            try:
                cap.fade_out()
            except Exception:
                pass
            return
        self._subtitle_job = None
        if getattr(self, "_subtitle_win", None) is not None:
            try:
                self._subtitle_win.withdraw()
            except Exception:
                pass

    def _show_subtitle(self, text: str, ttl_s: float = 5.0) -> None:
        """On-screen response caption (Skydive-style typewriter bubble; legacy capsule fallback)."""
        cap = getattr(self, "_caption", None)
        if cap is not None:
            try:
                cap.say(str(text or ""))
                return
            except Exception:
                pass
        t = " ".join(str(text or "").split())
        if not t:
            return
        if len(t) > 150:
            t = t[:147].rstrip() + "…"
        try:
            if not self.root.winfo_viewable():
                return
            tk = self._tk
            if getattr(self, "_subtitle_win", None) is None:
                win = tk.Toplevel(self.root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                try:
                    win.attributes("-transparentcolor", _KEY)
                except Exception:
                    pass
                win.configure(bg=_KEY)
                cv = tk.Canvas(win, bg=_KEY, highlightthickness=0, bd=0)
                cv.pack(fill="both", expand=True)
                self._subtitle_win = win
                self._subtitle_cv = cv
            win, cv = self._subtitle_win, self._subtitle_cv
            cv.delete("all")
            from tkinter import font as tkfont

            f = tkfont.Font(family="Segoe UI", size=10, weight="bold")
            tid = cv.create_text(16, 10, text=t, font=f, width=420, anchor="nw", fill="#f3f5fa")
            bx = cv.bbox(tid) or (0, 0, 200, 20)
            tw, th = bx[2] - bx[0], bx[3] - bx[1]
            w, h = tw + 32, th + 20
            self._subtitle_w, self._subtitle_h = w, h
            pts = [14, 0, w - 14, 0, w, 0, w, 14, w, h - 14, w, h, w - 14, h, 14, h, 0, h, 0, h - 14, 0, 14, 0, 0]
            cv.create_polygon(pts, smooth=True, splinesteps=24, fill="#12151c", outline="#3a4358")
            cv.create_text(16, 10, text=t, font=f, width=420, anchor="nw", fill="#f3f5fa")
            win.deiconify()
            win.attributes("-topmost", True)
            win.lift()
            self._position_subtitle()
            self._exclude_capture(win)
            if self._subtitle_job is not None:
                try:
                    self.root.after_cancel(self._subtitle_job)
                except Exception:
                    pass
            if ttl_s and ttl_s > 0:
                self._subtitle_job = self.root.after(int(ttl_s * 1000), self._hide_subtitle)
            else:
                self._subtitle_job = None
        except Exception:
            pass

    def _toggle_listen(self) -> None:
        if self.continuous is None:
            self.listen_enabled = True
            self._start_continuous()
            if self.continuous is None:
                self._set_status(T("Confira o microfone e o extra [voice]", "Check your mic and [voice] extra",
                                   "Revisa el micrófono y el extra [voice]"), "error")
            return
        self.listen_enabled = not self.listen_enabled
        self._refresh_engine_ui()
        self._sync_listen_pause()
        self._set_status(self._idle_hint() if self.listen_enabled else T(
            "Escuta pausada", "Listening paused", "Escucha en pausa",
        ))

    def _apply_listen_threshold(self) -> None:
        """Raise the RMS gate while the agent speaks so only a clear voice (barge-in) triggers it."""
        if self.continuous is None:
            return
        base = float(self.cfg.get("voice.speech_rms", 0.014) or 0.014)
        barge = float(self.cfg.get("voice.barge_in_rms", 0.035) or 0.035)
        speaking = time.time() < getattr(self, "_speaking_until", 0.0)
        try:
            self.continuous.set_threshold(barge if (speaking and bool(self.cfg.get("voice.barge_in", True))) else base)
        except Exception:
            pass

    def _sync_listen_pause(self) -> None:
        if self.continuous is None:
            return
        paused = (not self.listen_enabled) or self._listening or self._transcribing
        if paused:
            self._cancel_voice_utterance()
        try:
            self.continuous.set_paused(bool(paused))
        except Exception:
            pass
        self._apply_listen_threshold()
        self._sync_presence()

    def _arm_followup(self) -> None:
        try:
            self._followup_until = time.time() + float(self.cfg.get("voice.followup_s", 8) or 8)
        except Exception:
            self._followup_until = time.time() + 8

    def _start_continuous(self) -> None:
        if not self.listen_enabled:
            return
        from .voice.stt import parse_stt_role

        locally_transcribed = parse_stt_role(self.cfg.role("stt"))[0] == "local"
        cfg = SegmenterConfig(
            sample_rate=int(self.cfg.get("voice.sample_rate", 16000)),
            speech_rms=float(self.cfg.get("voice.speech_rms", 0.014)),
            partial_interval_s=0.65 if locally_transcribed else 0,
        )
        try:
            self.continuous = ContinuousListener(
                sample_rate=cfg.sample_rate,
                cfg=cfg,
                on_utterance=lambda audio: self._continuous_utterance(audio),
                on_partial=lambda audio: self._continuous_partial(audio),
                on_speech_start=lambda: self._queue_voice_event("speech_start", None),
                on_error=lambda m: self._queue_voice_event("continuous_error", m),
            )
            self.continuous.start()
            self._sync_listen_pause()
            self._voice_unavailable = False
        except Exception:
            self.continuous = None
            self.listen_enabled = False
            self._voice_unavailable = True
        self._paint_controls()
        self._set_status(self._idle_hint(), "info")

    def _stt_text(self, audio) -> str:
        from .voice import stt as stt_mod

        with self._stt_lock:
            lang = str(self.cfg.get("voice.language", "pt") or "") or None
            return stt_mod.transcribe(audio, self.cfg.role("stt"), lang, self.cfg).strip()

    def _queue_voice_event(self, kind: str, value: Any) -> None:
        listener = self.continuous
        if listener is None:
            return
        generation = listener.event_generation()
        if generation is not None:
            self.q.put((kind, (generation, value)))

    def _continuous_utterance(self, audio) -> None:
        try:
            text = self._stt_text(audio)
        except Exception as exc:
            self._queue_voice_event("continuous_error", str(exc))
            return
        # Even an empty final closes any provisional request.
        self._queue_voice_event("continuous_text", text)

    def _continuous_partial(self, audio) -> None:
        from .voice.stt import parse_stt_role

        if parse_stt_role(self.cfg.role("stt"))[0] != "local":
            return
        try:
            text = self._stt_text(audio)
        except Exception:
            return
        if text:
            self._queue_voice_event("continuous_partial_text", text)

    def _cancel_voice_utterance(self, *, stop: bool = False) -> None:
        steerer = getattr(self, "_voice_steerer", None)
        runner = getattr(self, "_voice_runner", None)
        self._voice_runner = None
        self._voice_provisional = False
        if steerer is not None:
            steerer.cancel()
            if runner is not None:
                if stop:
                    runner.stop()
                runner.cancel_voice(steerer.utterance_id)

    def _begin_voice_utterance(self) -> None:
        self._cancel_voice_utterance()
        self._voice_steerer.start()
        self._voice_addressed = bool((self.busy and not getattr(self, "_stopping", False))
                                     or time.time() < self._followup_until)
        self._voice_confirmation = self._confirm_fut if self.confirm_pending() else None

    def _voice_control(self, revision: SpeechRevision) -> bool:
        if revision.intent == "stop":
            self._stop_current(T("Parado (voz)", "Stopped (voice)", "Detenido (voz)"))
            return True
        if revision.intent == "hold":
            if self.confirm_pending():
                self._resolve_confirm(False)
            elif self._voice_provisional:
                self._cancel_voice_utterance()
            elif self.busy:
                if self.engine == "dive" and self.rt is not None:
                    self.rt.request_takeover("voice_hold")
                else:
                    self._stop_current(T("Pausado (voz)", "Paused (voice)", "Pausado (voz)"))
            return True
        return False

    def _on_continuous_text(self, text: str) -> None:
        text = (text or "").strip()
        if not self._voice_steerer.active:
            return
        has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
        command = rest if has_wake else text
        revision = self._voice_steerer.update(command, final=True)
        self._hide_subtitle()
        try:
            if revision is not None and self._voice_control(revision):
                return
            if self.confirm_pending():
                from .voice.intents import confirm_intent

                # A response must belong to a confirmation that was present when speech began.
                if self._confirm_fut is self._voice_confirmation and revision is not None:
                    intent = confirm_intent(command)
                    if intent is not None:
                        self._resolve_confirm(intent)
                return
            if self._voice_confirmation is not None or getattr(self, "_stopping", False):
                return
            if has_wake and not command:
                self._arm_followup()
                self._set_status("pode falar…", "listening")
                self._show_subtitle('Pode falar… ("oi bemtevi" ativado)', ttl_s=2.5)
                return
            if revision is None or not (has_wake or self._voice_addressed):
                return
            self._followup_until = 0.0
            if self._voice_provisional and self._voice_runner is not None:
                if self._voice_runner.steer_voice(revision):
                    self._agenda.start(Goal(revision.text))
                    self._add_user(revision.text)
                    self._dive_goal_text = revision.text
                    self._voice_runner = None
                    return
            # The agenda receives just the full instruction. Existing work remains
            # gated during routing, so a correction can never release an old batch.
            if self.busy:
                self._send(revision.text)
            else:
                self._send(revision.text, allow_local=True)
        finally:
            self._cancel_voice_utterance()

    def _on_continuous_partial(self, text: str) -> None:
        text = (text or "").strip()
        if not text or not self._voice_steerer.active:
            return
        has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
        command = rest if has_wake else text
        control = speech_intent(command) in ("stop", "hold")
        if not (has_wake or self._voice_addressed or control):
            return
        if control:
            revision = self._voice_steerer.update(command)
            if revision is not None:
                self._voice_control(revision)
            return
        if self.confirm_pending() or self._voice_confirmation is not None:
            return
        tail = text if len(text) <= 110 else "…" + text[-108:]
        self._show_subtitle("🎤 " + tail, ttl_s=0)
        if not bool(self.cfg.get("voice.early_start", True)):
            return
        if self.rt is None or self.rt.human_paused.is_set() or getattr(self, "_stopping", False):
            return
        revision = self._voice_steerer.update(command)
        if revision is None:
            return
        if self._voice_runner is not None:
            self._voice_runner.steer_voice(revision)
        elif self.busy and self.engine == "dive" and revision.intent != "append":
            runner = self._active_runner
            if runner is not None and runner.steer_voice(revision):
                self._voice_runner = runner
        elif not self.busy and self.engine == "dive" and revision.intent == "request":
            # Leave direct commands for the local router once speech is final.
            if classify_local(revision.text) is not None or self._agenda.pending:
                return
            self.busy = True
            self._turn_text = ""
            self._turn_error = False
            self._stream_open = False
            self._start_dive(revision.text, voice_revision=revision)
            if self.busy and self._active_runner is not None:
                self._voice_runner = self._active_runner
                self._voice_provisional = True
                self._add_chip(T("Preparando pedido enquanto você fala", "Preparing request while you speak", "Preparando solicitud mientras hablas"), "chip")
        elif not self.busy and self.engine == "codex":
            self._prepare_codex()

    # ------------------------------------------------------------------ lifecycle
    def _quit(self) -> None:
        if self.busy:
            self._stop_current(T("encerrando…", "closing…", "cerrando…"))
        self._closed = True
        from .codex_warm import close as close_codex

        close_codex()
        self._forget_routines()
        icon = getattr(self, '_tray_icon', None)
        self._tray_icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        for job_attr in ('_orb_job', '_remote_reset_job', '_mini_orb_job'):
            job = getattr(self, job_attr, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, job_attr, None)
        if self.continuous is not None:
            try:
                self.continuous.stop()
            except Exception:
                pass
            self.continuous = None
        self._save_position()
        self._clear_annotations()
        self._hide_subtitle()
        for attr in ("_caption", "_presence"):
            obj = getattr(self, attr, None)
            if obj is not None:
                try:
                    obj.destroy()
                except Exception:
                    pass
                setattr(self, attr, None)
        try:
            self._resolve_confirm(False)
        except Exception:
            pass
        try:
            if self._ctl_server is not None:
                self._ctl_server.close()
            _state_file().unlink(missing_ok=True)
        except Exception:
            pass
        self._release_single_instance()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def _acquire_single_instance(self) -> bool:
        """Windows named mutex keyed by data_dir: prevents duplicate popup processes on a startup race."""
        if not IS_WINDOWS:
            return True
        try:
            import ctypes
            import hashlib

            name = "Local\\bemtevi-popup-" + hashlib.sha1(str(data_dir()).encode("utf-8")).hexdigest()[:16]
            handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
            err = ctypes.windll.kernel32.GetLastError()
            if not handle:
                return True
            if err == 183:  # ERROR_ALREADY_EXISTS
                ctypes.windll.kernel32.CloseHandle(handle)
                return False
            self._single_mutex = handle
            return True
        except Exception:
            return True

    def _release_single_instance(self) -> None:
        handle = getattr(self, "_single_mutex", None)
        self._single_mutex = None
        if handle and IS_WINDOWS:
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass

    def run(self) -> int:
        if not self._acquire_single_instance():
            # Another instance won the startup race: give it a moment to publish its control port, then show it.
            for _ in range(30):
                ok, _reply = popup_control("show", timeout=0.3)
                if ok:
                    return 0
                time.sleep(0.15)
            popup_control("reveal", timeout=0.5)
            return 0
        ok_existing, _reply = popup_control("status", timeout=0.5)
        if ok_existing:
            popup_control("show")
            self._release_single_instance()
            return 0
        self._setup_tk()
        # Runtime wires desktop + monitor; this popup is the HUD (confirmations show inline).
        self.rt = Runtime(
            self.cfg, hud=self, fake=self.fake, headless=False, no_hooks=self.no_hooks, assume_yes=self.assume_yes,
            background=self.background_override,
        )
        try:
            self.rt.takeover_listeners.append(self._on_takeover_event)
        except Exception:
            pass
        mon = self.rt.monitor
        self.monitor = mon
        try:
            mon.on_ptt_down = lambda: self.q.put(("ptt_down", None))
            mon.on_ptt_up = lambda: self.q.put(("ptt_up", None))
            mon.on_toggle = lambda: self.q.put(("toggle", None))
            mon.on_listen_toggle = lambda: self.q.put(("listen_toggle", None))
            mon.on_kill = self._hook_kill
        except Exception:
            pass
        self.rt.start()
        self._start_control_server()
        self._prepare_codex()
        self._start_tray()
        self._refresh_engine_ui()
        self._start_continuous()
        self._show(expand=False, focus=False, activate=not self.no_activate)
        if self.initial_ask:
            self.root.after(500, lambda: self.q.put(("ctl_ask", self.initial_ask)))
        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        self.root.after(50, self._pump)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self._closed = True
            try:
                _state_file().unlink(missing_ok=True)
            except Exception:
                pass
            try:
                self.rt.stop()
            except Exception:
                pass
        return 0


# Signature check: Runtime's HUD expects BaseHUD methods; PopupChat implements them.
assert issubclass(PopupChat, BaseHUD)
