"""The managed browser transport is confined to one locally registered viewport."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from bemtevi.core import browser_cdp as mod
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.touch import TouchInterrupted


def binding(tmp_path):
    profile = tmp_path / ("managed-" + "a"*32) / "profile"
    profile.mkdir(parents=True)
    return mod.BrowserBinding(str(profile), 23, 41, "msedge.exe", 1000.0, 54321, "browser-1234", "target-5678", 72)


class Connection:
    def __init__(self):
        self.calls = []
        self.closed = False
        self.focus = {"safe": True, "editable": True}

    def close(self):
        self.closed = True

    def call(self, method, params=None):
        self.calls.append((method, params))
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "frame", "loaderId": "loader", "url": "http://localhost/"}}}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 5}
        if method == "Runtime.evaluate":
            return {"result": {"value": self.focus}}
        return {}


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    b = binding(tmp_path)
    connection = Connection()
    instance = mod.BrowserCDP(b, connection)
    viewport = mod._Viewport((-1000, 50, -500, 450), 250, 200)
    monkeypatch.setattr(instance, "_viewport", lambda: viewport)
    monkeypatch.setattr(mod, "_browser_windows", lambda pid: [b.hwnd])
    monkeypatch.setattr(mod, "_renderer_rect", lambda hwnd: viewport.rect)
    return instance, connection


def test_registration_round_trip_and_exact_owner(tmp_path, monkeypatch):
    b = binding(tmp_path)
    assert mod.BrowserBinding.from_dict(b.to_dict()) == b
    b.descriptor.write_text(json.dumps(b.to_dict()), encoding="utf-8")
    (Path(b.profile) / "DevToolsActivePort").write_text(f"{b.port}\n/devtools/browser/{b.browser_id}", encoding="ascii")
    monkeypatch.setattr(mod, "_process_identity", lambda pid: (b.process, b.created))
    monkeypatch.setattr(mod, "_browser_windows", lambda pid: [b.hwnd])
    b.verify_local(b.hwnd, b.pid)
    with pytest.raises(TargetUnavailable):
        b.verify_local(b.hwnd, b.pid+1)
    monkeypatch.setattr(mod, "_process_identity", lambda pid: (b.process, b.created+1))
    with pytest.raises(TargetUnavailable):
        b.verify_local(b.hwnd, b.pid)


def test_try_connect_does_not_attach_unmanaged_windows(tmp_path, monkeypatch):
    b = binding(tmp_path)
    b.descriptor.write_text(json.dumps(b.to_dict()), encoding="utf-8")
    monkeypatch.setattr(mod.BrowserCDP, "connect", lambda *args: args)
    assert mod.try_connect(tmp_path, b.hwnd+1, b.pid) is None
    assert mod.try_connect(tmp_path, b.hwnd, b.pid) == (b, b.hwnd, b.pid)
    raw = b.to_dict()
    raw["profile"] = str(tmp_path / "personal-profile")
    b.descriptor.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(TargetUnavailable):
        mod.try_connect(tmp_path, b.hwnd, b.pid)


def test_discovery_rejects_an_external_or_wrong_debug_endpoint(monkeypatch):
    monkeypatch.setattr(mod, "_http_json", lambda *_: [{"type": "page", "id": "target-5678",
                        "url": "https://example.com", "webSocketDebuggerUrl": "ws://example.com/devtools/page/target-5678"}])
    with pytest.raises(TargetUnavailable):
        mod._single_page(54321)


def test_click_converts_physical_pixels_to_css_and_uses_no_os_input(desktop):
    instance, connection = desktop
    assert instance.click(-900, 150, "right", 2)[0]
    events = [params for method, params in connection.calls if method == "Input.dispatchMouseEvent"]
    assert [event["type"] for event in events] == ["mouseMoved", "mousePressed", "mouseReleased", "mousePressed", "mouseReleased"]
    assert all(event["x"] == event["y"] == 50 for event in events)
    assert events[1]["buttons"] == 2 and events[2]["buttons"] == 0
    assert events[-1]["clickCount"] == 2


def test_stroke_rejects_all_out_of_bounds_points_before_input(desktop):
    instance, connection = desktop
    with pytest.raises(TargetUnavailable):
        instance.stroke([(-900, 150), (-499, 150)])
    assert connection.calls == []


def test_stroke_cancellation_releases_held_button_and_reports_samples(desktop):
    instance, connection = desktop
    samples = []
    with pytest.raises(TouchInterrupted):
        instance.stroke([(-900, 150), (-800, 170), (-700, 200)],
                        abort_check=lambda: len(samples) == 2, on_sample=samples.append)
    assert samples == [(-900, 150), (-800, 170)]
    events = [params for method, params in connection.calls if method == "Input.dispatchMouseEvent"]
    assert [event["type"] for event in events] == ["mouseMoved", "mousePressed", "mouseMoved", "mouseReleased"]
    assert events[-1]["x"] == 100 and events[-1]["y"] == 60 and events[-1]["buttons"] == 0


def test_text_and_key_input_refuse_protected_or_unknown_focus(desktop):
    instance, connection = desktop
    connection.focus = {"safe": False, "editable": False}
    with pytest.raises(TargetUnavailable):
        instance.type_text("synthetic")
    with pytest.raises(TargetUnavailable):
        instance.press("a")
    assert all(not name.startswith("Input.") for name, _ in connection.calls)
    connection.focus = {"safe": True, "editable": False}
    with pytest.raises(TargetUnavailable):
        instance.type_text("synthetic")


def test_press_and_type_use_page_input_only(desktop):
    instance, connection = desktop
    assert instance.type_text("Olá ✓")[0]
    assert instance.press("ctrl+a")[0]
    inputs = [(method, params) for method, params in connection.calls if method.startswith("Input.")]
    assert inputs[0] == ("Input.insertText", {"text": "Olá ✓"})
    assert [params["type"] for _, params in inputs[1:]] == ["rawKeyDown", "rawKeyDown", "keyUp", "keyUp"]
    assert [params["modifiers"] for _, params in inputs[1:]] == [2, 2, 2, 0]
    assert inputs[2][1]["code"] == "KeyA"
    with pytest.raises(TargetUnavailable):
        instance.press("ctrl+l")


def test_capture_requires_exact_native_viewport_pixels(desktop, monkeypatch):
    instance, connection = desktop
    original = connection.call

    def reply(method, params=None):
        if method == "Page.captureScreenshot":
            buf = io.BytesIO()
            with Image.new("RGB", (500, 400), "gray") as image:
                image.save(buf, format="PNG")
            return {"data": base64.b64encode(buf.getvalue()).decode()}
        return original(method, params)

    monkeypatch.setattr(connection, "call", reply)
    with instance.capture() as image:
        assert image.size == (500, 400)


def test_scrollbar_does_not_stretch_physical_x_coordinates(tmp_path, monkeypatch):
    b = binding(tmp_path)
    connection = Connection()
    instance = mod.BrowserCDP(b, connection)
    monkeypatch.setattr(mod.BrowserBinding, "verify_local", lambda *_: None)
    monkeypatch.setattr(mod, "_browser_windows", lambda _: [b.hwnd])
    monkeypatch.setattr(mod, "_renderer_rect", lambda _: (-1522, 61, -378, 962))
    original = connection.call
    target_calls = []

    def reply(method, params=None):
        info = {"targetId": b.target_id, "type": "page", "url": "http://localhost/"}
        if method.startswith("Target."):
            target_calls.append(method)
        if method == "Target.getTargets":
            return {"targetInfos": [info]}
        if method == "Browser.getWindowForTarget":
            return {"windowId": b.window_id}
        if method == "Page.getLayoutMetrics":
            return {"cssVisualViewport": {"clientWidth": 1129, "clientHeight": 901, "scale": 1}}
        if method == "Runtime.evaluate":
            return {"result": {"value": {"width": 1144, "height": 901, "dpr": 1}}}
        return original(method, params)

    monkeypatch.setattr(connection, "call", reply)
    viewport = instance._viewport()
    assert viewport.point(-405, 101) == (1117, 40)
    assert target_calls == ["Target.getTargets"]


@pytest.mark.parametrize("pages", [
    [],
    [{"targetId": "wrong-page", "type": "page", "url": "http://localhost/"}],
    [{"targetId": "target-5678", "type": "page", "url": "file:///protected"}],
    [{"targetId": "target-5678", "type": "page", "url": "http://localhost/"},
     {"targetId": "other-page", "type": "page", "url": "http://localhost/"}],
    [None],
])
def test_merged_target_snapshot_still_refuses_unsafe_pages(tmp_path, monkeypatch, pages):
    b = binding(tmp_path)
    connection = Connection()
    instance = mod.BrowserCDP(b, connection)
    monkeypatch.setattr(mod.BrowserBinding, "verify_local", lambda *_: None)

    def reply(method, params=None):
        assert method == "Target.getTargets"
        return {"targetInfos": pages}

    monkeypatch.setattr(connection, "call", reply)
    with pytest.raises(TargetUnavailable):
        instance._viewport()


def test_document_navigation_interrupts_held_stroke(desktop, monkeypatch):
    instance, connection = desktop
    viewport = mod._Viewport((-1000, 50, -500, 450), 250, 200, ("frame", "old"))
    monkeypatch.setattr(instance, "_viewport", lambda: viewport)
    points = []
    monkeypatch.setattr(instance, "_document", lambda: ("frame", "new" if points else "old"))
    with pytest.raises(TouchInterrupted):
        instance.stroke([(-900, 150), (-800, 170)], on_sample=points.append)
    assert points == [(-900, 150)]
    assert [params["type"] for method, params in connection.calls if method == "Input.dispatchMouseEvent"] == [
        "mouseMoved", "mousePressed", "mouseReleased",
    ]
