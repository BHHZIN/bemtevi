"""Synthetic frame source, generation and takeover checks. No desktop pixels."""

from __future__ import annotations

import io
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image

from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.mcp_perception import McpPerception
from bemtevi.core.types import ElementInfo, Observation, WindowInfo
from bemtevi.core.workspace import Binding

MONITOR = (-1920, 0, 0, 1080)
RECT = (-1900, 10, -1840, 50)
SIZE = (60, 40)
BINDING = Binding(201, 8, "mspaint.exe", "MSPaintApp", MONITOR, MONITOR)
ORIGINAL = WindowInfo(201, "Disposable", "mspaint.exe", "MSPaintApp", RECT)
FIRST = (40, 170, 180)
SECOND = (240, 145, 80)


def png(color):
    buffer = io.BytesIO()
    with Image.new("RGB", SIZE, color) as image:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def pixel(obs):
    with Image.open(io.BytesIO(obs.image)) as image:
        return image.getpixel((10, 10))


@pytest.fixture
def synthetic():
    state = SimpleNamespace(window=ORIGINAL, activity=0.0, color=FIRST, reads=[], captures=[])
    monitor = SimpleNamespace(
        hooked=True, _mouse_hook=object(), physical_activity_since=lambda ts: state.activity > ts,
    )
    desktop = SimpleNamespace(bind=BINDING, detached=True, _window=lambda: state.window,
                              _dialog_visible=lambda: False)
    config = Config()
    config.set("desktop.workspace", BINDING.selector)
    config.set("stream.mcp_continuous", True)
    runtime = SimpleNamespace(
        desktop=desktop, executor=SimpleNamespace(desktop=desktop), config=config, fake=False, isolated=True,
        monitor=monitor, human_paused=threading.Event(),
    )

    def read(include_image=True, **kwargs):
        state.reads.append(include_image)
        window = state.window
        l, t, r, b = window.rect
        return Observation(
            created_at=time.time(), monitor=(-1920, 0, 1920, 1080), capture=(l, t, r-l, b-t),
            image_size=(r-l, b-t), foreground=window, private=True, pinned=True,
            image=png(state.color) if include_image else None, image_mime="image/png",
            elements=[ElementInfo(1, "ButtonControl", "Test", (-1890, 20, -1860, 30))],
        )

    def capture(hwnd, rect):
        state.captures.append((time.perf_counter(), hwnd, rect))
        return Image.new("RGB", SIZE, state.color)

    return SimpleNamespace(state=state, runtime=runtime, config=config, read=read, capture=capture)


def wait_for(check, timeout=2.0):
    limit = time.perf_counter() + timeout
    while time.perf_counter() < limit:
        if check():
            return
        time.sleep(0.01)
    assert check()


def test_continuous_local_opt_in_requires_persisted_exact_binding_and_hooks(synthetic):
    s = synthetic
    saved = Config()
    assert McpPerception.from_config(s.runtime, saved) is None
    saved.set("stream.mcp_continuous", True)
    saved.set("desktop.workspace", "hwnd:201")
    assert McpPerception.from_config(s.runtime, saved) is None
    saved.set("desktop.workspace", BINDING.selector)
    assert McpPerception.from_config(s.runtime, saved) is not None
    s.runtime.monitor._mouse_hook = None
    assert McpPerception.from_config(s.runtime, saved) is None


def test_continuous_local_capture_and_fresh_post_action_metadata(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 3)
        initial_sequence = controller.status()["sequence"]
        # A lossy client only receives a snapshot on request. Meanwhile, the
        # local worker advances without waiting for any action or MCP request.
        wait_for(lambda: controller.status()["sequence"] >= initial_sequence + 2)
        s.state.color = SECOND
        after_action = time.perf_counter()
        obs = controller.observe(s.read, min_captured_at=after_action)
        assert pixel(obs) == SECOND
        assert s.state.reads == [False]
        assert obs.private and obs.pinned and obs.image_size == SIZE
        assert obs.map_to_screen(10, 10) == (-1890, 20)
        assert obs.element(1).name == "Test"
        assert "MCP snapshot" in obs.notes[-1]
        assert s.state.captures[-1][0] >= after_action
        assert controller.status()["frame_age_ms"] is not None
    finally:
        controller.stop()
    assert controller.status()["state"] == "stopped"
    assert controller.status()["frame_age_ms"] is None


def test_timeout_uses_verified_synchronous_observation_not_old_frame(synthetic):
    s = synthetic
    blocked = threading.Event()
    allow = threading.Event()

    def capture(hwnd, rect):
        if s.state.captures:
            blocked.set()
            assert allow.wait(2)
        return s.capture(hwnd, rect)

    controller = McpPerception(s.runtime, capture=capture, timeout_s=0.01)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 1)
        assert blocked.wait(1)
        s.state.color = SECOND
        obs = controller.observe(s.read, min_captured_at=time.perf_counter())
        assert pixel(obs) == SECOND
        assert s.state.reads == [False, True]
        assert controller.status()["sequence"] == 1
    finally:
        allow.set()
        controller.stop()


def test_explicit_observation_wakes_background_sampler_without_unbounded_bursts(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture, fps=1.0)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 1)
        for i in range(3):
            s.state.color = (10 + i, 140, 170)
            obs = controller.observe(s.read, min_captured_at=time.perf_counter())
            assert pixel(obs) == s.state.color
        assert s.state.reads == [False, False, False]
        starts = [event[0] for event in s.state.captures]
        # The low background rate does not force a 1-second visual response.
        assert len(starts) >= 4
        assert starts[-1] - starts[0] < 1.0
        assert all(b - a >= 0.03 for a, b in zip(starts, starts[1:], strict=False))
    finally:
        controller.stop()


def test_slow_metadata_requests_another_fresh_frame_before_falling_back(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture, fps=1.0, max_age_s=0.1)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] == 1)
        initial = controller.status()["sequence"]
        s.state.color = SECOND

        def read(include_image=True, **kwargs):
            if not include_image:
                wait_for(lambda: controller.status()["sequence"] > initial)
                # The first frame requested by observe expires before the UIA
                # read returns; the ordinary next capture is one second away.
                wait_for(lambda: (controller.status()["frame_age_ms"] or 0) > 110)
            return s.read(include_image=include_image, **kwargs)

        minimum = time.perf_counter()
        obs = controller.observe(read, min_captured_at=minimum)
        assert s.state.reads == [False]
        assert controller.status()["sequence"] >= initial + 2
        assert "MCP snapshot" in obs.notes[-1]
        assert pixel(obs) == SECOND
        assert s.state.captures[-1][0] >= minimum
    finally:
        controller.stop()


def test_idle_pause_preserves_demand_capture_and_nested_resume(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 1)
        with controller.pause_idle():
            with controller.pause_idle():
                # Let an already-started capture finish before measuring idle.
                time.sleep(0.15)
                initial = controller.status()["sequence"]
                time.sleep(0.28)
                assert controller.status()["sequence"] == initial
            s.state.color = SECOND
            minimum = time.perf_counter()
            observed = controller.observe(s.read, min_captured_at=minimum)
            assert pixel(observed) == SECOND
            assert s.state.captures[-1][0] >= minimum
            assert s.state.reads == [False]
            time.sleep(0.15)
            demand_sequence = controller.status()["sequence"]
            time.sleep(0.28)
            assert controller.status()["sequence"] == demand_sequence
        wait_for(lambda: controller.status()["sequence"] > demand_sequence)
    finally:
        controller.stop()


def test_idle_pause_checks_takeover_and_does_not_restart_stopped_source(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 1)
        with controller.pause_idle():
            s.state.activity = time.perf_counter()
            wait_for(lambda: controller.status()["state"] == "stopped")
            assert controller.status()["frame_age_ms"] is None
            with pytest.raises(TargetUnavailable):
                controller.observe(s.read)
        assert s.state.reads == []
        assert controller.status()["state"] == "stopped"
    finally:
        controller.stop()


def test_identical_pixels_reuse_encoding_only_after_a_new_capture(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture, fps=1.0)
    try:
        first = controller.observe(s.read)
        initial_sequence = controller.status()["sequence"]
        minimum = time.perf_counter()
        second = controller.observe(s.read, min_captured_at=minimum)
        status = controller.status()
        assert first.image is second.image
        assert status["sequence"] > initial_sequence and status["encoding_reuses"] >= 1
        assert status["encoded_frames"] == 1
        assert s.state.captures[-1][0] >= minimum
        assert pixel(second) == FIRST
        s.state.color = SECOND
        changed = controller.observe(s.read, min_captured_at=time.perf_counter())
        assert pixel(changed) == SECOND and changed.image != second.image
        assert controller.status()["encoded_frames"] == 2
    finally:
        controller.stop()


def test_same_pixel_bytes_are_reencoded_when_exact_window_title_changes(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture, fps=1.0)
    try:
        first = controller.observe(s.read)
        old_count = controller.status()["encoded_frames"]
        s.state.window = replace(s.state.window, title="Changed document title")
        second = controller.observe(s.read, min_captured_at=time.perf_counter())
        assert second.image == first.image and second.image is not first.image
        assert second.foreground.title == "Changed document title"
        assert controller.status()["encoded_frames"] == old_count + 1
    finally:
        controller.stop()


@pytest.mark.parametrize("kind", ("movement", "takeover", "dialog", "binding", "hook"))
def test_scope_changes_stop_capture_and_clear_cache(synthetic, kind):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture)
    try:
        controller.start()
        wait_for(lambda: controller.status()["sequence"] >= 1)
        if kind == "movement":
            s.state.window = replace(s.state.window, rect=(-1890, 10, -1830, 50))
        elif kind == "takeover":
            s.state.activity = time.perf_counter()
        elif kind == "dialog":
            s.runtime.desktop._dialog_visible = lambda: True
        elif kind == "binding":
            s.runtime.desktop.bind = replace(BINDING, pid=9)
        else:
            s.runtime.monitor.hooked = False
        wait_for(lambda: controller.status()["state"] == "stopped")
        assert controller.status()["frame_age_ms"] is None
        with pytest.raises(TargetUnavailable):
            controller.observe(s.read)
        assert s.state.reads == []
    finally:
        controller.stop()


def test_takeover_during_capture_cannot_fallback_or_deliver_pixels(synthetic):
    s = synthetic
    started = threading.Event()
    release = threading.Event()

    def capture(hwnd, rect):
        started.set()
        assert release.wait(2)
        return s.capture(hwnd, rect)

    controller = McpPerception(s.runtime, capture=capture)
    try:
        controller.start()
        assert started.wait(1)
        s.state.activity = time.perf_counter()
        release.set()
        wait_for(lambda: controller.status()["state"] == "stopped")
        assert controller.status()["sequence"] == 0
        with pytest.raises(TargetUnavailable):
            controller.observe(s.read)
        assert s.state.reads == []
    finally:
        release.set()
        controller.stop()


def test_agent_link_generation_rejects_frame_during_other_agent_action(synthetic):
    s = synthetic
    controller = McpPerception(s.runtime, capture=s.capture)
    link = AgentLink(None, pid_lookup=lambda hwnd: BINDING.pid)
    link.session = SimpleNamespace(observe=lambda hwnd, pid: 1, generation=lambda hwnd, pid: 2)
    try:
        with pytest.raises(TargetUnavailable):
            link.observe(s.runtime.desktop, lambda **kw: controller.observe(s.read, **kw),
                         private=True, include_image=True)
        assert link.snapshot is None
    finally:
        controller.stop()
