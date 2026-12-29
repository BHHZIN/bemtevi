"""Fixed-command native application compatibility probe, with no model calls.

Office UNO prepares and verifies disposable documents. Native controls are read
only for verification. All interaction after setup goes through the configured
Bemtevi MCP server in a separate, inactive Win32 desktop.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

from benchmark_target import operator_audit
from office_mcp_bench import PROGRAM, OfficeFixture, clean_environment, guard_private_desktop, launch_office
from PIL import Image
from pokelegacy_bench import private_desktop

OFFICE = ("writer", "calc", "draw", "impress", "math", "base")
NATIVE = ("charmap", "fontview", "winrar", "iexpress")
CASES = OFFICE + NATIVE
FIXTURE = Path(__file__).resolve().parent / "fixtures/native_compatibility_office.py"
SYSTEM = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"


class Unsupported(RuntimeError):
    """Unavailable or unsafe fixture before any input."""


def write_report(path, report):
    path.write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf8")


def summarize(report):
    cases = report["cases"]
    report["summary"] = {
        "planned": len(report["planned_cases"]),
        "attempted": len(cases),
        "observed": sum(bool(case.get("observation_verified")) for case in cases),
        "passed_interaction": sum(case["status"] == "passed" and case["coverage"] == "interaction"
                                  for case in cases),
        "passed_read_only": sum(case["status"] == "passed" and case["coverage"] == "read_only"
                               for case in cases),
        "partial": sum(case["status"] == "partial" for case in cases),
        "failed": sum(case["status"] == "failed" for case in cases),
        "skipped": sum(case["status"] == "skipped" for case in cases),
        "unattempted": [name for name in report["planned_cases"] if not any(case["case"] == name for case in cases)],
    }


class PrivateOffice(OfficeFixture):
    def __init__(self, folder, pipe):
        guard_private_desktop()
        self.log = (folder / "fixture.log").open("w", encoding="utf8")
        self.proc = subprocess.Popen(
            [str(PROGRAM / "python.exe"), str(FIXTURE), pipe, str(folder)], cwd=folder,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True,
            encoding="utf8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.lines = queue.Queue()

        def read():
            try:
                for line in self.proc.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        try:
            if not self.receive(90).get("ready"):
                raise RuntimeError("private Office preparation failed")
        except BaseException:
            self.close()
            raise


def assert_target(hwnd, pid):
    import win32con
    import win32gui
    import win32process
    import win32service

    name = guard_private_desktop()
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("target window disappeared")
    tid, owner = win32process.GetWindowThreadProcessId(hwnd)
    target_desktop = win32service.GetThreadDesktop(tid)
    if (owner != pid or win32service.GetUserObjectInformation(target_desktop, win32con.UOI_NAME) != name):
        raise RuntimeError("target window left the private desktop")


def place(hwnd, pid, *, resize):
    import win32api
    import win32con
    import win32gui

    assert_target(hwnd, pid)
    work = next(win32api.GetMonitorInfo(row[0])["Work"] for row in win32api.EnumDisplayMonitors()
                if win32api.GetMonitorInfo(row[0])["Flags"] & 1)
    l, t, r, b = work
    if win32gui.GetWindowPlacement(hwnd)[1] in (win32con.SW_SHOWMINIMIZED, win32con.SW_SHOWMAXIMIZED):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)
    width, height = min(1100, r - l - 40), min(850, b - t - 40)
    if not resize:
        width, height = x2 - x1, y2 - y1
    if width > r - l or height > b - t or width < 100 or height < 100:
        raise Unsupported("window cannot be contained on the private desktop monitor")
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, l + 20, t + 20, width, height,
                          win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW)
    time.sleep(.35)
    assert_target(hwnd, pid)


def launch_native(executable, arguments, folder, title_matches):
    import win32con
    import win32gui
    import win32process

    if not executable.is_file():
        raise Unsupported("application executable unavailable")
    name = guard_private_desktop()
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = "WinSta0\\" + name
    startup.dwFlags = win32con.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    args = [str(executable), *map(str, arguments)]
    proc, thread, pid, _ = win32process.CreateProcess(
        str(executable), subprocess.list2cmdline(args), None, None, False,
        win32con.CREATE_UNICODE_ENVIRONMENT, None, str(folder), startup)
    thread.Close()
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            guard_private_desktop()
            matches = []

            def visit(hwnd, _, matches=matches):
                if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid and win32gui.IsWindowVisible(hwnd)
                        and title_matches(win32gui.GetWindowText(hwnd).casefold())):
                    matches.append(hwnd)

                return True

            try:
                win32gui.EnumWindows(visit, None)
            except win32gui.error as exc:
                # A startup race can leave the new desktop temporarily busy.
                if exc.winerror not in (1400, 170):
                    raise
                time.sleep(.08)
                continue
            if len(matches) == 1:
                assert_target(matches[0], pid)
                return proc, matches[0], pid
            if win32process.GetExitCodeProcess(proc) != 259:
                break
            time.sleep(.2)
        raise Unsupported("no unique visible fixture window belonging to the launched process")
    except BaseException:
        if win32process.GetExitCodeProcess(proc) == 259:
            win32process.TerminateProcess(proc, 1)
        proc.Close()
        raise


def child_controls(hwnd, pid):
    import win32gui
    import win32process

    assert_target(hwnd, pid)
    controls = []

    def visit(child, _):
        if win32process.GetWindowThreadProcessId(child)[1] == pid and win32gui.IsWindowVisible(child):
            controls.append({"hwnd": child, "class": win32gui.GetClassName(child),
                             "text": win32gui.GetWindowText(child), "rect": win32gui.GetWindowRect(child)})

    win32gui.EnumChildWindows(hwnd, visit, None)
    return controls


def read_message(hwnd, pid, child, message, wparam=0, lparam=0):
    """Only read-only state messages on a validated child of our own process."""
    import win32con
    import win32gui
    import win32process

    assert_target(hwnd, pid)
    if not win32gui.IsChild(hwnd, child) or win32process.GetWindowThreadProcessId(child)[1] != pid:
        raise RuntimeError("verification control no longer belongs to the fixture")

    return win32gui.SendMessageTimeout(child, message, wparam, lparam, win32con.SMTO_ABORTIFHUNG, 700)[1]


def choose_control(controls, predicate):
    matches = [control for control in controls if predicate(control)]
    if len(matches) != 1:
        raise Unsupported("expected a unique observable control in the fixture")
    return matches[0]


def find_ref(observation, label):
    matches = re.findall(r"^\s*#(\d+)\s+\S+\s+['\"]" + re.escape(label) + r"['\"]", observation, re.M)
    if len(matches) != 1:
        raise Unsupported("expected a unique MCP reference for the safe control")
    return int(matches[0])


class Session:
    def __init__(self, folder, hwnd, pid, report, session):
        self.folder, self.hwnd, self.pid = folder, hwnd, pid
        self.report, self.session = report, session
        self.size = None
        self.capture = None

    async def call(self, tool, arguments, label):
        assert_target(self.hwnd, self.pid)
        if (self.folder.parent / "STOP").exists():
            raise RuntimeError("operator stop")
        started = time.perf_counter()
        response = await self.session.call_tool(tool, arguments)
        assert_target(self.hwnd, self.pid)
        text = "\n".join(part.text for part in response.content if part.type == "text")
        failed = bool(response.is_error or re.search(
            r"(?im)^\s*(?:DENIED|FAILED|INVALIDO|ERROR)\b|->\s*(?:DENIED|FAILED)\b", text))
        entry = {"tool": tool, "label": label, "arguments": arguments,
                 "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                 "error": failed, "receipts": [line for line in text.splitlines()
                                              if "->" in line or line.startswith(("DENIED", "FAILED"))]}
        self.report["calls"].append(entry)
        # Keep only a private target capture proven by the exact pinned window receipt.
        match = re.search(r"image: (\d+)x(\d+)px \(capture (\d+)x(\d+) at screen (-?\d+),(-?\d+);", text)
        if match and re.search(rf"\bhwnd={self.hwnd}\b", text):
            self.size = tuple(map(int, match.group(1, 2)))
            self.capture = tuple(map(int, match.group(3, 4, 5, 6)))
            parts = [part for part in response.content if part.type == "image"]
            if len(parts) == 1:
                with Image.open(io.BytesIO(base64.b64decode(parts[0].data, validate=True))) as image:
                    if image.size != self.size:
                        raise RuntimeError("MCP image dimensions differ from the scoped receipt")
                    if not any(lo != hi for lo, hi in image.convert("RGB").getextrema()):
                        raise RuntimeError("MCP observation returned uniformly colored pixels")
                    image.save(self.folder / (label + ".png"))
                    entry["image_sha256"] = hashlib.sha256(image.tobytes()).hexdigest()
        write_report(self.folder / "result.json", self.report)
        if failed and tool != "bemtevi_act":
            raise RuntimeError("MCP rejected the operation")
        return text

    async def observe(self, label="initial"):
        result = await self.call("bemtevi_observe", {"private": True}, label)
        if not self.report["calls"][-1].get("image_sha256") or not re.search(rf"\bhwnd={self.hwnd}\b", result):
            raise RuntimeError("no exact private MCP observation")
        if label == "initial":
            self.report["observation_verified"] = bool(self.report["calls"][-1].get("image_sha256"))
        return result

    async def act(self, commands, label="act"):
        return await self.call("bemtevi_act", {"commands": commands, "private": True, "background": True}, label)

    def coordinate(self, screen_point):
        width, height, left, top = self.capture
        image_width, image_height = self.size
        x, y = screen_point
        if not left <= x < left + width or not top <= y < top + height:
            raise RuntimeError("requested control lies outside the observed capture")
        return round((x - left) * image_width / width), round((y - top) * image_height / height)

    def read(self, child, message, wparam=0, lparam=0):
        return read_message(self.hwnd, self.pid, child, message, wparam, lparam)


async def transact(folder, hwnd, pid, launcher, report, exercise):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from bemtevi.config import Config

    home = folder / "profile"
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg = Config(path=home / "config.toml")
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", "auto")
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.set("stream.mcp_continuous", False)
    cfg.save()
    environment = clean_environment()
    environment.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_POPUP="1",
                       BEMTEVI_NO_VOICE="1", BEMTEVI_NO_TRAY="1", BEMTEVI_MCP_UI="0",
                       BEMTEVI_AGENT_CURSOR="0", PYTHONUTF8="1")
    params = StdioServerParameters(command=str(launcher), args=[
        "mcp", "--client-mode", "review", "--background", "--private",
        "--workspace", selector, "--workspace-input", "auto",
    ], env=environment)
    with (folder / "mcp-stderr.log").open("w", encoding="utf8") as errlog:
        async with stdio_client(params, errlog=errlog) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                active = Session(folder, hwnd, pid, report, session)
                observation = await active.observe()
                result = await exercise(active, observation)
                report["state_verified"] = bool(result)
                await active.observe("final")
                return result


def verify_office(case, before, after):
    if after.get("error") or before["hwnd"] != after.get("hwnd"):
        return False
    if case == "writer":
        return after["text"] == before["text"] + " edited"
    if case == "calc":
        return (before["selection"].endswith("$A$1") and after["selection"].endswith("$B$1")
                and before["values"] == after["values"])
    if case in ("draw", "impress"):
        return before["page"] == "Sample 1" and after["page"] == "Sample 2" and before["pages"] == after["pages"]
    if case == "math":
        return after["formula"].replace(" ", "") == "a^2+b^2+c^2"
    if case == "base":
        return after["database_url"] == before["database_url"] == "sdbc:embedded:firebird"
    return False


def office_exercise(case, fixture, report):
    async def exercise(session, observation):
        commands = {
            "draw": "press pagedown", "impress": "press pagedown",
            "math": 'press ctrl+end\ntype " + c^2"',
        }
        if case == "base":
            # The database remains empty; independently verify the exact loaded fixture.
            report["coverage"] = "read_only"
            after = fixture.ask("read")
            report["after"] = after
            return (verify_office(case, report["before"], after) and "bemtevi-sample" in observation.casefold()
                    and bool(report["calls"][0].get("image_sha256")))
        if case == "calc":
            # Prefer the exact accessible cell. The fallback is calibrated on
            # the private, 1100x850 fixture at the tested display scale.
            try:
                command = f"click #{find_ref(observation, 'beta')}"
            except Unsupported:
                if session.size != (1100, 850):
                    raise Unsupported("Calc's fixture layout differs from the calibrated grid") from None
                command = "click 160 194"
        elif case == "writer":
            # Focus the disposable document's single line before typing.
            if session.size != (1100, 850):
                raise Unsupported("Writer's fixture layout differs from the calibrated page")
            command = 'click 325 262\npress end\ntype " edited"'
        else:
            command = commands[case]
        await session.act(command)
        await asyncio.sleep(.4)
        after = fixture.ask("read")
        report["after"] = after
        return verify_office(case, report["before"], after)
    return exercise


def native_fixture(case, folder):
    if case == "charmap":
        return SYSTEM / "charmap.exe", [], lambda title: "character map" in title or "mapa de caracteres" in title
    if case == "fontview":
        # Windows' built-in system specimen contains no user document or account data.
        source = SYSTEM.parent / "Fonts/arial.ttf"
        if not source.is_file():
            raise Unsupported("system font specimen unavailable")
        return SYSTEM / "fontview.exe", [source], lambda title: "arial" in title
    if case == "winrar":
        installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WinRAR"
        if not (installed / "WinRAR.exe").is_file():
            raise Unsupported("WinRAR unavailable")
        portable = folder / "winrar"
        portable.mkdir()
        for filename in ("WinRAR.exe", "winrar.lng"):
            if (installed / filename).is_file():
                shutil.copy2(installed / filename, portable / filename)
        # A private INI prevents use of the installed interface's preferences.
        (portable / "WinRAR.ini").write_text("[Global]\nIntegration=0\n", encoding="utf8")
        archive = folder / "Bemtevi-sample.zip"
        with zipfile.ZipFile(archive, "w") as target:
            target.writestr("alpha.txt", "synthetic alpha")
            target.writestr("omega.txt", "synthetic omega")
        return portable / "WinRAR.exe", ["-cfg-", archive], lambda title: "bemtevi-sample.zip" in title
    return SYSTEM / "iexpress.exe", [], lambda title: "iexpress" in title


def native_exercise(case, report):
    async def exercise(session, observation):
        controls = child_controls(session.hwnd, session.pid)
        report["controls"] = [{key: value for key, value in row.items() if key != "hwnd"} for row in controls]
        if case == "fontview":
            report["coverage"] = "read_only"
            # The native preview must actually expose the opened font and pixels.
            return ("arial" in observation.casefold() and any(
                row["class"] == "FontDisplayClass" and "arial" in row["text"].casefold() for row in controls))
        if case == "iexpress":
            # Select the other radio button on the initial page. Never open
            # the file picker or advance the wizard.
            new = choose_control(controls, lambda row: row["class"] == "Button"
                                 and "create new self extraction directive" in row["text"].casefold())
            if session.read(new["hwnd"], 0xF0) != 1:
                raise Unsupported("new directive is not selected")
            control = choose_control(controls, lambda row: row["class"] == "Button"
                                     and "open existing self extraction directive" in row["text"].casefold())
            before = session.read(control["hwnd"], 0xF0)  # BM_GETCHECK
            if before:
                raise Unsupported("safe wizard alternative is already selected")
            l, t, r, b = control["rect"]
            x, y = session.coordinate(((l + r) // 2, (t + b) // 2))
            await session.act(f"click {x} {y}")
            after = session.read(control["hwnd"], 0xF0)
            report.update(before={"checked": before}, after={"checked": after})
            return before == 0 and after == 1
        if case == "winrar":
            control = choose_control(controls, lambda row: row["class"] == "SysListView32")
            archive = session.folder / "Bemtevi-sample.zip"
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            before = session.read(control["hwnd"], 0x100C, -1, 2)  # LVM_GETNEXTITEM, LVNI_SELECTED
            try:
                command = f"click #{find_ref(observation, 'alpha.txt')}"
            except Unsupported:
                l, t, r, _ = control["rect"]
                x, y = session.coordinate((l + min(80, (r - l) // 2), t + 56))
                command = f"click {x} {y}"
            await session.act(command)
            after = session.read(control["hwnd"], 0x100C, -1, 2)
            final_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            report.update(before={"selected_index": before, "archive_sha256": digest},
                          after={"selected_index": after, "archive_sha256": final_digest})
            return before != after and after == 1 and digest == final_digest
        # Character Map's selection/status text changes without copying a character.
        grid = choose_control(controls, lambda row: "grid" in row["class"].casefold())
        before = [row["text"] for row in controls if re.match(r"U\+[0-9A-Fa-f]{4,6}:", row["text"])]
        l, t, r, b = grid["rect"]
        x, y = session.coordinate((l + (r - l) // 3, t + (b - t) // 3))
        await session.act(f"click {x} {y}")
        updated = child_controls(session.hwnd, session.pid)
        after = [row["text"] for row in updated if re.match(r"U\+[0-9A-Fa-f]{4,6}:", row["text"])]
        report.update(before={"status": before}, after={"status": after})
        return bool(after and before != after)
    return exercise


def worker(folder, cases, launcher, timeout):
    import win32gui
    import win32process

    from bemtevi.core.winapi import enable_dpi_awareness

    guard_private_desktop()
    enable_dpi_awareness()
    version = subprocess.run([str(launcher), "--version"], capture_output=True, text=True, check=True,
                             env=clean_environment(), creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                                check=False).stdout.strip())
    report = {"version": version, "git_head": git, "git_dirty": dirty,
              "launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
              "mode": "fixed_commands_no_model", "transport": "auto",
              "platform": platform.platform(), "planned_cases": list(cases), "case_timeout_s": timeout,
              "cases": []}
    fixture = None
    office_error = None
    try:
        for case in cases:
            guard_private_desktop()
            if (folder / "STOP").exists():
                break
            case_folder = folder / case
            case_folder.mkdir()
            current = {"case": case, "coverage": "interaction", "status": "failed", "calls": []}
            report["cases"].append(current)
            started = time.monotonic()
            native = None
            try:
                if case in OFFICE:
                    if fixture is None and office_error is None:
                        if not all((PROGRAM / name).is_file() for name in ("soffice.bin", "python.exe")):
                            office_error = "LibreOffice with bundled UNO unavailable"
                        else:
                            try:
                                pipe = "btv-native-" + uuid.uuid4().hex
                                launch_office(folder, pipe)
                                fixture = PrivateOffice(folder, pipe)
                            except Exception as exc:
                                office_error = str(exc)
                    if fixture is None:
                        raise Unsupported(office_error)
                    current["before"] = fixture.ask(case)
                    if current["before"].get("error"):
                        raise Unsupported(current["before"]["error"])
                    hwnd = current["before"]["hwnd"]
                    if not win32gui.IsWindow(hwnd) or win32gui.GetClassName(hwnd) != "SALFRAME":
                        raise Unsupported("no exact LibreOffice fixture frame")
                    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                    exercise = office_exercise(case, fixture, current)
                else:
                    executable, args, matches = native_fixture(case, case_folder)
                    native, hwnd, pid = launch_native(executable, args, case_folder, matches)
                    exercise = native_exercise(case, current)
                place(hwnd, pid, resize=case in OFFICE or case == "winrar")
                current["identity"] = {"hwnd": hwnd, "pid": pid, "class": win32gui.GetClassName(hwnd)}
                verified = asyncio.run(asyncio.wait_for(
                    transact(case_folder, hwnd, pid, launcher, current, exercise), timeout))
                current["state_verified"] = bool(verified)
                rejected = any(call["error"] for call in current["calls"])
                current["status"] = (("partial" if rejected else "passed") if verified else "failed")
                if current["status"] == "partial":
                    current["reason"] = "Application state changed, but the MCP receipt reported failure."
                elif not verified:
                    current["reason"] = "The independent application-state verifier did not pass."
                if case == "iexpress" and not verified and current.get("observation_verified"):
                    current["coverage"] = "read_only"
                    current["interaction_status"] = "failed"
            except Unsupported as exc:
                current.update(status="skipped", reason=str(exc))
            except Exception as exc:
                # The MCP stdio task group wraps exceptions originating from an
                # exercise. Preserve the underlying reason and classify only
                # pre-input unsupported cases as skipped.
                while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
                    exc = exc.exceptions[0]
                acted = any(call["tool"] == "bemtevi_act" for call in current["calls"])
                status = "skipped" if isinstance(exc, Unsupported) and not acted else "failed"
                current.update(status=status, reason=f"{type(exc).__name__}: {exc}")
                if case == "iexpress" and current.get("observation_verified"):
                    current["coverage"] = "read_only"
                    current["interaction_status"] = status
            finally:
                if native is not None:
                    if win32process.GetExitCodeProcess(native) == 259:
                        win32process.TerminateProcess(native, 0)
                    native.Close()
                current["elapsed_s"] = round(time.monotonic() - started, 2)
                write_report(case_folder / "result.json", current)
                summarize(report)
                write_report(folder / "result.json", report)
    finally:
        if fixture is not None:
            fixture.close()
        summarize(report)
        write_report(folder / "result.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, default=Path(sys.executable).with_name("bemtevi.exe"))
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--timeout", type=float, default=40, help="Per-case MCP timeout (seconds).")
    parser.add_argument("--case-timeout", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder, launcher = args.out.resolve(), args.launcher.resolve()
    if sys.platform != "win32" or not launcher.is_file():
        parser.error("Windows and the requested Bemtevi launcher are required")
    if not 0 < args.timeout or (not args.worker and args.timeout > 120):
        parser.error("Use a positive per-case timeout of at most 120 seconds")
    if len(args.cases) != len(set(args.cases)):
        parser.error("Select each application at most once per trial")
    if args.worker:
        try:
            worker(folder, args.cases, launcher, args.case_timeout)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        with operator_audit(folder):
            private_desktop(folder, False, len(args.cases) * (args.timeout + 20) + 220,
                            worker_script=Path(__file__).resolve(),
                            worker_args=("--launcher", str(launcher), "--case-timeout", str(args.timeout),
                                         "--cases", *args.cases))
        report = json.loads((folder / "result.json").read_text(encoding="utf8"))
        print(json.dumps({"version": report["version"], "summary": report["summary"],
                          "report": str(folder / "result.json")}, indent=2))


if __name__ == "__main__":
    main()
