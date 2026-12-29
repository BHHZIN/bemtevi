"""Shared, explicit launch configuration for paired real-window evaluations."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path


def launcher_version() -> tuple[Path, str]:
    launcher = Path(os.environ.get("BEMTEVI_BENCH_LAUNCHER", str(Path(sys.executable).with_name("bemtevi.exe"))))
    if not launcher.is_file():
        raise RuntimeError("Requested Bemtevi launcher is unavailable.")
    version = subprocess.run([str(launcher), "--version"], check=True, capture_output=True, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip().removeprefix("bemtevi ")
    expected = os.environ.get("BEMTEVI_BENCH_VERSION")
    if expected and version != expected:
        raise RuntimeError(f"Required Bemtevi {expected}, selected {version}.")
    return launcher, version


def transport() -> str:
    route = os.environ.get("BEMTEVI_BENCH_TRANSPORT", "messages")
    if route not in ("messages", "cdp"):
        raise ValueError("Benchmark transport must be messages or cdp.")
    return route


def managed_browser(folder: Path, url: str):
    """Return the authorized page window in the same disposable desktop/job."""
    from bemtevi.core.browser_cdp import launch_managed_browser

    binding = launch_managed_browser(folder / "profile" / "managed-browsers", url,
                                     window_rect=(-1530, 30, -370, 970))
    return None, binding.hwnd, binding.pid


@contextmanager
def operator_audit(folder: Path):
    """Sample the physical pointer on the operator desktop, without moving it."""
    import win32gui

    stop = threading.Event()
    audit = dict.fromkeys(("samples", "cursor_movement_samples", "suppressed_samples", "read_errors"), 0)

    def sample():
        last = None
        while not stop.wait(.05):
            try:
                flags, _, position = win32gui.GetCursorInfo()
                audit["samples"] += 1
                audit["cursor_movement_samples"] += int(last is not None and position != last)
                audit["suppressed_samples"] += int(bool(flags & 2))
                last = position
            except Exception:
                audit["read_errors"] += 1

    observer = threading.Thread(target=sample, daemon=True)
    observer.start()
    try:
        yield
    finally:
        stop.set()
        observer.join(timeout=1)
        path = folder / "cursor-audit.json"
        path.write_text(json.dumps(audit, indent=2), encoding="utf-8")
