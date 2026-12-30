"""Exercise verified notebook routines using a synthetic browser and independent events."""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import subprocess
import threading
import time
import traceback
from contextlib import AsyncExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageChops
from pokelegacy_bench import private_desktop
from window_transport_bench import guard

from bemtevi import __version__
from bemtevi.core.browser_cdp import launch_managed_browser
from bemtevi.core.routine_session import ENV, ConversationRoutines

PAGE = """
<!doctype html><meta charset=utf-8><title>Bemtevi Routine Fixture</title>
<style>body{background:#eee;margin:0;font:22px sans-serif}
canvas{display:block;margin:30px}
</style><canvas id=board width=500 height=300></canvas>
<script>
const c=board.getContext('2d');
let step=0;
function draw(){
 c.fillStyle='#ffffff';c.fillRect(0,0,500,300);
 c.fillStyle='#0631d2';c.fillRect(30,30,160,160);
 c.fillStyle='#e628ab';c.fillRect(270,30,160,160);
 function tile(x,y,done){
  c.fillStyle=done?'#167045':'#f8be34';c.fillRect(x,y,100,100);
  c.fillStyle=done?'#ffffff':'#181818';
  for(let i=0;i<4;i++)for(let j=0;j<4;j++)if((i+j)%2===0)c.fillRect(x+i*25,y+j*25,25,25);
 }
 tile(60,60,true);tile(300,60,step===1);
 c.fillStyle='#111111';c.font='20px sans-serif';c.fillText('Reference',30,220);c.fillText('Target',270,220);
 c.fillText('W advances; R resets',30,265);
}
function event(type){fetch('/event',{method:'POST',body:JSON.stringify({type,step})});}
window.addEventListener('keydown',e=>{
 if(e.key.toLowerCase()==='w'){step++;draw();event('walk');}
 if(e.key.toLowerCase()==='r'){step=0;draw();event('reset');}
});
draw();event('ready');
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if self.path != "/event" or not 0 < length < 1024:
            self.send_error(400)
            return
        event = json.loads(self.rfile.read(length))
        with self.server.lock:
            self.server.events.append(event)
        self.send_response(204)
        self.end_headers()


def locate(image):
    def box(color):
        mask = ImageChops.difference(image, Image.new("RGB", image.size, color)).convert("RGB")
        red, green, blue = mask.split()
        white = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        bbox = white.point(lambda x: 255 if x < 20 else 0).getbbox()
        if not bbox:
            raise RuntimeError(f"Fixture marker absent: {color}")
        l, t, r, b = bbox
        if not 120 <= r-l <= 400 or not 120 <= b-t <= 400:
            raise RuntimeError(f"Unexpected marker bounds: {bbox}")
        return [round(l+(r-l)*.23), round(t+(b-t)*.23),
                round(l+(r-l)*.77), round(t+(b-t)*.77)]

    return {"reference": box((6, 49, 210)), "target": box((230, 40, 171))}


def events(server):
    with server.lock:
        return list(server.events)


async def exercise(folder, launcher, binding, server, calibrate, token):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    selector = f"hwnd:{binding.hwnd}:pid:{binding.pid}"
    env = dict(os.environ)
    env.update(BEMTEVI_HOME=str(folder / "profile"), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    env.pop("PYTHONPATH", None)
    if token:
        env[ENV] = token
    parameters = StdioServerParameters(command=str(launcher), args=[
        "mcp", "--client-mode", "review", "--background", "--private",
        "--workspace", selector, "--workspace-input", "auto"], env=env)
    calls = []
    with (folder / "mcp-stderr.txt").open("w", encoding="utf-8") as errlog:
        async with AsyncExitStack() as stack:
            async def connect():
                reader, writer = await stack.enter_async_context(stdio_client(parameters, errlog=errlog))
                client = await stack.enter_async_context(ClientSession(reader, writer))
                await client.initialize()
                return client

            session = await connect()
            async def call(label, tool, args):
                guard()
                before = events(server)
                started = time.perf_counter()
                response = await session.call_tool(tool, args)
                elapsed = round((time.perf_counter()-started)*1000, 3)
                await asyncio.sleep(.25)
                texts = [part.text for part in response.content if part.type == "text"]
                images = [part for part in response.content if part.type == "image"]
                calls.append({"label": label, "ms": elapsed, "error": response.is_error,
                              "text": texts, "new_events": events(server)[len(before):]})
                if not images:
                    return None
                with Image.open(io.BytesIO(base64.b64decode(images[0].data, validate=True))) as decoded:
                    image = decoded.convert("RGB")
                image.save(folder / f"{label}.png")
                return image

            async def observe(label, comparison=None):
                args = {"include_image": True}
                if comparison is not None:
                    args["comparison"] = comparison
                return await call(label, "bemtevi_observe", args)

            initial = await observe("initial")
            if initial is None:
                raise RuntimeError("Initial observation returned no image")
            comparison = locate(initial)
            await observe("initial-comparison", comparison)
            if calibrate:
                await call("calibration-press", "bemtevi_act",
                           {"commands": "press w", "comparison": comparison, "include_image": True})
                await observe("calibration-comparison", comparison)
            else:
                await call("learn", "bemtevi_act", {
                    "program": "return yield* learnRoutine('walk',[{press:'w',verify:{metric:'similarity',min:0.95}}]);",
                    "comparison": comparison, "include_image": True})
                await observe("learn-observed", comparison)
                await call("reset", "bemtevi_act", {"commands": "press r", "include_image": True})
                if token:
                    await stack.aclose()
                    session = await connect()
                await observe("reset-observed", comparison)
                await call("run", "bemtevi_act", {"program": "return yield* runRoutine('walk');",
                                                  "comparison": comparison, "include_image": True})
                await observe("run-observed", comparison)
                await call("already-satisfied-run", "bemtevi_act", {"program": "return yield* runRoutine('walk');",
                                                                    "comparison": comparison, "include_image": True})
                await observe("already-satisfied-observed", comparison)
                await call("list", "bemtevi_act", {"program": "return listRoutines();", "include_image": True})
                await observe("before-forget")
                await call("forget", "bemtevi_act", {"program": "return forgetRoutine('walk');", "include_image": True})
                await observe("before-list-final")
                await call("list-final", "bemtevi_act", {"program": "return listRoutines();", "include_image": True})
            return {"comparison": comparison, "calls": calls, "events": events(server)}


def worker(folder, timeout, launcher, calibrate, reconnect):
    import win32gui

    guard()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.events = []
    server.lock = threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    binding = launch_managed_browser(folder / "profile" / "managed-browsers",
                                     f"http://127.0.0.1:{server.server_port}/",
                                     window_rect=(30, 30, 900, 720), timeout=30)
    try:
        with closing(ConversationRoutines()) as owner:
            token = owner.token if reconnect and not calibrate else ""
            result = asyncio.run(asyncio.wait_for(exercise(folder, launcher, binding, server, calibrate, token), timeout))
        result["reconnected"] = bool(token)
        kinds = [item["type"] for item in result["events"]]
        result["verified"] = kinds == (["ready", "walk"] if calibrate else ["ready", "walk", "reset", "walk"])
        if not calibrate:
            def receipt(label):
                data = next(c for c in result["calls"] if c["label"] == label)
                for block in data["text"]:
                    for line in block.splitlines():
                        if line.startswith("NOTEBOOK: "):
                            return json.loads(line.removeprefix("NOTEBOOK: "))
                return {}

            replay = receipt("already-satisfied-run")
            result["verified"] &= (
                all(not call["error"] for call in result["calls"])
                and (receipt("learn").get("value") or {}).get("learned") is True
                and (receipt("run").get("value") or {}).get("status") == "completed"
                and (replay.get("value") or {}).get("status") == "needs_observation"
                and replay.get("attempted_actions") == 0 and receipt("list").get("value") == ["walk"]
                and receipt("forget").get("value") is True and receipt("list-final").get("value") == []
            )
        result["calibrate"] = calibrate
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        result["version"] = subprocess.run([str(launcher), "--version"], capture_output=True,
                                           text=True, check=True, env=env).stdout.strip()
        if result["version"] != f"bemtevi {__version__}":
            raise RuntimeError(f"Unexpected launcher version: {result['version']}")
        (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        if win32gui.IsWindow(binding.hwnd):
            win32gui.PostMessage(binding.hwnd, 0x0010, 0, 0)
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--reconnect", action="store_true", help="Reopen MCP between learning and replay")
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    launcher = args.launcher.resolve(strict=True)
    if args.worker:
        try:
            worker(folder, args.timeout, launcher, args.calibrate, args.reconnect)
        except Exception:
            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        worker_args = ["--launcher", str(launcher)]
        if args.reconnect:
            worker_args.append("--reconnect")
        if args.calibrate:
            worker_args.append("--calibrate")
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve(),
                        worker_args=worker_args)
        report = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        print(json.dumps({"verified": report["verified"], "events": report["events"], "version": report["version"]}))


if __name__ == "__main__":
    main()
