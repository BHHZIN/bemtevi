"""Qualify Windows 11 monitor-mapped pen on an invisible lab window station.

The worker belongs to a newly created non-interactive station and desktop. It
creates its own synthetic drawing window; the controller only samples physical
cursor feedback and the operator's active desktop. There is no RDP, desktop
switch, SendInput, or test against a real application. A refusal is a negative
result and never certifies the protected input route.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes
from dataclasses import asdict
from pathlib import Path

from bemtevi import __version__
from bemtevi.core.monitor_pen import (
    PEN_LAB_PREFIX,
    MonitorPenLab,
    lab_scope,
    monitor_pen_capability,
    pen_gesture,
    probe_device_creation,
)


def worker(out: Path, monitor: int, rect: tuple[int, int, int, int], origin: tuple[int, int], *, creation_only=False):
    import win32api
    import win32con as con
    import win32gui as gui

    from bemtevi.core.winapi import enable_dpi_awareness

    enable_dpi_awareness()
    events = {"down": 0, "update": 0, "up": 0, "mouse_down": 0, "mouse_up": 0}
    path = []
    cursor = (0, 0)
    active = False

    def wndproc(hwnd, message, wparam, lparam):
        nonlocal active, cursor
        if message in (0x246, 0x245, 0x247):  # WM_POINTERDOWN, UPDATE, UP
            name = {0x246: "down", 0x245: "update", 0x247: "up"}[message]
            events[name] += 1
            # Screen coordinates encoded by the actual target-window message.
            point = (ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value)
            cursor = gui.ScreenToClient(hwnd, point)
            if message == 0x246:
                active = True
            if active:
                path.append(cursor)
                gui.InvalidateRect(hwnd, None, False)
            if message == 0x247:
                active = False
            return 0
        if message in (con.WM_LBUTTONDOWN, con.WM_LBUTTONUP):
            events["mouse_down" if message == con.WM_LBUTTONDOWN else "mouse_up"] += 1
        if message == con.WM_PAINT:
            dc, paint = gui.BeginPaint(hwnd)
            try:
                gui.FillRect(dc, gui.GetClientRect(hwnd), con.COLOR_WINDOW + 1)
                if len(path) >= 2:
                    gui.Polyline(dc, path)
            finally:
                gui.EndPaint(hwnd, paint)
            return 0
        return gui.DefWindowProc(hwnd, message, wparam, lparam)

    cls = gui.WNDCLASS()
    cls.hInstance = win32api.GetModuleHandle(None)
    cls.lpszClassName = "BemteviMonitorPenFixture" + uuid.uuid4().hex
    cls.lpfnWndProc = wndproc
    gui.RegisterClass(cls)
    l, t, r, b = rect
    x, y = l + 30, t + 30
    width, height = min(320, r - x - 10), min(240, b - y - 10)
    hwnd = gui.CreateWindowEx(con.WS_EX_NOACTIVATE, cls.lpszClassName, "Bemtevi Pen Fixture", con.WS_POPUP,
                              x, y, width, height, 0, 0, cls.hInstance, None)
    result = {"version": __version__, "capability": asdict(monitor_pen_capability()),
              "fixture": "inactive private desktop (creation only)" if creation_only else "invisible private window station",
              "created": False, "injected": False,
              "verified": False, "independent": False, "error": None, "events": events}
    try:
        if creation_only:
            probe_device_creation(hwnd, monitor)
            result["created"] = True
            return
        lab_scope(hwnd)
        gui.ShowWindow(hwnd, con.SW_SHOWNOACTIVATE)
        gui.UpdateWindow(hwnd)
        target = tuple(gui.GetWindowRect(hwnd))
        points = [(x + 45, y + 45), (x + 90, y + 70), (x + 130, y + 100)]

        def guard():
            lab_scope(hwnd)
            if tuple(gui.GetWindowRect(hwnd)) != target:
                raise RuntimeError("Lab fixture moved")

        def pause(duration):
            time.sleep(duration)
            gui.PumpWaitingMessages()

        with MonitorPenLab(hwnd, monitor) as device:
            result["created"] = True
            pen_gesture(points, rect, target, origin, emit=device.emit, guard=guard, pause=pause)
            result["injected"] = True
            for _ in range(5):
                pause(.025)
        result["verified"] = (events["down"] == 1 and events["up"] == 1 and len(set(path)) >= 2)
        result["distinct_stroke_points"] = len(set(path))
    except (OSError, RuntimeError, ValueError) as exc:
        result["error"] = {"message": str(exc), "winerror": getattr(exc, "winerror", None)}
    finally:
        gui.DestroyWindow(hwnd)
        gui.UnregisterClass(cls.lpszClassName, cls.hInstance)
        (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf8")


def run_lab(out: Path):
    import win32api
    import win32con as con
    import win32event
    import win32gui
    import win32job
    import win32process
    from pokelegacy_bench import input_desktop_name

    api = ctypes.WinDLL("user32", use_last_error=True)
    api.GetProcessWindowStation.restype = wintypes.HANDLE
    api.CreateWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.CreateWindowStationW.restype = wintypes.HANDLE
    api.SetProcessWindowStation.argtypes = [wintypes.HANDLE]
    api.SetProcessWindowStation.restype = wintypes.BOOL
    api.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, ctypes.c_void_p]
    api.CreateDesktopW.restype = wintypes.HANDLE
    api.CloseDesktop.argtypes = [wintypes.HANDLE]
    api.CloseWindowStation.argtypes = [wintypes.HANDLE]
    original = api.GetProcessWindowStation()
    initial_input = input_desktop_name()
    monitors = [(int(m), tuple(rect)) for m, _, rect in win32api.EnumDisplayMonitors()]
    secondary = [entry for entry in monitors if not win32api.GetMonitorInfo(entry[0])["Flags"] & 1]
    monitor, rect = (secondary or monitors)[0]
    origin = (api.GetSystemMetrics(con.SM_XVIRTUALSCREEN), api.GetSystemMetrics(con.SM_YVIRTUALSCREEN))
    station_name = PEN_LAB_PREFIX + uuid.uuid4().hex
    station = api.CreateWindowStationW(station_name, 0, 0xF037F, None)
    if not station:
        raise ctypes.WinError(ctypes.get_last_error())
    desktop = None
    job = None
    ph = th = None
    audit = {"samples": 0, "desktop_changes": 0, "cursor_suppressed": 0, "operator_moves": 0,
             "fixture_foreground": 0}
    try:
        if not api.SetProcessWindowStation(station):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            desktop = api.CreateDesktopW("Fixture", None, None, 0, 0xF01FF, None)
            if not desktop:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if not api.SetProcessWindowStation(original):
                raise ctypes.WinError(ctypes.get_last_error())

        job = win32job.CreateJobObject(None, station_name)
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        si = win32process.STARTUPINFO()
        si.lpDesktop = station_name + "\\Fixture"
        si.dwFlags = con.STARTF_USESHOWWINDOW
        si.wShowWindow = con.SW_HIDE
        command = [sys.executable, str(Path(__file__).resolve()), "--out", str(out), "--worker",
                   "--monitor", str(monitor), "--rect", *map(str, rect), "--origin", *map(str, origin)]
        env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1", BEMTEVI_NO_AUTOSTART="1")
        ph, th, pid, _ = win32process.CreateProcess(sys.executable, subprocess.list2cmdline(command), None, None,
            False, con.CREATE_UNICODE_ENVIRONMENT | con.CREATE_SUSPENDED | con.CREATE_NO_WINDOW, env, str(out), si)
        win32job.AssignProcessToJobObject(job, ph)
        win32process.ResumeThread(th)
        deadline = time.monotonic() + 20
        previous = None
        while win32event.WaitForSingleObject(ph, 10) != 0:
            audit["samples"] += 1
            if input_desktop_name() != initial_input:
                audit["desktop_changes"] += 1
                raise RuntimeError("The operator's input desktop changed")
            flags, _, point = win32gui.GetCursorInfo()
            audit["cursor_suppressed"] += bool(flags & 2)
            audit["operator_moves"] += previous is not None and point != previous
            previous = point
            fg = win32gui.GetForegroundWindow()
            if fg and win32process.GetWindowThreadProcessId(fg)[1] == pid:
                audit["fixture_foreground"] += 1
                raise RuntimeError("Fixture leaked to the active desktop")
            if time.monotonic() >= deadline:
                raise TimeoutError("Pen qualification worker timed out")
        if win32process.GetExitCodeProcess(ph):
            raise RuntimeError("Pen qualification worker failed")
    finally:
        if job is not None:
            job.Close()
        for handle in (th, ph):
            if handle is not None:
                handle.Close()
        if desktop:
            api.CloseDesktop(desktop)
        api.CloseWindowStation(station)
        (out / "desktop-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf8")


def run_creation_only(out):
    """If station creation is denied, use a private desktop solely to test the factory."""
    import win32api
    import win32con as con
    import win32gui
    from pokelegacy_bench import input_desktop_name, private_desktop

    monitors = [(int(m), tuple(rect)) for m, _, rect in win32api.EnumDisplayMonitors()]
    secondary = [entry for entry in monitors if not win32api.GetMonitorInfo(entry[0])["Flags"] & 1]
    monitor, rect = (secondary or monitors)[0]
    origin = (win32api.GetSystemMetrics(con.SM_XVIRTUALSCREEN), win32api.GetSystemMetrics(con.SM_YVIRTUALSCREEN))
    stop = threading.Event()
    initial_input = input_desktop_name()
    audit = {"cursor_samples": 0, "cursor_suppressed": 0, "operator_moves": 0, "sampling_errors": 0,
             "input_desktop_changes": 0}

    def sample():
        previous = None
        while not stop.is_set():
            try:
                flags, _, point = win32gui.GetCursorInfo()
                audit["cursor_samples"] += 1
                audit["cursor_suppressed"] += bool(flags & 2)
                audit["operator_moves"] += previous is not None and point != previous
                audit["input_desktop_changes"] += input_desktop_name() != initial_input
                previous = point
            except Exception:
                audit["sampling_errors"] += 1
            stop.wait(.01)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        private_desktop(out, True, 15, worker_script=Path(__file__).resolve(), worker_args=("--creation-only",
            "--monitor", str(monitor), "--rect", *map(str, rect), "--origin", *map(str, origin)))
    finally:
        stop.set()
        thread.join(1)
        audit["input_desktop_changes"] += input_desktop_name() != initial_input
        (out / "cursor-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--creation-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--monitor", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--rect", type=int, nargs=4, help=argparse.SUPPRESS)
    parser.add_argument("--origin", type=int, nargs=2, help=argparse.SUPPRESS)
    opts = parser.parse_args()
    out = opts.out.resolve()
    if opts.worker:
        worker(out, opts.monitor, tuple(opts.rect), tuple(opts.origin), creation_only=opts.creation_only)
    else:
        out.mkdir(parents=True, exist_ok=False)
        try:
            run_lab(out)
        except Exception as exc:
            if not (out / "result.json").exists():
                # Never elevate privileges to create an invisible station. The
                # fallback can inspect device creation, but sends zero frames.
                (out / "lab-setup-error.json").write_text(json.dumps({"message": str(exc),
                    "winerror": getattr(exc, "winerror", None)}, indent=2), encoding="utf8")
                run_creation_only(out)
                result = json.loads((out / "result.json").read_text(encoding="utf8"))
                result["lab_setup_error"] = {"message": str(exc), "winerror": getattr(exc, "winerror", None)}
                (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf8")
            else:
                raise
        print((out / "result.json").read_text(encoding="utf8"))


if __name__ == "__main__":
    main()
