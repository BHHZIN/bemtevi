"""Managed Blender UI bridge. Run only by the explicit Bemtevi launcher.

The host sends authenticated bounded UI events or locally authorized
declarative primitive additions and scoped scene captures. The bridge never evaluates source text,
invokes arbitrary operators, reads existing geometry or warps the pointer.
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
from scene_capture import (  # noqa: E402
    CAPTURE_SECONDS,
    MAX_CAPTURE_REQUESTS,
    capture_dimensions,
    capture_path,
    read_capture,
)
from scene_meshes import SceneBatch, SceneSession  # noqa: E402
from scene_protocol import MAX_SESSION_PRIMITIVES, validate_primitives  # noqa: E402

ROOT = Path(os.environ.pop("BTV_BLENDER_EVENT_DIR")).resolve(strict=True)
TOKEN = os.environ.pop("BTV_BLENDER_EVENT_TOKEN")
SESSION = os.environ.pop("BTV_BLENDER_SESSION")
PROJECT = os.environ.pop("BTV_BLENDER_PROJECT")
ALLOW_SCENE = os.environ.pop("BTV_BLENDER_ALLOW_SCENE", "") == "1"
if not re.fullmatch(r"[0-9a-f]{64}", TOKEN) or not re.fullmatch(r"[0-9a-f]{32}", SESSION):
    raise RuntimeError("Invalid local Blender bridge registration.")
REQUEST = ROOT / "request.json"
RESPONSE = ROOT / "response.json"
CANCEL = ROOT / "cancel.json"
READY = ROOT / "ready.json"
PROGRESS = ROOT / "progress.json"

scene_session = None
if ALLOW_SCENE:
    scene_file = ROOT.parent / "Untitled.blend"
    if (ROOT.name != "events" or ROOT.parent.name != "managed-" + SESSION
            or scene_file.is_symlink() or not scene_file.is_file()
            or scene_file.resolve(strict=True) != scene_file
            or str(scene_file).casefold() != PROJECT):
        raise RuntimeError("Invalid disposable Blender scene scope.")
    scene_session = SceneSession(bpy)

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
capture_areas = {"VIEW_3D", "OUTLINER", "PROPERTIES", "DOPESHEET_EDITOR", "TIMELINE", "TOPBAR", "STATUSBAR"}
pointer_types = {"LEFTMOUSE", "RIGHTMOUSE", "MIDDLEMOUSE", "MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"}
momentary_types = {"MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TEXTINPUT"}

bound = None
pending = None
held = {}
last_ready = 0.0
stopped = False
capture_artifacts = {}
capture_nonces = set()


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
    data = {**identity(window), "at": time.perf_counter_ns()}
    if scene_session is not None:
        data["scene_allowed"] = scene_session.scene is not None and not scene_session.revoked
    write(READY, data, TOKEN)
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


def remove_capture(ident):
    try:
        capture_path(ROOT, ident).unlink(missing_ok=True)
    except OSError:
        # A concurrent reader on Windows can briefly prevent unlinking.
        return
    capture_artifacts.pop(ident, None)


def clean_captures(force=False):
    now = time.perf_counter_ns()
    for ident, expiry in tuple(capture_artifacts.items()):
        if force or expiry <= now or not capture_path(ROOT, ident).exists():
            remove_capture(ident)


def capture_scene(window):
    scene_session.verify(window)
    capture_dimensions(window.width, window.height)
    screen = window.screen
    screen_pointer = screen.as_pointer()
    areas = list(screen.areas)
    if not areas or any(area.type not in capture_areas for area in areas):
        raise RuntimeError("Blender capture scope unavailable.")
    area = next((item for item in areas if item.type == "VIEW_3D"), None)
    region = next((item for item in area.regions if item.type == "WINDOW"), None) if area else None
    if region is None:
        raise RuntimeError("Blender capture requires a modeling viewport.")

    ident = pending["id"]
    path = capture_path(ROOT, ident)
    if ROOT.resolve(strict=True) != ROOT or path.exists() or path.is_symlink():
        raise RuntimeError("Unexpected Blender capture path.")
    capture_artifacts[ident] = pending["expires"]
    # Exactly this window's built-in screenshot operator: no render scene,
    # file chooser, clipboard, desktop capture or model-supplied file path.
    with bpy.context.temp_override(window=window, area=area, region=region):
        result = bpy.ops.screen.screenshot("EXEC_DEFAULT", filepath=str(path),
                                           hide_props_region=False, check_existing=False)
    if result != {"FINISHED"}:
        raise RuntimeError("Blender screenshot unavailable.")
    _payload, description = read_capture(path)
    window = resolve_window()
    scene_session.verify(window)
    verify_pending(window)
    if window.screen.as_pointer() != screen_pointer or {area.type for area in window.screen.areas} - capture_areas:
        raise RuntimeError("Blender capture scope changed.")
    pending["image"] = description
    pending["index"] = 1
    ready(window)
    finish(True)


def finish(ok, detail=""):
    global pending
    release_held()
    if pending is None:
        return
    receipt = {"protocol": PROTOCOL, "session": SESSION, "id": pending["id"], "ok": ok,
               "completed": pending["index"], "detail": detail}
    batch = pending.get("batch")
    if pending.get("kind") == "capture":
        receipt["kind"] = "capture"
        if ok:
            receipt["image"] = pending["image"]
        else:
            if pending["id"] in capture_artifacts:
                remove_capture(pending["id"])
    if pending.get("kind") == "scene":
        receipt["kind"] = "scene"
        if not ok:
            if batch is not None and not batch.rollback():
                pending["rollback_failed"] = True
            if pending.get("rollback_failed"):
                scene_session.revoke()
                receipt["detail"] = "Scene rollback was incomplete. Inspect the managed window."
            receipt["completed"] = 0
    try:
        write(RESPONSE, receipt, TOKEN)
    except BaseException:
        if pending.get("kind") == "capture" and pending["id"] in capture_artifacts:
            remove_capture(pending["id"])
        if batch is not None and not batch.rollback():
            scene_session.revoke()
            pending["rollback_failed"] = True
        raise
    if batch is not None and ok:
        batch.commit()
        scene_session.created += pending["index"]
    # A published reply is final. If unlink fails, the next tick can retire
    # its request from the existing receipt without executing anything.
    pending = None
    REQUEST.unlink(missing_ok=True)


def revoke_scene(*_args):
    clean_captures(force=True)
    if scene_session is not None:
        scene_session.revoke()
        if pending is not None and pending.get("batch") is not None and not pending["batch"].rollback():
            pending["rollback_failed"] = True


if scene_session is not None:
    bpy.app.handlers.load_pre.append(revoke_scene)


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
    is_capture = "capture" in obj
    is_scene = "primitives" in obj
    pending = {"id": ident, "index": 0, "kind": "capture" if is_capture else "scene" if is_scene else "events"}
    expected = identity(window)
    if any(obj.get(key) != val for key, val in expected.items()):
        raise RuntimeError("Blender request target changed.")
    expiry = obj.get("expires")
    now = time.perf_counter_ns()
    if type(expiry) is not int or not now < expiry <= now + 120_000_000_000:
        raise RuntimeError("Blender request expired.")
    if is_capture:
        if (scene_session is None or obj["capture"] is not True
                or set(obj) != set(expected) | {"id", "expires", "capture"}
                or expiry > now + CAPTURE_SECONDS * 1_000_000_000):
            raise RuntimeError("Blender capture authorization is unavailable.")
        scene_session.verify(window)
        if ident in capture_nonces or len(capture_nonces) >= MAX_CAPTURE_REQUESTS:
            raise RuntimeError("Capture nonce already processed or exhausted.")
        capture_nonces.add(ident)
        pending.update(expires=expiry, width=window.width, height=window.height)
        return
    if is_scene:
        if set(obj) != set(expected) | {"id", "expires", "primitives"} or scene_session is None:
            raise RuntimeError("Scene creation is unavailable.")
        scene_session.verify(window)
        primitives = validate_primitives(obj["primitives"])
        if ident in scene_session.seen or len(scene_session.seen) >= MAX_SESSION_PRIMITIVES:
            raise RuntimeError("Scene request has already been processed or session budget exhausted.")
        if scene_session.created + len(primitives) > MAX_SESSION_PRIMITIVES:
            raise RuntimeError("Scene session budget exceeded.")
        scene_session.seen.add(ident)
        pending.update(primitives=primitives, expires=expiry, width=window.width, height=window.height,
                       batch=SceneBatch(bpy, scene_session.scene))
        return
    delay = obj.get("delay")
    if type(delay) not in (float, int) or not 0 <= delay <= .1:
        raise RuntimeError("Invalid Blender event delay.")
    events = obj.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise RuntimeError("Blender event budget exceeded.")
    for event in events:
        validate_event(event, window, context=False)
    pending.update(events=events, expires=expiry, delay=delay, width=window.width, height=window.height)


def verify_pending(window):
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


def tick():
    global stopped
    clean_captures()
    if stopped:
        return .25 if capture_artifacts else None
    try:
        window = resolve_window()
        if scene_session is not None and scene_session.scene is None and not scene_session.revoked:
            try:
                scene_session.bind(window)
            except Exception:
                scene_session.revoke()
        if time.monotonic() - last_ready >= .25:
            ready(window)
        if pending is None:
            if not REQUEST.exists():
                return .025
            begin(window)
            if pending is None:
                return .025
        verify_pending(window)
        if pending["kind"] == "capture":
            capture_scene(window)
            return .025
        if pending["kind"] == "scene":
            scene_session.verify(window)
            index = pending["index"]
            primitives = pending["primitives"]
            if index == len(primitives):
                finish(True)
                return .025
            pending["batch"].add(primitives[index])
            pending["index"] += 1
            return .012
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
                kind = pending.get("kind")
                detail = ("Managed scene request rejected or interrupted. Inspect the window before continuing."
                          if kind == "scene" else "Managed scene capture rejected or unavailable."
                          if kind == "capture" else str(exc)[:180])
                finish(False, detail)
            except Exception:
                release_held()
                # Retain the request as a fail-closed marker on I/O failure.
                stopped = True
                return .25 if capture_artifacts else None
        return .1


bpy.app.timers.register(tick, first_interval=.15, persistent=True)
