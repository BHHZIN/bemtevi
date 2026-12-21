"""Heads-up display: status pill, physical confirmation pill and annotations.

Tk runs in its own daemon thread; every method here is thread-safe and non-blocking
(except ask_confirm, which waits for the human answer or timeout → False).
"""

from __future__ import annotations

import queue
import threading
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

    def ask_confirm(self, text: str, timeout_s: float = 45.0) -> bool:  # pragma: no cover
        return False

    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:  # pragma: no cover
        pass

    def resolve_confirm(self, answer: bool) -> None:
        """Answer a pending ask_confirm from an external input source (e.g. global hooks)."""
        pass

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

    def ask_confirm(self, text: str, timeout_s: float = 45.0) -> bool:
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

    def __init__(self) -> None:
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
            self._yes_btn.pack(side="left", padx=(12, 4))
            self._no_btn.pack(side="left")

            root.bind("<Return>", lambda _e: self._resolve_confirm(True))
            root.bind("<Escape>", lambda _e: self._resolve_confirm(False))

            root.update_idletasks()
            try:
                root.update()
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
                    _, text, fut, timeout_s = item
                    self._begin_confirm(text, fut, timeout_s)
                elif kind == "annotate":
                    self._apply_annotate(item[1], item[2])
                elif kind == "resolve":
                    _, answer = item
                    self._finish_confirm(answer)
            except Exception:
                pass
            try:
                root.update()
            except Exception:
                break
        try:
            root.destroy()
        except Exception:
            pass

    # -- status --------------------------------------------------------------
    def status(self, text: str, state: str = "info") -> None:
        self._put("status", str(text), state)

    def _place_pill(self, extra_width: int = 0) -> None:
        root = self._root
        root.update_idletasks()
        w = root.winfo_reqwidth()
        sw = root.winfo_screenwidth()
        x = max(10, (sw - w) // 2)
        root.geometry(f"+{x}+18")

    def _apply_status(self, text: str, state: str) -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            return  # never paint over a pending confirmation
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
    _confirm_timer: str | None = None

    def ask_confirm(self, text: str, timeout_s: float = 45.0) -> bool:
        if not self._started.wait(timeout=1.0):
            return False
        fut: Future = Future()
        self._put("confirm", str(text)[:150], fut, float(timeout_s))
        try:
            return bool(fut.result(timeout=timeout_s + 3.0))
        except Exception:
            self._put("resolve", False)
            return False

    def _resolve_confirm(self, answer: bool) -> None:
        if self._confirm_fut is not None and not self._confirm_fut.done():
            self._confirm_fut.set_result(bool(answer))

    def _finish_confirm(self, answer: bool) -> None:
        self._resolve_confirm(answer)
        if self._confirm_timer:
            try:
                self._root.after_cancel(self._confirm_timer)
            except Exception:
                pass
            self._confirm_timer = None
        self._confirm_fut = None
        self._btn_row.pack_forget()
        self._apply_status("bemtevi", "info")

    def _begin_confirm(self, text: str, fut: Future, timeout_s: float) -> None:
        try:
            from winsound import MessageBeep

            MessageBeep(0)
        except Exception:
            pass
        self._confirm_fut = fut
        bg, fg, accent = self.COLORS["confirm"]
        self._frame.configure(bg=bg)
        self._dot.configure(bg=bg, fg=accent)
        self._label.configure(bg=bg, fg=fg, text=f"Confirmar: {text}")
        self._btn_row.configure(bg=bg)
        self._btn_row.pack(side="left")
        self._root.deiconify()
        self._root.attributes("-topmost", True)
        self._place_pill()
        try:
            fut.add_done_callback(lambda f: None)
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
        self._confirm_timer = self._root.after(int(timeout_s * 1000), lambda: self._finish_confirm(False))

    # -- annotations ---------------------------------------------------------
    def annotate(self, items: list[dict[str, Any]], ttl_s: float = 2.5) -> None:
        self._put("annotate", items, ttl_s)

    def resolve_confirm(self, answer: bool) -> None:
        self._put("resolve", bool(answer))

    def _clear_annotations(self) -> None:
        for job in self._ann_jobs:
            try:
                self._root.after_cancel(job)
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
        tk = self._tk
        root = self._root
        for it in items or []:
            kind = it.get("kind", "rect")
            label = str(it.get("label", ""))[:60]
            if kind == "rect":
                l, t, r, b = it["l"], it["t"], it["r"], it["b"]
                w, h = max(8, r - l), max(8, b - t)
                win = tk.Toplevel(root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                try:
                    win.attributes("-transparentcolor", self._default_bg)
                except Exception:
                    pass
                win.configure(bg=self._default_bg)
                win.geometry(f"{w + 8}x{h + 8}+{l - 4}+{t - 4}")
                for side in ("top", "bottom", "left", "right"):
                    kw = {"bg": "#ffb000", "highlightthickness": 0, "bd": 0}
                    if side in ("top", "bottom"):
                        f = tk.Frame(win, height=4, width=w + 8, **kw)
                        f.place(x=0, y=0 if side == "top" else h + 4, width=w + 8, height=4)
                    else:
                        f = tk.Frame(win, width=4, height=h + 8, **kw)
                        f.place(x=0 if side == "left" else w + 4, y=0, width=4, height=h + 8)
                if label:
                    lbl = tk.Label(win, text=label, bg="#ffb000", fg="#201600", font=("Segoe UI", 9, "bold"), padx=6)
                    lbl.place(x=6, y=-20 if t > 40 else 6)
                self._clickthrough(win)
                self._ann_windows.append(win)
            elif kind == "point":
                x, y = it["x"], it["y"]
                win = tk.Toplevel(root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                tk.Label(
                    win, text=("→ " + label) if label else "→", bg="#ffb000", fg="#201600",
                    font=("Segoe UI", 10, "bold"), padx=8, pady=3,
                ).pack()
                win.update_idletasks()
                win.geometry(f"+{int(x + 14)}+{int(y + 10)}")
                self._clickthrough(win)
                self._ann_windows.append(win)
        if self._ann_windows and ttl_s > 0:
            job = root.after(int(ttl_s * 1000), self._clear_annotations)
            self._ann_jobs.append(job)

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
