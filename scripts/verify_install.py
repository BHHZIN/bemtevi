"""Offline check of an installed CLI and its bundled Hermes plugin in an empty profile.

Only the standard library is required in the calling interpreter. The child is a real
MCP server with a simulated desktop. No model, microphone or live application is used.
"""

import argparse
import base64
import importlib.util
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(exe: Path, *, hermes=False, slow_start=False):
    exe = exe.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bemtevi check ") as temp:
        home = Path(temp)
        profile = home / "hermes"
        env = {
            "BEMTEVI_HOME": str(home / "state"),
            "BEMTEVI_BIN": str(exe),
            "BEMTEVI_NO_CLI_ENABLE": "1",
            "BEMTEVI_NO_VOICE": "1",
            "BEMTEVI_NATIVE": "0",
            "HERMES_HOME": str(profile),
            "HERMES_DISABLE_LAZY_INSTALLS": "1",
            "XDG_CONFIG_HOME": str(home / "config"),
            "PYTHONUTF8": "1",
        }
        with patch.dict(os.environ, env):
            def run(*args):
                return subprocess.run(
                    args, check=True, cwd=home, capture_output=True, encoding="utf-8",
                    errors="replace", timeout=60,
                ).stdout.strip()

            version = run(exe, "--version")
            check(version.startswith("bemtevi "), "version missing")
            run(exe, "--help")
            # A synthetic two-color swatch exercises the bundled Rust extensions
            # with the installed Python, independent of the developer environment.
            source = home / "swatch.png"
            source.write_bytes(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAWElEQVR4nGOUMQ39zzCAgGkgLR91wGgIjIYACLAQyiaP516m"
                "KJvJJuuOZkO8gIlhgAHTqAMYRqNggAHTqAMYRqNggAHTiHcA42i/gGE0EQ4wYBp1AMMAAwD96AaL1TujPwAAAABJRU5ErkJggg=="
            ))
            for mode in ("spline", "polygon", "exact"):
                output = home / mode
                metrics = json.loads(run(exe, "trace", source, "--out", output, "--mode", mode))
                check(metrics == json.loads((output / "metrics.json").read_bytes()), "trace metrics mismatch")
                check(metrics["mode"] == mode and metrics["paths"] > 0, "empty trace")
                check(b"<path" in (output / "trace.svg").read_bytes(), "SVG paths missing")
                check((output / "trace.png").read_bytes().startswith(b"\x89PNG"), "PNG missing")
                if mode == "exact":
                    check(metrics["exact_rgba"] == 1, "lossy exact trace")
            print("Trace OK | spline | polygon | exact", flush=True)
            python = exe.parent / ("python.exe" if os.name == "nt" else "python")
            check(python.is_file(), "installed notebook interpreter missing")
            notebook_smoke = """
import json
from bemtevi.core.notebook import Notebook
metadata = {"ok": True, "width": 64, "height": 48, "elements": []}
commands = []
def call(lines):
    commands.extend(lines)
    return metadata
notebook = Notebook()
try:
    first = notebook.run('state.n=7; click(12,13); yield refresh(); return state.n;',
                         call=call, observe=lambda:metadata, stop=lambda:False)
    second = notebook.run('return state.n;', call=call, observe=lambda:metadata, stop=lambda:False)
    assert first['status']=='completed' and first['value']==7 and first['refreshes']==1
    assert second['status']=='completed' and second['value']==7 and commands==['click 12 13']
    print(json.dumps({'notebook': 'ok', 'actions': len(commands), 'value': second['value']}))
finally:
    notebook.close()
"""
            notebook_result = json.loads(run(python, "-I", "-B", "-c", notebook_smoke))
            check(notebook_result == {"notebook": "ok", "actions": 1, "value": 7}, "notebook worker failed")
            print("Notebook OK | isolated worker | action | refresh | persistent state", flush=True)
            snippet = json.loads(run(exe, "setup", "mcp"))
            check(snippet["mcpServers"]["bemtevi"]["args"][-1] == "mcp", "MCP config missing")
            run(exe, "choose", "planner", "--set", "codex:gpt-6.1-terra")
            check(run(exe, "config", "get", "popup.engine").strip('"') == "codex", "Codex choice missing")
            run(exe, "demo")
            run(exe, "setup", "hermes", "--write")
            plugin = profile / "plugins" / "bemtevi"
            check((profile / "skills/desktop/bemtevi/SKILL.md").stat().st_size > 100, "skill missing")
            for asset in ("dashboard/manifest.json", "desktop/plugin.js", "plugin.yaml"):
                check((plugin / asset).is_file(), f"plugin missing {asset}")
            if hermes:
                result = json.loads(run("hermes", "plugins", "validate", str(plugin), "--json"))
                check(result["ok"], "Hermes rejected the plugin")
            spec = importlib.util.spec_from_file_location("installed_hermes_plugin", plugin / "__init__.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if (exe.parent / "bemtevi-runtime.txt").is_file():
                os.environ.pop("BEMTEVI_BIN")
                os.environ.pop("BEMTEVI_CLI", None)
                check(Path(mod._find_bemtevi()).samefile(exe), "Hermes did not resolve the installed launcher")
            registered = {}

            def register_tool(**fields):
                check(fields["name"] not in registered, "duplicate tool")
                registered[fields["name"]] = fields

            commands = []
            mod.register(SimpleNamespace(register_tool=register_tool,
                                         register_command=lambda name, **fields: commands.append(name)))
            check(not commands, "unexpected Hermes commands")
            check(len(registered) == 9, "unexpected Hermes tool count")
            act_schema = registered["bemtevi_act"]["schema"]["parameters"]
            check(act_schema["properties"]["program"]["type"] == "string" and
                  "commands" not in act_schema.get("required", []), "notebook schema missing")
            bridge = mod._Bridge(fake=True)
            mod._BRIDGE = bridge
            try:
                def tool(name, **kwargs):
                    return registered[f"bemtevi_{name}"]["handler"](kwargs)

                start = time.perf_counter()
                bridge.ensure()
                initialized = time.perf_counter()
                child = bridge._proc
                obs = tool("observe", rebind=True)
                observed = time.perf_counter()
                check(child is not None and bridge._proc is child, "first observation replaced the MCP process")
                check(isinstance(obs, dict) and obs.get("_multimodal"), "no multimodal observation")
                print(f"Hermes startup | initialize={initialized - start:.3f}s | "
                      f"first observation={observed - initialized:.3f}s | same process", flush=True)
                check("Demo" in obs["text_summary"], "unexpected desktop")
                check(any(c.get("type") == "image_url" for c in obs["content"]), "image missing")
                server = bridge._proc
                raw = bridge.call_tool("bemtevi_observe", {"since": "start"})
                check(not raw.get("structuredContent"), "duplicate screenshot payload")
                snapshot = raw["content"][0]["text"].split("snapshot=")[1].split()[0]
                diff = bridge.call_tool("bemtevi_observe", {"since": snapshot})
                check(len(diff["content"]) == 1 and "Image unchanged" in diff["content"][0]["text"], "delta failed")
                capabilities = bridge._request("tools/list", {}, 10)
                remote = {t["name"]: t["inputSchema"] for t in capabilities["tools"]}
                for name, reg in registered.items():
                    params = reg["schema"]["parameters"]
                    check(set(params["properties"]) == set(remote[name]["properties"]), f"{name} schema mismatch")
                    check(set(params.get("required", [])) == set(remote[name].get("required", [])), name)
                check(json.loads(tool("set_mode", mode="guide"))["mode"] == "guide", "mode switch failed")
                result = tool("act", commands='callout 50 50 "Olá"\nclick #2\ntype "should not run"', include_image=False)
                check("DENIED" in result and "cancelado" in result, "guide failed to stop batch")
                with ThreadPoolExecutor(max_workers=3) as pool:
                    replies = list(pool.map(lambda _: tool("task_status"), range(6)))
                check(all(json.loads(r)["status"] == "none" for r in replies), "multiplexing failed")
                check(server is bridge._proc, "unexpected restart")
                try:
                    bridge.call_tool("bemtevi_act", {"commands": 'wait 10000\nsay "too late"'}, timeout_s=0.5)
                except TimeoutError:
                    pass
                else:
                    raise RuntimeError("expected a transport timeout")
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    runs = (home / "state").rglob("run.json")
                    if any('"status": "stopped"' in r.read_text("utf-8") for r in runs):
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError("timeout did not cancel the running batch")
                bridge.close()
                check(server.poll() is not None, "child did not stop")
                check(json.loads(tool("task_status"))["status"] == "none", "reconnect failed")
                check(bridge._proc is not server, "no new child")
            finally:
                bridge.close()
            if slow_start:
                # Delay only the reader in the verifier. The installed plugin,
                # launcher, MCP server and the real timeouts are unchanged.
                class SlowReader(mod._Bridge):
                    starts = 0

                    def _reader(self, proc):
                        self.starts += 1
                        time.sleep(31)
                        super()._reader(proc)

                slow = SlowReader(fake=True)
                try:
                    start = time.perf_counter()
                    with ThreadPoolExecutor(max_workers=3) as pool:
                        calls = [pool.submit(slow.call_tool, "bemtevi_task_status", {}) for _ in range(3)]
                        for future in calls:
                            result = future.result(timeout=110)
                            check(json.loads(result["content"][0]["text"])["status"] == "none", "slow start failed")
                    elapsed = time.perf_counter() - start
                    check(slow.starts == 1 and elapsed >= 31 and slow._ready, "duplicate or premature initialization")
                    print(f"Hermes delayed reader OK | {elapsed:.3f}s | 1 child | 3 callers", flush=True)
                finally:
                    slow.close()
    print(f"{version} OK | demo | Hermes x9 | MCP stdio | multimodal | guide | 6 concurrent | restart")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--hermes", action="store_true", help="also run the installed Hermes validator")
    parser.add_argument("--slow-start", action="store_true", help="delay the first MCP response for 31 seconds")
    args = parser.parse_args()
    verify(args.exe, hermes=args.hermes, slow_start=args.slow_start)
