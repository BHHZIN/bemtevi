"""Fake-only coverage for the managed Blender handshake, UI events and cancellation."""
from __future__ import annotations

import json
import runpy
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from bemtevi.core import blender_events as blender
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.touch import TouchInterrupted
from bemtevi.resources.blender.protocol import PROTOCOL, read, seal, write

SESSION = "1" * 32
TOKEN = "ab" * 32


def test_ready_uses_shared_performance_counter_not_runtime_monotonic(binding, monkeypatch):
    monkeypatch.setattr(time, "monotonic_ns", lambda: 0)
    info = blender._ready(binding.directory, binding.token, binding.session, binding.pid, binding.project)
    assert info["window"] == binding.window


@pytest.fixture
def binding(tmp_path, monkeypatch):
    folder = tmp_path / f"managed-{SESSION}"
    profile, events = folder / "profile", folder / "events"
    profile.mkdir(parents=True)
    events.mkdir()
    b = blender.BlenderBinding(str(profile), 123, 456, str(tmp_path / "blender.exe"),
                               150.0, "", SESSION, 789, TOKEN)
    b.descriptor.write_text(json.dumps(b.to_dict()), encoding="utf-8")
    write(events / "ready.json", {
        "protocol": PROTOCOL, "pid": b.pid, "session": SESSION, "window": b.window,
        "project": "", "width": 900, "height": 600, "at": time.perf_counter_ns(),
    }, TOKEN)
    monkeypatch.setattr(blender, "_identity", lambda _: (b.executable, b.created))
    monkeypatch.setattr(blender, "_windows", lambda _: [b.hwnd])
    monkeypatch.setattr(blender, "_client_rect", lambda *a: (-1000, 20, -100, 620))
    monkeypatch.setattr(blender, "_request_lock", lambda *a: nullcontext())
    return b


def test_binding_lookup_requires_exact_identity_and_authenticated_scope(binding):
    root = binding.descriptor.parent.parent
    assert blender.try_connect(root, 999, binding.pid) is None
    client = blender.try_connect(root, binding.hwnd, binding.pid)
    assert client.binding == binding
    assert client.viewport_rect() == (-1000, 20, -100, 620)
    binding.descriptor.write_text(json.dumps({**binding.to_dict(), "created": 151.0}))
    with pytest.raises(TargetUnavailable):
        blender.try_connect(root, binding.hwnd, binding.pid)


def test_ready_rejects_modified_or_changed_application(binding):
    path = binding.directory / "ready.json"
    data = read(path, TOKEN)
    forged = seal(data, TOKEN)
    forged["body"]["project"] = "other"
    path.write_text(json.dumps(forged))
    with pytest.raises(TargetUnavailable):
        blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)
    write(path, {**data, "window": 903}, TOKEN)
    with pytest.raises(TargetUnavailable):
        blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)


def test_explicit_portable_blender(tmp_path):
    portable = tmp_path / "blender.exe"
    portable.touch()
    assert blender.find_blender(portable) == portable.resolve()


@pytest.mark.parametrize("existing", [False, True])
def test_launcher_uses_operator_project_or_saves_unchanged_default(tmp_path, monkeypatch, existing):
    win32gui = pytest.importorskip("win32gui")
    from bemtevi.core import winapi

    executable = tmp_path / "blender.exe"
    executable.touch()
    supplied = tmp_path / "Selected.blend" if existing else None
    if supplied:
        supplied.write_bytes(b"operator file")
    expected = []

    def prepare(argv, **options):
        assert argv[0] == str(executable)
        assert "--background" in argv
        if existing:
            assert "BTV_BLENDER_NEW_PROJECT" not in options["env"]
            expected.append(supplied)
        else:
            project = Path(options["env"]["BTV_BLENDER_NEW_PROJECT"])
            assert project.name == "Untitled.blend"
            project.write_bytes(b"default scene")
            expected.append(project)

    def launch(argv, **options):
        env = options["env"]
        assert "--disable-autoexec" in argv and "--enable-event-simulate" in argv
        assert str(expected[0]) in argv and Path(env["BTV_BLENDER_PROJECT"]) == expected[0]
        folder = Path(env["BTV_BLENDER_EVENT_DIR"])
        write(folder / "ready.json", {"protocol": PROTOCOL, "session": env["BTV_BLENDER_SESSION"],
              "pid": 456, "project": env["BTV_BLENDER_PROJECT"], "window": 789,
              "width": 900, "height": 600, "at": time.perf_counter_ns()}, env["BTV_BLENDER_EVENT_TOKEN"])
        return SimpleNamespace(pid=456, poll=lambda: None)

    monkeypatch.setattr(winapi, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 0)
    monkeypatch.setattr(blender, "_identity", lambda _: (str(executable), 10.0))
    monkeypatch.setattr(blender, "_windows", lambda _: [123])
    monkeypatch.setattr(blender.subprocess, "run", prepare)
    monkeypatch.setattr(blender.subprocess, "Popen", launch)
    monkeypatch.setattr(blender.BlenderEvents, "connect", lambda *_: SimpleNamespace(close=lambda: None))
    binding = blender.launch_managed_blender(tmp_path / "blenders", blender=executable, project=supplied)
    assert Path(binding.project) == expected[0]
    assert expected[0].read_bytes() == (b"operator file" if existing else b"default scene")


def _serve(binding, received, ready, rejected=False):
    request = binding.directory / "request.json"
    deadline = time.monotonic() + 3
    ready.set()
    while time.monotonic() < deadline:
        if request.exists():
            raw = read(request, TOKEN)
            received.append(raw)
            write(binding.directory / "progress.json", {"session": SESSION, "id": raw["id"],
                  "completed": len(raw["events"])}, TOKEN)
            write(binding.directory / "response.json", {"protocol": PROTOCOL, "session": SESSION,
                  "id": raw["id"], "ok": not rejected, "completed": 0 if rejected else len(raw["events"]),
                  "detail": "fake operator declined" if rejected else ""}, TOKEN)
            request.unlink()
            return
        time.sleep(.005)


def test_stroke_groups_ui_events_with_bottom_left_mapping_and_progress(binding):
    client = blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)
    received, callbacks = [], []
    ready = threading.Event()
    worker = threading.Thread(target=_serve, args=(binding, received, ready), daemon=True)
    worker.start()
    assert ready.wait(.5)
    points = [(-998, 22), (-992, 27), (-110, 610)]
    ok, _ = client.stroke(points, on_sample=callbacks.append)
    worker.join(1)
    assert ok and len(received) == 1
    events = received[0]["events"]
    assert [(e["type"], e["value"]) for e in events] == [
        ("MOUSEMOVE", "NOTHING"), ("LEFTMOUSE", "PRESS"), ("MOUSEMOVE", "NOTHING"),
        ("MOUSEMOVE", "NOTHING"), ("LEFTMOUSE", "RELEASE"),
    ]
    assert (events[0]["x"], events[0]["y"]) == (2, 597)
    assert callbacks == points


def test_partial_or_refused_receipt_permanently_closes_connection(binding):
    client = blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)
    ready = threading.Event()
    worker = threading.Thread(target=_serve, args=(binding, [], ready, True), daemon=True)
    worker.start()
    assert ready.wait(.5)
    with pytest.raises(TouchInterrupted, match="fake operator declined"):
        client.press("tab")
    worker.join(1)
    with pytest.raises(TargetUnavailable, match="closed"):
        client.press("tab")
    assert read(binding.directory / "cancel.json", TOKEN)["session"] == SESSION


def test_reconnect_after_fresh_observation_refuses_pending_request(binding):
    client = blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)
    client.close()
    pending = binding.directory / "request.json"
    pending.write_text("pending")
    with pytest.raises(TargetUnavailable, match="unacknowledged"):
        client.reconnect()
    pending.unlink()
    fresh = client.reconnect()
    assert fresh is not client and not fresh.closed


def test_unicode_is_sent_only_on_press():
    assert blender._event("A", "PRESS", (1, 2), unicode="a")["unicode"] == "a"
    assert "unicode" not in blender._event("A", "RELEASE", (1, 2), unicode="a")


def test_numeric_modal_input_is_one_bounded_event_sequence(binding):
    client = blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)
    received = []
    ready = threading.Event()
    worker = threading.Thread(target=_serve, args=(binding, received, ready), daemon=True)
    worker.start()
    assert ready.wait(.5)
    assert client.press("-0.09")[0]
    worker.join(1)
    presses = [event for event in received[0]["events"] if event["value"] == "PRESS"]
    assert [event["type"] for event in presses] == ["MINUS", "ZERO", "PERIOD", "ZERO", "NINE"]
    assert all("unicode" not in event for event in received[0]["events"] if event["value"] == "RELEASE")


def test_keyboard_aliases_and_invalid_keys():
    assert blender._key_kind("numpad1") == "NUMPAD_1"
    assert blender._key_kind("numdecimal") == "NUMPAD_PERIOD"
    assert blender._key_kind("page_up") == "PAGE_UP"
    assert blender._key_kind("decimal") == "PERIOD"
    with pytest.raises(ValueError):
        blender._key_kind("subprocess.run")


@pytest.fixture
def app_bridge(tmp_path, monkeypatch):
    area = SimpleNamespace(type="VIEW_3D", x=0, y=0, width=900, height=600)
    dispatch = []
    window = SimpleNamespace(as_pointer=lambda: 12345, width=900, height=600,
                             screen=SimpleNamespace(areas=[area]), event_simulate=lambda **ev: dispatch.append(ev))
    kinds = ["LEFTMOUSE", "MOUSEMOVE", "TAB", "F4", "F11", "A", "TEXTINPUT"]
    callbacks = []
    bpy = SimpleNamespace(
        data=SimpleNamespace(filepath=""),
        context=SimpleNamespace(window_manager=SimpleNamespace(windows=[window])),
        types=SimpleNamespace(Event=SimpleNamespace(bl_rna=SimpleNamespace(properties={
            "type": SimpleNamespace(enum_items=[SimpleNamespace(identifier=k) for k in kinds]),
        }))),
        app=SimpleNamespace(timers=SimpleNamespace(register=lambda fn, **kw: callbacks.append(fn))),
    )
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("BTV_BLENDER_EVENT_DIR", str(tmp_path))
    monkeypatch.setenv("BTV_BLENDER_EVENT_TOKEN", TOKEN)
    monkeypatch.setenv("BTV_BLENDER_SESSION", SESSION)
    monkeypatch.setenv("BTV_BLENDER_PROJECT", "")
    runpy.run_path(str(blender._RESOURCES / "event_bridge.py"))
    tick = callbacks[0]
    tick()
    ready = read(tmp_path / "ready.json", TOKEN)

    def request(events, ident="f"*32):
        body = {key: val for key, val in ready.items() if key != "at"}
        body.update(id=ident, expires=time.perf_counter_ns()+2_000_000_000, delay=0.0, events=events)
        write(tmp_path / "request.json", body, TOKEN)
        return body

    return SimpleNamespace(folder=tmp_path, window=window, area=area, bpy=bpy, events=dispatch, tick=tick, request=request)


def event(kind, value, **extra):
    return {"type": kind, "value": value, "x": 300, "y": 300, **extra}


def test_bridge_refuses_console_and_editor_shortcut_without_sending(app_bridge):
    app = app_bridge
    app.request([event("F4", "PRESS", shift=True)])
    app.tick()
    assert not read(app.folder / "response.json", TOKEN)["ok"]
    assert not app.events
    app.area.type = "CONSOLE"
    app.request([event("A", "PRESS", unicode="a")], "a"*32)
    app.tick()
    assert not read(app.folder / "response.json", TOKEN)["ok"]
    assert not app.events


def test_bridge_cancels_and_releases_held_mouse_before_more_events(app_bridge):
    app = app_bridge
    request = app.request([event("LEFTMOUSE", "PRESS"), event("MOUSEMOVE", "NOTHING"), event("LEFTMOUSE", "RELEASE")])
    app.tick()
    assert [e["value"] for e in app.events] == ["PRESS"]
    write(app.folder / "cancel.json", {"session": SESSION, "id": request["id"]}, TOKEN)
    app.tick()
    assert [e["value"] for e in app.events] == ["PRESS", "RELEASE"]
    receipt = read(app.folder / "response.json", TOKEN)
    assert not receipt["ok"] and receipt["completed"] == 1
    assert not (app.folder / "request.json").exists()


def test_bridge_does_not_replay_already_acknowledged_request(app_bridge):
    app = app_bridge
    body = app.request([event("TAB", "PRESS"), event("TAB", "RELEASE")])
    for _ in range(3):
        app.tick()
    assert read(app.folder / "response.json", TOKEN)["ok"]
    write(app.folder / "request.json", body, TOKEN)
    app.tick()
    assert [e["value"] for e in app.events] == ["PRESS", "RELEASE"]
    assert not (app.folder / "request.json").exists()


def test_bridge_refuses_changed_project_and_releases_same_window(app_bridge):
    app = app_bridge
    app.request([event("LEFTMOUSE", "PRESS"), event("MOUSEMOVE", "NOTHING")])
    app.tick()
    app.bpy.data.filepath = str(app.folder/"other.blend")
    app.tick()
    assert [e["value"] for e in app.events] == ["PRESS", "RELEASE"]
    assert not read(app.folder/"response.json", TOKEN)["ok"]
