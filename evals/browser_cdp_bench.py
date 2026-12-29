"""Real managed Chromium transport proof, independently scored by a local fixture.

No model, personal profile, network account, physical cursor input, or active
desktop switch is used. The original fixture reports only synthetic UI events.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pokelegacy_bench import private_desktop

from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.browser_cdp import launch_managed_browser, try_connect

FIXTURE = Path(__file__).parent / "fixtures/cdp_transport.html"


class FixtureServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.page = FIXTURE.read_bytes()
        self.events = []
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), FixtureHandler)


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(self.server.page)))
            self.end_headers()
            self.wfile.write(self.server.page)
        else:
            self.send_error(404)

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/event" or not 0 < size < 1024:
                raise ValueError("invalid synthetic event")
            event = json.loads(self.rfile.read(size))
            if event.get("event") not in {"click", "edge_click", "reset", "text", "key", "unexpected_password_input", "protected_focus", "down", "move", "up", "scroll"}:
                raise ValueError("invalid synthetic event")
            with self.server.lock:
                self.server.events.append(event)
            self.send_response(204)
            self.end_headers()
        except (ValueError, TypeError, AttributeError):
            self.send_error(400)


def edge_target(image):
    """Locate the narrow synthetic right-edge control from actual rendered pixels."""
    width = image.size[0]
    positions = [x for x in range(width-100, width) if image.getpixel((x, 40))[:3] == (194, 24, 91)]
    if not positions:
        raise RuntimeError("Narrow fixture edge control was not rendered")
    return (positions[0]+positions[-1])//2, 40


def worker(folder: Path, timeout: float):
    import win32gui

    server = FixtureServer()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = launch_managed_browser(folder / "managed", f"http://127.0.0.1:{server.server_port}/",
                                     window_rect=(-1530, 30, -370, 970), timeout=min(35, timeout))
    cdp = try_connect(folder / "managed", browser.hwnd, browser.pid)
    if cdp is None:
        raise RuntimeError("Local registration not resolved")
    try:
        viewport = cdp.viewport_rect()
        l, t, r, b = viewport
        if r-l < 750 or b-t < 460:
            raise RuntimeError("Unexpected fixture viewport size")
        with cdp.capture() as initial:
            initial.save(folder / "initial.png")
            # The fixture is CSS pixel sized. Verify native scale against the
            # visible white canvas before using its predetermined test points.
            if initial.getpixel((35, 205)) != (255, 255, 255):
                raise RuntimeError("Fixture scale changed")
            edge = edge_target(initial)
        calls = []

        def action(name, func):
            started = time.perf_counter()
            ok, detail = func()
            calls.append({"action": name, "ok": ok, "ms": round((time.perf_counter()-started)*1000, 3), "detail": detail})
            if not ok:
                raise RuntimeError("Controlled CDP action failed")

        point = lambda x, y: (l+x, t+y)  # noqa: E731
        action("click", lambda: cdp.click(*point(80, 40)))
        action("narrow scrollbar-edge click", lambda: cdp.click(*point(*edge)))
        samples = []
        action("stroke", lambda: cdp.stroke([point(x, y) for x, y in [(60, 240), (105, 265), (150, 290), (210, 315), (285, 350)]],
                                             on_sample=samples.append))
        action("focus text", lambda: cdp.click(*point(90, 100)))
        action("unicode text", lambda: cdp.type_text("Bemtevi ✓"))
        action("Ctrl+A", lambda: cdp.press("ctrl+a"))
        action("replace text", lambda: cdp.type_text("Verified"))
        action("wheel", lambda: cdp.scroll(*point(560, 260), 0, 3))
        action("focus protected test field", lambda: cdp.click(*point(90, 155)))
        denied = False
        try:
            cdp.type_text("synthetic secret")
        except TargetUnavailable:
            denied = True
        with cdp.capture() as final:
            final.save(folder / "final.png")
            ink = sum(1 for red, green, blue in final.crop((30, 200, 430, 440)).getdata()
                      if green > 80 and red < 40 and blue < 160)
        time.sleep(.4)
        with server.lock:
            events = list(server.events)
        event_types = [event["event"] for event in events]
        verified = (event_types.count("click") == 1 and event_types.count("edge_click") == 1 and event_types.count("down") == 1 and event_types.count("up") == 1
                    and event_types.count("move") >= 4 and ink > 1000 and len(samples) == 5 and denied
                    and "unexpected_password_input" not in event_types
                    and {"event": "text", "value": "Verified"} in events and "scroll" in event_types)
        result = {"verified": verified, "viewport": viewport, "pointer_samples": len(samples), "ink_pixels": ink,
                  "protected_field_denied": denied, "calls": calls, "events": events}
        (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        cdp.close()
        if win32gui.IsWindow(browser.hwnd):
            win32gui.PostMessage(browser.hwnd, 0x0010, 0, 0)
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=60)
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
