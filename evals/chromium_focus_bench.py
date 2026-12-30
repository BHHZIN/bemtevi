"""Synthetic Chromium coordinate and UIA focus probe on a private, inactive Win32 desktop."""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from browser_game_bench import browser_window
from pokelegacy_bench import private_desktop
from window_transport_bench import guard

TITLE = "Bemtevi Synthetic Focus Fixture"
PAGE = """
<!doctype html><meta charset=utf-8><title>Bemtevi Synthetic Focus Fixture</title>
<style>body{margin:0}button{position:absolute;left:30px;top:30px;width:180px;height:70px}
canvas{position:absolute;left:30px;top:160px;background:#ddd}</style>
<button id=action>Fixture action</button><canvas id=canvas width=300 height=200></canvas>
<script>
let trace = [];
function record(event, target='window') {
  trace.push({event,target,focus:document.hasFocus(),active:document.activeElement?.id||'',
              visibility:document.visibilityState,ms:performance.now()});
}
window.addEventListener('focus',()=>record('focus'));
window.addEventListener('blur',()=>record('blur'));
for(const id of ['action','canvas']){
  const e=document.getElementById(id);
  for(const name of ['mousedown','mouseup','click','focus','blur']){
    e.addEventListener(name,()=>record(name,id));
  }
}
record('ready');
setInterval(()=>{
  const batch={events:trace,focus:document.hasFocus(),active:document.activeElement?.id||'',
               devicePixelRatio:devicePixelRatio};
  trace=[];
  fetch('/event',{method:'POST',body:JSON.stringify(batch)}).catch(()=>{});
},100);
</script>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(self.server.page.encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if self.path != "/event" or not 0 < length < 65536:
            self.send_error(400)
            return
        sample = json.loads(self.rfile.read(length))
        with self.server.lock:
            self.server.samples.append(sample)
        self.send_response(204)
        self.end_headers()


def worker(folder):
    import uiautomation as auto
    import win32con as wc
    import win32gui as wg
    import win32process as wp

    from bemtevi.core.background import _uia_click

    guard()
    os.environ["BEMTEVI_BENCH_TRANSPORT"] = "messages"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.page = PAGE
    server.samples = []
    server.lock = threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc, hwnd, pid = browser_window(server, TITLE, folder)
    cover_server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    cover_title = "Synthetic Cover Window"
    cover_server.page = PAGE.replace(TITLE, cover_title)
    cover_server.samples = []
    cover_server.lock = threading.Lock()
    cover_proc = None
    cover_hwnd = 0
    threading.Thread(target=cover_server.serve_forever, daemon=True).start()
    try:
        wg.SetWindowPos(hwnd, wc.HWND_TOP, 30, 30, 900, 720, wc.SWP_NOACTIVATE)
        until = time.monotonic() + 10
        while not server.samples and time.monotonic() < until:
            time.sleep(.1)
        if not server.samples:
            raise RuntimeError("No fixture samples")
        children = []
        wg.EnumChildWindows(hwnd, lambda h, _: children.append(h), None)
        renderers = [h for h in children if wg.GetClassName(h) == "Chrome_RenderWidgetHostHWND"]
        if len(renderers) != 1:
            raise RuntimeError(f"Expected one renderer, found {len(renderers)}")
        renderer = renderers[0]
        auto.SetGlobalSearchTimeout(1)
        button = auto.ControlFromHandle(hwnd).ButtonControl(Name="Fixture action", searchDepth=18)
        result = {"hwnd_class": wg.GetClassName(hwnd), "renderer_class": wg.GetClassName(renderer),
                  "device_pixel_ratio": server.samples[-1]["devicePixelRatio"], "actions": []}

        cover_proc, cover_hwnd, _ = browser_window(cover_server, cover_title, folder / "cover")
        wg.SetWindowPos(cover_hwnd, wc.HWND_TOP, 1000, 30, 600, 500, wc.SWP_NOACTIVATE)
        until = time.monotonic() + 10
        while not cover_server.samples and time.monotonic() < until:
            time.sleep(.1)
        if not cover_server.samples:
            raise RuntimeError("No cover fixture samples")

        def native_focus():
            return {"foreground_is_fixture": wg.GetForegroundWindow() == hwnd,
                    "foreground_present": bool(wg.GetForegroundWindow())}

        def action(label, dispatch):
            guard()
            if wp.GetWindowThreadProcessId(hwnd)[1] != pid:
                raise RuntimeError("Fixture owner changed")
            time.sleep(.3)
            with server.lock:
                start = len(server.samples)
                before = server.samples[-1]
            native_before = native_focus()
            with cover_server.lock:
                cover_start = len(cover_server.samples)
                cover_before = cover_server.samples[-1]
            try:
                receipt = dispatch()
            except Exception as exc:
                receipt = str(exc)
            time.sleep(.7)
            with server.lock:
                after = server.samples[start:]
            with cover_server.lock:
                cover_after = cover_server.samples[cover_start:]
            result["actions"].append({"label": label, "receipt": receipt, "before": before,
                                      "native_before": native_before, "native_after": native_focus(),
                                      "samples": after, "cover_before": cover_before, "cover_samples": cover_after})

        def click(target, css_x, css_y, send):
            scale = result["device_pixel_ratio"]
            origin = wg.ClientToScreen(renderer, (round(css_x*scale), round(css_y*scale)))
            x, y = wg.ScreenToClient(target, origin)
            lp = (x & 65535) | ((y & 65535) << 16)
            if send:
                for msg, wparam in [(wc.WM_LBUTTONDOWN, wc.MK_LBUTTON), (wc.WM_LBUTTONUP, 0)]:
                    wg.SendMessageTimeout(target, msg, wparam, lp, wc.SMTO_ABORTIFHUNG, 1000)
            else:
                wg.PostMessage(target, wc.WM_LBUTTONDOWN, wc.MK_LBUTTON, lp)
                wg.PostMessage(target, wc.WM_LBUTTONUP, 0, lp)
            return "dispatched"

        action("UIA invoke", lambda: _uia_click(button, include_legacy=False))
        for label, target in [("renderer", renderer), ("top", hwnd)]:
            for send in (False, True):
                mode = "send" if send else "post"
                action(f"{mode} {label} button", lambda target=target, send=send: click(target, 100, 65, send))
                action(f"{mode} {label} canvas", lambda target=target, send=send: click(target, 100, 210, send))
        (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        if wg.IsWindow(hwnd):
            wg.PostMessage(hwnd, wc.WM_CLOSE, 0, 0)
        if cover_hwnd and wg.IsWindow(cover_hwnd):
            wg.PostMessage(cover_hwnd, wc.WM_CLOSE, 0, 0)
        if cover_proc is not None and cover_proc.poll() is None:
            cover_proc.terminate()
        cover_server.shutdown()
        cover_server.server_close()
        server.shutdown()
        server.server_close()
        if proc.poll() is None:
            proc.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(folder)
        except Exception:
            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve())
        print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
