"""Smoke test: talk MCP (JSON-RPC over stdio) to `bemtevi mcp` like OpenCode/Hermes/Claude Code do.

Usage: python scripts/smoke_mcp.py [--bemtevi path\to\bemtevi.exe]
Runs offline-safe calls: initialize, tools/list, bemtevi_observe (no image), bemtevi_set_mode guide,
bemtevi_act callout + click (guide must deny the click), bemtevi_task_status. Exits non-zero on failure.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time


class MCPClient:
    def __init__(self, cmd: list[str], env: dict[str, str]):
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True,
            encoding="utf-8", errors="replace", bufsize=1,
        )
        self._id = 0
        self._replies: dict[int, dict] = {}
        self._lock = threading.Lock()
        self._errors: list[str] = []
        self._t = threading.Thread(target=self._reader, daemon=True)
        self._t.start()

    def _reader(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if "id" in msg and ("result" in msg or "error" in msg):
                with self._lock:
                    self._replies[int(msg["id"])] = msg

    def request(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        with self._lock:
            self._id += 1
            rid = self._id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        t0 = time.time()
        while time.time() - t0 < timeout:
            with self._lock:
                if rid in self._replies:
                    return self._replies.pop(rid)
            if self.proc.poll() is not None:
                break
            time.sleep(0.02)
        raise TimeoutError(f"sem resposta MCP para {method} (id={rid})")

    def notify(self, method: str, params: dict | None = None) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()


def _texts(result: dict) -> list[str]:
    out = []
    for c in (result.get("content") or []):
        if isinstance(c, dict) and c.get("type") == "text":
            out.append(str(c.get("text", "")))
    return out


def main() -> int:
    exe = sys.argv[sys.argv.index("--bemtevi") + 1] if "--bemtevi" in sys.argv else "bemtevi"
    exe = os.path.expanduser(exe)
    env = dict(os.environ)
    env["BEMTEVI_NO_AUTOSTART"] = "1"
    env["BEMTEVI_NO_POPUP"] = "1"
    env["BEMTEVI_NO_VOICE"] = "1"
    env.setdefault("BEMTEVI_NATIVE", "auto")
    client = MCPClient([exe, "mcp"], env)
    failures: list[str] = []
    try:
        init = client.request("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "bemtevi-smoke", "version": "1.0"},
        })
        info = init.get("result", {}).get("serverInfo", {})
        print(f"initialize: ok server={info.get('name')} v{info.get('version')} protocol={init.get('result', {}).get('protocolVersion')}")
        client.notify("notifications/initialized", {})
        tools = client.request("tools/list", {})
        names = [t["name"] for t in tools.get("result", {}).get("tools", [])]
        print(f"tools/list: {len(names)} tools -> {', '.join(names)}")
        for required in ("bemtevi_observe", "bemtevi_act", "bemtevi_run_task", "bemtevi_task_status", "bemtevi_stop", "bemtevi_set_mode", "bemtevi_popup", "bemtevi_app"):
            if required not in names:
                failures.append(f"tool ausente: {required}")

        t0 = time.time()
        obs = client.request("tools/call", {"name": "bemtevi_observe", "arguments": {"include_image": False}})
        obs_text = "\n".join(_texts(obs.get("result", {})))
        ms = int((time.time() - t0) * 1000)
        ok_obs = "image:" in obs_text and "foreground:" in obs_text and "elements" in obs_text
        print(f"bemtevi_observe: {'ok' if ok_obs else 'FALHOU'} em {ms} ms; primeiras linhas:")
        for ln in obs_text.splitlines()[:4]:
            print("   ", ln[:110])
        if not ok_obs or obs.get("result", {}).get("isError"):
            failures.append(f"observe falhou: {obs_text[:200]}")

        mode = client.request("tools/call", {"name": "bemtevi_set_mode", "arguments": {"mode": "guide"}})
        print("bemtevi_set_mode guide:", " | ".join(_texts(mode.get("result", {})))[:100])
        act = client.request("tools/call", {
            "name": "bemtevi_act",
            "arguments": {"commands": 'callout 420 300 "smoke MCP v0.9"\nclick 420 300', "include_image": False},
        })
        act_text = "\n".join(_texts(act.get("result", {})))
        lines = [ln for ln in act_text.splitlines() if ln.startswith("- ")]
        print("bemtevi_act (guide):")
        for ln in lines[:4]:
            print("   ", ln[:120])
        allowed_callout = any("callout" in ln and "ok" in ln for ln in lines)
        denied_click = any("click" in ln and "denied" in ln.lower() for ln in lines)
        if not (allowed_callout and denied_click):
            failures.append(f"guide gate inesperado: {act_text[:300]}")
        print(f"guide gate: callout={'ok' if allowed_callout else 'FALHOU'} click_denied={'ok' if denied_click else 'FALHOU'}")

        st = client.request("tools/call", {"name": "bemtevi_task_status", "arguments": {}})
        st_text = " | ".join(_texts(st.get("result", {})))
        print("bemtevi_task_status:", st_text[:120])
        if st.get("result", {}).get("isError"):
            failures.append(f"task_status erro: {st_text[:160]}")
        client.request("tools/call", {"name": "bemtevi_set_mode", "arguments": {"mode": "review"}})
    except Exception as exc:
        failures.append(f"{type(exc).__name__}: {exc}")
    finally:
        client.close()
    if failures:
        print("FALHAS:")
        for f in failures:
            print(" -", f)
        return 1
    print("SMOKE MCP: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
