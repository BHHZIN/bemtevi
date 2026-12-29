"""Paired acknowledgement-paced vs delayed paths in one real Chromium canvas."""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import threading
import time
from pathlib import Path

from browser_cdp_bench import FixtureServer
from pokelegacy_bench import private_desktop

from bemtevi.core.browser_cdp import launch_managed_browser, try_connect
from bemtevi.core.workspace import stroke_points, window_pixels

ANCHORS = [(60, 240), (105, 265), (150, 290), (210, 315), (285, 350)]


def worker(folder: Path, timeout: float):
    import win32gui

    server = FixtureServer()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    binding = launch_managed_browser(folder / "managed", f"http://127.0.0.1:{server.server_port}/",
                                     window_rect=(-1530, 30, -370, 970), timeout=min(35, timeout))
    cdp = try_connect(folder / "managed", binding.hwnd, binding.pid)
    if cdp is None:
        raise RuntimeError("Managed browser registration unavailable")
    samples = []
    try:
        l, t, r, b = cdp.viewport_rect()
        outer = win32gui.GetWindowRect(binding.hwnd)
        path = stroke_points([(l+x, t+y) for x, y in ANCHORS])
        expected = sorted((x-l-30, y-t-200) for x, y in path[1:])
        for index, delay in enumerate((0.0, .007, .007, 0.0)):
            cdp.click(l+245, t+40)  # reset control in the independently scored fixture
            time.sleep(.25)
            with server.lock:
                if not server.events or server.events[-1]["event"] != "reset":
                    raise RuntimeError("Canvas reset was not observed")
                cursor = len(server.events)
            pointer_samples = []
            start = time.perf_counter()
            ok, _ = cdp.stroke(path, delay=delay, on_sample=pointer_samples.append)
            action_ms = (time.perf_counter()-start)*1000
            time.sleep(.35)
            with server.lock:
                events = list(server.events[cursor:])
            moves = sorted(tuple(event["value"]) for event in events if event["event"] == "move")
            downs = [event for event in events if event["event"] == "down"]
            ups = [event for event in events if event["event"] == "up"]
            x, y = l-outer[0], t-outer[1]
            with window_pixels(binding.hwnd, outer) as image, image.crop((x+30, y+200, x+430, y+440)) as canvas:
                canvas.save(folder / f"stroke-{index}.png")
                rgb = canvas.convert("RGB")
                pixel_hash = hashlib.sha256(rgb.tobytes()).hexdigest()
                ink = sum(1 for red, green, blue in rgb.getdata() if green > 80 and red < 40 and blue < 160)
                rgb.close()
            samples.append({"trial": index, "delay_ms": delay*1000, "action_ms": round(action_ms, 3),
                            "points": len(path), "moves": len(moves), "verified": bool(ok and moves == expected
                            and len(downs) == len(ups) == 1 and pointer_samples == path and ink > 1000),
                            "ink_pixels": ink, "pixel_sha256": pixel_hash})
        medians = {str(delay): statistics.median(row["action_ms"] for row in samples if row["delay_ms"] == delay)
                   for delay in (0.0, 7.0)}
        report = {"verified": all(row["verified"] for row in samples) and len({row["pixel_sha256"] for row in samples}) == 1,
                  "identical_pixels": len({row["pixel_sha256"] for row in samples}) == 1,
                  "samples": samples, "median_action_ms": medians}
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    finally:
        cdp.close()
        if win32gui.IsWindow(binding.hwnd):
            win32gui.PostMessage(binding.hwnd, 0x0010, 0, 0)
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=65)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(folder, args.timeout)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve())
        print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
