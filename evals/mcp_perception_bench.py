"""Paired continuous/synchronous observation benchmark with synthetic pixels.

Capture and metadata durations simulate a bounded-window workload. The same
frames are verified after each simulated action. No desktop or model is used.
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from bemtevi import __version__
from bemtevi.core.mcp_perception import McpPerception
from bemtevi.core.types import Observation, WindowInfo
from bemtevi.core.workspace import Binding

SIZE = (640, 400)
MONITOR = (-1920, 0, 0, 1080)
RECT = (-1900, 20, -1900 + SIZE[0], 20 + SIZE[1])
WINDOW = WindowInfo(100, "Synthetic window", "test.exe", "TestWindow", RECT)
BINDING = Binding(100, 20, "test.exe", "TestWindow", MONITOR, MONITOR)


def fixture(capture_ms: float, metadata_ms: float):
    state = SimpleNamespace(color=(20, 30, 40), captures=0)
    monitor = SimpleNamespace(hooked=True, _mouse_hook=object(), physical_activity_since=lambda ts: False)
    desktop = SimpleNamespace(bind=BINDING, detached=True, _window=lambda: WINDOW, _dialog_visible=lambda: False)
    runtime = SimpleNamespace(desktop=desktop, executor=SimpleNamespace(desktop=desktop), monitor=monitor,
                              human_paused=threading.Event())

    def capture(hwnd, rect):
        color = state.color
        state.captures += 1
        time.sleep(capture_ms / 1000.0)
        return Image.new("RGB", SIZE, color)

    def read(include_image=True, **kwargs):
        data = None
        if include_image:
            with capture(WINDOW.hwnd, RECT) as pic:
                buf = io.BytesIO()
                pic.save(buf, format="PNG", compress_level=2)
                data = buf.getvalue()
        time.sleep(metadata_ms / 1000.0)
        return Observation(created_at=time.time(), monitor=(-1920, 0, 1920, 1080),
                           capture=(RECT[0], RECT[1], *SIZE), image_size=SIZE, foreground=WINDOW,
                           private=True, pinned=True, image=data, image_mime="image/png")

    return state, runtime, capture, read


def measure(continuous, trials, capture_ms, metadata_ms, pause_ms):
    state, runtime, capture, read = fixture(capture_ms, metadata_ms)
    controller = McpPerception(runtime, capture=capture) if continuous else None
    durations, hits, advancing = [], 0, 0
    try:
        if controller:
            controller.start()
            sequence = controller.status()["sequence"]
            time.sleep(0.45)  # no MCP request; the local sampler continues running
            advancing = controller.status()["sequence"] - sequence
        for i in range(trials):
            time.sleep(pause_ms / 1000.0)
            color = (30 + i % 200, 220, 161)
            state.color = color  # simulate a newly completed action
            t0 = time.perf_counter()
            obs = controller.observe(read, min_captured_at=t0) if controller else read()
            durations.append((time.perf_counter() - t0) * 1000)
            with Image.open(io.BytesIO(obs.image)) as image:
                assert image.getpixel((30, 30)) == color, "stale frame"
            if any("Local perception frame" in note for note in obs.notes):
                hits += 1
    finally:
        if controller:
            controller.stop()
    return durations, hits, advancing, state.captures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--capture-ms", type=float, default=25)
    parser.add_argument("--metadata-ms", type=float, default=65)
    parser.add_argument("--pause-ms", type=float, default=80)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 2 or args.trials % 2 or min(args.capture_ms, args.metadata_ms, args.pause_ms) < 0:
        parser.error("trials must be positive and even, durations nonnegative")

    groups = {name: {"samples_ms": [], "cache_hits": 0, "idle_frames": 0, "capture_count": 0}
              for name in ("synchronous", "continuous")}
    for order in ((False, True), (True, False)):
        for continuous in order:
            name = "continuous" if continuous else "synchronous"
            samples, hits, advancing, captures = measure(
                continuous, args.trials // 2, args.capture_ms, args.metadata_ms, args.pause_ms,
            )
            group = groups[name]
            group["samples_ms"].extend(samples)
            group["cache_hits"] += hits
            group["idle_frames"] += advancing
            group["capture_count"] += captures
    for group in groups.values():
        group["median_ms"] = statistics.median(group["samples_ms"])
        group["p95_ms"] = statistics.quantiles(group["samples_ms"], n=100, method="inclusive")[94]
        group["fresh_frames_verified"] = len(group["samples_ms"])
    result = {
        "version": __version__, "synthetic": True, "real_desktop": False, "model": None,
        "trials_per_strategy": args.trials, "simulated_capture_ms": args.capture_ms,
        "simulated_metadata_ms": args.metadata_ms, "pause_between_trials_ms": args.pause_ms,
        "strategy": groups,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
