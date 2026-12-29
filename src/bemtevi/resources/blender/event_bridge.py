"""Managed Blender UI bridge. Run only by the explicit Bemtevi launcher.

The host sends authenticated, bounded UI events. The bridge never evaluates
source text, invokes arbitrary operators, reads model geometry or warps the
physical pointer. Blender's own event queue performs each permitted action.
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import MAX_EVENTS, PROTOCOL, read, write  # noqa: E402

ROOT = Path(os.environ.pop("BTV_BLENDER_EVENT_DIR")).resolve(strict=True)
TOKEN = os.environ.pop("BTV_BLENDER_EVENT_TOKEN")
SESSION = os.environ.pop("BTV_BLENDER_SESSION")
PROJECT = os.environ.pop("BTV_BLENDER_PROJECT")
if not re.fullmatch(r"[0-9a-f]{64}", TOKEN) or not re.fullmatch(r"[0-9a-f]{32}", SESSION):
    raise RuntimeError("Invalid local Blender bridge registration.")
REQUEST = ROOT / "request.json"
RESPONSE = ROOT / "response.json"
CANCEL = ROOT / "cancel.json"
READY = ROOT / "ready.json"
PROGRESS = ROOT / "progress.json"

valid_types = {item.identifier for item in bpy.types.Event.bl_rna.properties["type"].enum_items}
allowed_types = {
    name for name in valid_types
    if (len(name) == 1 and name.isascii() and name.isalpha() or name.startswith("NUMPAD_")
        or name.startswith("F") and name[1:].isdigit()
        or name in {
            "LEFTMOUSE", "RIGHTMOUSE", "MIDDLEMOUSE", "MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE",
            "TAB", "RET", "ESC", "SPACE", "BACK_SPACE", "DEL", "LEFT_ARROW", "RIGHT_ARROW", "UP_ARROW",
            "DOWN_ARROW", "HOME", "END", "PAGE_UP", "PAGE_DOWN", "INSERT", "PERIOD", "COMMA", "MINUS",
            "EQUAL", "SLASH", "BACK_SLASH", "SEMI_COLON", "QUOTE", "LEFT_BRACKET", "RIGHT_BRACKET",
            "ACCENT_GRAVE", "ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN",
            "EIGHT", "NINE", "TEXTINPUT", "LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL",
            "LEFT_ALT", "RIGHT_ALT",
        })
}
unsafe_areas = {"CONSOLE", "TEXT_EDITOR", "FILE_BROWSER", "PREFERENCES"}
pointer_types = {"LEFTMOUSE", "RIGHTMOUSE", "MIDDLEMOUSE", "MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"}
momentary_types = {"MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TEXTINPUT"}

bound = None
pending = None
held = {}
last_ready = 0.0
stopped = False


def resolve_window():
    global bound
    current_project = str(Path(bpy.data.filepath).resolve()).casefold() if bpy.data.filepath else ""
    if current_project != PROJECT:
        raise RuntimeError("Blender project changed.")
    windows = list(bpy.context.window_manager.windows)
    if len(windows) != 1:
        raise RuntimeError("Blender requires exactly one bound window.")
    window = windows[0]
    if bound is None:
        bound = window.as_pointer()
    if window.as_pointer() != bound:
        raise RuntimeError("Blender window changed.")
    return window


def identity(window):
    return {
        "protocol": PROTOCOL, "session": SESSION, "pid": os.getpid(),
        "project": PROJECT, "window": bound, "width": window.width, "height": window.height,
    }


def ready(window):
    global last_ready
    write(READY, {**identity(window), "at": time.perf_counter_ns()}, TOKEN)
    last_ready = time.monotonic()


def validate_event(event, window, *, context=True):
    if not isinstance(event, dict) or set(event) - {"type", "value", "x", "y", "unicode", "shift", "ctrl", "alt"}:
        raise RuntimeError("Invalid Blender UI event.")
    kind, value = event.get("type"), event.get("value")
    if not isinstance(kind, str) or kind not in allowed_types or value not in {"PRESS", "RELEASE", "NOTHING", "DOUBLE_CLICK"}:
        raise RuntimeError("Unsupported Blender UI event.")
    x, y = event.get("x"), event.get("y")
    if type(x) is not int or type(y) is not int or not (0 <= x < window.width and 0 <= y < window.height):
        raise RuntimeError("Blender event is outside the bound window.")
    if "unicode" in event and (value != "PRESS" or not isinstance(event["unicode"], str) or len(event["unicode"]) > 1
                               or "\x00" in event["unicode"]):
        raise RuntimeError("Invalid Blender text event.")
    if any(type(event.get(key, False)) is not bool for key in ("shift", "ctrl", "alt")):
        raise RuntimeError("Invalid Blender event modifiers.")
    if kind == "MOUSEMOVE" and value != "NOTHING":
        raise RuntimeError("Invalid Blender mouse move.")
    if kind in {"F4", "F11"} and event.get("shift"):
        raise RuntimeError("Opening a code editor is unavailable in protected Blender input.")
    if context and value != "RELEASE":
        areas = list(window.screen.areas)
        if not areas:
            raise RuntimeError("Blender editor scope unavailable.")
        for area in areas:
            over = area.x <= x < area.x + area.width and area.y <= y < area.y + area.height
            if area.type in unsafe_areas and (over or kind not in pointer_types):
                raise RuntimeError("Blender code editors and file dialogs require the operator.")
    return event


def release_held():
    # Release only held input in the same surviving Blender window. A changed
    # project or editor scope never authorizes a fresh press or another window.
    windows = list(bpy.context.window_manager.windows)
    window = next((item for item in windows if item.as_pointer() == bound), None)
    if window is not None:
        for event in reversed(tuple(held.values())):
            try:
                release = {**event, "value": "RELEASE"}
                release.pop("unicode", None)
                release["x"] = min(max(0, release["x"]), window.width - 1)
                release["y"] = min(max(0, release["y"]), window.height - 1)
                window.event_simulate(**release)
            except Exception:
                pass
    held.clear()


def finish(ok, detail=""):
    global pending
    release_held()
    if pending is not None:
        write(RESPONSE, {"protocol": PROTOCOL, "session": SESSION, "id": pending["id"], "ok": ok,
                         "completed": pending["index"], "detail": detail}, TOKEN)
        REQUEST.unlink(missing_ok=True)
    pending = None


def begin(window):
    global pending
    try:
        obj = read(REQUEST, TOKEN)
    except (OSError, ValueError, TypeError):
        return
    ident = obj.get("id")
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{32}", ident):
        return
    # A reply is published before the request is removed. After any abnormal
    # interruption, retire an already-acknowledged request without replay.
    try:
        prior = read(RESPONSE, TOKEN)
    except (OSError, ValueError):
        prior = {}
    if prior.get("id") == ident:
        REQUEST.unlink(missing_ok=True)
        return
    pending = {"id": ident, "index": 0}
    expected = identity(window)
    if any(obj.get(key) != val for key, val in expected.items()):
        raise RuntimeError("Blender request target changed.")
    expiry = obj.get("expires")
    now = time.perf_counter_ns()
    if type(expiry) is not int or not now < expiry <= now + 120_000_000_000:
        raise RuntimeError("Blender request expired.")
    delay = obj.get("delay")
    if type(delay) not in (float, int) or not 0 <= delay <= .1:
        raise RuntimeError("Invalid Blender event delay.")
    events = obj.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise RuntimeError("Blender event budget exceeded.")
    for event in events:
        validate_event(event, window, context=False)
    pending.update(events=events, expires=expiry, delay=delay, width=window.width, height=window.height)


def tick():
    global stopped
    if stopped:
        return None
    try:
        window = resolve_window()
        if time.monotonic() - last_ready >= .25:
            ready(window)
        if pending is None:
            if not REQUEST.exists():
                return .025
            begin(window)
            if pending is None:
                return .025
        if (window.width, window.height) != (pending["width"], pending["height"]):
            raise RuntimeError("Blender viewport changed while delivering events.")
        if time.perf_counter_ns() >= pending["expires"]:
            raise RuntimeError("Blender request expired.")
        if CANCEL.exists():
            try:
                cancelled = read(CANCEL, TOKEN)
                if cancelled.get("id") == pending["id"] and cancelled.get("session") == SESSION:
                    raise RuntimeError("Blender input cancelled.")
            except (OSError, ValueError):
                pass
        events = pending["events"]
        index = pending["index"]
        if index == len(events):
            finish(True)
            return .025
        event = validate_event(events[index], window)
        if event["type"] not in momentary_types and event["value"] in {"PRESS", "DOUBLE_CLICK"}:
            # Record before dispatch: an exception may still leave held input.
            held[event["type"]] = event
        window.event_simulate(**event)
        if event["value"] == "RELEASE":
            held.pop(event["type"], None)
        pending["index"] += 1
        # A compact authenticated progress marker drives the host's visual
        # cursor; it is evidence of queued UI events, not geometry success.
        if index % 3 == 0 or pending["index"] == len(events):
            write(PROGRESS, {"session": SESSION, "id": pending["id"], "completed": pending["index"]}, TOKEN)
        return max(.012, pending["delay"])
    except Exception as exc:
        if pending is not None:
            try:
                finish(False, str(exc)[:180])
            except Exception:
                release_held()
                # Retain the request as a fail-closed marker on I/O failure.
                stopped = True
                return None
        return .1


bpy.app.timers.register(tick, first_interval=.15, persistent=True)
