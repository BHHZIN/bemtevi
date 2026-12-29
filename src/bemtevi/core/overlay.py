"""Heads-up display: status pill, physical confirmation pill and annotations.

Tk runs in its own daemon thread; every method here is thread-safe and non-blocking
(except ask_confirm, which waits for the human answer or timeout → False).
"""

from __future__ import annotations

import math
import os
import queue
import threading
import time
from concurrent.futures import Future
from typing import Any

from .winapi import IS_WINDOWS, enable_dpi_awareness


class BaseHUD:
    def start(self) -> None:  # pragma: no cover - interface
        pass

    def stop(self) -> None:  # pragma: no cover - interface
        pass

    def status(self, text: str, state: str = "info") -> None:  # pragma: no cover
        pass

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:  # pragma: no cover
        return False

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:  # pragma: no cover
        pass

    def log(self, text: str, kind: str = "chip") -> None:
        """Append a short activity line to the visible HUD (popup transcript chip / remote feed)."""
        pass

    def say(self, text: str, ttl_s: float = 6.0) -> None:
        """Show a spoken/caption line on screen (the popup renders it as the floating subtitle)."""
        pass

    def resolve_confirm(self, answer: bool) -> None:
        """Answer a pending ask_confirm from an external input source (e.g. global hooks or voice)."""
        pass

    def confirm_pending(self) -> bool:
        """True while an ask_confirm is waiting for the human."""
        return False

    def speak(self, text: str) -> None:  # pragma: no cover
        pass


class NullHUD(BaseHUD):
    """Headless HUD. Confirmations are denied unless scripted answers are provided."""

    def __init__(self, answers: list[bool] | None = None, on_confirm=None):
        self.answers = list(answers or [])
        self.confirmations: list[str] = []
        self.on_confirm = on_confirm

    def status(self, text: str, state: str = "info") -> None:
        pass

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:
        self.confirmations.append(text)
        if self.on_confirm is not None:
            return bool(self.on_confirm(text))
        return self.answers.pop(0) if self.answers else False

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        pass

    def speak(self, text: str) -> None:
        pass


class TkHUD(BaseHUD):
    COLORS = {
        "info": ("#111318", "#e8eaf0", "#ffb000"),
        "listening": ("#0d1b2a", "#e8f1ff", "#ff4d4d"),
        "working": ("#111318", "#e8eaf0", "#ffb000"),
        "confirm": ("#3a2a00", "#fff4d6", "#ffd166"),
        "error": ("#3a1111", "#ffe3e3", "#ff6b6b"),
        "ok": ("#0f2a1a", "#e3ffe9", "#4ade80"),
    }

    def __init__(self, *, status_visible: bool = True) -> None:
        self.status_visible = status_visible
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._root = None
        self._default_bg = "#010203"
        self._ann_windows: list[Any] = []
        self._ann_jobs: list[str] = []
        self._hide_job = None
        self._started = threading.Event()
        self.ok = False

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        enable_dpi_awareness()
        self._thread = threading.Thread(target=self._run, name="bemtevi-hud", daemon=True)
        self._thread.start()
        self._started.wait(timeout=3.0)

    def stop(self) -> None:
        self._q.put(("quit",))
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    def _put(self, *item: Any) -> None:
        self._q.put(item)

    def _run(self) -> None:
        try:
            import tkinter as tk

            self._tk = tk
            root = tk.Tk()
            self._root = root
            root.withdraw()
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.configure(bg=self._default_bg)

            frame = tk.Frame(root, bg="#111318", padx=14, pady=8)
            frame.pack()
            self._dot = tk.Label(frame, text="●", fg="#ffb000", bg="#111318", font=("Segoe UI", 12, "bold"))
            self._dot.pack(side="left")
            self._label = tk.Label(
                frame, text="bemtevi", fg="#e8eaf0", bg="#111318", font=("Segoe UI", 10, "bold")
            )
            self._label.pack(side="left", padx=(8, 0))
            self._frame = frame
            self._btn_row = tk.Frame(frame, bg="#111318")
            self._yes_btn = tk.Button(
                self._btn_row, text="Sim (Enter)", command=lambda: self._resolve_confirm(True), takefocus=0,
                bg="#ffd166", fg="#201600", relief="flat", font=("Segoe UI", 9, "bold"), padx=8,
            )
            self._no_btn = tk.Button(
                self._btn_row, text="Não (Esc)", command=lambda: self._resolve_confirm(False), takefocus=0,
                bg="#2a2d35", fg="#e8eaf0", relief="flat", font=("Segoe UI", 9), padx=8,
            )
            self._count_lbl = tk.Label(
                self._btn_row, text="", bg="#3a2a00", fg="#ffe08a", font=("Segoe UI", 8, "bold"), padx=6,
            )
            self._voice_lbl = tk.Label(
                self._btn_row, text='voz: "sim" / "não"', bg="#3a2a00", fg="#c9b47a", font=("Segoe UI", 8), padx=6,
            )
            self._ring_cv = tk.Canvas(
                self._btn_row, width=30, height=30, bg="#3a2a00", highlightthickness=0, bd=0,
            )
            self._ring_cv.pack(side="left", padx=(8, 0))
            self._yes_btn.pack(side="left", padx=(12, 4))
            self._no_btn.pack(side="left")
            self._count_lbl.pack(side="left", padx=(8, 0))
            self._voice_lbl.pack(side="left")
            self._ring_cv.pack_forget()
            self._ring_cv.pack(side="left", padx=(8, 0))

            root.bind("<Return>", lambda _e: self._resolve_confirm(True))
            root.bind("<Escape>", lambda _e: self._resolve_confirm(False))
            root.bind("<Enter>", lambda _e: self._put("hover", True))
            root.bind("<Leave>", lambda _e: self._put("hover", False))

            from .annotations import AnnotationLayer

            self._ann_layer = AnnotationLayer(root, tk)
            root.update_idletasks()
            try:
                root.update()
                if not os.environ.get("BEMTEVI_CAPTURE_DEBUG"):
                    import ctypes

                    hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
                    ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
            except Exception:
                pass
            self.ok = True
        except Exception as exc:  # pragma: no cover - depends on display
            self._root = None
            import sys

            print(f"[bemtevi] HUD indisponível: {exc}", file=sys.stderr)
        finally:
            self._started.set()
        if self._root is None:
            return
        root = self._root
        while True:
            try:
                item = self._q.get(timeout=0.1)
            except queue.Empty:
                try:
                    root.update()
                except Exception:
                    break
                continue
            kind = item[0]
            try:
                if kind == "quit":
                    break
                if kind == "status":
                    self._apply_status(item[1], item[2])
                elif kind == "confirm":
                    _, text, fut, timeout_s, anchor = item
                    self._begin_confirm(text, fut, timeout_s, anchor)
                elif kind == "annotate":
                    self._apply_annotate(item[1], item[2])
                elif kind == "resolve":
                    _, answer = item
                    self._finish_confirm(answer)
                elif kind == "hover":
                    self._confirm_hover(bool(item[1]))
            except Exception:
                pass
            try:
                root.update()
            except Exception:
                break
        self.ok = False
        try:
            self._ann_layer.destroy()
        except Exception:
            pass
        try:
            root.destroy()
        finally:
            # Tcl objects must lose their final reference on this GUI thread.
            self._ann_windows.clear()
            self._root = self._frame = self._dot = self._label = self._ann_layer = None
            self._btn_row = self._yes_btn = self._no_btn = None
            self._count_lbl = self._voice_lbl = self._ring_cv = None

    # -- status --------------------------------------------------------------
    def status(self, text: str, state: str = "info") -> None:
        if self.status_visible:
            self._put("status", str(text), state)

    def _status_monitor(self) -> dict[str, Any] | None:
        """Monitor where the status pill should live: the foreground app's screen (not our own HUD)."""
        try:
            import os

            from .screen import list_monitors, monitor_for_rect
            from .winapi import get_cursor_pos, window_pid
            from .windows import foreground_window

            mons = list_monitors()
            fg = foreground_window()
            if fg is not None and window_pid(fg.hwnd) != os.getpid():
                return monitor_for_rect(fg.rect, mons)
            cx, cy = get_cursor_pos()
            return monitor_for_rect((cx, cy, cx + 1, cy + 1), mons)
        except Exception:
            return None

    _popup_check_at: float = 0.0
    _popup_check_ok: bool = False

    def _popup_is_running(self) -> bool:
        """True when the Dive Bar popup is open (its pill lives at top-center; shift ours below it)."""
        now = time.time()
        if now - self._popup_check_at < 3.0:
            return self._popup_check_ok
        running = False
        try:
            from ..popup import popup_control

            ok, _ = popup_control("status", timeout=0.12)
            running = bool(ok)
        except Exception:
            running = False
        self._popup_check_at = now
        self._popup_check_ok = running
        return running

    def _place_pill(self, extra_width: int = 0) -> None:
        root = self._root
        root.update_idletasks()
        w = root.winfo_reqwidth()
        offset = 78 if self._popup_is_running() else 18
        mon = self._status_monitor()
        if mon:
            x = int(mon["left"]) + max(10, (int(mon["width"]) - w) // 2)
            y = int(mon["top"]) + offset
        else:
            sw = root.winfo_screenwidth()
            x = max(10, (sw - w) // 2)
            y = offset
        root.geometry(f"+{x}+{y}")

    def _apply_status(self, text: str, state: str) -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return  # never paint over a pending confirmation
        if not self.status_visible:
            self._hide_pill()
            return
        bg, fg, accent = self.COLORS.get(state, self.COLORS["info"])
        self._frame.configure(bg=bg)
        self._dot.configure(bg=bg, fg=accent)
        self._label.configure(bg=bg, fg=fg, text=str(text)[:120])
        self._btn_row.pack_forget()
        self._root.deiconify()
        self._root.attributes("-topmost", True)
        self._place_pill()
        if self._hide_job:
            try:
                self._root.after_cancel(self._hide_job)
            except Exception:
                pass
            self._hide_job = None
        if state in ("ok", "info"):
            self._hide_job = self._root.after(4500, self._hide_pill)

    def _hide_pill(self) -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return
        try:
            self._root.withdraw()
        except Exception:
            pass

    # -- confirmations -------------------------------------------------------
    _confirm_fut: Future | None = None
    _confirm_tick_job: str | None = None
    _confirm_anchor: tuple[int, int] | None = None
    _confirm_deadline: float = 0.0
    _confirm_paused: bool = False
    _confirm_remaining_s: float = 0.0
    _confirm_total_s: float = 1.0

    def confirm_pending(self) -> bool:
        fut = self._confirm_fut
        return fut is not None and not fut.done()

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor: tuple[int, int] | None = None) -> bool:
        if not self._started.wait(timeout=1.0) or not self.ok:
            return False
        fut: Future = Future()
        self._put("confirm", str(text)[:170], fut, float(timeout_s), anchor)
        try:
            return bool(fut.result(timeout=timeout_s + 3.0))
        except Exception:
            self._put("resolve", False)
            return False

    def _resolve_confirm(self, answer: bool) -> None:
        self._finish_confirm(answer)

    def _place_confirm(self) -> None:
        root = self._root
        root.update_idletasks()
        w, h = int(root.winfo_reqwidth()), int(root.winfo_reqheight())
        sw, sh = int(root.winfo_screenwidth()), int(root.winfo_screenheight())
        try:
            from .annotations import _monitor_bounds_for_point, anchored_pill_position
        except Exception:
            return
        anchor = self._confirm_anchor
        if anchor is not None:
            ax, ay = int(anchor[0]), int(anchor[1])
            bounds = _monitor_bounds_for_point(ax, ay, (sw, sh))
            x, y = anchored_pill_position((ax, ay), bounds, w, h, gap=18)
        else:
            mon = self._status_monitor()
            bounds = (int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])) if mon else (0, 0, sw, sh)
            x, y = anchored_pill_position(None, bounds, w, h)
        root.geometry(f"+{x}+{y}")

    def _render_confirm_countdown(self) -> None:
        if self._confirm_fut is None:
            return
        try:
            if self._confirm_paused:
                rem_f = max(0.0, self._confirm_remaining_s)
                txt = f"⏸ {int(math.ceil(rem_f))}s pausado"
            else:
                rem_f = max(0.0, self._confirm_deadline - time.time())
                txt = f"⏱ {int(math.ceil(rem_f))}s"
            self._count_lbl.configure(text=txt)
            cv = getattr(self, "_ring_cv", None)
            if cv is not None:
                cv.delete("all")
                cv.create_oval(4, 4, 26, 26, outline="#5a4a20", width=3)
                frac = max(0.0, min(1.0, rem_f / max(0.01, self._confirm_total_s)))
                if frac > 0:
                    cv.create_arc(
                        4, 4, 26, 26, start=90, extent=-359.9 * frac, style="arc",
                        outline=("#ffd166" if self._confirm_paused else "#ffe08a"), width=4,
                    )
        except Exception:
            pass

    def _confirm_hover(self, inside: bool) -> None:
        """Hovering the confirm pill pauses the countdown; leaving resumes with the remaining time."""
        if self._confirm_fut is None or self._confirm_fut.done():
            return
        if inside and not self._confirm_paused:
            self._confirm_paused = True
            self._confirm_remaining_s = max(0.0, self._confirm_deadline - time.time())
        elif not inside and self._confirm_paused:
            self._confirm_paused = False
            self._confirm_deadline = time.time() + self._confirm_remaining_s
        self._render_confirm_countdown()
        self._confirm_tick()

    def _confirm_tick(self) -> None:
        self._confirm_tick_job = None
        if self._confirm_fut is None or self._confirm_fut.done():
            return
        if not self._confirm_paused and time.time() >= self._confirm_deadline:
            self._finish_confirm(False)
            return
        self._render_confirm_countdown()
        try:
            self._confirm_tick_job = self._root.after(150, self._confirm_tick)
        except Exception:
            self._confirm_tick_job = None

    def _begin_confirm(self, text: str, fut: Future, timeout_s: float, anchor: tuple[int, int] | None = None) -> None:
        try:
            from winsound import MessageBeep

            MessageBeep(0)
        except Exception:
            pass
        self._confirm_fut = fut
        self._confirm_anchor = anchor
        self._confirm_paused = False
        self._confirm_remaining_s = float(timeout_s)
        self._confirm_total_s = max(0.5, float(timeout_s))
        self._confirm_deadline = time.time() + float(timeout_s)
        bg, fg, accent = self.COLORS["confirm"]
        self._frame.configure(bg=bg)
        self._dot.configure(bg=bg, fg=accent)
        self._label.configure(bg=bg, fg=fg, text=f"Confirmar: {text}  ·  mouse em cima pausa")
        self._btn_row.configure(bg=bg)
        for wdg in (self._count_lbl, self._voice_lbl, getattr(self, "_ring_cv", None)):
            if wdg is None:
                continue
            try:
                wdg.configure(bg=bg)
            except Exception:
                pass
        self._count_lbl.configure(text=f"⏱ {int(math.ceil(float(timeout_s)))}s")
        self._btn_row.pack(side="left")
        self._root.deiconify()
        self._root.attributes("-topmost", True)
        self._place_confirm()
        try:
            self._root.lift()
            self._root.focus_force()
        except Exception:
            pass
        if self._hide_job:
            try:
                self._root.after_cancel(self._hide_job)
            except Exception:
                pass
            self._hide_job = None
        if self._confirm_tick_job:
            try:
                self._root.after_cancel(self._confirm_tick_job)
            except Exception:
                pass
            self._confirm_tick_job = None
        self._confirm_tick()

    def _finish_confirm(self, answer: bool) -> None:
        fut = self._confirm_fut
        if fut is None:
            return
        self._confirm_fut = None
        if not fut.done():
            try:
                fut.set_result(bool(answer))
            except Exception:
                pass
        if self._confirm_tick_job:
            try:
                self._root.after_cancel(self._confirm_tick_job)
            except Exception:
                pass
            self._confirm_tick_job = None
        self._confirm_anchor = None
        self._confirm_paused = False
        self._btn_row.pack_forget()
        self._apply_status("bemtevi", "info")

    # -- annotations ---------------------------------------------------------
    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        self._put("annotate", items, ttl_s)

    def resolve_confirm(self, answer: bool) -> None:
        self._put("resolve", bool(answer))

    def _clear_annotations(self) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is not None:
            layer.clear()

    def _apply_annotate(self, items: list[dict[str, Any]], ttl_s: float) -> None:
        layer = getattr(self, "_ann_layer", None)
        if layer is not None:
            layer.show(items, ttl_s)

    @staticmethod
    def _clickthrough(win) -> None:
        try:
            import ctypes

            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        except Exception:
            pass


def create_hud(enabled: bool = True, headless: bool = False) -> BaseHUD:
    if not enabled or headless or not IS_WINDOWS:
        return NullHUD()
    hud = TkHUD()
    hud.start()
    if not hud.ok:
        return NullHUD()
    return hud
