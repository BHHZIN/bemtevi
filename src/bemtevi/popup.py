"""bemtevi popup — the floating, always-on-top chat (Dive Bar) that turns the agent into an on-screen copilot.

Engines:
  dive     — bemtevi's own Dive loop (planner + decider + streaming line commands)
  hermes   — Hermes Agent CLI in stream-json mode (new session, then --resume)
  opencode — OpenCode CLI `run --format json` (new session, then --session)

Run `bemtevi popup` to open it. `bemtevi popup --show` signals a running instance (or spawns one).
"""

from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from .config import Config, data_dir
from .core.overlay import BaseHUD
from .core.policy import mode_from_str
from .core.types import Mode
from .core.winapi import IS_WINDOWS, enable_dpi_awareness
from .engines import (
    EngineRun,
    HermesStreamParser,
    OpenCodeStreamParser,
    build_hermes_command,
    build_opencode_command,
    find_exe,
)
from .runtime import Runtime
from .voice.continuous import ContinuousListener, SegmenterConfig, fold, is_stop, split_wake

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
_KEY = "#010203"

ENGINES = ("dive", "opencode", "hermes", "live")
ENGINE_LABEL = {"dive": "Dive", "opencode": "OpenCode", "hermes": "Hermes", "live": "Live"}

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


# ---------------------------------------------------------------------------
# single-instance control channel
# ---------------------------------------------------------------------------

def _state_file() -> Path:
    return data_dir() / "popup.json"


def _ui_file() -> Path:
    return data_dir() / "popup_ui.json"


def popup_control(command: str, timeout: float = 2.0) -> tuple[bool, str]:
    """Send a control command ('show', 'hide', 'toggle', 'quit', 'status') to a running popup."""
    p = _state_file()
    if not p.exists():
        return False, "não está rodando"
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


def ensure_popup(show: bool = True, quiet: bool = False, extra_args: list[str] | None = None) -> tuple[bool, str]:
    """Show a running popup or spawn a detached one (used by /bemtevi commands)."""
    ok, reply = popup_control("show" if show else "toggle")
    if ok:
        msg = "bemtevi: popup aberto"
        return True, msg
    cmd = [sys.executable, "-m", "bemtevi", "popup", *(extra_args or [])]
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
        return False, "bemtevi: o popup não respondeu a tempo (veja se há outro processo travado)"
    except Exception as exc:
        return False, f"bemtevi: não consegui abrir o popup ({exc})"


# ---------------------------------------------------------------------------
# PopupChat
# ---------------------------------------------------------------------------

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
        no_hooks: bool = False,
        fake: bool = False,
        expanded: bool = False,
        assume_yes: bool = False,
        initial_ask: str | None = None,
        mute: bool = False,
        no_listen: bool = False,
        background: bool | None = None,
    ):
        self.cfg = config or Config.load()
        self.background_override = background
        self.q: queue.Queue = queue.Queue()
        self.engine = (engine or str(self.cfg.get("popup.engine", "dive")) or "dive").lower()
        if self.engine not in ENGINES:
            self.engine = "dive"
        self.planner = planner or self.cfg.role("planner")
        self.decider = decider or self.cfg.role("decider")
        self.mode: Mode = mode_from_str(mode or self.cfg.get("safety.mode"), Mode.REVIEW)
        self.cwd = cwd or str(self.cfg.get("popup.cwd", "") or "") or os.getcwd()
        self.fake = fake
        self.no_hooks = no_hooks
        self.assume_yes = assume_yes
        self.expanded = False
        self._want_expanded = bool(expanded)
        self.initial_ask = (initial_ask or "").strip() or None
        self._pill_w = 380
        self.speak_enabled = bool(self.cfg.get("popup.speak", True)) and not mute
        self.listen_enabled = bool(self.cfg.get("voice.always_listen", True)) and not no_listen
        self.continuous = None
        self._followup_until = 0.0
        self._partial_sent = False
        self._last_partial_text = ""
        self._tts_pause_until = 0.0
        self._subtitle_win = None
        self._subtitle_job = None
        self._last_engine_text = ""
        self._ann_layer = None
        self._speaking_until = 0.0
        self._early_started = False
        self._early_text = ""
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

        # Runtime state
        self.busy = False
        self._engine_run: EngineRun | None = None
        self._active_runner = None
        self._active_task_id: str | None = None
        self._turn_text = ""
        self._turn_error = False
        self._stream_open = False
        self._last_say = ""
        self._confirm_fut: Future | None = None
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
        self._token = uuid.uuid4().hex[:16]
        self._stt_lock = threading.Lock()
        self._confirm_win = None
        self._confirm_lbl2 = None
        self._confirm_anchor = None
        # Live (realtime) engine state
        self._live = None
        self._live_ready = False
        self._live_pending_text = ""
        self._live_user_buf = ""
        self._live_stream_open = False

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

    # ------------------------------------------------------------------ setup
    def _setup_tk(self) -> None:
        import tkinter as tk

        self._tk = tk
        enable_dpi_awareness()
        root = tk.Tk()
        self.root = root
        root.title("bemtevi")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=BORDER)
        try:
            root.attributes("-alpha", 0.97)
        except Exception:
            pass
        self._w = int(self.cfg.get("popup.width", 440) or 440)
        self._h = int(self.cfg.get("popup.height", 580) or 580)

        outer = tk.Frame(root, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        main = tk.Frame(outer, bg=BG)
        main.pack(fill="both", expand=True)
        self._main = main

        # ---- header: compact pill when collapsed, full bar when expanded
        header = tk.Frame(main, bg=BG, padx=8, pady=5)
        header.pack(fill="x")
        self._header = header
        grip = tk.Label(header, text="⠿", bg=BG, fg=DIM, font=("Segoe UI", 9), cursor="fleur")
        grip.pack(side="left")
        title = tk.Label(header, text="🐦 bemtevi", bg=BG, fg=ACCENT, font=("Segoe UI", 10, "bold"), cursor="fleur")
        title.pack(side="left", padx=(4, 6))
        self._dot = tk.Label(header, text="●", bg=BG, fg=DIM, font=("Segoe UI", 8))
        self._dot.pack(side="left")
        self.pill_lbl = tk.Label(header, text="", bg=BG, fg=DIM, font=("Segoe UI", 9), anchor="w", cursor="hand2")
        self.pill_lbl.pack(side="left", padx=(4, 6))
        self.pill_lbl.bind("<Button-1>", lambda _e: self._set_expanded(True))

        close_btn = tk.Label(header, text="✕", bg=PANEL2, fg=DIM, font=("Segoe UI", 9), padx=6, pady=2, cursor="hand2")
        close_btn.pack(side="right", padx=(4, 0))
        close_btn.bind("<Button-1>", lambda _e: self._hide())
        self.btn_expand = tk.Label(header, text="▾", bg=PANEL2, fg=FG, font=("Segoe UI", 9, "bold"), padx=6, pady=2, cursor="hand2")
        self.btn_expand.pack(side="right", padx=(4, 0))
        self.btn_expand.bind("<Button-1>", lambda _e: self._set_expanded(not self.expanded))
        self.btn_mic = tk.Label(header, text="🎤", bg=PANEL2, fg=FG, font=("Segoe UI", 9), padx=6, pady=2, cursor="hand2")
        self.btn_mic.pack(side="right", padx=(4, 0))
        self.btn_mic.bind("<Button-1>", lambda _e: self._toggle_listen())

        # engine chips: only shown when the chat is expanded
        self._engine_bar = tk.Frame(header, bg=BG)
        for eng in ENGINES:
            b = tk.Label(self._engine_bar, text=ENGINE_LABEL[eng], bg=PANEL, fg=DIM, font=("Segoe UI", 8, "bold"), padx=5, pady=3, cursor="hand2")
            b.pack(side="left", padx=(3, 0))
            b.bind("<Button-1>", lambda _e, e=eng: self._set_engine(e))
            self.engine_btns[eng] = b

        for w in (grip, title, self.pill_lbl, header):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)

        # ---- body (hidden when collapsed)
        body = tk.Frame(main, bg=BG)
        self._body = body

        # second row inside body: status + new/stop buttons
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", padx=10, pady=(0, 4))
        self.status_lbl = tk.Label(bar, text="", bg=BG, fg=DIM, font=("Segoe UI", 8), anchor="w", justify="left")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.btn_stop = tk.Label(bar, text="■ parar", bg="#3a1515", fg="#ffb3b3", font=("Segoe UI", 8, "bold"), padx=7, pady=2, cursor="hand2")
        self.btn_stop.pack(side="right", padx=(4, 0))
        self.btn_stop.bind("<Button-1>", lambda _e: self._stop_current("parado por você"))
        self.btn_new = tk.Label(bar, text="＋ nova", bg=PANEL2, fg=FG, font=("Segoe UI", 8), padx=7, pady=2, cursor="hand2")
        self.btn_new.pack(side="right", padx=(4, 0))
        self.btn_new.bind("<Button-1>", lambda _e: self._new_chat())
        self.btn_speak = tk.Label(bar, text="🔊" if self.speak_enabled else "🔇", bg=PANEL2, fg=FG, font=("Segoe UI", 8), padx=7, pady=2, cursor="hand2")
        self.btn_speak.pack(side="right", padx=(4, 0))
        self.btn_speak.bind("<Button-1>", lambda _e: self._toggle_speak())

        # transcript (Text + scrollbar)
        tf = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        tf.pack(fill="both", expand=True, padx=10)
        self.text = tk.Text(
            tf, bg=PANEL, fg=FG, bd=0, padx=8, pady=8, wrap="word", font=("Segoe UI", 10),
            cursor="arrow", insertwidth=0, state="disabled", highlightthickness=0, spacing1=0, spacing3=0,
        )
        sb = tk.Scrollbar(tf, command=self.text.yview, width=10, bg=PANEL, troughcolor=PANEL, bd=0, relief="flat", highlightthickness=0)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("user", background=USER_BG, foreground="#eef4ff", lmargin1=96, lmargin2=96, rmargin=4, spacing1=5, spacing3=5)
        self.text.tag_configure("assistant", foreground=FG, lmargin1=4, lmargin2=4, rmargin=64, spacing1=5, spacing3=3)
        self.text.tag_configure("chip", foreground=DIM, font=("Consolas", 8), lmargin1=8, lmargin2=8, rmargin=4, spacing1=1, spacing3=1)
        self.text.tag_configure("chip_ok", foreground="#7aa88a", font=("Consolas", 8), lmargin1=8, lmargin2=8, spacing1=1, spacing3=1)
        self.text.tag_configure("chip_warn", foreground=WARN, font=("Consolas", 8), lmargin1=8, lmargin2=8, spacing1=1, spacing3=1)
        self.text.tag_configure("chip_err", foreground=ERR, font=("Consolas", 8), lmargin1=8, lmargin2=8, spacing1=1, spacing3=1)
        self.text.tag_configure("error", foreground=ERR, lmargin1=4, lmargin2=4, rmargin=48, spacing1=5, spacing3=4)
        self.text.tag_configure("note", foreground=DIM, font=("Segoe UI", 9), lmargin1=4, lmargin2=4, spacing1=4, spacing3=2)

        # inline confirmation bar (hidden unless a confirmation is pending)
        self.confirm_bar = tk.Frame(body, bg="#3a2a00", padx=10, pady=8)
        self.confirm_lbl = tk.Label(self.confirm_bar, text="", bg="#3a2a00", fg="#fff4d6", font=("Segoe UI", 9, "bold"), anchor="w", justify="left", wraplength=self._w - 150)
        self.confirm_lbl.pack(side="left", fill="x", expand=True)
        no_b = tk.Label(self.confirm_bar, text="Não (Esc)", bg="#2a2d35", fg=FG, font=("Segoe UI", 8), padx=7, pady=3, cursor="hand2")
        no_b.pack(side="right", padx=(4, 0))
        no_b.bind("<Button-1>", lambda _e: self._resolve_confirm(False))
        yes_b = tk.Label(self.confirm_bar, text="Sim (Enter)", bg=ACCENT, fg="#201600", font=("Segoe UI", 8, "bold"), padx=7, pady=3, cursor="hand2")
        yes_b.pack(side="right", padx=(4, 0))
        yes_b.bind("<Button-1>", lambda _e: self._resolve_confirm(True))

        # input row
        footer = tk.Frame(body, bg=BG, padx=10, pady=8)
        footer.pack(fill="x")
        self._entry_frame = tk.Frame(footer, bg=PANEL2, highlightthickness=1, highlightbackground=BORDER)
        self._entry_frame.pack(side="left", fill="x", expand=True)
        self.entry = tk.Entry(
            self._entry_frame, bg=PANEL2, fg=FG, insertbackground=ACCENT, relief="flat", bd=0,
            font=("Segoe UI", 10), highlightthickness=0,
        )
        self.entry.pack(fill="x", padx=8, pady=7)
        self.entry.bind("<Return>", self._on_entry_return)
        self.entry.bind("<Escape>", self._on_escape)
        send_btn = tk.Label(footer, text="➤", bg=ACCENT, fg="#1a1200", font=("Segoe UI", 11, "bold"), padx=12, pady=6, cursor="hand2")
        send_btn.pack(side="right", padx=(6, 0))
        send_btn.bind("<Button-1>", lambda _e: self._send_from_entry())
        hint = tk.Label(body, text='Enter envia · mãos livres: diga "oi bemtevi" · Ctrl+Alt+Espaço (segurar) · Ctrl+Alt+B abre/fecha', bg=BG, fg="#5f677a", font=("Segoe UI", 7))
        hint.pack(fill="x", padx=12, pady=(0, 6))

        root.bind("<Escape>", self._on_escape)
        from .core.annotations import AnnotationLayer

        self._ann_layer = AnnotationLayer(root, tk)
        self._restore_position()
        self._refresh_engine_ui()
        self._set_expanded(self._want_expanded, first=True)
        self._add_assistant("Pronto. Diga ou digite o que você quer fazer no computador — eu opero e mostro cada passo aqui.", tag="note")

    # ------------------------------------------------------------------ drag / position
    def _drag_start(self, event) -> None:
        self._drag["x"] = event.x_root - self.root.winfo_x()
        self._drag["y"] = event.y_root - self.root.winfo_y()

    def _drag_move(self, event) -> None:
        nx = max(0, event.x_root - self._drag["x"])
        ny = max(0, event.y_root - self._drag["y"])
        self.root.geometry(f"+{int(nx)}+{int(ny)}")

    def _drag_end(self, _event) -> None:
        self._save_position()

    def _save_position(self) -> None:
        try:
            _ui_file().write_text(json.dumps({"x": self.root.winfo_x(), "y": self.root.winfo_y()}), encoding="utf-8")
        except Exception:
            pass

    def _restore_position(self) -> None:
        x = y = None
        try:
            d = json.loads(_ui_file().read_text(encoding="utf-8"))
            x, y = int(d.get("x")), int(d.get("y"))
        except Exception:
            pass
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if x is None or y is None:
            x, y = max(0, (sw - self._w) // 2), 22
        x = min(max(0, x), max(0, sw - self._w))
        y = min(max(0, y), max(0, sh - 120))
        self._pos = (x, y)

    def _place(self) -> None:
        h = self._h if self.expanded else self._header_h()
        w = self._w if self.expanded else self._pill_w
        x, y = getattr(self, "_pos", (40, 22))
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.update_idletasks()
        self._position_subtitle()

    def _header_h(self) -> int:
        try:
            self.root.update_idletasks()
            return max(38, self._header.winfo_reqheight() + 2)
        except Exception:
            return 38

    # ------------------------------------------------------------------ visibility / expand
    def _set_expanded(self, flag: bool, first: bool = False) -> None:
        self.expanded = bool(flag)
        try:
            if self.expanded:
                if not self._engine_bar.winfo_ismapped():
                    self._engine_bar.pack(side="right", padx=(0, 4))
                if not self._body.winfo_ismapped():
                    self._body.pack(fill="both", expand=True)
            else:
                if self._body.winfo_ismapped():
                    self._body.pack_forget()
                if self._engine_bar.winfo_ismapped():
                    self._engine_bar.pack_forget()
        except Exception:
            pass
        self._place()
        try:
            self.btn_expand.configure(text="▴" if self.expanded else "▾")
        except Exception:
            pass
        self._position_subtitle()
        if self.expanded and not first:
            self._show(expand=False)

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

    def _show(self, expand: bool = True) -> None:
        if expand and not self.expanded:
            self._set_expanded(True)
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        self._exclude_capture(self.root)
        if IS_WINDOWS:
            try:
                from .core.windows import bring_to_front

                hwnd = int(self.root.winfo_id())
                import ctypes

                hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd
                bring_to_front(hwnd, wait_s=0.25)
            except Exception:
                pass
        try:
            if expand and self.expanded:
                self.entry.focus_set()
        except Exception:
            pass

    def _hide(self) -> None:
        try:
            self._save_position()
            self.root.withdraw()
        except Exception:
            pass

    # ------------------------------------------------------------------ transcript helpers
    def _append_raw(self, text: str, tag: str) -> None:
        t = self.text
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
        t.see("end")

    def _add_user(self, text: str) -> None:
        self._stream_open = False
        self._append_raw(f"\n{text}\n", "user")

    def _add_assistant(self, text: str, tag: str = "assistant") -> None:
        self._stream_open = False
        txt = (text or "").strip()
        if not txt:
            return
        self._append_raw(f"\n{txt}\n", tag)

    def _add_stream(self, chunk: str) -> None:
        if not chunk:
            return
        if not self._stream_open:
            self._append_raw("\n", "assistant")
            self._stream_open = True
            self._turn_text = ""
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
    def _idle_hint(self) -> str:
        if self.listen_enabled:
            return 'diga "oi bemtevi"'
        return "Ctrl+Alt+Espaço p/ falar"

    def _start_listen_anim(self, base: str) -> None:
        self._anim_base = base or "Ouvindo"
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
        color = {"info": DIM, "working": ACCENT, "listening": "#ff5d5d", "ok": OK, "error": ERR, "confirm": WARN}.get(state, DIM)
        if state == "listening":
            self._start_listen_anim(str(text).split("(")[0].strip().rstrip("… .") or "Ouvindo")
        else:
            self._stop_listen_anim()
        t = str(text)
        short = t
        for pre in ("bemtevi: ", "bemtevi está ", "bemtevi "):
            if short.startswith(pre):
                short = short[len(pre):]
        short = short.replace("pensando…", "pensando…").strip("… ")
        if len(short) > 34:
            short = short[:33] + "…"
        try:
            self.status_lbl.configure(text=t[:130], fg=color)
            self.pill_lbl.configure(text=short, fg=color if state != "info" else DIM)
            self._dot.configure(fg=color)
        except Exception:
            pass

    def _refresh_engine_ui(self) -> None:
        for eng, b in self.engine_btns.items():
            active = eng == self.engine
            try:
                b.configure(bg=ACCENT if active else PANEL, fg="#1a1200" if active else DIM)
            except Exception:
                pass
        try:
            self.btn_mic.configure(bg="#1d3a26" if self.listen_enabled else PANEL2, fg="#9ff0b5" if self.listen_enabled else DIM)
        except Exception:
            pass
        self._set_status(self._idle_hint(), "info")

    def _set_engine(self, eng: str) -> None:
        if eng == self.engine:
            return
        if self.busy:
            self._add_chip("pare a tarefa atual antes de trocar de motor (■ parar ou Esc×2)", "chip_warn")
            return
        self.engine = eng
        self._refresh_engine_ui()
        self._add_assistant(f"— motor: {ENGINE_LABEL[eng]} —", tag="note")
        if eng == "live":
            self._start_live()
        try:
            self.entry.focus_set()
        except Exception:
            pass

    # ------------------------------------------------------------------ sending
    def _on_entry_return(self, _event=None):
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(True)
            return "break"
        self._send_from_entry()
        return "break"

    def _on_escape(self, _event=None):
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(False)
        elif self._listening:
            self.q.put(("cancel_record", None))
        elif self.busy:
            self._stop_current("parado por você (Esc)")
        else:
            self._hide()
        return "break"

    def _send_from_entry(self) -> None:
        try:
            text = self.entry.get().strip()
        except Exception:
            return
        if not text:
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return
        try:
            self.entry.delete(0, "end")
        except Exception:
            pass
        self._send(text)

    def _send(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if is_stop(text):
            if self.busy or self._listening or self._transcribing:
                self._stop_current("Parado (voz)")
            else:
                self._set_status("nada para parar", "info")
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._add_chip("responda a confirmação primeiro (Enter = sim, Esc = não)", "chip_warn")
            return
        if self.engine == "live":
            if self._live is not None:
                self._add_user(text)
                if self._live_ready:
                    self._live.send_text(text)
                else:
                    self._live_pending_text = text
                return
            if self.busy:
                self._add_chip("ocupado — aguarde terminar ou clique em ■ parar", "chip_warn")
                return
            self._add_user(text)
            self.busy = True
            self._turn_text = ""
            self._turn_error = False
            self._stream_open = False
            self._start_live(initial_text=text)
            return
        # Steering an active Dive task.
        if self.busy:
            if self.engine == "dive" and self._active_runner is not None and self._active_runner.running:
                self._add_user(text)
                try:
                    self._active_runner.inject_user_update(text)
                    self._add_chip("↪ redirecionando a tarefa em andamento…", "chip_warn")
                except Exception:
                    pass
                return
            self._add_chip("ocupado — aguarde terminar ou clique em ■ parar", "chip_warn")
            return
        self._add_user(text)
        self.busy = True
        self._turn_text = ""
        self._turn_error = False
        self._stream_open = False
        if self.engine == "dive":
            self._start_dive(text)
        elif self.engine == "hermes":
            self._start_engine("hermes", text)
        else:
            self._start_engine("opencode", text)

    # ------------------------------------------------------------------ dive engine
    def _start_dive(self, text: str) -> None:
        self._dive_goal_text = text
        self._set_status("bemtevi pensando…", "working")

        def cb(ev: dict[str, Any]) -> None:
            self.q.put(("dive_event", ev))

        try:
            res = self.rt.run_goal(
                text, background=True, mode=self.mode, planner=self.planner, decider=self.decider,
                use_instant=True, interactive=False, on_event=cb, label=text[:40],
                context=self._dive_memory[-6:],
            )
        except Exception as exc:
            self._finish_busy()
            self._add_assistant(f"erro ao iniciar a tarefa: {type(exc).__name__}: {exc}", "error")
            return
        if res.get("status") == "failed" and not res.get("task_id"):
            self._finish_busy()
            msg = str(res.get("summary", "falha ao iniciar"))
            self._add_assistant("não consegui iniciar: " + msg, "error")
            if "consent" in msg.lower() or "consentimento" in msg.lower():
                self._add_chip("dica: rode `bemtevi consent --yes` uma vez (ou inicie o popup com --yes)", "chip_warn")
            return
        tid = res.get("task_id")
        self._active_task_id = tid
        task = self.rt.tasks.get(tid) if tid else None
        self._active_runner = task.runner if task else None
        self._add_chip(f"tarefa {tid} · {self.planner}", "chip")
        self._sync_buttons()

    def _on_dive_event(self, ev: dict[str, Any]) -> None:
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
                detail = str(ev.get("detail", ""))
                if "confirmação" in detail.lower():
                    self._add_chip(f"não confirmado · {raw}", "chip_warn")
                else:
                    self._add_chip(f"negado · {raw} — {detail[:70]}", "chip_warn")
            elif ev.get("ok"):
                self._add_chip(f"› {raw} · ok {int(ev.get('ms', 0))}ms", "chip_ok")
            else:
                self._add_chip(f"falhou · {raw} — {str(ev.get('detail', ''))[:80]}", "chip_err")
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
                elif summary:
                    self._add_chip("✓ concluído", "chip_ok")
                self._set_status("concluído", "ok")
            elif status == "failed":
                if summary and not self._turn_error:
                    self._add_assistant(summary, "error")
                self._set_status("falhou", "error")
            else:
                self._add_chip(summary or "parado", "chip_warn")
                self._set_status("parado", "info")
            self._last_say = ""
            if status in ("done", "failed") and self._dive_goal_text:
                goal_txt = self._dive_goal_text[:160].replace('"', "'")
                summ = (summary or status)[:160].replace('"', "'")
                self._dive_memory.append(f'- Usuário pediu: "{goal_txt}" → {status}: {summ}')
                self._dive_memory = self._dive_memory[-6:]
            self._dive_goal_text = ""
            self._arm_followup()
            self._finish_busy()

    # ------------------------------------------------------------------ hermes / opencode engines
    def _start_engine(self, kind: str, text: str) -> None:
        if kind == "hermes":
            exe = find_exe("hermes")
            if not exe:
                self._finish_busy()
                self._add_assistant("não encontrei o comando `hermes` no PATH. Instale/abra o Hermes ou use o motor Dive.", "error")
                return
            sid = self.hermes_session
            cmd = build_hermes_command(exe, text, session_id=sid, cwd=None if sid else self.cwd)
            parser = HermesStreamParser()
            label = "Hermes"
        else:
            exe = find_exe("opencode")
            if not exe:
                self._finish_busy()
                self._add_assistant("não encontrei o comando `opencode` no PATH. Use o motor Dive ou o chat do OpenCode com @bemtevi.", "error")
                return
            cmd = build_opencode_command(
                exe, text, session_id=self.oc_session, continue_last=(self.oc_continue and not self.oc_session),
                cwd=self.cwd, agent=str(self.cfg.get("popup.opencode_agent", "") or "") or None,
            )
            parser = OpenCodeStreamParser()
            label = "OpenCode"
        self._turn_text = ""
        self._last_engine_text = ""
        self._turn_error = False
        self._stream_open = False
        self._set_status(f"{label} está respondendo…", "working")

        def on_ev(ev: dict[str, Any]) -> None:
            self.q.put(("engine_event", (kind, ev)))

        run = EngineRun(cmd, parser, cwd=self.cwd if kind == "opencode" else None, on_event=on_ev)
        self._engine_run = run
        self._add_chip(f"{label} · {'sessão ' + (self.hermes_session or self.oc_session) if (self.hermes_session or self.oc_session) else 'nova sessão'}", "chip")
        run.start()
        self._sync_buttons()

    def _on_engine_event(self, kind: str, ev: dict[str, Any]) -> None:
        t = ev.get("type")
        if t == "text_delta":
            self._add_stream(str(ev.get("text", "")))
        elif t == "tool":
            name = str(ev.get("name", "tool"))
            status = str(ev.get("status", ""))
            if "tool_result" not in name.lower():
                self._add_chip(f"⚙ {name} {status}".strip(), "chip")
        elif t == "result":
            sid = ev.get("session_id")
            if kind == "hermes" and sid:
                self.hermes_session = str(sid)
            txt = str(ev.get("text", ""))
            if txt.strip():
                self._last_engine_text = txt.strip()
            if kind == "hermes" and self._turn_text.strip() == "" and txt.strip():
                self._add_assistant(txt)
            dur = ev.get("duration_ms")
            toks = (ev.get("tokens") or {}).get("total") if isinstance(ev.get("tokens"), dict) else None
            bits = ["hermes"]
            if dur is not None:
                bits.append(f"{int(dur)} ms")
            if toks:
                bits.append(f"{int(toks)} tokens")
            self._add_chip(" · ".join(bits), "chip")
        elif t == "error":
            self._turn_error = True
            self._end_stream()
            self._add_assistant(str(ev.get("text", "erro"))[:500], "error")
        elif t == "exit":
            self._end_stream()
            sid = ev.get("session_id")
            if sid:
                if kind == "hermes":
                    self.hermes_session = str(sid)
                else:
                    self.oc_session = str(sid)
            code = int(ev.get("code", 0))
            cancelled = bool(ev.get("cancelled"))
            if cancelled:
                self._add_chip("parado", "chip_warn")
            elif code != 0 and not self._turn_error:
                tail = " | ".join(ev.get("tail") or [])[:220]
                msg = f"{ENGINE_LABEL[kind]} saiu com código {code}" + (f": {tail}" if tail else "")
                if kind == "opencode":
                    msg += " — se o CLI do OpenCode estiver com problema, use o motor Dive ou digite /bemtevi dentro do OpenCode."
                self._add_assistant(msg, "error")
            elif kind == "opencode" and not self._turn_text.strip() and not self._turn_error:
                self._add_chip("OpenCode terminou sem texto de resposta", "chip")
            if code == 0 and not cancelled and not self._turn_error:
                self._set_status("concluído", "ok")
                final_text = (self._last_engine_text or self._turn_text or "").strip()
                if final_text:
                    self._show_subtitle(final_text)
                    self._speak(final_text)
            self._last_engine_text = ""
            self._engine_run = None
            self._arm_followup()
            self._finish_busy()

    # ------------------------------------------------------------------ live (realtime) engine
    def _live_spec(self) -> str:
        from .realtime.protocol import REALTIME_PROVIDERS

        raw = str(self.planner or "").strip()
        prov = raw.split(":", 1)[0].strip().lower() if ":" in raw else ""
        if prov in REALTIME_PROVIDERS:
            return raw
        if self.fake:
            return "fake:demo"
        return str(
            self.cfg.get("realtime.model", "gemini:gemini-live-2.5-flash-native-audio")
            or "gemini:gemini-live-2.5-flash-native-audio"
        )

    def _ensure_live(self) -> None:
        if self.engine == "live" and self._live is None and not self._closed:
            self._start_live()

    def _start_live(self, initial_text: str = "") -> None:
        if self._live is not None:
            if initial_text:
                if self._live_ready:
                    self._live.send_text(initial_text)
                else:
                    self._live_pending_text = initial_text
            return
        if self.rt is None:
            return
        from .realtime import RealtimeSession

        spec = self._live_spec()
        self._live_ready = False
        self._live_pending_text = (initial_text or "").strip()
        self._live_user_buf = ""
        self._live_stream_open = False
        self.busy = True
        self._turn_text = ""
        self._turn_error = False
        self._stream_open = False
        self._set_status("Live conectando…", "working")
        self._sync_buttons()

        def on_ev(ev: dict[str, Any]) -> None:
            self.q.put(("live_event", ev))

        try:
            sess = RealtimeSession(
                self.rt, spec, config=self.cfg, mode=self.mode,
                private=bool(self.cfg.get("safety.private", False)),
                background=self.background_override, on_event=on_ev,
            )
        except Exception as exc:
            self._finish_live(error=f"{type(exc).__name__}: {exc}")
            return
        self._live = sess

        def _boot() -> None:
            try:
                sess.start()
            except Exception as exc:
                self.q.put(("live_event", {"type": "error", "message": str(exc), "fatal": True}))

        threading.Thread(target=_boot, name="bemtevi-live-boot", daemon=True).start()

    def _finish_live(self, error: str | None = None) -> None:
        sess = self._live
        self._live = None
        self._live_ready = False
        self._live_pending_text = ""
        self._live_user_buf = ""
        if sess is not None:
            try:
                sess.stop()
            except Exception:
                pass
        else:
            if self.busy:
                self._finish_busy()
            return
        if self._stream_open or self._live_stream_open:
            try:
                self._end_stream()
            except Exception:
                pass
        self._stream_open = False
        self._live_stream_open = False
        self._hide_subtitle()
        if error:
            self._set_status(f"Live: {error[:70]}", "error")
            self._add_chip(f"Live indisponível: {error[:140]}", "chip_err")
        else:
            self._set_status("Live encerrado", "info")
        if self.busy:
            self._finish_busy()
        else:
            self._sync_buttons()

    def _on_live_event(self, ev: dict[str, Any]) -> None:
        if not isinstance(ev, dict):
            return
        t = str(ev.get("type") or "")
        if t == "ready":
            self._live_ready = True
            self._add_chip(
                f"🎙 Live conectado · {ev.get('provider')}:{ev.get('model')} — fale à vontade ou digite (■ parar encerra)",
                "chip_ok",
            )
            self._set_status("ao vivo — fale ou digite (■ parar encerra)", "working")
            try:
                self._show(expand=False)
            except Exception:
                pass
            pending = self._live_pending_text
            self._live_pending_text = ""
            if pending and self._live is not None:
                self._live.send_text(pending)
        elif t == "warning":
            self._add_chip("⚠ " + str(ev.get("message", ""))[:150], "chip_warn")
        elif t == "user_transcript":
            txt = str(ev.get("text") or "")
            final = bool(ev.get("final"))
            if txt:
                b = self._live_user_buf
                if b and not b.endswith(" ") and not txt.startswith(" "):
                    self._live_user_buf = b + " " + txt
                else:
                    self._live_user_buf = b + txt
            if final:
                full = self._live_user_buf.strip()
                self._live_user_buf = ""
                self._hide_subtitle()
                if full:
                    self._add_user(full)
            elif self._live_user_buf.strip():
                self._show_subtitle("🎤 " + self._live_user_buf.strip()[-100:], ttl_s=0)
        elif t == "assistant_transcript":
            txt = str(ev.get("text") or "")
            if txt:
                self._live_stream_open = True
                self._stream_open = True
                self._add_stream(txt)
        elif t == "turn_end":
            if self._stream_open or self._live_stream_open:
                self._end_stream()
            self._stream_open = False
            self._live_stream_open = False
            self._live_user_buf = ""
            self._hide_subtitle()
            if self._live is not None:
                self._set_status("ao vivo — fale ou digite (■ parar encerra)", "working")
        elif t == "interrupted":
            if self._stream_open or self._live_stream_open:
                self._end_stream()
            self._stream_open = False
            self._live_stream_open = False
            self._live_user_buf = ""
            self._hide_subtitle()
            self._set_status("interrompido — ouvindo… (barge-in)", "listening")
        elif t == "action":
            kind = str(ev.get("kind") or "")
            st = str(ev.get("status") or "")
            raw = str(ev.get("raw") or "")[:80]
            detail = str(ev.get("detail") or "")
            ms = ev.get("ms") or 0
            if kind in ("say", "done", "fail", "callout", "point", "circle", "highlight", "clear", "wait"):
                if st not in ("ok", "dry-run"):
                    tag = "chip_err" if st == "failed" else "chip_warn"
                    self._add_chip(f"› {raw} · {st}" + (f" · {detail[:50]}" if detail else ""), tag)
            else:
                icons = {"ok": "ok", "dry-run": "dry-run", "denied": "negado", "failed": "falhou", "invalid": "inválido"}
                icon = icons.get(st, st)
                tag = "chip_ok" if st == "ok" else ("chip_warn" if st in ("denied", "dry-run", "invalid") else "chip_err")
                self._add_chip(
                    f"› {raw} · {icon}" + (f" · {ms}ms" if ms else "") + (f" · {detail[:46]}" if detail and st != "ok" else ""),
                    tag,
                )
        elif t == "say":
            txt = str(ev.get("text") or "").strip()
            if txt:
                self._last_say = txt
                self._show_subtitle(txt, ttl_s=6.0)
        elif t == "done":
            self._set_status(str(ev.get("summary") or "concluído")[:70], "ok")
        elif t == "fail":
            self._set_status("falhou: " + str(ev.get("summary") or "")[:60], "error")
        elif t == "error":
            msg = str(ev.get("message") or "erro")
            self._add_assistant(msg, "error")
            if ev.get("fatal"):
                self._finish_live(error=msg)
            else:
                self._add_chip("⚠ " + msg[:150], "chip_warn")
        elif t == "closed":
            self._finish_live()

    # ------------------------------------------------------------------ busy / buttons / stop
    def _sync_buttons(self) -> None:
        try:
            if self.busy:
                self.btn_stop.configure(bg="#5a1c1c", fg="#ffd6d6")
            else:
                self.btn_stop.configure(bg=PANEL, fg="#5f677a")
        except Exception:
            pass

    def _finish_busy(self) -> None:
        self.busy = False
        self._active_runner = None
        self._active_task_id = None
        self._turn_text = ""
        self._early_started = False
        self._early_text = ""
        self._sync_buttons()
        self._sync_listen_pause()

    def _stop_current(self, reason: str = "parado") -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(False)
        self._interrupt_speech()
        self._early_started = False
        self._early_text = ""
        self._hide_subtitle()
        if self._live is not None:
            sess = self._live
            self._live = None
            self._live_ready = False
            self._live_pending_text = ""
            self._live_user_buf = ""
            try:
                sess.stop()
            except Exception:
                pass
            if self._stream_open or self._live_stream_open:
                self._end_stream()
            self._stream_open = False
            self._live_stream_open = False
            self._set_status(reason, "info")
            if self.busy:
                self._finish_busy()
            return
        if self._listening or self._transcribing:
            self.q.put(("cancel_record", None))
        if self._active_runner is not None:
            try:
                self._active_runner.stop()
            except Exception:
                pass
        if self._engine_run is not None:
            self._engine_run.stop()
        if self.busy:
            self._set_status(reason, "info")
            if self.engine != "dive" and self._engine_run is None:
                self._finish_busy()

    def _new_chat(self) -> None:
        if self.busy:
            self._add_chip("pare a tarefa atual antes de iniciar uma nova conversa", "chip_warn")
            return
        self.hermes_session = None
        self.oc_session = None
        self.oc_continue = False
        self._dive_memory = []
        self._dive_goal_text = ""
        self._early_started = False
        self._early_text = ""
        self._clear_transcript()
        self._add_assistant("Nova conversa. O que você quer fazer?", tag="note")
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
        outer = tk.Frame(win, bg=WARN, padx=2, pady=2)
        outer.pack(fill="both", expand=True)
        box = tk.Frame(outer, bg="#2b2000", padx=12, pady=9)
        box.pack(fill="both", expand=True)
        self._confirm_lbl2 = tk.Label(
            box, text="", bg="#2b2000", fg="#fff4d6", font=("Segoe UI", 10, "bold"), justify="left", anchor="w", wraplength=380,
        )
        self._confirm_lbl2.pack(side="left", fill="x", expand=True)
        no_b = tk.Label(box, text="Não (Esc)", bg="#2a2d35", fg=FG, font=("Segoe UI", 8), padx=8, pady=4, cursor="hand2")
        no_b.pack(side="right", padx=(8, 0))
        no_b.bind("<Button-1>", lambda _e: self._resolve_confirm(False))
        yes_b = tk.Label(box, text="Sim (Enter)", bg=ACCENT, fg="#201600", font=("Segoe UI", 8, "bold"), padx=8, pady=4, cursor="hand2")
        yes_b.pack(side="right", padx=(8, 0))
        yes_b.bind("<Button-1>", lambda _e: self._resolve_confirm(True))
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
            w = max(400, min(600, win.winfo_reqwidth()))
            h = max(44, win.winfo_reqheight())
            anchor = getattr(self, "_confirm_anchor", None)
            if anchor is not None:
                from .core.annotations import _monitor_bounds_for_point, anchored_pill_position

                bounds = _monitor_bounds_for_point(int(anchor[0]), int(anchor[1]), (sw, sh))
                x, y = anchored_pill_position((int(anchor[0]), int(anchor[1])), bounds, w, h, gap=18)
            else:
                try:
                    x = self.root.winfo_x() + self.root.winfo_width() // 2 - w // 2
                    y = self.root.winfo_y() + self.root.winfo_height() + 10
                except Exception:
                    x, y = (sw - w) // 2, 80
                x = max(8, min(x, sw - w - 8))
            win.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _begin_confirm(self, text: str, fut: Future, timeout_s: float, anchor: tuple[int, int] | None = None) -> None:
        win = self._ensure_confirm_win()
        self._confirm_fut = fut
        self._confirm_anchor = anchor
        self._confirm_text = text
        try:
            from winsound import MessageBeep

            MessageBeep(0)
        except Exception:
            pass
        try:
            self._confirm_lbl2.configure(text=f"Confirmar? {text}  ·  voz: sim/não")
            win.deiconify()
            win.attributes("-topmost", True)
            win.lift()
            self._position_confirm_win()
            self._exclude_capture(win)
        except Exception:
            pass
        self._set_status("aguardando confirmação… (Enter = sim, Esc = não, ou diga sim/não)", "confirm")
        if self._confirm_timer is not None:
            try:
                self.root.after_cancel(self._confirm_timer)
            except Exception:
                pass
        self._confirm_timer = self.root.after(int(timeout_s * 1000), lambda: self._resolve_confirm(False))

    def _resolve_confirm(self, answer: bool) -> None:
        fut = self._confirm_fut
        self._confirm_fut = None
        self._confirm_anchor = None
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
                self._set_status(f"microfone indisponível: {exc}", "error")
                return
        self._listening = True
        self._interrupt_speech()
        self._sync_listen_pause()
        self._show(expand=False)
        self._set_status("Ouvindo… solte para enviar (Esc cancela)", "listening")
        try:
            self.btn_mic.configure(bg="#7a1f1f", fg="#ffffff")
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
            self.btn_mic.configure(bg=PANEL2, fg=FG)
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
            self.btn_mic.configure(bg=PANEL2, fg=FG)
        except Exception:
            pass
        self._set_status("gravação cancelada", "info")
        self._sync_listen_pause()
        self._refresh_engine_ui()

    # ------------------------------------------------------------------ control server
    def _start_control_server(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", 0))
            srv.listen(8)
            srv.settimeout(0.5)
        except Exception:
            return
        self._ctl_server = srv
        port = srv.getsockname()[1]
        try:
            _state_file().write_text(json.dumps({"pid": os.getpid(), "port": port, "token": self._token}), encoding="utf-8")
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
                try:
                    conn.settimeout(1.0)
                    line = conn.recv(2048).decode("utf-8", "replace").strip()
                    parts = line.split(" ", 1)
                    tok = parts[0] if parts else ""
                    raw_cmd = parts[1].strip() if len(parts) > 1 else ""
                    cmd = raw_cmd.lower()
                    if tok != self._token:
                        conn.sendall(b"err token\n")
                        continue
                    if cmd in ("show", "toggle", "hide", "quit"):
                        self.q.put(("ctl", cmd))
                        conn.sendall(b"ok\n")
                    elif cmd.startswith("ask "):
                        self.q.put(("ctl_ask", raw_cmd[4:]))
                        conn.sendall(b"ok\n")
                    elif cmd == "status":
                        conn.sendall(f"ok pid={os.getpid()} engine={self.engine} busy={self.busy}\n".encode())
                    elif cmd == "transcript":
                        fut: Future = Future()
                        self.q.put(("ctl_transcript", fut))
                        try:
                            txt = fut.result(timeout=1.5)
                        except Exception:
                            txt = ""
                        conn.sendall(("ok " + json.dumps(txt[:6000], ensure_ascii=False) + "\n").encode())
                    else:
                        conn.sendall(b"err unknown\n")
                except Exception:
                    pass
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threading.Thread(target=_loop, name="bemtevi-popup-ctl", daemon=True).start()

    # ------------------------------------------------------------------ event pump
    def _pump(self) -> None:
        if self._closed:
            return
        try:
            for _ in range(200):
                kind, payload = self.q.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        except Exception as exc:  # keep UI alive
            try:
                self._add_assistant(f"erro interno do popup: {exc}", "error")
            except Exception:
                pass
        if not self._closed:
            try:
                self.root.after(40, self._pump)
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
        elif kind == "live_event":
            self._on_live_event(payload)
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
                self.btn_mic.configure(bg=PANEL2, fg=FG)
            except Exception:
                pass
            self._set_status(str(payload)[:120], "error")
            self._add_assistant(f"voz: {payload}", "error")
            self._sync_listen_pause()
        elif kind == "speech_start":
            self._partial_sent = False
            self._last_partial_text = ""
            if self._interrupt_speech():
                self._arm_followup()
                self._set_status("Ouvindo… (interrompeu a fala)", "listening")
            else:
                self._set_status("Ouvindo…", "listening")
        elif kind == "continuous_text":
            self._on_continuous_text(str(payload or ""))
        elif kind == "continuous_partial_text":
            self._on_continuous_partial(str(payload or ""))
        elif kind == "voice_text":
            self._transcribing = False
            try:
                self.btn_mic.configure(bg=PANEL2, fg=FG)
            except Exception:
                pass
            text = str(payload or "").strip()
            self._sync_listen_pause()
            if not text:
                self._set_status("não entendi — tente de novo", "error")
                return
            self._set_status(f'🎤 "{text[:70]}"', "info")
            self._send(text)
        elif kind == "ctl_ask":
            text = str(payload or "").strip()
            if text:
                self._show(expand=False)
                self._send(text)
        elif kind == "ctl_transcript":
            try:
                payload.set_result(self.text.get("1.0", "end"))
            except Exception:
                pass
        elif kind == "ctl":
            if payload == "show":
                self._show(expand=False)
            elif payload == "hide":
                self._hide()
            elif payload == "toggle":
                self._toggle_key()
            elif payload == "quit":
                self._quit()
        elif kind == "toggle":
            self._toggle_key()
        elif kind == "kill":
            self._stop_current("Parado (Esc×2)")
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
        self.q.put(("kill", None))

    # ------------------------------------------------------------------ annotations (AnnotationLayer)
    def _clear_annotations(self) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is not None:
            layer.clear()

    def _apply_annotate(self, items: list[dict[str, Any]], ttl_s: float) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is not None:
            layer.show(items, ttl_s)

    # ------------------------------------------------------------------ TTS / subtitle / continuous listening
    def _toggle_speak(self) -> None:
        self.speak_enabled = not self.speak_enabled
        try:
            self.btn_speak.configure(text="🔊" if self.speak_enabled else "🔇")
        except Exception:
            pass
        self._add_chip("voz de resposta ligada" if self.speak_enabled else "voz de resposta desligada", "chip")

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
                y = self.root.winfo_y() + self.root.winfo_height() + 8
            except Exception:
                cx, y = self.root.winfo_screenwidth() // 2, 70
            sw = self.root.winfo_screenwidth()
            x = max(8, min(cx - w // 2, sw - w - 8))
            win.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _hide_subtitle(self) -> None:
        self._subtitle_job = None
        if getattr(self, "_subtitle_win", None) is not None:
            try:
                self._subtitle_win.withdraw()
            except Exception:
                pass

    def _show_subtitle(self, text: str, ttl_s: float = 5.0) -> None:
        """Skydive-style subtitle capsule under the pill (latest agent line)."""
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
        if self.engine == "live" and self._live is None:
            self._start_live()
            return
        if self.continuous is None:
            self._add_chip("escuta contínua indisponível (instale o extra [voice] e reinicie o popup)", "chip_warn")
            self._sync_listen_pause()
            return
        self.listen_enabled = not self.listen_enabled
        self._refresh_engine_ui()
        self._sync_listen_pause()
        self._add_chip("mãos livres ligadas — diga 'oi bemtevi'" if self.listen_enabled else "mãos livres pausadas (use Ctrl+Alt+Espaço)", "chip")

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
        try:
            self.continuous.set_paused(bool(paused))
        except Exception:
            pass
        self._apply_listen_threshold()

    def _arm_followup(self) -> None:
        try:
            self._followup_until = time.time() + float(self.cfg.get("voice.followup_s", 8) or 8)
        except Exception:
            self._followup_until = time.time() + 8

    def _start_continuous(self) -> None:
        if not self.listen_enabled:
            return
        cfg = SegmenterConfig(
            sample_rate=int(self.cfg.get("voice.sample_rate", 16000)),
            speech_rms=float(self.cfg.get("voice.speech_rms", 0.014)),
        )
        try:
            self.continuous = ContinuousListener(
                sample_rate=cfg.sample_rate,
                cfg=cfg,
                on_utterance=lambda audio: self._continuous_utterance(audio),
                on_partial=lambda audio: self._continuous_partial(audio),
                on_speech_start=lambda: self.q.put(("speech_start", None)),
                on_error=lambda m: self.q.put(("voice_error", m)),
            )
            self.continuous.start()
            self._sync_listen_pause()
        except Exception as exc:
            self.continuous = None
            self._add_chip(f"escuta contínua indisponível: {exc}", "chip")
            self._set_status(self._idle_hint(), "info")

    def _stt_text(self, audio) -> str:
        from .voice import stt as stt_mod

        with self._stt_lock:
            lang = str(self.cfg.get("voice.language", "pt") or "") or None
            return stt_mod.transcribe(audio, self.cfg.role("stt"), lang, self.cfg).strip()

    def _continuous_utterance(self, audio) -> None:
        try:
            text = self._stt_text(audio)
        except Exception as exc:
            self.q.put(("voice_error", str(exc)))
            return
        if text:
            self.q.put(("continuous_text", text))

    def _continuous_partial(self, audio) -> None:
        if self._partial_sent:
            return
        try:
            text = self._stt_text(audio)
        except Exception:
            return
        if text:
            self.q.put(("continuous_partial_text", text))

    def _on_continuous_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if is_stop(text):
            self._partial_sent = False
            self._early_started = False
            self._early_text = ""
            self._stop_current("Parado (voz)")
            return
        if self._confirm_fut is not None and not self._confirm_fut.done():
            from .voice.intents import confirm_intent

            intent = confirm_intent(text)
            if intent is not None:
                self._resolve_confirm(intent)
            return
        has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
        now = time.time()
        if has_wake:
            self._arm_followup()
            if not rest:
                self._set_status("pode falar…", "listening")
                self._show_subtitle('Pode falar… ("oi bemtevi" ativado)', ttl_s=2.5)
                return
            command = rest
        elif now < self._followup_until or (self.busy and self.engine == "dive") or self._early_started:
            command = text
        else:
            self._hide_subtitle()
            self._set_status('ignorado (diga "oi bemtevi")', "info")
            return
        self._followup_until = 0.0
        self._hide_subtitle()
        # Early-start coordination: a provisional Dive task was already launched from a partial transcript.
        if self._early_started:
            early = self._early_text
            self._early_started = False
            self._early_text = ""
            self._partial_sent = False
            self._last_partial_text = ""
            if self.busy and self.engine == "dive" and self._active_runner is not None:
                ff, ef = fold(command), fold(early)
                if ff.startswith(ef) and len(ff) > len(ef):
                    delta = command[len(early):].strip(" ,.!?;:-—")
                    update = f'complemento da fala do usuário (ele continuou falando): "{delta}" — fala completa: "{command}"'
                elif ff != ef:
                    update = f'fala completa do usuário (completa/corrige o que você ouviu antes): "{command}"'
                else:
                    update = ""
                if update:
                    self._add_user(command)
                    self._dive_goal_text = command
                    try:
                        self._active_runner.inject_user_update(update)
                        self._add_chip("↪ complemento enviado ao planejador", "chip_warn")
                    except Exception:
                        pass
                return
            if fold(command) == fold(early):
                return
            self._add_chip("tarefa provisória terminou; enviando a fala completa", "chip")
            self._send(command)
            return
        if self._partial_sent and fold(command).strip(" .!?") == self._last_partial_text:
            self._partial_sent = False
            self._last_partial_text = ""
            return
        self._partial_sent = False
        self._last_partial_text = ""
        self._send(command)

    def _on_continuous_partial(self, text: str) -> None:
        text = (text or "").strip()
        if not text or self._partial_sent:
            return
        # Live dictation caption under the pill while the user is still talking.
        tail = text if len(text) <= 110 else "…" + text[-108:]
        self._show_subtitle("🎤 " + tail, ttl_s=0)
        if is_stop(text):
            if self.busy or self._listening or self._transcribing:
                self._stop_current("Parado (voz)")
            return
        has_wake, rest = split_wake(text, self.cfg.get("voice.wake_words"))
        in_followup = time.time() < self._followup_until
        cand = (rest if has_wake else (text if in_followup else "")).strip(" ,.!?")
        if len(cand) < 4 or self.rt is None:
            return
        if not self.busy:
            cmds = None
            if bool(self.cfg.get("voice.partial_commands", True)):
                try:
                    cmds = self.rt.grammar.match(cand, pointer=self.rt.desktop.cursor_pos(), screen_size=self.rt.desktop.mon_rect()[2:4])
                except Exception:
                    cmds = None
            if cmds:
                self._partial_sent = True
                self._last_partial_text = fold(cand).strip(" .!?")
                self._followup_until = 0.0
                self._hide_subtitle()
                self._add_chip("⚡ executei enquanto você ainda falava", "chip_ok")
                self._send(cand)
                return
            # "Starts working while you are still talking": launch the planner on a plausible partial request.
            if (
                bool(self.cfg.get("voice.early_start", True))
                and len(cand.split()) >= 4
                and _looks_like_request(cand)
                and not self._early_started
                and self.engine == "dive"
            ):
                self._early_started = True
                self._early_text = cand
                self._last_partial_text = fold(cand).strip(" .!?")
                self._followup_until = 0.0
                self._hide_subtitle()
                self._add_chip("⚡ comecei a agir enquanto você fala — pode continuar", "chip_ok")
                self._send(cand)

    # ------------------------------------------------------------------ lifecycle
    def _quit(self) -> None:
        if self.busy:
            self._stop_current("encerrando…")
        self._closed = True
        if self.continuous is not None:
            try:
                self.continuous.stop()
            except Exception:
                pass
            self.continuous = None
        self._save_position()
        self._clear_annotations()
        self._hide_subtitle()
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
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> int:
        ok_existing, _reply = popup_control("status", timeout=0.5)
        if ok_existing:
            popup_control("show")
            return 0
        self._setup_tk()
        # Runtime wires desktop + monitor; this popup is the HUD (confirmations show inline).
        self.rt = Runtime(
            self.cfg, hud=self, fake=self.fake, headless=False, no_hooks=self.no_hooks, assume_yes=self.assume_yes,
            background=self.background_override,
        )
        mon = self.rt.monitor
        self.monitor = mon
        try:
            mon.on_ptt_down = lambda: self.q.put(("ptt_down", None))
            mon.on_ptt_up = lambda: self.q.put(("ptt_up", None))
            mon.on_toggle = lambda: self.q.put(("toggle", None))
            mon.on_kill = self._hook_kill
        except Exception:
            pass
        self.rt.start()
        self._start_control_server()
        self._refresh_engine_ui()
        self._start_continuous()
        self._show(expand=False)
        if self.engine == "live" and not self.initial_ask:
            self.root.after(600, self._ensure_live)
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
