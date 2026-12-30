"""Synthetic coverage for the opt-in Blender scene route."""
from __future__ import annotations

import json
import math
import runpy
import sys
import threading
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from bemtevi.core import blender_events as blender
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.touch import TouchInterrupted
from bemtevi.resources.blender.protocol import PROTOCOL, read, write
from bemtevi.resources.blender.scene_capture import capture_path, read_capture
from bemtevi.resources.blender.scene_meshes import geometry
from bemtevi.resources.blender.scene_protocol import PRIMITIVES, validate_primitives

SESSION = "2" * 32
TOKEN = "cd" * 32


def piece(kind="box", **kwargs):
    return {"kind": kind, "dimensions": [2, 4, 6], **kwargs}


@pytest.mark.parametrize("kind", sorted(PRIMITIVES))
def test_primitive_geometry_has_exact_bounds_and_closed_outward_faces(kind):
    vertices, faces = geometry(validate_primitives([piece(kind)])[0])
    assert [max(col) - min(col) for col in zip(*vertices, strict=True)] == pytest.approx([2, 4, 6])
    edges = Counter()
    for face in faces:
        for i, left in enumerate(face):
            right = face[(i + 1) % len(face)]
            edges[tuple(sorted([left, right]))] += 1
        a, b, c = (vertices[i] for i in face[:3])
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        normal = (u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0])
        centroid = [sum(vertices[j][i] for j in face) / len(face) for i in range(3)]
        assert sum(normal[i] * centroid[i] for i in range(3)) > 0
    assert set(edges.values()) == {2}


@pytest.mark.parametrize("bad", [
    piece("mesh"), piece(path="external.blend"), piece(name="../personal"),
    piece(dimensions=[0, 1, 1]), piece(dimensions=[True, 1, 1]),
    piece(dimensions=[1e300, 1, 1]), piece(position=[0, float("nan"), 0]),
    piece(rotation=[0, 0, 361]), piece(color=[1, 2, 0]), piece(color=[0, 0]),
])
def test_schema_validates_all_primitives(bad):
    with pytest.raises(ValueError):
        validate_primitives([piece(), bad])


class Blocks:
    def __init__(self, kind, objects):
        self.kind, self.objects = kind, objects
        self.items = []
        self.fail = False

    def new(self, name, mesh=None):
        if self.fail:
            raise RuntimeError("synthetic failure")
        block = SimpleNamespace(name=name, users=0)
        if self.kind == "mesh":
            block.vertices = []
            block.faces = []

            def from_pydata(v, _edges, f):
                block.vertices, block.faces = v, f

            block.from_pydata = from_pydata
            block.update = lambda: None
            block.materials = []

        elif self.kind == "material":
            shader = SimpleNamespace(inputs={key: SimpleNamespace(default_value=None) for key in ("Alpha", "Base Color")})
            block.node_tree = SimpleNamespace(nodes={"Principled BSDF": shader})
        else:
            block.data = mesh
        self.items.append(block)
        return block

    def remove(self, block, do_unlink=True):
        assert do_unlink
        if self.kind == "object":
            self.objects.remove(block)
            block.data.users -= 1
        self.items.remove(block)


def make_bridge(tmp_path, monkeypatch, *, allowed=True, occupied=False):
    folder = tmp_path / f"managed-{SESSION}"
    profile, events = folder / "profile", folder / "events"
    profile.mkdir(parents=True)
    events.mkdir()
    project = folder / "Untitled.blend"
    project.touch()
    items = []
    objects, meshes, mats = (Blocks(kind, items) for kind in ("object", "mesh", "material"))

    def link(obj):
        items.append(obj)
        obj.data.users += 1

    if occupied:
        link(objects.new("Existing", meshes.new("Existing")))
    collection = SimpleNamespace(as_pointer=lambda: 12, objects=SimpleNamespace(link=link))
    scene = SimpleNamespace(as_pointer=lambda: 13, collection=collection, objects=items)
    window = SimpleNamespace(as_pointer=lambda: 789, width=900, height=600, scene=scene)
    callbacks, load_pre = [], []
    bpy = SimpleNamespace(
        data=SimpleNamespace(filepath=str(project), scenes=[scene], objects=objects, meshes=meshes, materials=mats),
        context=SimpleNamespace(window_manager=SimpleNamespace(windows=[window]), mode="OBJECT"),
        types=SimpleNamespace(Event=SimpleNamespace(bl_rna=SimpleNamespace(properties={
            "type": SimpleNamespace(enum_items=[]),
        }))),
        app=SimpleNamespace(timers=SimpleNamespace(register=lambda fn, **kw: callbacks.append(fn)),
                            handlers=SimpleNamespace(load_pre=load_pre)),
    )
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("BTV_BLENDER_EVENT_DIR", str(events))
    monkeypatch.setenv("BTV_BLENDER_EVENT_TOKEN", TOKEN)
    monkeypatch.setenv("BTV_BLENDER_SESSION", SESSION)
    monkeypatch.setenv("BTV_BLENDER_PROJECT", str(project).casefold())
    if allowed:
        monkeypatch.setenv("BTV_BLENDER_ALLOW_SCENE", "1")
    else:
        monkeypatch.delenv("BTV_BLENDER_ALLOW_SCENE", raising=False)
    runpy.run_path(str(blender._RESOURCES / "event_bridge.py"))
    tick = callbacks[0]
    tick()
    ready = read(events / "ready.json", TOKEN)

    def request(primitives, ident="f"*32):
        body = {key: val for key, val in ready.items() if key not in ("at", "scene_allowed")}
        body.update(id=ident, expires=time.perf_counter_ns()+2_000_000_000, primitives=primitives)
        write(events / "request.json", body, TOKEN)
        return body

    return SimpleNamespace(tick=tick, ready=ready, folder=events, items=items, meshes=meshes,
                           objects=objects, mats=mats, request=request, load_pre=load_pre, bpy=bpy)


def _receipt(app):
    return read(app.folder / "response.json", TOKEN)


@pytest.mark.parametrize(("allowed", "occupied"), [(False, False), (True, True)])
def test_bridge_denies_scene_without_explicit_empty_scene_authorization(tmp_path, monkeypatch, allowed, occupied):
    app = make_bridge(tmp_path, monkeypatch, allowed=allowed, occupied=occupied)
    assert not app.ready.get("scene_allowed")
    app.request([piece()])
    app.tick()
    assert not _receipt(app)["ok"]
    assert len(app.items) == int(occupied)


def test_bridge_revalidates_whole_list_before_addition(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    assert app.ready["scene_allowed"]
    app.request([piece(), piece("unsupported")])
    app.tick()
    assert not _receipt(app)["ok"]
    assert not app.items and not app.meshes.items and not app.mats.items


def test_scene_addition_can_commit_and_cancels_only_pending_batch(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    body = app.request([piece("sphere", name="Sample Sphere", position=[1, 2, 3], rotation=[90, 0, -45],
                              color=[.1, .2, .3])])
    app.tick()
    app.tick()
    assert _receipt(app)["ok"] and _receipt(app)["kind"] == "scene"
    prior = app.items[0]
    assert prior.name == "Sample Sphere" and prior.location == [1, 2, 3]
    assert prior.rotation_euler == pytest.approx([math.pi / 2, 0, -math.pi / 4])
    assert prior.color == [.1, .2, .3, 1.]
    assert prior.data.vertices
    material = prior.data.materials[0]
    assert material.diffuse_color == prior.color
    assert material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value == prior.color

    cancelled = app.request([piece("cylinder"), piece("pyramid")], "a"*32)
    app.tick()
    assert len(app.items) == 2
    write(app.folder / "cancel.json", {"session": SESSION, "id": cancelled["id"]}, TOKEN)
    app.tick()
    assert not _receipt(app)["ok"] and _receipt(app)["completed"] == 0
    assert app.items == [prior] and len(app.meshes.items) == len(app.mats.items) == 1

    # Replay an older successful identifier after a later response.
    write(app.folder / "request.json", body, TOKEN)
    app.tick()
    assert not _receipt(app)["ok"] and app.items == [prior]


def test_error_rolls_back_created_objects_and_data(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    app.request([piece(), piece("pyramid")])
    app.tick()
    assert len(app.items) == 1
    app.meshes.fail = True
    app.tick()
    assert not _receipt(app)["ok"]
    assert not app.items and not app.meshes.items and not app.mats.items


def test_scene_revoked_on_file_load_even_same_path(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    app.request([piece(), piece()])
    app.tick()
    app.load_pre[0](None)
    app.tick()
    assert not _receipt(app)["ok"] and not app.items
    app.request([piece()], "a"*32)
    app.tick()
    assert not _receipt(app)["ok"] and not app.items


def _host(app, tmp_path, monkeypatch, *, allowed=True):
    project = app.folder.parent / "Untitled.blend"
    binding = blender.BlenderBinding(str(app.folder.parent / "profile"), 123, 456, str(tmp_path / "blender.exe"),
                                     150., str(project), SESSION, 789, TOKEN, allowed)
    binding.descriptor.write_text(json.dumps(binding.to_dict()), encoding="utf-8")
    write(app.folder / "ready.json", {**app.ready, "pid": binding.pid}, TOKEN)
    monkeypatch.setattr(blender, "_identity", lambda _: (binding.executable, binding.created))
    monkeypatch.setattr(blender, "_windows", lambda _: [binding.hwnd])
    monkeypatch.setattr(blender, "_client_rect", lambda *a: (0, 0, 900, 600))
    monkeypatch.setattr(blender, "_request_lock", lambda *a: nullcontext())
    return blender.BlenderEvents.connect(binding, binding.hwnd, binding.pid)


def test_host_refuses_ui_only_and_invalid_payload_before_dispatch(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    client = _host(app, tmp_path, monkeypatch, allowed=False)
    assert not client.scene_enabled
    with pytest.raises(TargetUnavailable, match="authorization"):
        client.add_scene([piece()])
    with pytest.raises(ValueError):
        client.add_scene([piece(path="external.blend")])
    assert not (app.folder / "request.json").exists()


def test_host_submits_once_and_validates_signed_scene_receipt(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    client = _host(app, tmp_path, monkeypatch)
    assert client.scene_enabled
    received = []

    def serve():
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            path = app.folder / "request.json"
            if path.exists():
                body = read(path, TOKEN)
                received.append(body)
                write(app.folder / "response.json", {
                    "protocol": PROTOCOL, "session": SESSION, "kind": "scene",
                    "id": body["id"], "ok": True, "completed": len(body["primitives"]),
                }, TOKEN)
                path.unlink()
                return
            time.sleep(.005)

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    result = client.add_scene([piece("cylinder", color=[.3, .4, .5])])
    worker.join(1)
    assert len(received) == 1 and "events" not in received[0] and "delay" not in received[0]
    assert result == {"status": "completed", "created": 1, "request_id": received[0]["id"]}
    assert received[0]["primitives"][0]["color"] == [.3, .4, .5, 1.]


def test_host_never_replays_after_cancellation(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    client = _host(app, tmp_path, monkeypatch)
    marker = app.folder / "request.json"
    with pytest.raises(TouchInterrupted):
        client.add_scene([piece()], abort_check=marker.exists)
    body = read(marker, TOKEN)
    assert read(app.folder / "cancel.json", TOKEN)["id"] == body["id"]
    assert client.closed
    with pytest.raises(TargetUnavailable, match="closed"):
        client.add_scene([piece()])
    assert read(marker, TOKEN) == body


def test_existing_project_cannot_authorize_scene(tmp_path):
    with pytest.raises(ValueError, match="new managed project"):
        blender.launch_managed_blender(tmp_path, project=Path("operator.blend"), allow_scene=True)
    with pytest.raises(TargetUnavailable):
        blender.BlenderBinding.from_dict({
            "profile": str(tmp_path / f"managed-{SESSION}" / "profile"), "hwnd": 123, "pid": 456,
            "executable": str(tmp_path / "blender.exe"), "created": 1., "project": str(tmp_path / "operator.blend"),
            "session": SESSION, "window": 789, "token": TOKEN, "allow_scene": True,
        })


def test_session_budget_is_checked_before_any_addition(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    session = app.tick.__globals__["scene_session"]
    session.created = 511
    app.request([piece(), piece()])
    app.tick()
    assert not _receipt(app)["ok"] and not app.items


@pytest.mark.parametrize("allow_scene", [True, False])
def test_factory_profile_empty_only_for_explicit_scene_mode(tmp_path, monkeypatch, allow_scene):
    folder = tmp_path / f"managed-{SESSION}"
    folder.mkdir()
    project = folder / "Untitled.blend"
    objects = ["factory cube", "factory camera", "factory light"]

    class FactoryObjects(list):
        def remove(self, obj, do_unlink):
            assert do_unlink
            super().remove(obj)

    data = FactoryObjects(objects)

    def save(filepath, check_existing):
        assert not check_existing
        Path(filepath).write_text(json.dumps(data), encoding="utf-8")

    bpy = SimpleNamespace(data=SimpleNamespace(objects=data),
        context=SimpleNamespace(preferences=SimpleNamespace(view=SimpleNamespace(), filepaths=SimpleNamespace())),
        ops=SimpleNamespace(wm=SimpleNamespace(save_userpref=lambda: None, save_as_mainfile=save)))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setenv("BTV_BLENDER_NEW_PROJECT", str(project))
    if allow_scene:
        monkeypatch.setenv("BTV_BLENDER_EMPTY_SCENE", "1")
    else:
        monkeypatch.delenv("BTV_BLENDER_EMPTY_SCENE", raising=False)
    runpy.run_path(str(blender._RESOURCES / "prepare_profile.py"))
    saved = json.loads(project.read_text(encoding="utf-8"))
    assert saved == ([] if allow_scene else objects)


def test_launcher_records_scene_authorization_only_after_handshake(tmp_path, monkeypatch):
    win32gui = pytest.importorskip("win32gui")
    from bemtevi.core import winapi

    executable = tmp_path / "blender.exe"
    executable.touch()
    seen = {}

    def prepare(_argv, **options):
        env = options["env"]
        assert env["BTV_BLENDER_EMPTY_SCENE"] == "1"
        project = Path(env["BTV_BLENDER_NEW_PROJECT"])
        project.touch()
        seen["project"] = project

    def launch(_argv, **options):
        env = options["env"]
        assert env["BTV_BLENDER_ALLOW_SCENE"] == "1"
        assert env["BTV_BLENDER_PROJECT"] == str(seen["project"]).casefold()
        events = Path(env["BTV_BLENDER_EVENT_DIR"])
        write(events / "ready.json", {
            "protocol": PROTOCOL, "session": env["BTV_BLENDER_SESSION"], "pid": 456,
            "window": 789, "project": env["BTV_BLENDER_PROJECT"],
            "width": 900, "height": 600, "at": time.perf_counter_ns(), "scene_allowed": True,
        }, env["BTV_BLENDER_EVENT_TOKEN"])
        return SimpleNamespace(pid=456, poll=lambda: None)

    monkeypatch.setattr(winapi, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 0)
    monkeypatch.setattr(blender, "_identity", lambda _: (str(executable), 10.))
    monkeypatch.setattr(blender, "_windows", lambda _: [123])
    monkeypatch.setattr(blender.subprocess, "run", prepare)
    monkeypatch.setattr(blender.subprocess, "Popen", launch)
    monkeypatch.setattr(blender.BlenderEvents, "connect", lambda *_: SimpleNamespace(close=lambda: None))
    binding = blender.launch_managed_blender(tmp_path / "blenders", blender=executable, allow_scene=True)
    assert binding.allow_scene and Path(binding.project) == seen["project"]
    assert blender.BlenderBinding.from_dict(json.loads(binding.descriptor.read_text(encoding="utf-8"))) == binding


def _capture_operator(app, *, fails=False, cancel=False):
    window = app.bpy.context.window_manager.windows[0]
    region = SimpleNamespace(type="WINDOW")
    area = SimpleNamespace(type="VIEW_3D", regions=[region])
    window.screen = SimpleNamespace(as_pointer=lambda: 42, areas=[area])
    calls = []

    def override(**context):
        assert context == {"window": window, "area": area, "region": region}
        return nullcontext()

    def screenshot(operation, *, filepath, hide_props_region, check_existing):
        assert operation == "EXEC_DEFAULT" and not hide_props_region and not check_existing
        path = Path(filepath)
        assert path.parent == app.folder and path.name.startswith("capture-")
        assert not path.exists()
        calls.append(path)
        Image.new("RGB", (900, 600), "red").save(path)
        if cancel:
            request = read(app.folder / "request.json", TOKEN)
            write(app.folder / "cancel.json", {"session": SESSION, "id": request["id"]}, TOKEN)
        if fails:
            raise RuntimeError("synthetic screenshot failure")
        return {"FINISHED"}

    app.bpy.context.temp_override = override
    app.bpy.ops = SimpleNamespace(screen=SimpleNamespace(screenshot=screenshot))
    return calls


def _capture_request(app, ident="c"*32, **kwargs):
    request = {key: val for key, val in app.ready.items() if key not in ("at", "scene_allowed")}
    request.update(id=ident, expires=time.perf_counter_ns()+2_000_000_000, capture=True, **kwargs)
    write(app.folder / "request.json", request, TOKEN)
    return request


def test_authorized_bridge_capture_binds_nonce_hash_and_expires_if_host_disappears(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    calls = _capture_operator(app)
    request = _capture_request(app)
    app.tick()
    receipt = _receipt(app)
    path = capture_path(app.folder, request["id"])
    assert calls == [path]
    assert receipt["kind"] == "capture" and receipt["ok"] and receipt["completed"] == 1
    assert receipt["id"] == request["id"]
    assert receipt["image"] == read_capture(path)[1]
    assert not (app.folder / "request.json").exists()

    # An abandoned capture is removed after its authenticated deadline,
    # even if the scene identity is no longer available.
    app.bpy.data.filepath = str(tmp_path / "SomeOther.blend")
    app.tick.__globals__["capture_artifacts"][request["id"]] = 0
    app.tick()
    assert not path.exists()


@pytest.mark.parametrize("reason", ["unauthorized", "layout", "extra_field"])
def test_bridge_rejects_capture_outside_authorized_scope(tmp_path, monkeypatch, reason):
    app = make_bridge(tmp_path, monkeypatch, allowed=reason != "unauthorized")
    calls = _capture_operator(app)
    if reason == "layout":
        window = app.bpy.context.window_manager.windows[0]
        window.screen.areas.append(SimpleNamespace(type="FILE_BROWSER"))
    _capture_request(app, **({"filepath": "arbitrary.png"} if reason == "extra_field" else {}))
    app.tick()
    assert not _receipt(app)["ok"]
    assert not calls and not list(app.folder.glob("capture-*.png"))


@pytest.mark.parametrize("reason", ["operator_failure", "cancelled"])
def test_bridge_removes_capture_when_operator_fails_or_request_is_cancelled(tmp_path, monkeypatch, reason):
    app = make_bridge(tmp_path, monkeypatch)
    calls = _capture_operator(app, fails=reason == "operator_failure", cancel=reason == "cancelled")
    _capture_request(app)
    app.tick()
    assert not _receipt(app)["ok"] and len(calls) == 1
    assert not calls[0].exists()


@pytest.mark.parametrize("failure", [None, "wrong_hash", "wrong_size", "black"])
def test_capture_host_verifies_and_deletes_nonce_file(tmp_path, monkeypatch, failure):
    app = make_bridge(tmp_path, monkeypatch)
    client = _host(app, tmp_path, monkeypatch)
    # A DPI-scaled logical screenshot must become the native client size.
    monkeypatch.setattr(blender, "_client_rect", lambda *a: (10, 10, 1210, 810))
    received = []

    def serve():
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            marker = app.folder / "request.json"
            if marker.exists():
                body = read(marker, TOKEN)
                received.append(body)
                path = capture_path(app.folder, body["id"])
                size = (800, 600) if failure == "wrong_size" else (900, 600)
                color = "black" if failure == "black" else "red"
                Image.new("RGB", size, color).save(path)
                metadata = read_capture(path)[1]
                if failure == "wrong_hash":
                    metadata["sha256"] = "0"*64
                write(app.folder / "response.json", {
                    "protocol": PROTOCOL, "session": SESSION, "kind": "capture",
                    "id": body["id"], "ok": True, "completed": 1, "image": metadata,
                }, TOKEN)
                marker.unlink()
                return
            time.sleep(.005)

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    if failure:
        with pytest.raises(TargetUnavailable, match="capture"):
            client.capture_scene()
    else:
        image = client.capture_scene()
        assert image.mode == "RGB" and image.size == (1200, 800)
        assert image.getpixel((0, 0)) == (255, 0, 0)
    worker.join(1)
    assert len(received) == 1 and received[0]["capture"] is True
    assert not any(key in received[0] for key in ("events", "primitives", "filepath"))
    assert not list(app.folder.glob("capture-*.png"))


def test_ui_only_host_cannot_initiate_capture(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    client = _host(app, tmp_path, monkeypatch, allowed=False)
    with pytest.raises(TargetUnavailable, match="authorization"):
        client.capture_scene()
    assert not (app.folder / "request.json").exists()


def test_capture_nonces_cannot_be_replayed_after_other_receipts(tmp_path, monkeypatch):
    app = make_bridge(tmp_path, monkeypatch)
    calls = _capture_operator(app)
    request = _capture_request(app)
    app.tick()
    assert _receipt(app)["ok"] and len(calls) == 1
    calls[0].unlink()
    _capture_request(app, "d"*32)
    app.tick()
    assert _receipt(app)["ok"] and len(calls) == 2

    write(app.folder / "request.json", request, TOKEN)
    app.tick()
    assert not _receipt(app)["ok"] and len(calls) == 2
