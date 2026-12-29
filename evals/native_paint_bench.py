"""Autonomous native Microsoft Paint benchmark, with protected window input.

The operator creates only the initial document. The model uses the ordinary MCP
tools and the visible application. No touch/global input or RDP is enabled.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from jspaint_bench import capture_score, cursor_audit, find_canvas, initial_document, run_model


def open_paint(folder: Path, document):
    import win32con
    import win32gui
    import win32process

    source = folder / "Bemtevi-Miku-benchmark.png"
    document.save(source)
    foreground = win32gui.GetForegroundWindow()
    old = set()
    win32gui.EnumWindows(lambda hwnd, _: old.add(hwnd), None)
    alias = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WindowsApps/mspaint.exe"
    if not alias.is_file():
        raise RuntimeError("Microsoft Paint app alias is not available.")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    subprocess.Popen([str(alias), str(source)], startupinfo=startup)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        found = []

        def visit(hwnd, _, found=found):
            if (hwnd not in old and win32gui.IsWindowVisible(hwnd)
                    and win32gui.GetClassName(hwnd) == "MSPaintApp"
                    and source.name in win32gui.GetWindowText(hwnd)):
                found.append(hwnd)

        win32gui.EnumWindows(visit, None)
        if len(found) == 1:
            hwnd = found[0]
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940,
                                  win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW)
            if foreground and win32gui.GetForegroundWindow() == hwnd and win32gui.IsWindow(foreground):
                try:
                    win32gui.SetForegroundWindow(foreground)
                except Exception:
                    pass
            return hwnd, win32process.GetWindowThreadProcessId(hwnd)[1]
        time.sleep(.2)
    raise RuntimeError("Could not identify the new disposable Paint window.")


def main():
    import win32gui

    from bemtevi.core.workspace import window_pixels

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--launcher", required=True, type=Path)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--mode", choices=("replica", "original"), default="replica")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--keep-window", action="store_true")
    args = parser.parse_args()
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    document, reference = initial_document(args.reference, args.mode)
    hwnd, pid = open_paint(folder, document)
    rect = win32gui.GetWindowRect(hwnd)
    origin = None
    for _ in range(60):
        with window_pixels(hwnd, rect) as screenshot:
            initial = screenshot.copy()
        origin = find_canvas(initial, document, reference, args.mode)
        if origin is not None:
            break
        time.sleep(.25)
    initial.save(folder / "initial.png")
    if origin is None:
        raise RuntimeError("Paint did not display the initial document at native pixel scale.")
    (folder / "target-audit.json").write_text(json.dumps({"hwnd": hwnd, "pid": pid, "rect": rect,
        "origin": origin, "application": "Microsoft Paint"}), encoding="utf-8")
    audit = dict.fromkeys(("samples", "cursor_movement_samples", "suppressed_samples",
                           "target_foreground_samples", "read_errors"), 0)
    stop = threading.Event()
    observer = threading.Thread(target=cursor_audit, args=(folder, stop, audit), daemon=True)
    observer.start()
    try:
        report = run_model(folder, hwnd, pid, origin, document, reference, args.mode, args.timeout, "medium",
                           launcher=args.launcher, expected_version=args.expected_version, transport="auto",
                           tool_names=("bemtevi_observe", "bemtevi_act"), native_paint=True,
                           stop_check=lambda: bool(audit["suppressed_samples"]))
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "final.png")
            report["score"] = capture_score(image, origin, document, reference, args.mode, folder)
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        # A modified drawing remains visible and unsaved. Close a blank,
        # unchanged benchmark document only when the operator requested cleanup.
        if not args.keep_window and report["score"]["ink_pixels"] == 0 and report["score"].get("reference_preserved", True):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
    finally:
        stop.set()
        observer.join(timeout=1)
        (folder / "cursor-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(json.dumps({"version": report["version"], "elapsed_s": report["elapsed_s"],
                      "score": report["score"], "stop_reason": report["stop_reason"]}, indent=2))


if __name__ == "__main__":
    main()
