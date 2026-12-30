"""Bounded local JavaScript cells whose only effects are ordinary UI commands.

The child interpreter receives JSON, never a Python callable, image, desktop
handle or unrestricted host tool. Every action is independently checked against
the current authorized observation before the existing executor sees it.
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

MAX_SOURCE_BYTES = 32_768
MAX_IPC_BYTES = 262_144
MAX_BATCH_ACTIONS = 24
MAX_CELL_ACTIONS = 120
MAX_REFRESHES = 12
MAX_CELLS = 64
MAX_STATE_BYTES = 65_536
MAX_RESULT_BYTES = 16_384
MAX_WAIT_MS = 1_000
MAX_CELL_WAIT_MS = 5_000
MAX_COMMAND_BYTES = 131_072
MEMORY_LIMIT = 16 * 1024 * 1024
STACK_LIMIT = 512 * 1024
CPU_STEP_SECONDS = 0.5
STEP_WALL_SECONDS = 2.0
STARTUP_SECONDS = 5.0


class NotebookError(RuntimeError):
    pass


class NotebookStopped(NotebookError):
    pass


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _integer(value: Any, low: int, high: int, label: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise NotebookError(f"Invalid {label}.")
    return value


def _pixel_rect(value, width: int, height: int) -> bool:
    return (isinstance(value, list) and len(value) == 4 and all(type(n) is int for n in value)
            and 0 <= value[0] < value[2] <= width and 0 <= value[1] < value[3] <= height)


def _issue_diagnostics(value, width: int, height: int) -> list[dict]:
    issues = {"missing_foreground", "extra_foreground", "color_mismatch", "missing_edge", "extra_edge", "pixel_mismatch"}
    regions = []
    for raw in value[:5]:
        if not isinstance(raw, dict):
            continue
        issue, count = raw.get("issue"), raw.get("analysis_pixels")
        if (not isinstance(issue, str) or issue not in issues or type(count) is not int
                or not 0 < count <= width * height or not _pixel_rect(raw.get("target_rect"), width, height)
                or not _pixel_rect(raw.get("reference_rect"), width, height)):
            continue
        item = {"issue": issue, "analysis_pixels": count, "target_rect": raw["target_rect"][:],
                "reference_rect": raw["reference_rect"][:]}
        for name in ("reference_rgb", "target_rgb"):
            color = raw.get(name)
            if isinstance(color, list) and len(color) == 3 and all(type(n) is int and 0 <= n <= 255 for n in color):
                item[name] = color[:]
        regions.append(item)
    return regions


def _frame_diagnostics(raw, width: int, height: int) -> dict | None:
    size = raw.get("image_size")
    capture = raw.get("capture_screen_xywh")
    scales = raw.get("screen_pixels_per_image_pixel")
    convention = "full-image pixels, right and bottom exclusive"
    if (not isinstance(size, list) or len(size) != 2 or any(type(n) is not int for n in size) or size != [width, height]
            or not isinstance(capture, list) or len(capture) != 4 or any(type(n) is not int for n in capture)
            or not 0 < capture[2] <= 16384 or not 0 < capture[3] <= 16384
            or not isinstance(scales, list) or len(scales) != 2
            or raw.get("rect_convention") != convention):
        return None
    expected = [capture[2] / width, capture[3] / height]
    if any(type(scale) not in (float, int) or not math.isfinite(scale)
           or not math.isclose(scale, ratio, rel_tol=1e-9) for scale, ratio in zip(scales, expected, strict=True)):
        return None
    # Local cells stay in image pixels; never give the interpreter a physical
    # screen origin. Scale alone is sufficient to reason about detail crops.
    return {"image_size": size[:], "screen_pixels_per_image_pixel": expected, "rect_convention": convention}


def _metadata(raw: Any) -> dict:
    """Only bounded authorization results, geometry and projected UI metadata."""
    if not isinstance(raw, dict) or raw.get("ok") is not True:
        detail = raw.get("detail") if isinstance(raw, dict) else None
        raise NotebookError(detail[:240] if isinstance(detail, str) and detail else "The authorized UI operation did not complete.")
    size = raw.get("image_size")
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        size = (None, None)
    width = _integer(raw.get("width", size[0]), 1, 16384, "observation width")
    height = _integer(raw.get("height", size[1]), 1, 16384, "observation height")
    result = {"width": width, "height": height, "elements": []}
    if type(raw.get("elements_complete")) is bool:
        result["elements_complete"] = raw["elements_complete"]
    elements = raw.get("elements", [])
    if not isinstance(elements, list) or len(elements) > 200:
        raise NotebookError("Invalid authorized element metadata.")
    ids = set()
    for element in elements:
        if not isinstance(element, dict):
            raise NotebookError("Invalid authorized element.")
        ref = _integer(element.get("id"), 1, 100_000, "element reference")
        rect = element.get("rect")
        if (ref in ids or not isinstance(rect, (list, tuple)) or len(rect) != 4
                or any(type(v) is not int or not -65535 <= v <= 65535 for v in rect)):
            raise NotebookError("Invalid authorized element geometry.")
        ids.add(ref)
        password = bool(element.get("password"))
        role, name = str(element.get("role", "")), str(element.get("name", ""))
        result["elements"].append({
            "id": ref, "rect": list(rect), "role": role[:80],
            "name": "[protected]" if password else name[:160],
            "enabled": element.get("enabled", True) is True, "password": password,
            "focused": element.get("focused", False) is True,
            "visible": element.get("visible", True) is True and _pixel_rect(list(rect), width, height),
            "selectable": element.get("selectable", True) is True and len(role) <= 80 and len(name) <= 160,
        })
        if not password:
            if type(element.get("selected")) is bool:
                result["elements"][-1]["selected"] = element["selected"]
            if type(element.get("expanded")) is bool:
                result["elements"][-1]["expanded"] = element["expanded"]
            state = element.get("toggle_state")
            if type(state) is int and state in (0, 1, 2):
                result["elements"][-1]["toggle_state"] = state
    if isinstance(raw.get("summary"), str):
        result["summary"] = raw["summary"][:8192]
    if isinstance(raw.get("capabilities"), dict):
        allowed = {}
        options = {"transport": {"messages", "cdp", "touch", "blender"},
                   "coordinate_input": {"page_cdp_or_window", "legacy_touch", "accessibility_or_messages", "blender_events", "accessible_control_only"},
                   "continuous_path": {"page_cdp", "legacy_touch", "window_messages", "unavailable", "blender_events"}}
        for name, choices in options.items():
            value = raw["capabilities"].get(name)
            if isinstance(value, str) and value in choices:
                allowed[name] = value
        if raw["capabilities"].get("focus_mode") == "exclusive":
            allowed["focus_mode"] = "exclusive"
        independent = raw["capabilities"].get("physical_pointer_independent")
        if type(independent) is bool:
            allowed["physical_pointer_independent"] = independent
        detached = raw["capabilities"].get("detached")
        if type(detached) is bool:
            allowed["detached"] = detached
        page_rect = raw["capabilities"].get("page_rect")
        if _pixel_rect(page_rect, width, height):
            allowed["page_rect"] = page_rect[:]
        if allowed:
            result["capabilities"] = allowed
    if isinstance(raw.get("comparison"), dict):
        # The host owns the comparison; local code can read bounded numeric
        # feedback but cannot inject an image or arbitrary nested payload.
        metrics = {}
        for key, value in raw["comparison"].items():
            if not isinstance(key, str) or len(key) > 64:
                continue
            if type(value) is bool or type(value) in (float, int) and math.isfinite(value):
                metrics[key] = value
            elif key == "request" and isinstance(value, dict):
                reference, target = value.get("reference"), value.get("target")
                tolerance, threshold = value.get("tolerance"), value.get("threshold")
                if (_pixel_rect(reference, width, height) and _pixel_rect(target, width, height)
                        and type(tolerance) is int and 0 <= tolerance <= 255
                        and type(threshold) in (int, float) and 0 <= threshold <= 1):
                    metrics[key] = {"reference": reference[:], "target": target[:], "tolerance": tolerance,
                                    "threshold": threshold, "verify_on_done": value.get("verify_on_done") is True}
            elif key == "reference_digest" and isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value):
                metrics[key] = value
            elif key == "worst_target_regions" and isinstance(value, list):
                regions = []
                for region in value[:8]:
                    if isinstance(region, dict):
                        item = {}
                        for name, field in region.items():
                            if name in {"rect", "target_rect", "reference_rect"} and isinstance(field, list) and len(field) == 4 and all(type(n) is int for n in field):
                                item[name] = field[:]
                            elif isinstance(name, str) and len(name) <= 64 and type(field) in (float, int) and math.isfinite(field):
                                item[name] = field
                        regions.append(item)
                metrics[key] = regions
            elif key == "issue_regions" and isinstance(value, list):
                metrics[key] = _issue_diagnostics(value, width, height)
            elif key == "frame_geometry" and isinstance(value, dict):
                projected = _frame_diagnostics(value, width, height)
                if projected is not None:
                    metrics[key] = projected
        if len(metrics) > 80 or len(_json(metrics)) > MAX_RESULT_BYTES:
            raise NotebookError("Authorized comparison metadata is too large.")
        result["comparison"] = metrics
    if len(_json(result).encode("ascii")) > MAX_IPC_BYTES // 2:
        raise NotebookError("Authorized observation metadata is too large.")
    return result


def _action_line(record: Any, observation: dict) -> str:
    """Translate one typed action record. Never accept raw command lines."""
    from .curves import MAX_CURVE_SEGMENTS
    from .grammar import MAX_TYPE_CHARS, parse_line
    from .types import CommandParseError

    if not isinstance(record, list) or not record or type(record[0]) is not str:
        raise NotebookError("Invalid notebook action record.")
    kind, args = record[0], record[1:]
    width, height = observation["width"], observation["height"]

    def point(pair):
        if not isinstance(pair, list) or len(pair) != 2:
            raise NotebookError("A notebook point requires X and Y.")
        return f"{_integer(pair[0], 0, width-1, 'X coordinate')} {_integer(pair[1], 0, height-1, 'Y coordinate')}"

    def reference(value):
        if isinstance(value, str) and re.fullmatch(r"#[1-9][0-9]{0,5}", value):
            value = int(value[1:])
        ref = _integer(value, 1, 100_000, "element reference")
        element = next((item for item in observation["elements"] if item["id"] == ref), None)
        if element is None or not element["enabled"] or element["password"]:
            raise NotebookError("Use a current enabled, unprotected element reference.")
        return f"#{ref}"

    def quoted(value):
        if (not isinstance(value, str) or len(value) > MAX_TYPE_CHARS
                or any(ord(c) < 32 and c not in "\n\t" or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
            raise NotebookError("Invalid notebook text.")
        return json.dumps(value, ensure_ascii=False)

    if kind in ("click", "double", "right") and len(args) in (1, 2):
        line = f"{kind} " + (reference(args[0]) if len(args) == 1 else point(args))
    elif kind == "move" and len(args) == 2:
        line = "move " + point(args)
    elif kind == "drag" and len(args) == 4:
        line = "drag " + point(args[:2]) + " " + point(args[2:])
    elif kind in ("stroke", "curve") and len(args) == 1 and isinstance(args[0], list):
        path = args[0]
        if kind == "stroke" and not 2 <= len(path) <= 1024:
            raise NotebookError("A stroke needs 2–1024 points.")
        if kind == "curve" and (not 4 <= len(path) <= 1 + 3 * MAX_CURVE_SEGMENTS or (len(path)-1) % 3):
            raise NotebookError("A curve needs a starting point and bounded cubic control/end triples.")
        line = kind + " " + " ".join(point(pair) for pair in path)
    elif kind == "scroll" and len(args) == 4:
        dx, dy = (_integer(value, -30, 30, "scroll delta") for value in args[2:])
        if bool(dx) == bool(dy):
            raise NotebookError("Scroll must request one nonzero axis.")
        line = f"scroll {point(args[:2])} {dx} {dy}"
    elif kind == "type" and len(args) in (1, 2):
        if len(args) == 1 and isinstance(args[0], str) and re.fullmatch(r"#[0-9]+", args[0]):
            raise NotebookError("Use an explicit element reference to type this text.")
        line = "type " + (reference(args[0]) + " " if len(args) == 2 else "") + quoted(args[-1])
    elif kind == "press" and len(args) == 1 and isinstance(args[0], str) and re.fullmatch(r"[A-Za-z0-9_.+\-/]{1,40}", args[0]):
        line = "press " + args[0]
    elif kind == "wait" and len(args) == 1:
        line = f"wait {_integer(args[0], 0, MAX_WAIT_MS, 'wait duration')}"
    else:
        raise NotebookError("Unsupported notebook action. Use the provided UI primitives.")
    try:
        parsed = parse_line(line)
    except CommandParseError as exc:
        raise NotebookError("Notebook action is not a valid executor command.") from exc
    expected = "drag" if kind in {"stroke", "curve"} else kind
    if parsed.kind != expected or len(line.splitlines()) != 1:
        raise NotebookError("Notebook action serialization failed.")
    return line


def _minimal_environment(scratch: str) -> dict[str, str]:
    names = ("SYSTEMROOT", "WINDIR", "SystemDrive") if os.name == "nt" else ("LANG", "LC_ALL")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(TEMP=scratch, TMP=scratch, TMPDIR=scratch)
    return env


def _worker_launch(scratch: str) -> tuple[str, dict[str, str]]:
    """Launch the actual Windows interpreter with its virtual environment."""
    env = _minimal_environment(scratch)
    executable = sys.executable
    if os.name == "nt" and sys.implementation.name == "cpython" and sys.prefix != sys.base_prefix:
        # The Windows venv redirector can spawn its child in a separate job
        # before we attach our limits. Use CPython's own launcher convention
        # so Popen owns the worker PID, and keep -I plus the filtered env.
        base = getattr(sys, "_base_executable", None)
        if base and os.path.isabs(base) and os.path.normcase(base) != os.path.normcase(executable):
            env["__PYVENV_LAUNCHER__"] = executable
            executable = base
    return executable, env


def _windows_job(proc: subprocess.Popen):
    if os.name != "nt":
        return None
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, "BemteviNotebook-" + uuid.uuid4().hex)
    try:
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        basic = info["BasicLimitInformation"]
        basic["LimitFlags"] |= (win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
                                | win32job.JOB_OBJECT_LIMIT_JOB_MEMORY | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        # Windows virtual environments can use a small Python redirector
        # which starts the actual interpreter inside this same job.
        basic["ActiveProcessLimit"] = 2
        info["ProcessMemoryLimit"] = 192 * 1024 * 1024
        info["JobMemoryLimit"] = 256 * 1024 * 1024
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid)
        try:
            win32job.AssignProcessToJobObject(job, handle)
        finally:
            handle.Close()
        return job
    except Exception:
        job.Close()
        raise


def _verify_worker_job(job, pid: int) -> None:
    if job is None:
        return
    import win32api
    import win32con
    import win32job

    if pid not in win32job.QueryInformationJobObject(job, win32job.JobObjectBasicProcessIdList):
        # The trusted bootstrap announces the interpreter PID before it receives
        # any model code. A venv redirector may have spawned it before the job
        # assignment, so independently attach and verify the actual worker.
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
        try:
            win32job.AssignProcessToJobObject(job, handle)
        finally:
            handle.Close()
    if pid not in win32job.QueryInformationJobObject(job, win32job.JobObjectBasicProcessIdList):
        raise NotebookError("Notebook worker is outside its process resource limits.")


class Notebook:
    """One lazily started, resource-bounded interpreter for an MCP session."""

    def __init__(self):
        self._run_lock = threading.Lock()
        self._lifecycle = threading.RLock()
        self._cancelled = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._job = None
        self._scratch: tempfile.TemporaryDirectory | None = None
        self._responses: queue.Queue | None = None
        self._cells = 0
        # Only the host can opt in to a conversation-owned, volatile table.
        # This is never part of the cell result sent to the model.
        self.routine_table: dict | None = None

    def _terminate(self):
        with self._lifecycle:
            proc, job, scratch = self._proc, self._job, self._scratch
            self._proc = self._job = self._scratch = self._responses = None
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass
            if job is not None:
                job.Close()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
            for pipe in (proc.stdin, proc.stdout):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        if scratch is not None:
            try:
                scratch.cleanup()
            except OSError:
                pass

    def close(self):
        """Interrupt current cell and discard the persistent interpreter."""
        self._cancelled.set()
        self._terminate()

    @staticmethod
    def _reader(proc, responses):
        try:
            while True:
                line = proc.stdout.readline(MAX_IPC_BYTES + 1)
                if not line or len(line) > MAX_IPC_BYTES or not line.endswith(b"\n"):
                    raise NotebookError("Notebook worker closed or exceeded its response limit.")
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise NotebookError("Malformed notebook worker response.")
                responses.put_nowait(value)
        except Exception:
            try:
                responses.put_nowait({"kind": "error", "detail": "Notebook worker failed or exceeded its output bound."})
            except queue.Full:
                pass

    def _check(self, deadline, stop):
        if self._cancelled.is_set() or stop():
            raise NotebookStopped("Notebook interrupted.")
        if time.monotonic() >= deadline:
            raise NotebookStopped("Notebook time budget elapsed.")

    def _receive(self, responses, deadline, stop):
        while True:
            self._check(deadline, stop)
            try:
                value = responses.get(timeout=min(0.025, max(0.001, deadline-time.monotonic())))
            except queue.Empty:
                continue
            if value.get("kind") == "error":
                raise NotebookError(str(value.get("detail", "Notebook interpreter failed."))[:240])
            return value

    def _spawn(self):
        """Launch an idle worker; the first authorized read can overlap startup."""
        with self._lifecycle:
            if self._proc is not None and self._proc.poll() is None:
                return None
            if self._proc is not None:
                self._terminate()
            self._scratch = tempfile.TemporaryDirectory(prefix="bemtevi-notebook-")
            scratch = self._scratch.name
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            try:
                executable, env = _worker_launch(scratch)
                self._proc = subprocess.Popen([executable, "-I", "-B", "-m", "bemtevi.core.notebook_worker"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=scratch,
                    env=env, bufsize=65_536, **options)
                self._job = _windows_job(self._proc)
                self._responses = queue.Queue(maxsize=2)
                threading.Thread(target=self._reader, args=(self._proc, self._responses), daemon=True).start()
                return self._responses
            except Exception as exc:
                self._terminate()
                raise NotebookError("Notebook worker could not start with its resource limits.") from exc

    def _await_ready(self, responses, deadline, stop):
        if responses is None:
            return
        ready = self._receive(responses, min(deadline, time.monotonic()+STARTUP_SECONDS), stop)
        if ready.get("kind") != "ready" or type(ready.get("pid")) is not int or ready["pid"] <= 0:
            raise NotebookError("Notebook worker did not initialize.")
        try:
            _verify_worker_job(self._job, ready["pid"])
        except Exception as exc:
            raise NotebookError("Could not verify the notebook interpreter resource limits.") from exc

    def _exchange(self, message, deadline, stop):
        with self._lifecycle:
            proc, responses = self._proc, self._responses
        if proc is None or proc.stdin is None or responses is None:
            raise NotebookStopped("Notebook worker is closed.")
        payload = (_json(message) + "\n").encode("ascii")
        if len(payload) > MAX_IPC_BYTES:
            raise NotebookError("Notebook request exceeds its bounded JSON buffer.")

        def write():
            try:
                view = memoryview(payload)
                while view:
                    count = proc.stdin.write(view)
                    if not count:
                        raise OSError("Notebook pipe closed")
                    view = view[count:]
                proc.stdin.flush()
            except Exception:
                try:
                    responses.put_nowait({"kind": "error", "detail": "Notebook worker input closed."})
                except queue.Full:
                    pass

        self._check(deadline, stop)
        threading.Thread(target=write, daemon=True).start()
        return self._receive(responses, min(deadline, time.monotonic()+STEP_WALL_SECONDS), stop)

    def run(self, source: str, *, call: Callable[[list[str]], dict], observe: Callable[[], dict],
            stop: Callable[[], bool], timeout: float = 45.0, cancel: Callable[[], None] | None = None) -> dict:
        """Run a generator cell, executing each validated queued batch in the host.

        The callbacks must use the ordinary guarded executor. `cancel`, when
        supplied, signals that executor if the cell's total deadline expires.
        Ordinary refresh only resumes after confirmation of all queued actions.
        An explicit checkpoint can also receive a host-certified partial
        receipt when a visual fence cancels the untouched suffix. The generator
        receives fresh metadata and must formulate any subsequent input itself.
        """
        result = {"status": "failed", "actions": 0, "completed_actions": 0, "refreshes": 0,
                  "replans": 0, "value": None, "detail": ""}
        if not self._run_lock.acquire(blocking=False):
            return {**result, "detail": "Another notebook cell is running."}
        timer = None
        try:
            if (not isinstance(source, str) or not source.strip() or len(source.encode("utf-8")) > MAX_SOURCE_BYTES
                    or type(timeout) not in (float, int) or not 0 < timeout <= 60):
                raise NotebookError("Invalid notebook cell source or time budget.")
            if self._cells >= MAX_CELLS:
                raise NotebookError("Notebook session cell limit reached.")
            self._cells += 1
            self._cancelled.clear()
            deadline = time.monotonic() + timeout

            def expire():
                self._cancelled.set()
                if cancel is not None:
                    try:
                        cancel()
                    except Exception:
                        pass

            timer = threading.Timer(timeout, expire)
            timer.daemon = True
            timer.start()
            self._check(deadline, stop)
            # The child receives neither source nor metadata until its resource
            # limits and the current authorized observation have been verified.
            # Its imports and QuickJS initialization can run during the read.
            responses = self._spawn()
            raw = observe()
            self._check(deadline, stop)
            observation = _metadata(raw)
            self._await_ready(responses, deadline, stop)
            request = {"op": "start", "source": source, "observation": observation}
            if self.routine_table is not None:
                request["routineTable"] = self.routine_table if self._cells == 1 else {}
            response = self._exchange(request, deadline, stop)
            wait_ms = command_bytes = 0
            while True:
                self._check(deadline, stop)
                kind = response.get("kind")
                records = response.get("actions")
                if kind not in {"checkpoint", "completed"} or not isinstance(records, list) or len(records) > MAX_BATCH_ACTIONS:
                    raise NotebookError("Invalid notebook checkpoint response.")
                recover = kind == "checkpoint" and response.get("recover") is True
                if kind == "checkpoint" and result["refreshes"] >= MAX_REFRESHES:
                    raise NotebookError("Notebook refresh limit reached.")
                if result["actions"] + len(records) > MAX_CELL_ACTIONS:
                    raise NotebookError("Notebook action limit reached.")
                lines = [_action_line(record, observation) for record in records]
                command_bytes += sum(len(line.encode("utf-8")) for line in lines)
                wait_ms += sum(int(line[5:]) for line in lines if line.startswith("wait "))
                if command_bytes > MAX_COMMAND_BYTES or wait_ms > MAX_CELL_WAIT_MS:
                    raise NotebookError("Notebook command or wait budget exceeded.")
                if kind == "completed" and len(_json(response.get("value")).encode("ascii")) > MAX_RESULT_BYTES:
                    raise NotebookError("Notebook result exceeds its output limit.")
                completed = 0
                replan = False
                if lines:
                    result["actions"] += len(lines)
                    raw = call(lines)
                    self._check(deadline, stop)
                    if isinstance(raw, dict) and raw.get("safe_refresh") is True:
                        if not recover or raw.get("ok") is not True:
                            raise NotebookError("A visual fence cancelled the remaining actions; inspect the fresh authorized observation.")
                        completed = _integer(raw.get("completed_actions"), 0, len(lines)-1, "certified action count")
                        replan = True
                    else:
                        completed = len(lines)
                    observation = _metadata(raw)
                    result["completed_actions"] += completed
                elif kind == "checkpoint":
                    raw = observe()
                    self._check(deadline, stop)
                    observation = _metadata(raw)
                self._check(deadline, stop)
                if kind == "completed":
                    if self.routine_table is not None and "routineTable" in response:
                        data = response["routineTable"]
                        if not isinstance(data, dict) or len(data) > 12 or len(_json(data)) > MAX_STATE_BYTES:
                            raise NotebookError("Invalid session routine table.")
                        self.routine_table = data
                    result.update(status="completed", value=response.get("value"), detail="Notebook cell completed.")
                    return result
                if recover:
                    # Counts describe only this checkpoint's submitted chunk.
                    # No action records for the cancelled suffix cross back
                    # into the interpreter or get submitted by the host again.
                    observation["receipt"] = {"status": "replan" if replan else "completed",
                                              "completed": completed, "cancelled": len(lines)-completed}
                    if isinstance(raw, dict) and type(raw.get("simulated")) is bool:
                        observation["receipt"]["simulated"] = raw["simulated"]
                    result["replans"] += int(replan)
                result["refreshes"] += 1
                response = self._exchange({"op": "resume", "observation": observation}, deadline, stop)
        except NotebookStopped as exc:
            result.update(status="stopped", detail=str(exc)[:240])
        except (NotebookError, OSError, ValueError, TypeError, UnicodeError) as exc:
            result["detail"] = str(exc)[:240]
        except Exception:
            result["detail"] = "Notebook operation failed; inspect the authorized window before continuing."
        finally:
            if timer is not None:
                timer.cancel()
            if result["status"] != "completed":
                # A partially applied cell must never resume with a stale
                # generator or state after a denial or an interpreter failure.
                self._terminate()
            self._run_lock.release()
        return result
