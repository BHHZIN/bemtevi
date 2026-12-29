"""Autonomous offline browser-game benchmark with independently verified game state.

Run in a private Win32 desktop; the game is original synthetic content. The only
model-facing interface is Bemtevi observe/act. No DOM or network tool is exposed.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = (
    "############",
    "#S...#...G.#",
    "#.##.#.##..#",
    "#....#.....#",
    "###.##.###.#",
    "#G.........#",
    "#..###.##..#",
    "#...G....E.#",
    "############",
)
MOVES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
PATROL = ((6, 5), (7, 5), (8, 5), (9, 5), (10, 5), (9, 5), (8, 5), (7, 5))


def positions(symbol):
    return [(x, y) for y, row in enumerate(MAP) for x, char in enumerate(row) if char == symbol]


@dataclass
class GameState:
    scenario: str
    player: tuple[int, int] = field(default_factory=lambda: positions("S")[0])
    remaining: set[tuple[int, int]] = field(default_factory=lambda: set(positions("G")))
    moves: int = 0
    invalid: int = 0
    hits: int = 0
    done: bool = False
    first_action: float | None = None
    completed_at: float | None = None
    events: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def enemy(self):
        return PATROL[self.moves % len(PATROL)] if self.scenario == "patrol" else None

    def snapshot(self):
        return {"map": MAP, "player": self.player, "exit": positions("E")[0], "remaining": sorted(self.remaining),
                "enemy": self.enemy(), "moves": self.moves, "invalid": self.invalid, "hits": self.hits,
                "done": self.done}

    def move(self, direction):
        with self.lock:
            if self.done or direction not in MOVES:
                return self.snapshot()
            now = time.monotonic()
            if self.first_action is None:
                self.first_action = now
            dx, dy = MOVES[direction]
            x, y = self.player[0] + dx, self.player[1] + dy
            if MAP[y][x] == "#":
                self.invalid += 1
            else:
                old_enemy = self.enemy()
                self.player = (x, y)
                self.moves += 1
                if self.player in (old_enemy, self.enemy()):
                    self.hits += 1
                    self.player = positions("S")[0]
                else:
                    self.remaining.discard(self.player)
                    if not self.remaining and self.player == positions("E")[0]:
                        self.done = True
                        self.completed_at = now
            self.events.append({"elapsed_s": round(now - self.first_action, 4), "direction": direction,
                                "player": self.player, "remaining": len(self.remaining), "hits": self.hits,
                                "invalid": self.invalid, "done": self.done})
            return self.snapshot()


@dataclass
class ReflexState:
    """Time-driven targets scored by the server independently of UI polling."""
    scenario: str = "reflex"
    targets: tuple[int, ...] = (7, 1, 13, 4, 10, 3)
    window_s: float = 6.0
    started: float | None = None
    completed_at: float | None = None
    first_action: float | None = None
    correct_rounds: set[int] = field(default_factory=set)
    moves: int = 0
    invalid: int = 0
    hits: int = 0
    done: bool = False
    events: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def remaining(self):
        return set(range(len(self.targets))) - self.correct_rounds

    def snapshot(self):
        now = time.monotonic()
        elapsed = now - self.started if self.started is not None else 0.0
        index = int(elapsed / self.window_s)
        if self.started is not None and index >= len(self.targets) and not self.done:
            self.done = True
            self.completed_at = self.started + len(self.targets) * self.window_s
        return {"started": self.started is not None, "round": index, "score": self.hits,
                "target": self.targets[index] if self.started is not None and not self.done else None,
                "hit_current": index in self.correct_rounds,
                "seconds_left": 0.0 if self.done else max(0.0, self.window_s - elapsed % self.window_s),
                "invalid": self.invalid, "done": self.done, "win": self.done and self.hits >= 4}

    def start(self):
        with self.lock:
            if self.started is None:
                self.started = self.first_action = time.monotonic()
            return self.snapshot()

    def hit(self, tile):
        with self.lock:
            snapshot = self.snapshot()
            if snapshot["started"] and not snapshot["done"]:
                self.moves += 1
                index = snapshot["round"]
                correct = tile == snapshot["target"] and index not in self.correct_rounds
                if correct:
                    self.correct_rounds.add(index)
                    self.hits += 1
                else:
                    self.invalid += 1
                self.events.append({"round": index, "tile": tile, "correct": correct,
                                    "reaction_s": round(self.window_s - snapshot["seconds_left"], 4)})
            return self.snapshot()


@dataclass
class ReplicaState:
    scenario: str = "replica"
    reference: tuple[int, ...] = (0,0,1,1,0,0, 0,1,2,2,1,0, 1,2,0,0,2,1,
                                  0,1,3,3,1,0, 0,0,3,3,0,0, 0,0,0,0,0,0)
    target: list[int] = field(default_factory=lambda: [0] * 36)
    moves: int = 0
    invalid: int = 0
    hits: int = 0
    done: bool = False
    first_action: float | None = None
    completed_at: float | None = None
    events: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def remaining(self):
        return [i for i, (a, b) in enumerate(zip(self.reference, self.target, strict=True)) if a != b]

    def snapshot(self):
        return {"reference": self.reference, "target": self.target, "matches": 36 - len(self.remaining),
                "moves": self.moves, "done": self.done}

    def paint(self, cell, color):
        with self.lock:
            if self.done:
                return self.snapshot()
            now = time.monotonic()
            if self.first_action is None:
                self.first_action = now
            self.moves += 1
            self.target[cell] = color
            if not self.remaining:
                self.done = True
                self.completed_at = now
            self.events.append({"elapsed_s": round(now - self.first_action, 4), "cell": cell, "color": color,
                                "matching_tiles": 36 - len(self.remaining), "done": self.done})
            return self.snapshot()


class GameServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state, title):
        self.game = state
        fixture = {"reflex": "browser_reflex_game.html", "replica": "browser_replica_game.html"}.get(state.scenario, "browser_game.html")
        self.page = (ROOT / "evals/fixtures" / fixture).read_text(encoding="utf-8-sig").replace(
            "<title>Grid Quest</title>", f"<title>{title}</title>", 1)
        super().__init__(("127.0.0.1", 0), GameHandler)


class GameHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, data, mime="application/json", status=200):
        body = data.encode("utf-8") if isinstance(data, str) else json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply(self.server.page, "text/html; charset=utf-8")
        elif self.path == "/state":
            with self.server.game.lock:
                self.reply(self.server.game.snapshot())
        else:
            self.reply({}, status=404)

    def do_POST(self):
        game = self.server.game
        if int(self.headers.get("Content-Length", "0")) > 128:
            self.reply({}, status=400)
            return
        if isinstance(game, ReplicaState):
            try:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                cell, color = data["cell"], data["color"]
                if self.path == "/paint" and type(cell) is int and 0 <= cell < 36 and type(color) is int and 0 <= color < 4:
                    self.reply(game.paint(cell, color))
                    return
            except (ValueError, KeyError, TypeError):
                pass
            self.reply({}, status=400)
            return
        if isinstance(game, ReflexState):
            try:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/start":
                    self.reply(game.start())
                    return
                if self.path == "/hit" and type(data.get("tile")) is int and 0 <= data["tile"] < 15:
                    self.reply(game.hit(data["tile"]))
                    return
            except (ValueError, KeyError, TypeError):
                pass
            self.reply({}, status=400)
            return
        if self.path != "/move":
            self.reply({}, status=404)
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            direction = data["direction"]
            if direction not in MOVES:
                raise ValueError("invalid direction")
        except (ValueError, KeyError, TypeError):
            self.reply({}, status=400)
            return
        self.reply(self.server.game.move(direction))


def browser_window(server, title, folder):
    from benchmark_target import managed_browser, transport

    if transport() == "cdp":
        return managed_browser(folder, f"http://127.0.0.1:{server.server_port}/")
    import win32con
    import win32gui
    import win32process

    browser = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
    if not browser.is_file():
        raise RuntimeError("Microsoft Edge is unavailable")
    proc = subprocess.Popen([str(browser), f"--app=http://127.0.0.1:{server.server_port}/",
                             f"--user-data-dir={folder / 'browser'}", "--no-first-run", "--no-default-browser-check", "--mute-audio",
                             "--disable-sync", "--disable-extensions", "--disable-background-networking",
                             "--disable-component-update", "--disable-notifications", "--disable-background-timer-throttling",
                             "--disable-renderer-backgrounding", "--window-position=-1530,30",
                             "--window-size=1160,940"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    until = time.monotonic() + 25
    while time.monotonic() < until:
        candidates = []
        win32gui.EnumWindows(lambda h, _, found=candidates: found.append(h) if title in win32gui.GetWindowText(h) else None, None)
        if len(candidates) == 1:
            hwnd = candidates[0]
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940, win32con.SWP_NOACTIVATE)
            return proc, hwnd, win32process.GetWindowThreadProcessId(hwnd)[1]
        time.sleep(.2)
    raise RuntimeError("Fixture browser window was not found on the private desktop")


def run_scenario(folder: Path, scenario: str, timeout: float):
    import win32gui
    import win32process
    from benchmark_target import launcher_version, transport

    from bemtevi.config import Config
    from bemtevi.core.workspace import window_pixels
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import client_environment, codex_command

    folder.mkdir(parents=True, exist_ok=True)
    state = ReflexState() if scenario == "reflex" else ReplicaState() if scenario == "replica" else GameState(scenario)
    title = f"Grid Quest {scenario} {uuid.uuid4().hex[:7]}"
    server = GameServer(state, title)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    hwnd = 0
    model_proc = None
    try:
        proc, hwnd, pid = browser_window(server, title, folder)
        rect = win32gui.GetWindowRect(hwnd)
        time.sleep(.5)
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "initial.png")
        home = folder / "profile"
        cfg = Config(path=home / "config.toml")
        selector = f"hwnd:{hwnd}:pid:{pid}"
        cfg.set("desktop.workspace", selector)
        route = transport()
        cfg.set("desktop.workspace_input", route)
        cfg.set("stream.mcp_continuous", True)
        cfg.set("safety.mode", "review")
        cfg.set("safety.private", True)
        cfg.set("safety.require_visual_verification", scenario == "replica")
        if scenario == "replica":
            # Operator benchmark preset: the two visible boards define the
            # measurement scope, never the tile commands or drawing plan.
            from PIL import Image

            reference = (125, 295, 485, 655)
            target = (595, 295, 955, 655)
            palette = [(255, 255, 255), (23, 169, 174), (239, 188, 86), (53, 61, 76)]
            with Image.open(folder / "initial.png") as screenshot:
                picture = screenshot.convert("RGB")
                for i, color in enumerate(state.reference):
                    x, y = i % 6 * 60 + 30, i // 6 * 60 + 30
                    if picture.getpixel((reference[0] + x, reference[1] + y)) != palette[color]:
                        raise RuntimeError("Reference board geometry changed")
                    if picture.getpixel((target[0] + x, target[1] + y)) != palette[0]:
                        raise RuntimeError("Destination board geometry changed")
            cfg.set("safety.visual_verification", {"reference": list(reference), "target": list(target),
                                                  "threshold": 0.95, "tolerance": 12})
        cfg.save()
        binpath, version = launcher_version()
        server_argv = [str(binpath), "mcp", "--client-mode", "review", "--background", "--private",
                       "--workspace", selector, "--workspace-input", route]
        prompt = ("Play the game displayed in the approved browser window until the game registers a win. "
                  "Use only bemtevi_observe and bemtevi_act to work through the real browser UI. "
                  "Plan your own route from the visible screen and use efficient batches when safe. "
                  "Do not use shell, files, DOM access, network requests, or other applications. "
                  "Respect all input safeguards; verify the actual in-game result before reporting completion.")
        command = codex_command(find_exe("codex"), "gpt-6.1-terra", server_argv, effort="low")
        env = client_environment()
        env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
                   BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
        started = time.monotonic()
        model_proc = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=subprocess.CREATE_NO_WINDOW)
        model_proc.stdin.write(prompt.encode())
        model_proc.stdin.close()
        stream = queue.Queue()

        def read():
            try:
                for line in model_proc.stdout:
                    stream.put(line)
            finally:
                stream.put(None)

        threading.Thread(target=read, daemon=True).start()
        calls = []
        errors = 0
        comparisons = []
        reason = ""
        monitor_samples = 0
        active_desktop_changes = 0
        from win32con import DESKTOP_READOBJECTS, UOI_NAME
        from win32service import GetUserObjectInformation, OpenInputDesktop

        def active_desktop():
            handle = OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
            try:
                return GetUserObjectInformation(handle, UOI_NAME)
            finally:
                handle.CloseDesktop()

        baseline_desktop = active_desktop()
        while True:
            monitor_samples += 1
            if active_desktop() != baseline_desktop:
                active_desktop_changes += 1
                reason = "input desktop changed"
                break
            if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                reason = "window changed"
                break
            if time.monotonic() - started > timeout:
                reason = "timeout"
                break
            if (folder / "STOP").exists():
                reason = "operator stop"
                break
            with state.lock:
                won_at = state.completed_at
            if won_at and time.monotonic() - won_at >= 12:
                break
            try:
                line = stream.get(timeout=.20)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") == "mcp_tool_call":
                args = item.get("arguments") or {}
                cmd = args.get("commands", "") if isinstance(args, dict) else ""
                result = item.get("result") or {}
                receipts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"] if isinstance(result, dict) else []
                failures = [l[:180] for text in receipts for l in text.splitlines() if "FAILED" in l or "DENIED" in l]
                for text in receipts:
                    for line in text.splitlines():
                        if line.startswith("VISUAL COMPARISON: "):
                            try:
                                metrics = json.loads(line.removeprefix("VISUAL COMPARISON: "))
                                comparisons.append({"similarity": metrics.get("similarity"), "passed": metrics.get("passed")})
                            except ValueError:
                                pass
                calls.append({"elapsed_s": round(time.monotonic() - started, 3), "tool": item.get("tool"),
                              "commands": len(cmd.splitlines()) if isinstance(cmd, str) else 0, "failure": failures[:3]})
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
        if model_proc.poll() is None:
            EngineRun._kill_proc(model_proc)
            model_proc.wait(timeout=10)
        elapsed = time.monotonic() - started
        with state.lock:
            verified = state.done and (not isinstance(state, ReflexState) or state.hits >= 4)
            report = {"scenario": scenario, "version": version, "transport": route,
                      "model": "gpt-6.1-terra", "verified_win": verified,
                      "elapsed_s": round(state.completed_at-started, 3) if state.completed_at is not None else round(elapsed, 3),
                      "process_wall_s": round(elapsed, 3), "first_action_s": round(state.first_action-started, 3) if state.first_action else None,
                      "moves": state.moves, "invalid": state.invalid, "hits": state.hits,
                      "remaining": len(state.remaining), "tool_calls": len(calls),
                      "acts": sum(c["tool"] == "bemtevi_act" for c in calls), "engine_errors": errors,
                      "exit_code": model_proc.poll(), "stop_reason": reason,
                      "input_desktop_samples": monitor_samples, "input_desktop_changes": active_desktop_changes,
                      "calls": calls, "events": state.events, "visual_comparisons": comparisons}
            if isinstance(state, ReflexState):
                report.update(score=state.hits, possible_score=len(state.targets), target_window_s=state.window_s)
            elif isinstance(state, ReplicaState):
                report.update(matching_tiles=36-len(state.remaining), total_tiles=36)
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "final.png")
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k not in ("calls", "events")}), flush=True)
        return report
    finally:
        if model_proc is not None and model_proc.poll() is None:
            EngineRun._kill_proc(model_proc)
        if hwnd and win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        if proc is not None:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
        server.shutdown()
        server.server_close()


def private_desktop(out: Path, scenario: str, timeout: float):
    import win32con as wc
    import win32event as we
    import win32job as wj
    import win32process as wp
    import win32service as ws

    name = "Bemtevi-Game-" + uuid.uuid4().hex
    access = (wc.DESKTOP_READOBJECTS | wc.DESKTOP_CREATEWINDOW | wc.DESKTOP_CREATEMENU
              | wc.DESKTOP_ENUMERATE | wc.DESKTOP_WRITEOBJECTS)
    desktop = ws.CreateDesktop(name, 0, access, None)
    job = wj.CreateJobObject(None, name)
    info = wj.QueryInformationJobObject(job, wj.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= wj.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    wj.SetInformationJobObject(job, wj.JobObjectExtendedLimitInformation, info)
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + name
    si.dwFlags = wc.STARTF_USESHOWWINDOW
    si.wShowWindow = wc.SW_HIDE
    env = dict(os.environ)
    env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1")
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--out", str(out), "--scenario", scenario, "--timeout", str(timeout)]
    ph, th, _, _ = wp.CreateProcess(sys.executable, subprocess.list2cmdline(command), None, None, False,
                                   wc.CREATE_UNICODE_ENVIRONMENT | wc.CREATE_SUSPENDED | wc.CREATE_NO_WINDOW,
                                   env, str(ROOT), si)
    try:
        wj.AssignProcessToJobObject(job, ph)
        wp.ResumeThread(th)
        limit = int((timeout * (2 if scenario == "both" else 1) + 100) * 1000)
        if we.WaitForSingleObject(ph, limit) != 0:
            raise TimeoutError("Private desktop benchmark exceeded its limit")
        code = wp.GetExitCodeProcess(ph)
        if code:
            raise RuntimeError(f"Private benchmark failed: {code}; see {out / 'worker-error.txt'}")
    finally:
        job.Close()
        th.Close()
        ph.Close()
        desktop.CloseDesktop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", choices=("route", "patrol", "reflex", "replica", "both"), default="both")
    parser.add_argument("--timeout", type=float, default=150)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.worker:
        try:
            scenarios = ("route", "patrol") if args.scenario == "both" else (args.scenario,)
            results = [run_scenario(out / scenario, scenario, args.timeout) for scenario in scenarios]
            (out / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        except Exception:
            import traceback
            (out / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        from benchmark_target import operator_audit

        out.mkdir(parents=True, exist_ok=True)
        with operator_audit(out):
            private_desktop(out, args.scenario, args.timeout)
        print((out / "summary.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
