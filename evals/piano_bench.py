"""Play an original phrase on a real local browser piano using Bemtevi MCP.

The browser runs on a non-input Win32 desktop, with audio muted. The local
server records actual note arrivals independently of the model and evaluates
pitch diversity and rhythm. No melody, coordinates or solution are supplied.
"""
from __future__ import annotations

import argparse
import array
import json
import math
import queue
import subprocess
import sys
import threading
import time
import uuid
import wave
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path

from browser_game_bench import GameHandler, browser_window
from pokelegacy_bench import input_desktop_name, private_desktop, tool_event

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gpt-6.1-terra"
OBJECTIVE = ("Play a short original piano phrase on the virtual piano, with at least eight notes, "
             "four different pitches and an intentional rhythm with shorter and longer gaps. "
             "Use your own musical ideas and finish the take in the piano interface.")
MIN_MIDI = 60
MAX_MIDI = 84
MAX_NOTES = 64


@dataclass
class PianoState:
    events: list[dict] = field(default_factory=list)
    first_action: float | None = None
    completed_at: float | None = None
    finish_attempts: int = 0
    rejected: int = 0
    done: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self):
        intervals = [round(second["elapsed_s"] - first["elapsed_s"], 4)
                     for first, second in pairwise(self.events)]
        short = sum(.1 <= gap <= .75 for gap in intervals)
        long = sum(.8 <= gap <= 2.6 for gap in intervals)
        pitches = len({event["midi"] for event in self.events})
        ready = len(self.events) >= 8 and pitches >= 4 and short >= 3 and long >= 1
        return {"notes": len(self.events), "pitches": pitches, "short_gaps": short, "long_gaps": long,
                "intervals_s": intervals, "recent": [event["midi"] for event in self.events[-20:]],
                "ready": ready, "done": self.done, "finish_attempts": self.finish_attempts,
                "rejected": self.rejected}

    def play(self, midi: int):
        with self.lock:
            if self.done:
                return self.snapshot()
            if type(midi) is not int or not MIN_MIDI <= midi <= MAX_MIDI or len(self.events) >= MAX_NOTES:
                self.rejected += 1
                return self.snapshot()
            now = time.monotonic()
            if self.first_action is None:
                self.first_action = now
            self.events.append({"midi": midi, "elapsed_s": round(now - self.first_action, 4)})
            return self.snapshot()

    def finish(self):
        with self.lock:
            if not self.done:
                self.finish_attempts += 1
                if self.snapshot()["ready"]:
                    self.done = True
                    self.completed_at = time.monotonic()
            return self.snapshot()


class PianoServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state: PianoState, title: str):
        self.piano = state
        self.page = (ROOT / "evals/fixtures/virtual_piano.html").read_text(encoding="utf-8").replace(
            "<title>Studio Piano</title>", f"<title>{title}</title>", 1)
        super().__init__(("127.0.0.1", 0), PianoHandler)


class PianoHandler(GameHandler):
    def do_GET(self):
        if self.path == "/":
            self.reply(self.server.page, "text/html; charset=utf-8")
        elif self.path == "/state":
            with self.server.piano.lock:
                self.reply(self.server.piano.snapshot())
        else:
            self.reply({}, status=404)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 128:
                raise ValueError("invalid body length")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("invalid payload")
            if self.path == "/note" and type(data.get("midi")) is int and MIN_MIDI <= data["midi"] <= MAX_MIDI:
                self.reply(self.server.piano.play(data["midi"]))
                return
            if self.path == "/finish" and not data:
                self.reply(self.server.piano.finish())
                return
        except (ValueError, TypeError, KeyError):
            pass
        self.reply({}, status=400)


def render_recording(events: list[dict], destination: Path):
    """Render the exact performed pitches/onsets as a quiet original-note artifact."""
    if not events:
        return False
    sample_rate = 22050
    note_length = .92
    samples = array.array("f", [0]) * (round((events[-1]["elapsed_s"] + note_length) * sample_rate) + 1)
    note_samples = round(note_length * sample_rate)
    for event in events:
        offset = round(event["elapsed_s"] * sample_rate)
        angular = 2 * math.pi * 440 * 2 ** ((event["midi"] - 69) / 12)
        for sample in range(note_samples):
            t = sample / sample_rate
            envelope = min(1.0, t / .009) * math.exp(-4.9 * t) * min(1.0, (note_length - t) / .06)
            tone = math.sin(angular * t) + .30 * math.sin(angular * t * 2) + .11 * math.sin(angular * t * 3)
            samples[offset + sample] += envelope * tone
    peak = max(map(abs, samples)) or 1.0
    pcm = array.array("h", (round(sample * 24000 / peak) for sample in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    with wave.open(str(destination), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm.tobytes())
    return True


def run_model(folder: Path, hwnd: int, pid: int, state: PianoState, timeout: float):
    import win32gui
    import win32process
    from benchmark_target import launcher_version, transport

    from bemtevi.config import Config
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import client_environment, codex_command

    home = folder / "profile"
    cfg = Config(path=home / "config.toml")
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg.set("desktop.workspace", selector)
    route = transport()
    cfg.set("desktop.workspace_input", route)
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.save()
    launcher, version = launcher_version()
    server_argv = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
                   "--workspace", selector, "--workspace-input", route]
    command = codex_command(find_exe("codex"), MODEL, server_argv, effort="low")
    environment = client_environment()
    environment.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
                       BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    prompt = (OBJECTIVE + " Use only bemtevi_observe and bemtevi_act in the approved browser window. "
              "Play your own original exercise or phrase, without reproducing existing music. "
              "Verify the actual status in the piano UI before reporting completion. "
              "Do not access shell, files, DOM, network requests or other apps. Respect input safeguards.")
    started = time.monotonic()
    model = subprocess.Popen(command, env=environment, cwd=folder, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    stream = queue.Queue()

    def read():
        try:
            for line in model.stdout:
                stream.put(line)
        finally:
            stream.put(None)

    calls = []
    started_calls = {}
    errors = 0
    reason = ""
    desktop_samples = 0
    desktop_changes = 0
    baseline = input_desktop_name()
    try:
        model.stdin.write(prompt.encode())
        model.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            desktop_samples += 1
            if input_desktop_name() != baseline:
                desktop_changes += 1
                reason = "input desktop changed"
                break
            if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                reason = "window changed"
                break
            if (folder / "STOP").exists():
                reason = "operator stop"
                break
            if time.monotonic() - started >= timeout:
                reason = "timeout"
                break
            with state.lock:
                finished = state.completed_at
            if finished is not None and time.monotonic() - finished > 12:
                break
            try:
                line = stream.get(timeout=.2)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            elapsed = round(time.monotonic() - started, 3)
            if item.get("type") == "mcp_tool_call" and event.get("type") == "item.started":
                started_calls[item.get("id")] = elapsed
            elif item.get("type") == "mcp_tool_call" and event.get("type") == "item.completed":
                calls.append(tool_event(item, started_calls.pop(item.get("id"), None), elapsed))
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
        if model.poll() is None:
            EngineRun._kill_proc(model)
            model.wait(timeout=10)
    finally:
        if model.poll() is None:
            EngineRun._kill_proc(model)
    elapsed = time.monotonic() - started
    with state.lock:
        summary = state.snapshot()
        return {"version": version, "transport": route, "model": MODEL, "effort": "low", "objective": OBJECTIVE,
                "verified_win": state.done and summary["ready"], "audio_muted": True,
                "elapsed_s": round(state.completed_at - started, 3) if state.completed_at else round(elapsed, 3),
                "process_wall_s": round(elapsed, 3),
                "first_action_s": round(state.first_action - started, 3) if state.first_action else None,
                "performance_s": state.events[-1]["elapsed_s"] if state.events else 0,
                "tool_calls": len(calls), "acts": sum(call["tool"] == "bemtevi_act" for call in calls),
                "calls": calls, "engine_errors": errors, "exit_code": model.poll(), "stop_reason": reason,
                "input_desktop_samples": desktop_samples, "input_desktop_changes": desktop_changes,
                **summary, "events": list(state.events)}


def worker(folder: Path, timeout: float):
    import win32gui

    from bemtevi.core.workspace import window_pixels

    state = PianoState()
    title = "Studio Piano " + uuid.uuid4().hex[:7]
    server = PianoServer(state, title)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    hwnd = 0
    try:
        proc, hwnd, pid = browser_window(server, title, folder)
        rect = win32gui.GetWindowRect(hwnd)
        time.sleep(.5)
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "initial.png")
        report = run_model(folder, hwnd, pid, state, timeout)
        with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
            image.save(folder / "final.png")
        if report["verified_win"] and render_recording(report["events"], folder / "phrase.wav"):
            report["recording"] = "phrase.wav"
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    finally:
        if hwnd and win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        if proc is not None:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    if not 0 < args.timeout <= 600:
        parser.error("Timeout must be in (0, 600] seconds")
    if args.worker:
        try:
            worker(out, args.timeout)
        except Exception:
            import traceback

            (out / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        from benchmark_target import operator_audit

        out.mkdir(parents=True, exist_ok=False)
        with operator_audit(out):
            private_desktop(out, False, args.timeout, worker_script=Path(__file__).resolve())
        print((out / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
