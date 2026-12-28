"""Measure local Tk presentation work in a disposable Windows desktop."""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
import tkinter as tk
from concurrent.futures import Future
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import win32api as wa
import win32con as wc
import win32gui as wg
import win32service as ws

from bemtevi import bar_ui
from bemtevi.config import Config
from bemtevi.core.types import Mode
from bemtevi.core.winapi import enable_dpi_awareness
from bemtevi.core.workspace import window_pixels
from bemtevi.popup import PopupChat
from bemtevi.ui import palette


def guard():
    desktop = ws.GetUserObjectInformation(ws.GetThreadDesktop(wa.GetCurrentThreadId()), wc.UOI_NAME)
    if not desktop.startswith("Bemtevi-QA-") or desktop != os.getenv("BENCH_DESK"):
        raise RuntimeError("Run through evals/daily_windows.py ui")
    active = ws.OpenInputDesktop(0, False, wc.DESKTOP_READOBJECTS)
    try:
        if ws.GetUserObjectInformation(active, wc.UOI_NAME).casefold() != "default":
            raise RuntimeError("Input desktop changed")
    finally:
        active.CloseDesktop()


def measure(fn, n):
    values = []
    for i in range(n):
        started = time.perf_counter()
        fn(i)
        values.append((time.perf_counter() - started) * 1000)
    return {
        "n": len(values),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(sorted(values)[max(0, len(values) - len(values) // 20 - 1)], 3),
        "samples_ms": [round(v, 3) for v in values],
    }


def render_metrics():
    p = palette("midnight")
    bar_ui.card_surface(460, 360, 24, p)
    bar_ui.pill_surface("Codex", p)
    bar_ui.mic_icon(36, p)
    return {
        "new_card_size": measure(lambda i: bar_ui.card_surface(460, 365 + i, 24, p), 40),
        "cached_pill": measure(lambda _: bar_ui.pill_surface("Codex", p), 100),
        "repeated_icon": measure(lambda _: bar_ui.mic_icon(36, p), 100),
    }


def pump(root):
    # Tk events only, no system cursor movement or global input injection.
    root.update_idletasks()
    root.update()


def snapshot(root, out, label):
    guard()
    pump(root)
    hwnd = wg.GetAncestor(root.winfo_id(), 2)
    with window_pixels(hwnd, wg.GetWindowRect(hwnd)) as img:
        img.save(out / (label + ".png"))


def popup_metrics(out, theme, scale, n):
    root = tk.Tk()
    root.withdraw()
    root.tk.call("tk", "scaling", scale * 96 / 72)
    cfg = Config()
    cfg.set("ui.theme", theme)
    cfg.set("ui.language", "en")
    cfg.set("safety.mode", "review")
    with patch.object(tk, "Tk", return_value=root):
        app = PopupChat(cfg, engine="codex", fake=True, no_hooks=True,
                        no_listen=True, expanded=True, no_activate=True, mute=True)
        app._setup_tk()
    root.deiconify()
    pump(root)
    view = app._conversation
    app._set_status(app._idle_hint())
    snapshot(root, out, theme + "-idle")

    def mode(i):
        value = (Mode.GUIDE, Mode.REVIEW, Mode.DRY_RUN)[i % 3]
        view.modes[value].event_generate("<Button-1>", x=8, y=8)
        pump(root)
        assert app.mode == value

    def draft(i):
        app.entry.delete("1.0", "end")
        app.entry.insert("1.0", "Review this document." + "\nPlease check the totals." * (i % 4))
        app._sync_composer()
        pump(root)

    for i in range(6):
        mode(i)
        draft(i)
    app.entry.delete("1.0", "end")
    app.entry.insert("1.0", "Short draft")
    app._sync_composer()
    pump(root)

    def type_key(i):
        if i % 2 == 0:
            app.entry.insert("end", "a")
        else:
            app.entry.delete("end-2c")
        app._sync_composer()
        pump(root)

    results = {"mode_click": measure(mode, n * 12), "single_line_edit": measure(type_key, n * 12),
               "edit_draft": measure(draft, n * 12)}
    app.entry.delete("1.0", "end")
    app._sync_composer()
    app.mode = Mode.REVIEW
    app._add_user("Review sales spreadsheet totals")
    app.busy = True
    for label in ("Found the open spreadsheet", "Checked 12 table values", "Compared sales columns"):
        app._add_chip(label, "chip_ok")
    app._set_status("Checking totals", "working")
    pump(root)
    results["status_burst"] = measure(
        lambda i: (app._add_chip(f"Checked sample row {i + 1}", "chip_ok"), pump(root)), n * 12,
    )
    app._add_user("Review sales spreadsheet totals")
    for label in ("Found the open spreadsheet", "Checked 12 table values", "Compared sales columns"):
        app._add_chip(label, "chip_ok")
    app._set_status("Checking totals", "working")
    snapshot(root, out, theme + "-working")
    app.rt = SimpleNamespace(human_paused=Event(), isolated=False)
    app.rt.human_paused.set()
    app._set_status("Waiting to resume", "confirm")
    snapshot(root, out, theme + "-paused")
    app.rt.human_paused.clear()
    app.rt = None
    future = Future()
    # Only this synthetic confirmation is shown in the isolated desktop.
    with patch.object(app, "_exclude_capture"), patch("winsound.PlaySound"), patch("winsound.MessageBeep"):
        app._begin_confirm("Send the sample report to the test recipient?", future, 45)
        snapshot(app._confirm_win, out, theme + "-confirm")
        app._resolve_confirm(False)
    assert future.done() and future.result() is False
    app.busy = False
    app._set_status("Window moved. Choose the window again.", "error")
    snapshot(root, out, theme + "-error")
    app._closed = True
    for job in root.tk.call("after", "info"):
        root.after_cancel(job)
    root.destroy()
    return results


def main():
    guard()
    enable_dpi_awareness()
    n = int(sys.argv[2])
    out = Path(sys.argv[3])
    sys.stdout = sys.stderr = (out / "ui.log").open("w", encoding="utf8", buffering=1)
    results = {"renderer": render_metrics()}
    for theme, scale in (("midnight", 1.0), ("aurora", 1.25), ("daylight", 1.5)):
        guard()
        results[theme] = popup_metrics(out, theme, scale, n)
    (out / "ui.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    for group, stats in results.items():
        print(group, {k: v["median_ms"] for k, v in stats.items()})
    guard()


if __name__ == "__main__":
    main()
