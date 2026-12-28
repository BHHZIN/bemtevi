"""Run repeatable Windows application tasks in a temporary non-input desktop.

Only the bundled fixture runs here. It never switches desktops. The worker
uses local, disposable profiles and never opens the user's documents.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def run(task, trials, out, scratch, reverse=False, case=None):
    import win32api
    import win32con as wc
    import win32event as we
    import win32job as wj
    import win32process as wp
    import win32service as ws

    def current():
        d = ws.OpenInputDesktop(0, False, wc.DESKTOP_READOBJECTS)
        try:
            return ws.GetUserObjectInformation(d, wc.UOI_NAME)
        finally:
            d.CloseDesktop()

    if current().casefold() != "default":
        raise RuntimeError("Use an unlocked Windows desktop")
    monitors = [win32api.GetMonitorInfo(h) for h, _, _ in win32api.EnumDisplayMonitors()]
    if task != "ui" and not any(
        m["Monitor"][0] <= -1700
        and m["Monitor"][2] >= -640
        and m["Monitor"][1] <= 92
        and m["Monitor"][3] >= 852
        and not m["Flags"] & 1
        for m in monitors
    ):
        raise RuntimeError("This calibration needs a secondary monitor to the left.")
    name = "Bemtevi-QA-" + uuid.uuid4().hex
    acc = (
        wc.DESKTOP_READOBJECTS
        | wc.DESKTOP_CREATEWINDOW
        | wc.DESKTOP_CREATEMENU
        | wc.DESKTOP_ENUMERATE
        | wc.DESKTOP_WRITEOBJECTS
    )
    desktop = ws.CreateDesktop(name, 0, acc, None)
    job = wj.CreateJobObject(None, name)
    info = wj.QueryInformationJobObject(job, wj.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= wj.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    wj.SetInformationJobObject(job, wj.JobObjectExtendedLimitInformation, info)
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + name
    si.dwFlags = wc.STARTF_USESHOWWINDOW
    si.wShowWindow = wc.SW_HIDE
    env = {
        k: v
        for k, v in os.environ.items()
        if not any(word in k.upper() for word in ("SECRET", "PASSWORD", "TOKEN", "API_KEY"))
    }
    env.update(
        BENCH_DESK=name,
        BENCH_REVERSE="1" if reverse else "0",
        BENCH_CASE=case or "",
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
        BEMTEVI_NO_AUTOSTART="1",
        BEMTEVI_HOME=str(scratch / "home"),
        BEMTEVI_NO_VOICE="1",
        BEMTEVI_NATIVE="0",
        HERMES_CUA_DRIVER_CMD=shutil.which("cua-driver") or "",
        HERMES_HOME=str(scratch / "hermes"),
        HERMES_DISABLE_LAZY_INSTALLS="1",
        HERMES_NO_AUTO_UPDATE="1",
        CUA_DRIVER_RS_TELEMETRY_ENABLED="0",
    )
    if task.startswith("hermes-live-"):
        # Pass only the explicitly selected provider credential to the isolated
        # worker. It removes this variable before starting any test app.
        env["BENCH_DEEPSEEK_KEY"] = os.environ["OPENCODE_API_KEY"]
    worker = Path(__file__).resolve().parent / "fixtures" / (
        {"agents": "team_worker.py", "ui": "ui_worker.py"}.get(task, "daily_worker.py")
    )
    cmd = [sys.executable, "-u", str(worker), task, str(trials), str(out), str(scratch)]
    ph, th, pid, tid = wp.CreateProcess(
        sys.executable,
        subprocess.list2cmdline(cmd),
        None,
        None,
        False,
        wc.CREATE_UNICODE_ENVIRONMENT | wc.CREATE_SUSPENDED | wc.CREATE_NO_WINDOW,
        env,
        os.getcwd(),
        si,
    )
    try:
        try:
            wj.AssignProcessToJobObject(job, ph)
        except Exception:
            win32api.TerminateProcess(ph, 1)
            raise
        wp.ResumeThread(th)
        deadline = time.monotonic() + 240 + trials * (1200 if task.startswith(("terra-", "hermes-live-")) else 90)
        while we.WaitForSingleObject(ph, 400) != 0:
            if current().casefold() != "default" or time.monotonic() >= deadline:
                raise RuntimeError("Desktop changed or benchmark timeout")
        if wp.GetExitCodeProcess(ph):
            raise RuntimeError(f"Worker failed. See {out / (task + '.log')}")
    finally:
        job.Close()
        th.Close()
        ph.Close()
        desktop.CloseDesktop()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("task", choices=("agents", "ui", "office", "workbooks", "documents", "edge", "dialog", "relayout", "read",
                                     "terra-edge", "terra-office", "hermes-live-edge", "hermes-live-office",
                                     "vision-check", "pending", "pointer"))
    ap.add_argument("--trials", type=int, choices=range(1, 11))
    ap.add_argument("--reverse", action="store_true", help="Reverse the initial order of the two executors.")
    ap.add_argument("--case", choices=("orders", "contact", "calendar", "writer", "bold", "sheet"),
                    help="Repeat one case from a Hermes live group with a fresh fixture.")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    if args.trials is None:
        args.trials = 1 if args.task.startswith(("terra-", "hermes-live-")) else 5
    if args.case:
        cases = {"hermes-live-edge": {"orders", "contact", "calendar"},
                 "hermes-live-office": {"writer", "bold", "sheet"}}
        if args.case not in cases.get(args.task, set()):
            ap.error("--case must belong to the selected Hermes live group")
    if sys.platform != "win32" or not __debug__:
        ap.error("Use Python for Windows without -O.")
    if not args.task.startswith("hermes-live-") and args.task not in ("agents", "ui", "dialog", "relayout", "read", "pending", "pointer") and not (
        os.getenv("BENCH_HERMES") and shutil.which("cua-driver")
    ):
        ap.error("Set BENCH_HERMES to the installed Hermes Agent directory and install cua-driver")
    if args.task.startswith("terra-") and not shutil.which("codex"):
        ap.error("The autonomous benchmark requires the signed-in Codex CLI.")
    if args.task.startswith("hermes-live-") and not (
        os.getenv("OPENCODE_API_KEY") and os.getenv("BENCH_HERMES_RUNTIME")
        and os.getenv("BENCH_HERMES_PYTHON") and shutil.which("cua-driver")
    ):
        ap.error("Set OPENCODE_API_KEY and the isolated Hermes runtime directory and interpreter paths; install cua-driver.")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / (args.task + ".log")).exists():
        ap.error("Use a new output directory for each run")
    with tempfile.TemporaryDirectory(prefix="bemtevi-daily-", ignore_cleanup_errors=True) as tmp:
        run(args.task, args.trials, out, Path(tmp), reverse=args.reverse, case=args.case)
    print("Completed", args.task, out)


if __name__ == "__main__":
    main()
