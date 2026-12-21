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

ENGINES = ("dive", "opencode", "hermes")
ENGINE_LABEL = {"dive": "Dive", "opencode": "OpenCode", "hermes": "Hermes"}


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
        # Wait briefly so a fast failure (missing display etc.) is less likely to be silent.
        time.sleep(0.4)
        msg = "bemtevi: popup aberto"
        _ = reply, quiet
        return True, msg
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
        expanded: bool = True,
        assume_yes: bool = False,
        initial_ask: str | None = None,
    ):
        self.cfg = config or Config.load()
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

    def ask_confirm(self, text: str, timeout_s: float = 45.0) -> bool:
        if self._closed:
            return False
        fut: Future = Future()
        self.q.put(("hud_confirm", (str(text), fut, float(timeout_s))))
        try:
            return bool(fut.result(timeout=timeout_s + 4.0))
        except Exception:
            self.q.put(("hud_resolve", False))
            return False

    def resolve_confirm(self, answer: bool) -> None:
        self.q.put(("hud_resolve", bool(answer)))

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

        # ---- header (drag handle + title + engine chips + controls)
        header = tk.Frame(main, bg=BG, padx=8, pady=6)
        header.pack(fill="x")
        self._header = header
        grip = tk.Label(header, text="⠿", bg=BG, fg=DIM, font=("Segoe UI", 10), cursor="fleur")
        grip.pack(side="left")
        title = tk.Label(header, text="🐦 bemtevi", bg=BG, fg=ACCENT, font=("Segoe UI", 10, "bold"), cursor="fleur")
        title.pack(side="left", padx=(4, 8))
        self._dot = tk.Label(header, text="●", bg=BG, fg=DIM, font=("Segoe UI", 8))
        self._dot.pack(side="left")

        close_btn = tk.Label(header, text="✕", bg=PANEL2, fg=DIM, font=("Segoe UI", 9), padx=6, pady=2, cursor="hand2")
        close_btn.pack(side="right", padx=(4, 0))
        close_btn.bind("<Button-1>", lambda _e: self._hide())
        self.btn_expand = tk.Label(header, text="▴", bg=PANEL2, fg=FG, font=("Segoe UI", 9, "bold"), padx=6, pady=2, cursor="hand2")
        self.btn_expand.pack(side="right", padx=(4, 0))
        self.btn_expand.bind("<Button-1>", lambda _e: self._set_expanded(not self.expanded))
        self.btn_mic = tk.Label(header, text="🎤", bg=PANEL2, fg=FG, font=("Segoe UI", 9), padx=6, pady=2, cursor="hand2")
        self.btn_mic.pack(side="right", padx=(4, 0))

        # engine chips (between the title and the buttons)
        for eng in ("dive", "opencode", "hermes"):
            b = tk.Label(header, text=ENGINE_LABEL[eng], bg=PANEL, fg=DIM, font=("Segoe UI", 8, "bold"), padx=5, pady=3, cursor="hand2")
            b.pack(side="left", padx=(3, 0))
            b.bind("<Button-1>", lambda _e, e=eng: self._set_engine(e))
            self.engine_btns[eng] = b

        for w in (grip, title, header):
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
        hint = tk.Label(body, text="Enter envia · segure Ctrl+Alt+Espaço para falar · Ctrl+Alt+B abre/fecha", bg=BG, fg="#5f677a", font=("Segoe UI", 7))
        hint.pack(fill="x", padx=12, pady=(0, 6))

        # mic button = push-to-talk (hold)
        self.btn_mic.bind("<ButtonPress-1>", lambda _e: self.q.put(("ptt_down", None)))
        self.btn_mic.bind("<ButtonRelease-1>", lambda _e: self.q.put(("ptt_up", None)))

        root.bind("<Escape>", self._on_escape)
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
        h = self._header_h() if not self.expanded else self._h
        w = self._w
        x, y = getattr(self, "_pos", (40, 22))
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.update_idletasks()

    def _header_h(self) -> int:
        try:
            self.root.update_idletasks()
            return max(40, self._header.winfo_reqheight() + 2)
        except Exception:
            return 42

    # ------------------------------------------------------------------ visibility / expand
    def _set_expanded(self, flag: bool, first: bool = False) -> None:
        self.expanded = bool(flag)
        if self.expanded:
            if not self._body.winfo_ismapped():
                self._body.pack(fill="both", expand=True)
            self._place()
        else:
            if self._body.winfo_ismapped():
                self._body.pack_forget()
            self._place()
        try:
            self.btn_expand.configure(text="▴" if self.expanded else "▾")
        except Exception:
            pass
        if self.expanded and not first:
            self._show(expand=False)

    def _exclude_capture(self, win) -> None:
        if not IS_WINDOWS:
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
    def _set_status(self, text: str, state: str = "info") -> None:
        color = {"info": DIM, "working": ACCENT, "listening": "#ff5d5d", "ok": OK, "error": ERR, "confirm": WARN}.get(state, DIM)
        try:
            self.status_lbl.configure(text=str(text)[:130], fg=color)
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
        if self.engine == "dive":
            hint = f"Dive · {self.planner} · {self.mode.value}"
        elif self.engine == "hermes":
            hint = "Hermes Agent · skill bemtevi" + (" · retomando conversa" if self.hermes_session else "")
        else:
            hint = "OpenCode CLI · " + (self.cwd or os.getcwd())
        self._set_status(hint, "info")

    def _set_engine(self, eng: str) -> None:
        if eng == self.engine:
            return
        if self.busy:
            self._add_chip("pare a tarefa atual antes de trocar de motor (■ parar ou Esc×2)", "chip_warn")
            return
        self.engine = eng
        self._refresh_engine_ui()
        self._add_assistant(f"— motor: {ENGINE_LABEL[eng]} —", tag="note")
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
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._add_chip("responda a confirmação primeiro (Enter = sim, Esc = não)", "chip_warn")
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
        self._set_status("bemtevi pensando…", "working")

        def cb(ev: dict[str, Any]) -> None:
            self.q.put(("dive_event", ev))

        try:
            res = self.rt.run_goal(
                text, background=True, mode=self.mode, planner=self.planner, decider=self.decider,
                use_instant=True, interactive=False, on_event=cb, label=text[:40],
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
            self._engine_run = None
            self._finish_busy()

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
        self._sync_buttons()
        if self._confirm_fut is None:
            try:
                self.confirm_bar.pack_forget()
            except Exception:
                pass

    def _stop_current(self, reason: str = "parado") -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._resolve_confirm(False)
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
        self._clear_transcript()
        self._add_assistant("Nova conversa. O que você quer fazer?", tag="note")
        self._refresh_engine_ui()
        try:
            self.entry.focus_set()
        except Exception:
            pass

    # ------------------------------------------------------------------ confirmations (HUD)
    def _begin_confirm(self, text: str, fut: Future, timeout_s: float) -> None:
        if not self.expanded:
            self._set_expanded(True)
        self._show(expand=False)
        self._confirm_fut = fut
        self._confirm_text = text
        try:
            from winsound import MessageBeep

            MessageBeep(0)
        except Exception:
            pass
        try:
            self.confirm_lbl.configure(text=f"Confirmar? {text}")
            self.confirm_bar.pack(fill="x", padx=10, pady=(6, 0), before=self._entry_frame.master)
        except Exception:
            pass
        self._set_status("aguardando sua confirmação… (Enter = sim, Esc = não)", "confirm")
        if self._confirm_timer is not None:
            try:
                self.root.after_cancel(self._confirm_timer)
            except Exception:
                pass
        self._confirm_timer = self.root.after(int(timeout_s * 1000), lambda: self._resolve_confirm(False))

    def _resolve_confirm(self, answer: bool) -> None:
        fut = self._confirm_fut
        self._confirm_fut = None
        if self._confirm_timer is not None:
            try:
                self.root.after_cancel(self._confirm_timer)
            except Exception:
                pass
            self._confirm_timer = None
        try:
            self.confirm_bar.pack_forget()
        except Exception:
            pass
        if fut is not None and not fut.done():
            fut.set_result(bool(answer))

    # ------------------------------------------------------------------ annotations
    def _clickthrough(self, win) -> None:
        if not IS_WINDOWS:
            return
        try:
            import ctypes

            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            GWL_EXSTYLE = -20
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x80 | 0x08000000)
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)
        except Exception:
            pass

    def _clear_annotations(self) -> None:
        for job in self._ann_jobs:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._ann_jobs.clear()
        for w in self._ann_windows:
            try:
                w.destroy()
            except Exception:
                pass
        self._ann_windows.clear()

    def _apply_annotate(self, items: list[dict[str, Any]], ttl_s: float) -> None:
        self._clear_annotations()
        if not items:
            return
        tk = self._tk
        root = self.root
        for it in items:
            kind = it.get("kind", "rect")
            label = str(it.get("label", ""))[:60]
            if kind == "rect":
                l, t, r, b = it["l"], it["t"], it["r"], it["b"]
                w, h = max(8, r - l), max(8, b - t)
                win = tk.Toplevel(root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                try:
                    win.attributes("-transparentcolor", _KEY)
                except Exception:
                    pass
                win.configure(bg=_KEY)
                win.geometry(f"{w + 8}x{h + 8}+{l - 4}+{t - 4}")
                for side in ("top", "bottom", "left", "right"):
                    if side in ("top", "bottom"):
                        fr = tk.Frame(win, bg=ACCENT, bd=0, highlightthickness=0)
                        fr.place(x=0, y=0 if side == "top" else h + 4, width=w + 8, height=4)
                    else:
                        fr = tk.Frame(win, bg=ACCENT, bd=0, highlightthickness=0)
                        fr.place(x=0 if side == "left" else w + 4, y=0, width=4, height=h + 8)
                if label:
                    tk.Label(win, text=label, bg=ACCENT, fg="#201600", font=("Segoe UI", 9, "bold"), padx=6).place(x=6, y=-20 if t > 40 else 6)
                self._clickthrough(win)
                self._ann_windows.append(win)
            elif kind == "point":
                x, y = it["x"], it["y"]
                win = tk.Toplevel(root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                tk.Label(win, text=("→ " + label) if label else "→", bg=ACCENT, fg="#201600", font=("Segoe UI", 10, "bold"), padx=8, pady=3).pack()
                win.update_idletasks()
                win.geometry(f"+{int(x + 14)}+{int(y + 10)}")
                self._clickthrough(win)
                self._ann_windows.append(win)
        if self._ann_windows and ttl_s > 0:
            self._ann_jobs.append(root.after(int(ttl_s * 1000), self._clear_annotations))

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
        if not self.expanded:
            self._set_expanded(True)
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
            text, fut, timeout_s = payload
            self._begin_confirm(text, fut, timeout_s)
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
        elif kind == "voice_text":
            self._transcribing = False
            try:
                self.btn_mic.configure(bg=PANEL2, fg=FG)
            except Exception:
                pass
            text = str(payload or "").strip()
            if not text:
                self._set_status("não entendi — tente de novo", "error")
                return
            self._set_status(f'🎤 "{text[:70]}"', "info")
            self._send(text)
        elif kind == "ctl_ask":
            text = str(payload or "").strip()
            if text:
                if not self.expanded:
                    self._set_expanded(True)
                self._show(expand=False)
                self._send(text)
        elif kind == "ctl_transcript":
            try:
                payload.set_result(self.text.get("1.0", "end"))
            except Exception:
                pass
        elif kind == "ctl":
            if payload == "show":
                self._show(expand=True)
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
                self._show(expand=True)
            elif not self.expanded:
                self._set_expanded(True)
            else:
                self._hide()
        except Exception:
            pass

    def _hook_kill(self) -> None:
        self.q.put(("kill", None))

    # ------------------------------------------------------------------ lifecycle
    def _quit(self) -> None:
        if self.busy:
            self._stop_current("encerrando…")
        self._closed = True
        self._save_position()
        self._clear_annotations()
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
        self._setup_tk()
        # Runtime wires desktop + monitor; this popup is the HUD (confirmations show inline).
        self.rt = Runtime(
            self.cfg, hud=self, fake=self.fake, headless=False, no_hooks=self.no_hooks, assume_yes=self.assume_yes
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
        self._show(expand=True)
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
