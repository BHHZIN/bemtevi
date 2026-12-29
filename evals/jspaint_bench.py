"""Draw with ordinary Bemtevi MCP in upstream JS Paint on a private Win32 desktop.

This is a browser UI fallback, not Microsoft Paint. The supplied document is
loaded by the upstream application's URL feature before any model starts. All
subsequent marks must be made through its actual interface.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import numpy as np
from PIL import Image, ImageChops
from pokelegacy_bench import input_desktop_name, private_desktop, tool_event

from bemtevi import __version__
from bemtevi.core.types import Observation
from bemtevi.core.visual_compare import compare_regions

MODEL = "gpt-6.1-terra"
MARGIN_X = 24
MARGIN_Y = 16


def initial_document(reference_path: Path, mode: str):
    with Image.open(reference_path) as image:
        rgba = image.convert("RGBA")
    reference = Image.new("RGB", rgba.size, "white")
    reference.paste(rgba, mask=rgba.getchannel("A"))
    if mode == "replica":
        # JS Paint's software pointer can extend into the canvas while clicking
        # nearby tools. Keep a blank gutter outside both verification rectangles.
        document = Image.new("RGB", (reference.width * 2 + 24 + 2 * MARGIN_X,
                                      reference.height + 2 * MARGIN_Y), "white")
        document.paste(reference, (MARGIN_X, MARGIN_Y))
    else:
        document = Image.new("RGB", (600, reference.height), "white")
    return document, reference


class PaintHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/__document.png":
            body = self.server.document_png
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()


def browser_window(server, folder: Path):
    import win32con
    import win32gui
    import win32process

    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    origin = f"http://127.0.0.1:{server.server_port}"
    url = f"{origin}/#load:{quote(origin + '/__document.png', safe=':/')}"
    proc = subprocess.Popen(
        [str(edge), f"--app={url}", f"--user-data-dir={folder / 'browser'}", "--no-first-run",
         "--no-default-browser-check", "--mute-audio", "--disable-sync", "--disable-extensions",
         "--disable-background-networking", "--disable-component-update", "--disable-notifications",
         "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
         "--window-position=-1530,30", "--window-size=1160,940"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        found = []

        def visit(hwnd, _, found=found):
            title = win32gui.GetWindowText(hwnd).casefold()
            if win32gui.IsWindowVisible(hwnd) and "paint" in title:
                found.append(hwnd)

        win32gui.EnumWindows(visit, None)
        if len(found) == 1:
            hwnd = found[0]
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940, win32con.SWP_NOACTIVATE)
            return proc, hwnd, win32process.GetWindowThreadProcessId(hwnd)[1]
        time.sleep(.25)
    proc.terminate()
    raise RuntimeError("JS Paint window not found on private desktop")


def managed_window(server, home: Path):
    """Operator-created CDP registration inside the exact model profile."""
    from bemtevi.core.browser_cdp import launch_managed_browser, try_connect

    origin = f"http://127.0.0.1:{server.server_port}"
    url = f"{origin}/#load:{quote(origin + '/__document.png', safe=':/')}"
    binding = launch_managed_browser(home / "managed-browsers", url, window_rect=(-1530, 30, -370, 970))
    checked = try_connect(home / "managed-browsers", binding.hwnd, binding.pid)
    if checked is None:
        raise RuntimeError("Managed browser registry was not usable")
    try:
        viewport = checked.viewport_rect()
    finally:
        checked.close()
    return binding.hwnd, binding.pid, viewport


def find_canvas(screenshot: Image.Image, document: Image.Image, reference: Image.Image, mode: str):
    pixels = np.asarray(screenshot.convert("RGB"))
    height, width = pixels.shape[:2]
    if mode == "replica":
        source = np.asarray(reference)
        saturation = source.max(axis=2).astype(np.int16) - source.min(axis=2).astype(np.int16)
        anchor_y, anchor_x = np.unravel_index(saturation.argmax(), saturation.shape)
        color = source[anchor_y, anchor_x]
        ys, xs = np.nonzero(np.all(pixels == color, axis=2))
        candidates = ((int(x - anchor_x - MARGIN_X), int(y - anchor_y - MARGIN_Y))
                      for y, x in zip(ys, xs, strict=True))
    else:
        white = np.all(pixels == 255, axis=2)
        left = np.pad(white[:, :-1], ((0, 0), (1, 0)))
        above = np.pad(white[:-1, :], ((1, 0), (0, 0)))
        ys, xs = np.nonzero(white & ~left & ~above)
        candidates = ((int(x), int(y)) for y, x in zip(ys, xs, strict=True))
    expected = np.asarray(document)
    for x, y in candidates:
        if x < 0 or y < 0 or x + document.width > width or y + document.height > height:
            continue
        if mode == "original":
            right, bottom = x + document.width, y + document.height
            if right >= width or bottom >= height:
                continue
            # The document edge must be visible, rather than merely a white
            # rectangle somewhere inside a browser's unloaded white viewport.
            if (np.all(pixels[y:bottom, right] == 255, axis=1).mean() > .1
                    or np.all(pixels[bottom, x:right] == 255, axis=1).mean() > .1):
                continue
        crop = pixels[y:y + document.height, x:x + document.width]
        if np.array_equal(crop, expected):
            return x, y
    return None


def capture_score(image: Image.Image, origin, document, reference, mode, folder):
    x, y = origin
    canvas = image.convert("RGB").crop((x, y, x + document.width, y + document.height))
    canvas.save(folder / "canvas.png")
    if mode == "replica":
        rw, rh = reference.size
        target_x = document.width - rw - MARGIN_X
        target = canvas.crop((target_x, MARGIN_Y, target_x + rw, MARGIN_Y + rh))
        source_crop = canvas.crop((MARGIN_X, MARGIN_Y, MARGIN_X + rw, MARGIN_Y + rh))
        reference_preserved = ImageChops.difference(source_crop, reference).getbbox() is None
        # Score against the supplied immutable source even if an application
        # overlay temporarily obstructed the observed reference rectangle.
        compared = Image.new("RGB", (rw * 2, rh), "white")
        compared.paste(reference, (0, 0))
        compared.paste(target, (rw, 0))
        with io.BytesIO() as buffer:
            compared.save(buffer, "PNG")
            encoded = buffer.getvalue()
        obs = Observation(0, (0, 0, compared.width, compared.height), (0, 0, compared.width, compared.height),
                          compared.size, image=encoded, image_mime="image/png")
        metrics = compare_regions(obs, (0, 0, rw, rh), (rw, 0, rw * 2, rh), threshold=.85).metrics
        src = np.asarray(reference, dtype=np.int16)
        dst = np.asarray(target, dtype=np.int16)
        skin = ((src[:, :, 0] > 180) & (src[:, :, 1] > 135) & (src[:, :, 2] > 115)
                & (src[:, :, 0] >= src[:, :, 1]) & (src[:, :, 1] >= src[:, :, 2])
                & ((src.max(axis=2) - src.min(axis=2)) > 12))
        skin_like = ((dst[:, :, 0] > 155) & (dst[:, :, 1] > 100) & (dst[:, :, 2] > 80)
                     & (dst[:, :, 0] >= dst[:, :, 1]) & (dst[:, :, 1] >= dst[:, :, 2])
                     & ((dst.max(axis=2) - dst.min(axis=2)) > 12))
        score = {"reference_preserved": reference_preserved, **metrics,
                 "skin_color_coverage": float((skin & skin_like).sum() / max(1, skin.sum()))}
    else:
        target = canvas
        score = {}
    target.save(folder / "drawing.png")
    pixels = np.asarray(target)
    ink = pixels.min(axis=2) < 235
    unique_colors = len(np.unique(pixels[ink], axis=0)) if ink.any() else 0
    score.update(ink_pixels=int(ink.sum()), distinct_ink_colors=unique_colors)
    return score


def run_model(folder, hwnd, pid, origin, document, reference, mode, timeout, effort, *, continuing=False,
              home=None, launcher=None, expected_version=None, transport="messages", tool_names=None,
              native_paint=False, stop_check=None):
    import win32gui
    import win32process

    from bemtevi.config import Config
    from bemtevi.core.workspace import window_pixels
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import client_environment, codex_command

    home = home or folder / "profile"
    cfg = Config(path=home / "config.toml")
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", transport)
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.set("speed.profile", "fast")
    if mode == "replica":
        x, y = origin
        w, h = reference.size
        rx, ry = x + MARGIN_X, y + MARGIN_Y
        tx = x + document.width - w - MARGIN_X
        cfg.set("safety.require_visual_verification", True)
        cfg.set("safety.visual_verification", {"reference": [rx, ry, rx + w, ry + h],
                                              "target": [tx, ry, tx + w, ry + h],
                                              "threshold": .85, "tolerance": 18})
        objective = ("Draw a complete, faithful, fully colored Hatsune Miku on the blank right half of the Paint canvas. "
                     "Use the reference on the left, preserve it, and draw the character yourself including the whole body and visible skin. "
                     "Inspect and refine your result until as similar as possible.")
    else:
        objective = ("Create your own original, fully colored illustration of Hatsune Miku in a different pose, "
                     "using your own creative judgment. Draw a complete character on the blank Paint canvas.")
    if continuing:
        objective = ("Continue the current unfinished illustration on the canvas. "
                     + objective.replace("blank Paint canvas", "current Paint canvas").replace("blank right half", "right half"))
    cfg.save()
    launcher = Path(launcher) if launcher else Path(sys.executable).with_name("bemtevi.exe")
    version_output = subprocess.run([str(launcher), "--version"], capture_output=True, text=True,
                                    check=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    server_version = version_output.removeprefix("bemtevi ")
    if expected_version and expected_version != server_version:
        raise RuntimeError(f"Required Bemtevi {expected_version}, selected {server_version}")
    server_argv = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
                   "--workspace", selector, "--workspace-input", transport]
    tool_options = {"tool_names": tuple(tool_names)} if tool_names else {}
    command = codex_command(find_exe("codex"), MODEL, server_argv, effort=effort, **tool_options)
    env = client_environment()
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    paint_window = "Microsoft Paint" if native_paint else "browser Paint"
    prompt = (objective + f" Use only Bemtevi's desktop tools in the approved {paint_window} window, using the visible drawing tools of the application. "
              "Do not paste, copy, duplicate or import any image, and do not use shell, files, DOM, network requests, direct rendering, or any other application. "
              "Respect input safeguards. Keep the canvas in its current geometry, and verify the actual visible result before concluding.")
    (folder / "objective.txt").write_text(prompt, encoding="utf-8")
    started = time.monotonic()
    proc = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    events = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                events.put(line)
        finally:
            events.put(None)

    calls = []
    started_calls = {}
    errors = 0
    similarities = []
    transfers = 0
    visual_refreshes = 0
    program_calls = 0
    cdp_receipts = 0
    samples = changes = 0
    last_capture = 0.0
    reason = ""
    final_message = ""
    baseline = input_desktop_name()
    rect = win32gui.GetWindowRect(hwnd)
    try:
        proc.stdin.write(prompt.encode())
        proc.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            samples += 1
            if input_desktop_name() != baseline:
                changes += 1
                reason = "input desktop changed"
                break
            if (not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                    or win32gui.GetWindowRect(hwnd) != rect):
                reason = "window changed"
                break
            if (folder / "STOP").exists() or (continuing and (folder.parent / "STOP").exists()):
                reason = "operator stop"
                break
            if stop_check is not None and stop_check():
                reason = "physical cursor or input safety check"
                break
            elapsed = time.monotonic() - started
            if elapsed >= timeout:
                reason = "timeout"
                break
            if elapsed - last_capture >= 25:
                last_capture = elapsed
                with window_pixels(hwnd, rect) as image:
                    image.save(folder / f"progress-{int(elapsed):03}.png")
            try:
                line = events.get(timeout=.2)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                final_message = str(item.get("text", ""))[:1000]
            if item.get("type") == "mcp_tool_call" and event.get("type") == "item.started":
                started_calls[item.get("id")] = elapsed
            elif item.get("type") == "mcp_tool_call" and event.get("type") == "item.completed":
                call = tool_event(item, started_calls.pop(item.get("id"), None), elapsed)
                calls.append(call)
                args = item.get("arguments") or {}
                if ("program" in str(item.get("tool", "")) or (isinstance(args, dict)
                        and any(args.get(key) for key in ("program", "notebook", "code")))):
                    program_calls += 1
                    call["program_requested"] = True
                commands = (args.get("commands") or "").casefold() if isinstance(args, dict) else ""
                transfers += sum("press ctrl+" in line and any(key in line for key in ("ctrl+c", "ctrl+v", "ctrl+x"))
                                 for line in commands.splitlines())
                program_text = str(args.get("program") or "").casefold() if isinstance(args, dict) else ""
                transfers += sum(program_text.count(key) for key in ("ctrl+c", "ctrl+v", "ctrl+x"))
                result = item.get("result") or {}
                failures = []
                call_scores = []
                if isinstance(result, dict):
                    for part in result.get("content", []):
                        if part.get("type") == "text":
                            for text in part.get("text", "").splitlines():
                                if any(marker in text.casefold() for marker in ("chromium", "transport: cdp", "transporte: cdp")):
                                    call["cdp_reported"] = True
                                if any(word in text for word in ("DENIED", "FAILED", "VIEW_CHANGED", "VERIFICATION PENDING",
                                                                 "VISUAL REFRESH REQUIRED")):
                                    failures.append(text[:200])
                                if "VISUAL REFRESH REQUIRED" in text:
                                    call["visual_refresh_required"] = True
                                if text.startswith("NOTEBOOK: "):
                                    try:
                                        notebook = json.loads(text.removeprefix("NOTEBOOK: "))
                                        fields = ("status", "actions", "completed_actions", "attempted_actions", "delivered_actions", "simulated_actions",
                                                  "cancelled_actions", "action_limit", "refreshes", "replans", "visual_refresh_required")
                                        call["notebook_receipt"] = {key: notebook[key] for key in fields if key in notebook}
                                        if notebook.get("visual_refresh_required"):
                                            call["visual_refresh_required"] = True
                                    except ValueError:
                                        pass
                                if text.startswith("VISUAL COMPARISON: "):
                                    try:
                                        metrics = json.loads(text.removeprefix("VISUAL COMPARISON: "))
                                        call_scores.append({"similarity": metrics.get("similarity"), "passed": metrics.get("passed")})
                                    except ValueError:
                                        pass
                if call_scores:
                    # A notebook may report several internal checkpoints; the
                    # model receives them at the tool-return boundary. Compare
                    # the last verified score per call, preserve checkpoints.
                    call["visual_scores"] = call_scores
                    similarities.append({"elapsed_s": round(elapsed, 3), **call_scores[-1]})
                if failures:
                    call["failure_receipts"] = failures[:4]
                visual_refreshes += int(bool(call.get("visual_refresh_required")))
                cdp_receipts += int(bool(call.get("cdp_reported")))
                (folder / "calls.json").write_text(json.dumps(calls, indent=2), encoding="utf-8")
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
            proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
    elapsed = time.monotonic() - started
    return {"version": server_version, "harness_version": __version__, "launcher": str(launcher),
            "launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
            "application": "Microsoft Paint" if native_paint else "upstream JS Paint 1.1.0 in Microsoft Edge", "native_paint": native_paint,
            "model": MODEL, "effort": effort, "mode": mode, "elapsed_s": round(elapsed, 3), "tool_calls": len(calls),
            "acts": sum(call["tool"] == "bemtevi_act" for call in calls), "calls": calls, "similarities": similarities,
            "visual_refreshes": visual_refreshes, "program_calls": program_calls, "transport": transport, "cdp_receipts": cdp_receipts,
            "transfer_shortcuts_seen": transfers, "objective_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "engine_errors": errors, "stop_reason": reason, "exit_code": proc.poll(),
            "input_desktop_samples": samples, "input_desktop_changes": changes, "audio_muted": True,
            "canvas_origin": list(origin), "document_size": list(document.size), "last_model_message": final_message}


def worker(folder: Path, timeout: float):
    import win32gui

    from bemtevi.core.workspace import window_pixels

    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    mode = spec["mode"]
    document, reference = initial_document(Path(spec["reference"]), mode)
    resumed = bool(spec.get("resume_document"))
    if resumed:
        # The previous worker saved its actual canvas before closing. Reload
        # those observed pixels, without synthesizing or altering the drawing.
        with Image.open(spec["resume_document"]) as saved:
            restored = saved.convert("RGB")
        if restored.size != document.size or mode != "replica":
            raise ValueError("Continuation document geometry differs from the original approved task")
        rw, rh = reference.size
        saved_reference = restored.crop((MARGIN_X, MARGIN_Y, MARGIN_X + rw, MARGIN_Y + rh))
        if ImageChops.difference(saved_reference, reference).getbbox() is not None:
            raise ValueError("Continuation reference does not match the supplied original")
        document = restored
    with io.BytesIO() as buffer:
        document.save(buffer, "PNG")
        encoded = buffer.getvalue()
    handler = partial(PaintHandler, directory=spec["app"])
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.document_png = encoded
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    hwnd = 0
    transport = spec.get("transport", "messages")
    home = folder / "profile"
    model_options = {"home": home, "launcher": spec.get("launcher"), "expected_version": spec.get("expected_version"),
                     "transport": transport, "tool_names": spec.get("tool_names")}
    try:
        if transport == "cdp":
            hwnd, pid, viewport = managed_window(server, home)
        else:
            proc, hwnd, pid = browser_window(server, folder)
            viewport = None
        rect = win32gui.GetWindowRect(hwnd)
        (folder / "target-audit.json").write_text(json.dumps({"hwnd": hwnd, "pid": pid, "rect": rect,
                                                             "viewport": viewport}), encoding="utf-8")
        origin = None
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            with window_pixels(hwnd, rect) as image:
                initial = image.copy()
                origin = find_canvas(initial, document, reference, mode)
            if origin is not None:
                break
            time.sleep(.4)
        initial.save(folder / "initial.png")
        if origin is None:
            raise RuntimeError("The expected document was not visible at native 1:1 pixel scale")
        report = run_model(folder, hwnd, pid, origin, document, reference, mode, timeout, spec["effort"],
                           continuing=resumed, **model_options)
        report["restored_observed_document"] = resumed
        report["viewport"] = viewport
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "final.png")
            report["score"] = capture_score(image, origin, document, reference, mode, folder)
        remaining = timeout - report["elapsed_s"]
        policy = spec.get("continuation", "legacy")
        repair_replica = (policy == "repair-replica" and mode == "replica" and report["score"]["reference_preserved"]
                          and not report["score"]["passed"] and report["score"]["ink_pixels"] > 0)
        legacy_original = (policy == "legacy" and mode == "original"
                           and any(call["failures"] or call.get("visual_refresh_required") for call in report["calls"]))
        if ((repair_replica or legacy_original) and remaining >= 30 and not report["stop_reason"]
                and not report["engine_errors"] and not (folder / "STOP").exists()):
            # A failed guarded batch is never replayed. Give one fresh model
            # continuation the existing drawing and the same objective.
            continuation = folder / "continuation"
            continuation.mkdir()
            second = run_model(continuation, hwnd, pid, origin, document, reference, mode, remaining,
                               spec["effort"], continuing=True, **model_options)
            with window_pixels(hwnd, rect) as image:
                image.save(continuation / "final.png")
                second["score"] = capture_score(image, origin, document, reference, mode, continuation)
            (continuation / "result.json").write_text(json.dumps(second, indent=2), encoding="utf-8")
            report["continuation"] = second
            report["total_model_s"] = round(report["elapsed_s"] + second["elapsed_s"], 3)
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    finally:
        if hwnd and win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        if proc is not None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
        server.shutdown()
        server.server_close()


def cursor_audit(folder: Path, stop: threading.Event, result: dict):
    """Read-only sampling on the operator's input desktop, never publish positions."""
    import win32gui

    last = None
    hwnd = None
    while not stop.wait(.05):
        try:
            if hwnd is None:
                path = folder / "target-audit.json"
                if path.is_file():
                    hwnd = json.loads(path.read_text(encoding="utf-8"))["hwnd"]
            flags, _, position = win32gui.GetCursorInfo()
            result["samples"] += 1
            result["cursor_movement_samples"] += int(last is not None and position != last)
            result["suppressed_samples"] += int(bool(flags & 2))
            result["target_foreground_samples"] += int(hwnd is not None and win32gui.GetForegroundWindow() == hwnd)
            last = position
        except Exception:
            result["read_errors"] += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--resume-document", type=Path, help="Reload a prior observed replica canvas without modifying its pixels.")
    parser.add_argument("--launcher", type=Path, help="Exact Bemtevi executable under test.")
    parser.add_argument("--expected-version", help="Abort if the selected executable reports a different version.")
    parser.add_argument("--transport", choices=("messages", "cdp"), default="messages")
    parser.add_argument("--continuation", choices=("legacy", "none", "repair-replica"), default="legacy")
    parser.add_argument("--mode", choices=("replica", "original"), default="replica")
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(folder, args.timeout)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        if args.app is None or args.reference is None or not (args.app / "index.html").is_file() or not args.reference.is_file():
            parser.error("Supply an unpacked JS Paint directory and the provided reference image")
        if args.resume_document is not None and (args.mode != "replica" or not args.resume_document.is_file()):
            parser.error("A continuation requires an existing observed replica canvas")
        if args.launcher is not None and not args.launcher.is_file():
            parser.error("The supplied Bemtevi executable does not exist")
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "spec.json").write_text(json.dumps({"app": str(args.app.resolve()), "reference": str(args.reference.resolve()),
                                                       "mode": args.mode, "effort": args.effort,
                                                       "transport": args.transport, "continuation": args.continuation,
                                                       "launcher": str(args.launcher.resolve()) if args.launcher else None,
                                                       "expected_version": args.expected_version,
                                                       "tool_names": ["bemtevi_observe", "bemtevi_act"],
                                                       "resume_document": str(args.resume_document.resolve()) if args.resume_document else None}),
                                                encoding="utf-8")
        stop = threading.Event()
        audit = dict.fromkeys(("samples", "cursor_movement_samples", "suppressed_samples", "target_foreground_samples", "read_errors"), 0)
        observer = threading.Thread(target=cursor_audit, args=(folder, stop, audit), daemon=True)
        observer.start()
        try:
            private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve())
        finally:
            stop.set()
            observer.join(timeout=1)
            (folder / "cursor-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
        print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
