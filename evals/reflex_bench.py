#!/usr/bin/env python
"""Reflex Bench — local, reproducible A/B benchmark for bemtevi's computer-use reflexes.

OpenAI measured Skydive's speed with two metrics (OSWorld 2.1, Dec 2026):
  1. action response time — how fast the model sees new screen information and clicks;
  2. time per completed task (with similar accuracy).
OSWorld 2.1 / WindowsAgentArena need VM images or Azure and are not runnable from a single
desktop, so this bench uses the same concepts on deterministic local tasks in a real browser
window (local HTML app on a separate monitor) driven by the real OpenCode engine + model.

Profiles (same model, same tasks, fresh session per run):
  before : v0.20.2 behaviour — old bemtevi mode prompt + old OpenCode plugin, default model
           reasoning effort, no context slimming, old observe hint (fixtures/).
  after  : v0.21.0 defaults — current prompt + plugin, `--variant low`, context slimming,
           current observe hint.
  dive   : bemtevi's embedded Dive loop (`python -m bemtevi run ... --json`), measured
           from its run journal events plus the local app server's verified completion.

Measured per run: task success (graded by the local app server), time to verified completion,
steps, tool calls, action-response latency (prev tool result end -> next action start),
TTFT, reasoning time, tool time, tokens and end-of-run context size (from OpenCode's SQLite DB;
for `dive`, from the run journal — see notes for approximations).
A small component microbench (caption autofit vs legacy truncation on a ~3.7k-char answer)
runs too, unless --no-micro.

Usage:
  uv run python evals/reflex_bench.py --profiles before,after --trials 1 \\
      --out docs/benchmarks/2026-12-22-reflex-v0.21.0.json
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# ---------------------------------------------------------------------------
# Tasks (deterministic local browser app, graded by the local server)
# ---------------------------------------------------------------------------

TASKS: dict[str, dict[str, Any]] = {
    "seq": {
        "title": "Ordem crescente",
        "goal": (
            'Na janela "Reflex Bench" aberta, clique nos botões de número em ordem crescente '
            "(do menor para o maior) e depois clique em CONCLUIR."
        ),
        "values": [42, 7, 19, 3, 28, 11, 35, 15],
    },
    "form": {
        "title": "Formulário",
        "goal": (
            'Na janela "Reflex Bench" aberta, preencha o formulário exatamente assim: '
            "Nome = Bemtevi, Código = 4821, Cidade = Curitiba. Depois clique em ENVIAR."
        ),
        "expected": {"nome": "Bemtevi", "codigo": "4821", "cidade": "Curitiba"},
    },
    "pick": {
        "title": "Marque as frutas",
        "goal": (
            'Na janela "Reflex Bench" aberta, marque todos os botões que são frutas '
            "(e só as frutas) e depois clique em CONFIRMAR."
        ),
        "items": [
            "Maçã", "Cenoura", "Uva", "Batata",
            "Banana", "Brócolis", "Laranja", "Alface",
            "Abacaxi", "Cebola", "Manga", "Pera",
        ],
        "fruits": ["Maçã", "Banana", "Uva", "Laranja", "Abacaxi", "Manga", "Pera"],
    },
}

BASE_CSS = """
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font-family: 'Segoe UI', Arial, sans-serif; background: #eef2f8; color: #0f172a; }
.wrap { width: 1160px; margin: 24px auto; background: #ffffff; border: 3px solid #94a3b8;
        border-radius: 24px; padding: 26px 38px 30px; }
h1 { font-size: 40px; line-height: 1.1; margin: 0 0 12px; color: #0f172a; }
.inst { font-size: 29px; line-height: 1.3; margin: 0 0 22px; color: #1e293b; font-weight: 700; }
.grid4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
.btn { font-family: inherit; font-size: 31px; font-weight: 800; padding: 18px 8px; min-height: 86px;
       border-radius: 16px; border: 3px solid #1e293b; background: #ffffff; color: #0f172a; cursor: pointer; }
.btn.picked { background: #86efac; border-color: #166534; color: #052e16; }
.btn.selected { background: #93c5fd; border-color: #1d4ed8; color: #0b1e4d; }
.action { margin-top: 22px; width: 100%; font-family: inherit; font-size: 34px; font-weight: 900;
          padding: 20px; border-radius: 18px; border: 3px solid #0f172a; background: #fde68a; cursor: pointer; }
.action.ready { background: #facc15; }
.action:disabled { opacity: 0.45; cursor: default; }
.msg { margin-top: 14px; min-height: 38px; font-size: 28px; font-weight: 800; color: #b91c1c; }
.msg.done { color: #166534; }
.field { display: flex; align-items: center; gap: 18px; margin: 20px 0; font-size: 30px; font-weight: 800; }
.field label { width: 200px; }
.field input { flex: 1; font-family: inherit; font-size: 32px; padding: 14px 18px; border: 3px solid #1e293b;
               border-radius: 14px; color: #0f172a; background: #ffffff; }
.sub { font-size: 20px; color: #475569; margin: -4px 0 12px; }
"""

COMMON_JS = """
function post(payload) {
  payload.run = RUN;
  var x = new XMLHttpRequest();
  x.open("POST", "/api/event", false);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify(payload));
  try { return JSON.parse(x.responseText || "{}"); } catch (e) { return {}; }
}
function getState() {
  var x = new XMLHttpRequest();
  x.open("GET", "/api/state?run=" + encodeURIComponent(RUN), false);
  x.send();
  try { return JSON.parse(x.responseText || "{}"); } catch (e) { return {}; }
}
function announceReady() {
  post({type: "ready"});
}
if (document.readyState === "complete") { announceReady(); }
else { window.addEventListener("load", announceReady); }
"""


def bench_title(task_id: str) -> str:
    return f"Reflex Bench — {TASKS[task_id]['title']}"


def render_page(task_id: str, run_id: str, nonce: str) -> str:
    task = TASKS[task_id]
    title = bench_title(task_id)
    if task_id == "seq":
        buttons = "\n".join(
            f'<button class="btn" data-v="{v}">{v}</button>' for v in task["values"]
        )
        body = f"""
<div class="wrap">
  <h1>Ordem crescente</h1>
  <p class="inst">Clique nos botões em ordem crescente de valor (do menor para o maior) e depois clique em CONCLUIR.</p>
  <div class="grid4" id="grid">{buttons}</div>
  <button class="action" id="finish" disabled>CONCLUIR</button>
  <div class="msg" id="msg"></div>
</div>
<script>
var RUN = {json.dumps(run_id)};
{COMMON_JS}
var finish = document.getElementById("finish");
var msg = document.getElementById("msg");
function render(st, wrong) {{
  var picked = st.picked || [];
  document.querySelectorAll(".btn").forEach(function(b) {{
    var v = Number(b.dataset.v);
    if (picked.indexOf(v) >= 0) {{ b.classList.add("picked"); b.disabled = true; b.textContent = "✓ " + v; }}
  }});
  if (st.all_done) {{ finish.disabled = false; finish.classList.add("ready"); }}
  if (st.done && st.success) {{
    msg.textContent = "Concluído!"; msg.className = "msg done"; finish.disabled = true;
  }} else if (wrong) {{
    msg.textContent = "Ordem errada: " + wrong + " não é o próximo. Tente de novo."; msg.className = "msg";
  }} else {{
    msg.textContent = ""; msg.className = "msg";
  }}
}}
document.querySelectorAll(".btn").forEach(function(b) {{
  b.onclick = function() {{
    var v = Number(b.dataset.v);
    var st = post({{type: "click", value: v}});
    render(st, st.wrong);
  }};
}});
finish.onclick = function() {{ render(post({{type: "done"}}), null); }};
render(getState(), null);
</script>"""
    elif task_id == "pick":
        buttons = "\n".join(
            f'<button class="btn" data-item="{it}">{it}</button>' for it in task["items"]
        )
        body = f"""
<div class="wrap">
  <h1>Marque as frutas</h1>
  <p class="inst">Marque TODAS as frutas (e só as frutas) e depois clique em CONFIRMAR.</p>
  <div class="grid4" id="grid">{buttons}</div>
  <button class="action ready" id="confirm">CONFIRMAR</button>
  <div class="msg" id="msg"></div>
</div>
<script>
var RUN = {json.dumps(run_id)};
{COMMON_JS}
var msg = document.getElementById("msg");
function render(st, justConfirmed) {{
  var selected = st.selected || [];
  document.querySelectorAll(".btn").forEach(function(b) {{
    if (selected.indexOf(b.dataset.item) >= 0) {{ b.classList.add("selected"); }} else {{ b.classList.remove("selected"); }}
  }});
  if (st.done && st.success) {{
    msg.textContent = "Concluído!"; msg.className = "msg done";
  }} else if (justConfirmed) {{
    msg.textContent = "Ainda não está certo. Revise as frutas marcadas e clique em CONFIRMAR de novo."; msg.className = "msg";
  }} else {{
    msg.textContent = ""; msg.className = "msg";
  }}
}}
document.querySelectorAll(".btn").forEach(function(b) {{
  b.onclick = function() {{ render(post({{type: "toggle", item: b.dataset.item}}), false); }};
}});
document.getElementById("confirm").onclick = function() {{ render(post({{type: "confirm"}}), true); }};
render(getState(), false);
</script>"""
    else:
        body = f"""
<div class="wrap">
  <h1>Formulário</h1>
  <p class="inst">Preencha os três campos exatamente assim e depois clique em ENVIAR.</p>
  <p class="sub">Nome: Bemtevi &nbsp;·&nbsp; Código: 4821 &nbsp;·&nbsp; Cidade: Curitiba</p>
  <div class="field"><label for="nome">Nome:</label><input id="nome" autocomplete="off" aria-label="Nome"></div>
  <div class="field"><label for="codigo">Código:</label><input id="codigo" autocomplete="off" aria-label="Código"></div>
  <div class="field"><label for="cidade">Cidade:</label><input id="cidade" autocomplete="off" aria-label="Cidade"></div>
  <button class="action ready" id="send">ENVIAR</button>
  <div class="msg" id="msg"></div>
</div>
<script>
var RUN = {json.dumps(run_id)};
{COMMON_JS}
var msg = document.getElementById("msg");
document.addEventListener("keydown", function(e) {{ if (e.key === "Enter") e.preventDefault(); }});
document.getElementById("send").onclick = function() {{
  var st = post({{
    type: "submit",
    nome: document.getElementById("nome").value,
    codigo: document.getElementById("codigo").value,
    cidade: document.getElementById("cidade").value
  }});
  if (st.done && st.success) {{ msg.textContent = "Concluído!"; msg.className = "msg done"; }}
  else {{ msg.textContent = "Valores incorretos. Confira os três campos e clique em ENVIAR de novo."; msg.className = "msg"; }}
}};
var st = getState();
if (st.done && st.success) {{ msg.textContent = "Concluído!"; msg.className = "msg done"; }}
</script>"""
    return (
        "<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        f"<title>{title}</title><style>{BASE_CSS}</style></head><body data-nonce=\"{nonce}\">{body}</body></html>"
    )


class BenchState:
    """Thread-safe per-run state on the local benchmark server."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.runs: dict[str, dict[str, Any]] = {}

    def new_run(self, task_id: str, meta: dict[str, Any] | None = None) -> str:
        rid = uuid.uuid4().hex[:12]
        with self._lock:
            self.runs[rid] = {
                "task": task_id, "events": [], "done": False, "done_at": None, "success": False,
                "ready": False, "ready_at": None,
                "idx": 0, "picked": [], "selected": [], "mistakes": 0, "attempts": 0, "meta": meta or {},
            }
        return rid

    def is_ready(self, rid: str) -> bool:
        with self._lock:
            r = self.runs.get(rid)
            return bool(r and r.get("ready"))

    def snapshot(self, rid: str) -> dict[str, Any]:
        with self._lock:
            r = self.runs.get(rid)
            if not r:
                return {}
            out = {k: v for k, v in r.items() if k not in ("events", "meta")}
            out["events"] = len(r["events"])
            return out

    def apply(self, rid: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            r = self.runs.get(rid)
            if not r:
                return {"error": "run desconhecido"}
            typ = str(payload.get("type") or "")
            now = time.time() * 1000.0
            r["events"].append({"t": now, "type": typ, "data": {k: v for k, v in payload.items() if k not in ("run", "type")}})
            task_id = r["task"]
            wrong = None
            just_confirmed = False
            if typ == "ready":
                if not r.get("ready_at"):
                    r["ready_at"] = now
                r["ready"] = True
            elif task_id == "seq" and not r["done"]:
                values = TASKS["seq"]["values"]
                expected = sorted(values)
                if typ == "click":
                    try:
                        v = int(payload.get("value"))
                    except Exception:
                        v = None
                    if r["idx"] < len(expected) and v == expected[r["idx"]]:
                        r["picked"].append(v)
                        r["idx"] += 1
                    else:
                        r["mistakes"] += 1
                        wrong = v
                elif typ == "done":
                    if r["idx"] >= len(expected):
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
            elif task_id == "pick" and not r["done"]:
                items = TASKS["pick"]["items"]
                fruits = TASKS["pick"]["fruits"]
                if typ == "toggle":
                    item = str(payload.get("item") or "")
                    if item in items:
                        if item in r["selected"]:
                            r["selected"].remove(item)
                        else:
                            r["selected"].append(item)
                elif typ == "confirm":
                    just_confirmed = True
                    r["attempts"] += 1
                    if set(r["selected"]) == set(fruits):
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
                    else:
                        r["mistakes"] += 1
            elif task_id == "form" and not r["done"]:
                if typ == "submit":
                    r["attempts"] += 1
                    exp = TASKS["form"]["expected"]
                    vals = {k: str(payload.get(k) or "").strip() for k in exp}
                    if vals == exp:
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
                    else:
                        r["mistakes"] += 1
            return {
                "done": r["done"], "success": r["success"], "picked": list(r["picked"]),
                "selected": list(r["selected"]), "all_done": r["idx"] >= len(TASKS["seq"]["values"]) if task_id == "seq" else False,
                "wrong": wrong, "just_confirmed": just_confirmed, "ready": bool(r.get("ready")),
            }


class BenchServer:
    def __init__(self) -> None:
        self.state = BenchState()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:  # keep stdout clean
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path.startswith("/task/"):
                    task_id = parsed.path[len("/task/"):].strip("/")
                    qs = urllib.parse.parse_qs(parsed.query)
                    rid = (qs.get("run") or [""])[0]
                    if task_id not in TASKS or rid not in outer.state.runs:
                        self._send(404, b"not found", "text/plain")
                        return
                    nonce = uuid.uuid4().hex[:8]
                    html = render_page(task_id, rid, nonce).encode("utf-8")
                    self._send(200, html, "text/html; charset=utf-8")
                    return
                if parsed.path == "/api/state":
                    qs = urllib.parse.parse_qs(parsed.query)
                    rid = (qs.get("run") or [""])[0]
                    snap = outer.state.snapshot(rid)
                    self._send(200, json.dumps(snap, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                    return
                if parsed.path == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                    return
                self._send(404, b"not found", "text/plain")

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/api/event":
                    self._send(404, b"not found", "text/plain")
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    payload = json.loads(self.rfile.read(n).decode("utf-8"))
                except Exception:
                    self._send(400, b"bad json", "text/plain")
                    return
                res = outer.state.apply(str(payload.get("run") or ""), payload)
                self._send(200, json.dumps(res, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="reflex-bench-http", daemon=True)
        self.thread.start()

    def url(self, task_id: str, rid: str) -> str:
        return f"http://127.0.0.1:{self.port}/task/{task_id}?run={rid}"

    def wait_ready(self, run_id: str, timeout_s: float = 10.0, poll_s: float = 0.05) -> bool:
        """Wait until the page's load handshake reached the in-memory state (no HTTP polling)."""
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        step = max(0.005, float(poll_s))
        while True:
            if self.state.is_ready(run_id):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(step, remaining))

    def close(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Browser window (local app on a separate monitor when available)
# ---------------------------------------------------------------------------

def find_browser() -> str | None:
    candidates = [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    for name in ("brave", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def pick_bench_monitor() -> dict[str, Any]:
    from bemtevi.core.screen import list_monitors

    mons = list_monitors() or [{"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}]
    for m in mons:
        if not m.get("is_primary"):
            return m
    return mons[0]


WINDOW_LOST_GRACE_S = 1.0
WINDOW_WATCH_POLL_S = 0.25
PAGE_READY_TIMEOUT_S = 10.0
PAGE_READY_POLL_S = 0.05


def window_title_matches(title: Any, expected_title: str) -> bool:
    expected = str(expected_title or "").strip()
    if not expected:
        return False
    return str(title or "").strip() == expected


def _window_pid_of(hwnd: int, pid_of: Any = None) -> int:
    try:
        if pid_of is not None:
            return int(pid_of(hwnd) or 0)
        from bemtevi.core import windows

        return int(windows.window_pid(hwnd) or 0)
    except Exception:
        return 0


def find_bench_hwnd(
    windows_list: Any,
    expected_title: str,
    *,
    tree_pids: Any = (),
    root_pid: int = 0,
    pid_of: Any = None,
    require_tree: bool = False,
) -> int:
    """First window with the exact expected title; when possible, owned by our browser process tree."""
    expected = str(expected_title or "").strip()
    if not expected:
        return 0
    tree = {int(p) for p in (tree_pids or ()) if p}
    if root_pid:
        tree.add(int(root_pid))
    for w in windows_list or []:
        if not window_title_matches(getattr(w, "title", ""), expected):
            continue
        hwnd = int(getattr(w, "hwnd", 0) or 0)
        if hwnd <= 0:
            continue
        pid = _window_pid_of(hwnd, pid_of)
        if pid <= 0:
            continue
        if require_tree and pid not in tree:
            continue
        return hwnd
    return 0


def window_visible(windows_list: Any, hwnd: int) -> bool:
    target = int(hwnd or 0)
    if not target:
        return False
    for w in windows_list or []:
        try:
            if int(getattr(w, "hwnd", 0) or 0) == target:
                return True
        except Exception:
            continue
    return False


def bench_window_alive(
    windows_list: Any,
    hwnd: int,
    expected_title: str,
    *,
    tree_pids: Any = (),
    root_pid: int = 0,
    pid_of: Any = None,
) -> int:
    """Live hwnd of the bench window (0 if gone). Original hwnd wins; same-title/tree window is grace."""
    target = int(hwnd or 0)
    ws = list(windows_list or [])
    if target and window_visible(ws, target):
        return target
    if not expected_title:
        return 0
    return find_bench_hwnd(
        ws, expected_title, tree_pids=tree_pids, root_pid=root_pid, pid_of=pid_of, require_tree=True,
    )


def matching_bench_window_hwnds(
    windows_list: Any,
    expected_title: str,
    *,
    hwnd: int = 0,
    tree_pids: Any = (),
    root_pid: int = 0,
    pid_of: Any = None,
) -> list[tuple[int, int]]:
    """(hwnd, pid) pairs matching this bench run: exact title, current hwnd, or our process tree."""
    tree = {int(p) for p in (tree_pids or ()) if p}
    if root_pid:
        tree.add(int(root_pid))
    target = int(hwnd or 0)
    out: list[tuple[int, int]] = []
    seen: set[int] = set()
    for w in windows_list or []:
        h = int(getattr(w, "hwnd", 0) or 0)
        if h <= 0 or h in seen:
            continue
        pid = _window_pid_of(h, pid_of)
        title_ok = window_title_matches(getattr(w, "title", ""), expected_title)
        if (target and h == target) or title_ok or (pid > 0 and pid in tree):
            seen.add(h)
            out.append((h, pid))
    return out


class BenchWindow:
    """Owns the browser app window and its throwaway profile."""

    def __init__(
        self, browser: str, url: str, profile_dir: Path, monitor: dict[str, Any],
        expected_title: str | None = None,
    ) -> None:
        self.browser = browser
        self.url = url
        self.profile_dir = profile_dir
        self.monitor = monitor
        self.proc: subprocess.Popen | None = None
        self.hwnd = 0
        self.error = ""
        self.expected_title = str(expected_title or "").strip()
        if not self.expected_title:
            try:
                path = urllib.parse.urlparse(url).path
                if path.startswith("/task/"):
                    tid = path[len("/task/"):].strip("/")
                    if tid in TASKS:
                        self.expected_title = bench_title(tid)
            except Exception:
                pass
        self.width = min(1400, int(monitor["width"]) - 20)
        self.height = min(960, int(monitor["height"]) - 40)

    def _tree_pids(self) -> tuple[set[int], bool]:
        """PIDs in the launched browser process tree + whether enumeration was reliable."""
        if self.proc is None:
            return set(), False
        try:
            root = int(self.proc.pid)
        except Exception:
            return set(), False
        if root <= 0:
            return set(), False
        pids = {root}
        try:
            from bemtevi.core import proctree

            children = proctree._windows_children()
            if not children:
                return pids, False
            pids.update(int(p) for p in proctree.descendants_from_map(children, root) if p)
            return pids, True
        except Exception:
            return pids, False

    def _window_visible(self, windows_list: Any = None) -> bool:
        from bemtevi.core import windows

        if not self.hwnd:
            return False
        try:
            ws = windows_list if windows_list is not None else windows.list_windows(limit=60)
        except Exception:
            return False
        return window_visible(ws, self.hwnd)

    def _process_alive(self) -> bool:
        if self.proc is None:
            return False
        try:
            return self.proc.poll() is None
        except Exception:
            return False

    def is_foreground(self) -> bool:
        from bemtevi.core import windows

        if not self.hwnd:
            return False
        try:
            fg = windows.foreground_window()
        except Exception:
            return False
        if fg is None:
            return False
        try:
            return int(fg.hwnd) == int(self.hwnd)
        except Exception:
            return False

    def ensure_foreground(self, timeout_s: float = 2.0, *, poll_s: float = 0.15) -> bool:
        from bemtevi.core import windows

        if not self.hwnd:
            return False
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        while True:
            if self.is_foreground():
                return True
            if not self._window_visible():
                return False
            try:
                windows.bring_to_front(self.hwnd, wait_s=0.3)
            except Exception:
                pass
            if self.is_foreground():
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(max(0.01, float(poll_s)), remaining))

    def open(
        self, timeout_s: float = 20.0, *, poll_s: float = 0.25, settle_s: float = 0.45,
        focus_timeout_s: float = 3.0, focus_poll_s: float = 0.15,
    ) -> bool:
        from bemtevi.core import windows

        self.error = ""
        self.hwnd = 0
        if not self.expected_title:
            self.error = "título esperado da janela não definido"
            self.close()
            return False
        args = [
            self.browser,
            f"--app={self.url}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-notifications",
            "--hide-crash-restore-bubble",
            "--disable-features=Translate,TranslateUI,OptimizationHints,MediaRouter,InterestFeedContentSuggestions",
            f"--window-position={int(self.monitor['left'])},{int(self.monitor['top'])}",
            f"--window-size={self.width},{self.height}",
        ]
        try:
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            self.error = f"falha ao abrir navegador: {type(exc).__name__}: {exc}"
            self.close()
            return False
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        while True:
            if not self._process_alive():
                self.error = "navegador encerrou antes de abrir a janela"
                self.close()
                return False
            try:
                ws = windows.list_windows(limit=60)
            except Exception:
                ws = []
            pids, reliable = self._tree_pids()
            root = int(self.proc.pid) if self.proc is not None else 0
            hwnd = find_bench_hwnd(
                ws, self.expected_title, tree_pids=pids, root_pid=root,
                pid_of=getattr(windows, "window_pid", None), require_tree=reliable,
            )
            if hwnd:
                self.hwnd = int(hwnd)
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.error = "janela do benchmark não apareceu"
                self.close()
                return False
            time.sleep(min(max(0.005, float(poll_s)), remaining))
        if not self._process_alive():
            self.error = "navegador encerrou antes de abrir a janela"
            self.close()
            return False
        try:
            windows.bring_to_front(self.hwnd, wait_s=1.0)
        except Exception:
            pass
        # Wait until the window really owns the foreground (page painted, title visible).
        if not self.ensure_foreground(timeout_s=focus_timeout_s, poll_s=focus_poll_s):
            self.error = "janela do benchmark não ficou em primeiro plano"
            self.close()
            return False
        if settle_s > 0:
            time.sleep(float(settle_s))
        return True

    def close(
        self, *, settle_s: float = 0.4, window_wait_s: float = 2.5,
        profile_tries: int = 10, profile_retry_s: float = 0.25,
    ) -> None:
        from bemtevi.core import windows

        tree_pids, _reliable = self._tree_pids()
        root = int(self.proc.pid) if self.proc is not None else 0
        if root:
            tree_pids.add(root)
        has_target = self.proc is not None or bool(self.hwnd)

        def _matching() -> list[tuple[int, int]]:
            try:
                ws = windows.list_windows(limit=60)
            except Exception:
                ws = []
            return matching_bench_window_hwnds(
                ws, self.expected_title, hwnd=self.hwnd, tree_pids=tree_pids, root_pid=root,
                pid_of=getattr(windows, "window_pid", None),
            )

        try:
            import win32con
            import win32gui
        except Exception:
            win32con = win32gui = None  # type: ignore[assignment]

        if has_target:
            # Ask only the matching bench windows to close gracefully.
            for hwnd, _pid in _matching():
                try:
                    if win32gui is not None:
                        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                except Exception:
                    pass
            if settle_s > 0:
                time.sleep(min(float(settle_s), 1.0))

        try:
            from bemtevi.core.proctree import kill_tree
        except Exception:
            kill_tree = None  # type: ignore[assignment]
        if kill_tree is not None:
            if root:
                try:
                    kill_tree(root)
                except Exception:
                    pass
            for pid in sorted(tree_pids - {root}, reverse=True):
                if pid and pid != os.getpid():
                    try:
                        kill_tree(pid)
                    except Exception:
                        pass
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    pass

        # Bounded wait for matching windows to disappear; never touch unrelated browser windows.
        deadline = time.monotonic() + max(0.0, float(window_wait_s))
        while has_target:
            left = _matching()
            if not left:
                break
            for hwnd, pid in left:
                try:
                    if win32gui is not None:
                        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                except Exception:
                    pass
                if kill_tree is not None and pid and pid in tree_pids:
                    try:
                        kill_tree(pid)
                    except Exception:
                        pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.15, remaining))

        tries = max(1, int(profile_tries))
        for i in range(tries):
            try:
                if self.profile_dir.exists():
                    shutil.rmtree(self.profile_dir, ignore_errors=True)
                if not self.profile_dir.exists():
                    break
            except Exception:
                pass
            if i < tries - 1 and profile_retry_s > 0:
                time.sleep(float(profile_retry_s))


# ---------------------------------------------------------------------------
# Engine profiles and run
# ---------------------------------------------------------------------------

def _baseline_prompt(goal: str) -> str:
    prefix = " ".join((FIXTURES / "v0.20.2_mode_prefix.txt").read_text(encoding="utf-8").split())
    request = " ".join(str(goal or "").split())
    return prefix + " Pedido do usuário: " + request


FAST_PLANNER = "opencode-go:deepseek-v4.1-flash-fast"


def prepare_profile(profile: str, root: Path, planner_spec: str) -> dict[str, Any]:
    from bemtevi.config import Config
    from bemtevi.engines import opencode_engine_base, prepare_opencode_engine

    spec = FAST_PLANNER if profile == "fast" else planner_spec
    prof_root = root / f"config-{profile}"
    prof_root.mkdir(parents=True, exist_ok=True)
    real_oc = opencode_engine_base() / "opencode"  # warm engine dir: has node_modules installed by setup
    old_xdg = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = str(prof_root)
    try:
        cfg = Config({"popup": {"opencode_variant": "" if profile == "before" else "low"}})
        env_map = prepare_opencode_engine(cfg, planner=spec)
    finally:
        if old_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = old_xdg
    engine_base = Path(env_map["XDG_CONFIG_HOME"])
    dst_oc = engine_base / "opencode"
    # Reuse the already-installed OpenCode plugin dependencies so runs don't pay a cold npm install
    # (15 s) on every benchmark profile; otherwise first-action timing measures package installs.
    for name in ("package.json", "package-lock.json"):
        src = real_oc / name
        if src.is_file() and not (dst_oc / name).exists():
            shutil.copy2(src, dst_oc / name)
    if (real_oc / "node_modules").is_dir() and not (dst_oc / "node_modules").exists():
        try:
            shutil.copytree(real_oc / "node_modules", dst_oc / "node_modules", symlinks=True)
        except Exception:
            pass
    plug = dst_oc / "plugins" / "bemtevi"
    if profile == "before":
        # True v0.20.2 plugin: old tool descriptions, no context-slimming hook.
        shutil.copyfile(FIXTURES / "v0.20.2_opencode_index.js", plug / "index.js")
        try:
            (plug / "context.js").unlink()
        except FileNotFoundError:
            pass
    return {
        "engine_base": str(engine_base),
        "model": _engine_model_label(engine_base),
        "cfg_variant": "low" if profile in ("after", "fast") else "",
        "planner_spec": spec,
        "preobserve": profile in ("after", "fast"),
    }


def _engine_model_label(engine_base: Path) -> str:
    try:
        conf = json.loads((engine_base / "opencode" / "opencode.json").read_text(encoding="utf-8"))
        return str(conf.get("model") or "")
    except Exception:
        return ""


def build_engine_cmd(
    opencode_exe: str, profile: str, prompt: str, workdir: Path, files: list[str] | None = None
) -> list[str]:
    from bemtevi.engines import build_opencode_command

    variant = "low" if profile in ("after", "fast") else None
    return build_opencode_command(
        opencode_exe, prompt, cwd=str(workdir), pure=False, variant=variant, files=files or None,
    )


def build_engine_env(profile: str, engine_base: str) -> dict[str, str]:
    env = dict(os.environ)
    env["XDG_CONFIG_HOME"] = engine_base
    env["BEMTEVI_NO_AUTOSTART"] = "1"
    env["BEMTEVI_NO_POPUP"] = "1"
    env["BEMTEVI_NO_VOICE"] = "1"
    env["BEMTEVI_REMOTE_HUD"] = "0"
    if profile == "before":
        env["BEMTEVI_CONTEXT_SLIM"] = "0"
        env["BEMTEVI_LEGACY_HINTS"] = "1"
        env.pop("BEMTEVI_CONTEXT_KEEP_TOOLS", None)
        env.pop("BEMTEVI_CONTEXT_OLD_CHARS", None)
    else:
        env["BEMTEVI_CONTEXT_SLIM"] = "1"
        env["BEMTEVI_CONTEXT_KEEP_TOOLS"] = "2"
        env["BEMTEVI_CONTEXT_OLD_CHARS"] = "700"
        env.pop("BEMTEVI_LEGACY_HINTS", None)
    return env


def find_opencode_db() -> Path | None:
    cands = [
        Path.home() / ".local" / "share" / "opencode" / "opencode.db",
        Path(os.environ.get("LOCALAPPDATA", "")) / "opencode" / "opencode.db",
    ]
    for c in cands:
        try:
            if c.is_file():
                return c
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Dive profile (embedded bemtevi Dive loop, measured from its run journal)
# ---------------------------------------------------------------------------

VALID_PROFILES = ("before", "after", "fast", "dive")
DIVE_MAX_TURNS = 24
PROFILE_DESCRIPTIONS = {
    "before": "v0.20.2 behaviour: old mode prompt + old OpenCode plugin, model default effort, no context slimming, first bemtevi_observe turn",
    "after": "v0.23.0 defaults: current prompt + plugin, --variant low, context slimming (keep 2 tools, 700 chars), pre-observed screen attached at prompt (no first observe turn), current observe hint",
    "fast": "after + planner model opencode-go/deepseek-v4.1-flash-fast (fastest vision TTFT in the model matrix)",
    "dive": "bemtevi embedded Dive loop (python -m bemtevi run --json): embedded planner/executor, metrics from run journal + server completion",
}


def parse_profiles(raw: str) -> list[str]:
    return [p.strip() for p in str(raw or "").split(",") if p.strip() in VALID_PROFILES]


def prepare_profiles(profiles: list[str], root: Path, planner_spec: str) -> dict[str, dict[str, Any]]:
    """Prepare OpenCode engine profiles only; Dive uses the normal bemtevi config/API key."""
    return {p: prepare_profile(p, root, planner_spec) for p in profiles if p in ("before", "after", "fast")}


def build_dive_cmd(planner_spec: str, goal: str, *, python_exe: str | None = None) -> list[str]:
    cmd = [python_exe or sys.executable, "-m", "bemtevi", "run", str(goal)]
    if planner_spec:
        cmd += ["--model", str(planner_spec)]
    cmd += [
        "--max-turns", str(DIVE_MAX_TURNS),
        "--decider", "local",
        "--mode", "auto",
        "--yes",
        "--json",
        "--no-hud",
        "--no-hooks",
    ]
    return cmd


def build_dive_env() -> dict[str, str]:
    """Inherit the user's env/config (Dive needs the normal API key), plus bench isolation flags."""
    env = dict(os.environ)
    src = str(ROOT / "src")
    parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    if src not in parts:
        parts.insert(0, src)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["BEMTEVI_NO_AUTOSTART"] = "1"
    env["BEMTEVI_NO_POPUP"] = "1"
    env["BEMTEVI_NO_VOICE"] = "1"
    env["BEMTEVI_REMOTE_HUD"] = "0"
    return env


def parse_dive_output(stdout: str) -> dict[str, Any]:
    """Parse the JSON object printed by `bemtevi run --json`, tolerating log lines around it."""
    text = (stdout or "").strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    dec = json.JSONDecoder()
    fallback: dict[str, Any] = {}
    idx = len(text)
    while True:
        idx = text.rfind("{", 0, idx)
        if idx < 0:
            break
        try:
            obj, _end = dec.raw_decode(text[idx:])
        except Exception:
            continue
        if isinstance(obj, dict):
            if any(k in obj for k in ("run_dir", "status", "summary")):
                return obj
            if not fallback:
                fallback = obj
    return fallback


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _dive_token_fields(usage: Any) -> tuple[dict[str, int], int]:
    """Map OpenAI-style or OpenCode-style usage dicts to bench token keys + context size."""
    zeros = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    if not isinstance(usage, dict) or not usage:
        return zeros, 0
    openai_style = any(
        k in usage for k in (
            "prompt_tokens", "completion_tokens", "input_tokens", "output_tokens",
            "prompt_tokens_details", "completion_tokens_details",
        )
    )
    if openai_style:
        prompt = _as_int(usage.get("prompt_tokens") if usage.get("prompt_tokens") is not None else usage.get("input_tokens"))
        completion = _as_int(usage.get("completion_tokens") if usage.get("completion_tokens") is not None else usage.get("output_tokens"))
        pdet = usage.get("prompt_tokens_details") or usage.get("input_tokens_details")
        pdet = pdet if isinstance(pdet, dict) else {}
        cdet = usage.get("completion_tokens_details") or usage.get("output_tokens_details")
        cdet = cdet if isinstance(cdet, dict) else {}
        tokens = {
            "input": prompt,
            "output": completion,
            "reasoning": _as_int(cdet.get("reasoning_tokens") if cdet.get("reasoning_tokens") is not None else usage.get("reasoning_tokens")),
            "cache_read": _as_int(pdet.get("cached_tokens") if pdet.get("cached_tokens") is not None else usage.get("cache_read_input_tokens")),
            "cache_write": _as_int(pdet.get("cache_creation_input_tokens") if pdet.get("cache_creation_input_tokens") is not None else usage.get("cache_write_input_tokens")),
        }
        # OpenAI-style prompt_tokens already includes cached input tokens.
        return tokens, prompt
    cache = usage.get("cache") if isinstance(usage.get("cache"), dict) else {}
    prompt = _as_int(usage.get("input"))
    tokens = {
        "input": prompt,
        "output": _as_int(usage.get("output")),
        "reasoning": _as_int(usage.get("reasoning")),
        "cache_read": _as_int(cache.get("read", usage.get("cache_read"))),
        "cache_write": _as_int(cache.get("write", usage.get("cache_write"))),
    }
    ctx = prompt + tokens["cache_read"] + tokens["cache_write"] if (tokens["cache_read"] or tokens["cache_write"]) else prompt
    return tokens, ctx


def dive_metrics(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Map Dive journal events onto the Reflex Bench metrics schema.

    Caveats: reasoning_ms is not logged separately (kept empty); action_response_ms uses each
    turn's first_action_ms as an approximation of new-screen -> first action (the first turn is
    reported as first_action_ms, not in action_response_ms), and tokens come from run_end usage
    when present, otherwise summed across planner_turn usage dicts.
    """
    evs = [e for e in (events or []) if isinstance(e, dict)]
    turns = [e for e in evs if e.get("type") == "planner_turn"]
    commands = [e for e in evs if e.get("type") == "command"]
    run_end = next((e for e in reversed(evs) if e.get("type") == "run_end"), {})
    out: dict[str, Any] = {
        "steps": len(turns),
        "tool_calls": len(commands),
        "action_response_ms": [],
        "ttft_ms": [],
        "reasoning_ms": [],
        "tool_ms": [],
        "step_gap_ms": [],
        "first_action_ms": None,
        "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0},
        "context_end_tokens": 0,
        "step_rows": [],
        "status": str(run_end.get("status") or ""),
        "summary": str(run_end.get("summary") or ""),
        "duration_ms": run_end.get("duration_ms"),
    }
    for i, t in enumerate(turns):
        row: dict[str, Any] = {"turn": t.get("turn", i + 1), "lines": t.get("lines")}
        ttft = _as_float(t.get("ttft_ms"))
        total = _as_float(t.get("total_ms"))
        first_action = _as_float(t.get("first_action_ms"))
        if ttft is not None:
            row["ttft_ms"] = round(ttft, 1)
            out["ttft_ms"].append(row["ttft_ms"])
        if total is not None:
            row["total_ms"] = round(total, 1)
        if first_action is not None:
            val = round(first_action, 1)
            if i == 0:
                out["first_action_ms"] = val
                row["first_action_ms"] = val
            else:
                out["action_response_ms"].append(val)
                row["action_response_ms"] = val
        out["step_rows"].append(row)
    for c in commands:
        action = c.get("action") if isinstance(c.get("action"), dict) else {}
        ms = _as_float(action.get("ms"))
        if ms is not None:
            out["tool_ms"].append(round(ms, 1))
    usage = run_end.get("usage")
    if isinstance(usage, dict) and usage:
        out["tokens"], out["context_end_tokens"] = _dive_token_fields(usage)
    else:
        for t in turns:
            u = t.get("usage")
            if not isinstance(u, dict) or not u:
                continue
            mapped, ctx = _dive_token_fields(u)
            for k in out["tokens"]:
                out["tokens"][k] += mapped[k]
            if ctx:
                out["context_end_tokens"] = ctx
    return out


def _pct(values: list[float], q: float) -> float | None:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return round(vals[0], 1)
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(len(vals) - 1, lo + 1)
    frac = pos - lo
    return round(vals[lo] * (1 - frac) + vals[hi] * frac, 1)


def _stat_block(values: list[float]) -> dict[str, Any]:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"n": 0, "p50": None, "mean": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "p50": _pct(vals, 0.5),
        "mean": round(statistics.fmean(vals), 1),
        "min": round(min(vals), 1),
        "max": round(max(vals), 1),
    }


def session_metrics(db_path: Path | None, session_id: str | None, workdir: str, launch_ms: float | None = None) -> dict[str, Any]:
    """Timing/token metrics from OpenCode's SQLite session store (read-only)."""
    out: dict[str, Any] = {
        "session_id": session_id or "",
        "steps": 0,
        "tool_calls": 0,
        "action_response_ms": [],
        "ttft_ms": [],
        "reasoning_ms": [],
        "tool_ms": [],
        "step_gap_ms": [],
        "first_action_ms": None,
        "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0},
        "context_end_tokens": 0,
        "step_rows": [],
    }
    if db_path is None or not db_path.exists():
        return out
    con = None
    try:
        con = sqlite3.connect(f"file:{str(db_path).replace(os.sep, '/')}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        sid = session_id
        if not sid:
            for wd in (workdir, str(Path(workdir)), workdir.replace("\\", "/")):
                rows = cur.execute(
                    "select id from session where directory=? order by time_created desc limit 1", (wd,)
                ).fetchall()
                if rows:
                    sid = str(rows[0]["id"])
                    break
            out["session_id"] = sid or ""
        if not sid:
            return out
        msgs = cur.execute(
            "select id, time_created, time_updated, data from message where session_id=? order by time_created",
            (sid,),
        ).fetchall()
        prev_tool_end: float | None = None
        for m in msgs:
            try:
                md = json.loads(m["data"])
            except Exception:
                continue
            if md.get("role") != "assistant":
                continue
            tok = md.get("tokens") or {}
            cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
            out["tokens"]["input"] += int(tok.get("input") or 0)
            out["tokens"]["output"] += int(tok.get("output") or 0)
            out["tokens"]["reasoning"] += int(tok.get("reasoning") or 0)
            out["tokens"]["cache_read"] += int(cache.get("read") or 0)
            out["tokens"]["cache_write"] += int(cache.get("write") or 0)
            ctx = int(tok.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
            if ctx:
                out["context_end_tokens"] = ctx

            parts = cur.execute(
                "select time_created, time_updated, data from part where message_id=? order by time_created",
                (m["id"],),
            ).fetchall()
            step_start: float | None = None
            reasoning_ms = 0.0
            tools: list[dict[str, Any]] = []
            for pr in parts:
                try:
                    pd = json.loads(pr["data"])
                except Exception:
                    continue
                pt = pd.get("type")
                if pt == "step-start":
                    step_start = float(pr["time_created"])
                elif pt == "reasoning" and pd.get("text"):
                    reasoning_ms += max(0.0, float(pr["time_updated"]) - float(pr["time_created"]))
                elif pt == "tool":
                    st = pd.get("state") or {}
                    tm = st.get("time") or {}
                    s, e = tm.get("start"), tm.get("end")
                    if s is not None and e is not None:
                        tools.append({
                            "tool": str(pd.get("tool") or "?"),
                            "start": float(s),
                            "end": float(e),
                            "status": str(st.get("status") or ""),
                        })
            if not tools:
                continue
            tools.sort(key=lambda t: t["start"])
            first_start = tools[0]["start"]
            last_end = max(t["end"] for t in tools)
            tool_ms = sum(max(0.0, t["end"] - t["start"]) for t in tools)
            step_start = step_start if step_start is not None else float(m["time_created"])
            row: dict[str, Any] = {
                "tools": [t["tool"] for t in tools],
                "tool_ms": round(tool_ms, 1),
                "reasoning_ms": round(reasoning_ms, 1),
                "step_start": step_start,
                "first_tool_start": first_start,
                "last_tool_end": last_end,
            }
            if prev_tool_end is not None:
                response = max(0.0, first_start - prev_tool_end)
                ttft = max(0.0, step_start - prev_tool_end)
                out["action_response_ms"].append(round(response, 1))
                out["ttft_ms"].append(round(ttft, 1))
                row["action_response_ms"] = round(response, 1)
                row["ttft_ms"] = round(ttft, 1)
            else:
                if launch_ms is not None:
                    out["first_action_ms"] = round(max(0.0, first_start - launch_ms), 1)
                    row["first_action_ms"] = out["first_action_ms"]
            out["reasoning_ms"].append(round(reasoning_ms, 1))
            out["tool_ms"].append(round(tool_ms, 1))
            out["steps"] += 1
            out["tool_calls"] += len(tools)
            out["step_rows"].append(row)
            prev_tool_end = last_end
        return out
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


def _extract_session_id(stdout: str) -> str:
    sid = ""
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        cand = ev.get("sessionID") or ev.get("sessionId")
        if not cand and isinstance(ev.get("properties"), dict):
            cand = ev["properties"].get("sessionID") or ev["properties"].get("sessionId")
        if not cand and isinstance(ev.get("part"), dict):
            cand = ev["part"].get("sessionID")
        if cand:
            sid = str(cand)
    return sid


def _engine_version(opencode_exe: str) -> str:
    if not opencode_exe:
        return ""
    try:
        r = subprocess.run([opencode_exe, "--version"], capture_output=True, text=True, timeout=15)
        return (r.stdout or r.stderr or "").strip().splitlines()[-1][:40]
    except Exception:
        return ""


def run_one(
    *, server: BenchServer, task_id: str, profile: str, trial: int, browser: str, monitor: dict[str, Any],
    root: Path, opencode_exe: str, planner_spec: str, profiles: dict[str, dict[str, Any]],
    db_path: Path | None, timeout_s: float,
) -> dict[str, Any]:
    from bemtevi.core.proctree import kill_tree

    rid = server.state.new_run(task_id, {"profile": profile, "trial": trial})
    key = f"{task_id}-{profile}-t{trial}"
    win_dir = root / "browser" / key
    workdir = root / "work" / key
    workdir.mkdir(parents=True, exist_ok=True)
    goal = TASKS[task_id]["goal"]
    is_dive = profile == "dive"
    env = build_dive_env() if is_dive else build_engine_env(profile, profiles[profile]["engine_base"])
    profile_info = profiles.get(profile) or {}
    use_preobs = (not is_dive) and bool(profile_info.get("preobserve", profile in ("after", "fast")))
    cmd: list[str] = []
    window = BenchWindow(
        browser, server.url(task_id, rid), win_dir, monitor, expected_title=bench_title(task_id),
    )
    result: dict[str, Any] = {
        "task": task_id, "profile": profile, "trial": trial, "success": False, "timed_out": False,
        "task_time_s": None, "engine_s": None, "steps": 0, "tool_calls": 0, "action_response_ms": [],
        "ttft_ms": [], "reasoning_ms": [], "tool_ms": [], "first_action_ms": None, "tokens": {},
        "context_end_tokens": 0, "error": "", "session_id": "",
        "page_ready": False, "window_foreground_at_start": False,
        "metrics_source": "", "dive_status": "", "dive_summary": "", "run_dir": "",
        "preobserve": False, "preobs_capture_ms": None,
    }
    if not window.open():
        result["error"] = "janela do benchmark não abriu"
        open_error = str(getattr(window, "error", "") or "")
        if open_error:
            result["open_error"] = open_error
        window.close()
        return result

    # Handshake before launching the engine: the page must be loaded on the server AND the
    # bench window must still own the foreground. Otherwise the engine would search the desktop.
    ready = server.wait_ready(rid, timeout_s=PAGE_READY_TIMEOUT_S, poll_s=PAGE_READY_POLL_S)
    result["page_ready"] = bool(ready)
    fg_ok = False
    if ready:
        browser_proc = getattr(window, "proc", None)
        if browser_proc is None or browser_proc.poll() is None:
            fg_ok = bool(window.ensure_foreground(timeout_s=2.0))
    result["window_foreground_at_start"] = fg_ok
    if not ready or not fg_ok:
        result["error"] = "janela do benchmark não ficou pronta/em primeiro plano"
        window.close()
        return result

    # Include prompt-time pre-observation in the task clock (as the popup user experiences it).
    launch_wall = time.time() * 1000.0
    # Build the engine command now that the bench window is ready and foreground.
    if is_dive:
        cmd = build_dive_cmd(planner_spec, goal)
    else:
        from bemtevi.engines import bemtevi_mode_prompt

        files: list[str] | None = None
        if profile in ("after", "fast"):
            prompt = bemtevi_mode_prompt(goal)
            if use_preobs:
                try:
                    # Mirror the popup's prompt-time pre-observation: capture the screen once and
                    # attach it (JPEG + element summary) so the model can act on turn 1 without a
                    # separate bemtevi_observe round trip.
                    from bemtevi.core.desktop import WindowsDesktop

                    t_obs = time.perf_counter()
                    desk = getattr(profiles[profile], "_desktop", None)
                    if desk is None:
                        desk = WindowsDesktop(max_width=1280, max_elements=120, quality=72, cursor=True)
                        profiles[profile]["_desktop"] = desk
                    obs = desk.observe(
                        private=False, include_image=True, include_elements=True, max_width=1280, max_elements=120,
                    )
                    result["preobs_capture_ms"] = round((time.perf_counter() - t_obs) * 1000.0, 1)
                    if obs.image and obs.text_summary():
                        preobs_path = workdir / "preobs.jpg"
                        preobs_path.write_bytes(obs.image)
                        files = [str(preobs_path)]
                        prompt = bemtevi_mode_prompt(goal, initial_obs=obs.text_summary())
                        result["preobserve"] = True
                except Exception as exc:
                    result["preobs_error"] = f"{type(exc).__name__}: {exc}"
                    result["preobserve"] = False
        else:
            prompt = _baseline_prompt(goal) if profile == "before" else bemtevi_mode_prompt(goal)
        cmd = build_engine_cmd(opencode_exe, profile, prompt, workdir, files=files)

    # Keep the benchmark window in the foreground: background SetForegroundWindow calls can be
    # reverted by Windows' foreground lock when another process starts (e.g. the engine CLI).
    stop_focus = threading.Event()
    lost_window = threading.Event()

    def _focus_keeper() -> None:
        try:
            from bemtevi.core import windows

            while not stop_focus.wait(0.2):
                try:
                    if not window.hwnd:
                        return
                    fg = windows.foreground_window()
                    if fg is None:
                        continue
                    if int(fg.hwnd) == int(window.hwnd):
                        continue
                    # A child dialog/tab of the same browser process is fine; only reclaim from other apps.
                    try:
                        same_browser = windows.window_pid(fg.hwnd) == windows.window_pid(window.hwnd)
                    except Exception:
                        same_browser = False
                    if not same_browser:
                        windows.bring_to_front(window.hwnd, wait_s=0.4)
                except Exception:
                    pass
        except Exception:
            pass

    keeper = threading.Thread(target=_focus_keeper, name="reflex-bench-focus", daemon=True)
    keeper.start()
    watcher: threading.Thread | None = None
    stdout = stderr = ""
    timed_out = False
    t0 = time.perf_counter()
    try:
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(workdir), env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace",
            )
        except Exception as exc:
            result["error"] = f"falha ao iniciar engine: {type(exc).__name__}: {exc}"
            return result

        def _window_watch() -> None:
            """If the bench window vanishes mid-run, stop the engine instead of letting it wander the desktop."""
            try:
                from bemtevi.core import windows

                gone_for = 0.0
                while not stop_focus.wait(WINDOW_WATCH_POLL_S):
                    try:
                        ws = windows.list_windows(limit=60)
                        pids, _reliable = window._tree_pids()
                        root = int(window.proc.pid) if window.proc is not None else 0
                        live = bench_window_alive(
                            ws, window.hwnd, window.expected_title,
                            tree_pids=pids, root_pid=root, pid_of=getattr(windows, "window_pid", None),
                        )
                    except Exception:
                        gone_for = 0.0
                        continue
                    if live:
                        if int(live) != int(window.hwnd or 0):
                            window.hwnd = int(live)
                        gone_for = 0.0
                        continue
                    gone_for += WINDOW_WATCH_POLL_S
                    if gone_for >= WINDOW_LOST_GRACE_S:
                        lost_window.set()
                        try:
                            kill_tree(int(proc.pid))
                        except Exception:
                            pass
                        return
            except Exception:
                pass

        watcher = threading.Thread(target=_window_watch, name="reflex-bench-watch", daemon=True)
        watcher.start()
        try:
            stdout, stderr = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            try:
                kill_tree(int(proc.pid))
            except Exception:
                pass
            try:
                out, err = proc.communicate(timeout=10)
                stdout, stderr = out or "", err or ""
            except Exception:
                stdout = exc.output if isinstance(exc.output, str) else ""
                stderr = exc.stderr if isinstance(exc.stderr, str) else ""
                try:
                    proc.kill()
                except Exception:
                    pass
        engine_s = time.perf_counter() - t0
        # Give the browser a beat to flush the last event to the server.
        time.sleep(0.35)
        snap = server.state.snapshot(rid)
        result["success"] = bool(snap.get("done") and snap.get("success"))
        result["timed_out"] = timed_out
        result["engine_s"] = round(engine_s, 2)
        if snap.get("done_at"):
            result["task_time_s"] = round((float(snap["done_at"]) - launch_wall) / 1000.0, 2)
        result["mistakes"] = int(snap.get("mistakes") or 0)
        if is_dive:
            parsed = parse_dive_output(stdout)
            run_dir = str(parsed.get("run_dir") or "")
            result["run_dir"] = run_dir
            result["dive_status"] = str(parsed.get("status") or "")
            result["dive_summary"] = str(parsed.get("summary") or "")
            metrics = {}
            if run_dir:
                try:
                    from bemtevi.core.journal import load_events

                    metrics = dive_metrics(load_events(Path(run_dir)))
                    if not result["dive_status"]:
                        result["dive_status"] = str(metrics.get("status") or "")
                    if not result["dive_summary"]:
                        result["dive_summary"] = str(metrics.get("summary") or "")
                except Exception as exc:
                    result["metrics_error"] = f"{type(exc).__name__}: {exc}"
            result["metrics_source"] = "dive_journal"
            for k in ("steps", "tool_calls", "action_response_ms", "ttft_ms", "reasoning_ms",
                      "tool_ms", "first_action_ms", "tokens", "context_end_tokens"):
                if k in metrics:
                    result[k] = metrics[k]
            result["step_rows"] = metrics.get("step_rows", [])
        else:
            sid = _extract_session_id(stdout)
            metrics = session_metrics(db_path, sid, str(workdir), launch_ms=launch_wall)
            for k in ("session_id", "steps", "tool_calls", "action_response_ms", "ttft_ms", "reasoning_ms",
                      "tool_ms", "first_action_ms", "tokens", "context_end_tokens"):
                result[k] = metrics.get(k, result.get(k))
            result["step_rows"] = metrics.get("step_rows", [])
        if not result["success"]:
            if lost_window.is_set():
                result["error"] = "janela do benchmark sumiu durante a execução"
            elif timed_out:
                result["error"] = f"timeout de {timeout_s:.0f}s"
            elif is_dive and (result.get("dive_status") or result.get("dive_summary")):
                detail = f"{result.get('dive_status') or '?'}: {result.get('dive_summary') or ''}".strip()
                result["error"] = "tarefa não concluída" + (f" ({detail[:220]})" if detail else "")
            else:
                tail = (stderr or stdout or "").strip().splitlines()[-3:]
                result["error"] = "tarefa não concluída" + (f" ({' | '.join(tail)[:220]})" if tail else "")
        result["returncode"] = proc.returncode
    finally:
        stop_focus.set()
        for t in (keeper, watcher):
            if t is None:
                continue
            try:
                t.join(timeout=1.5)
            except Exception:
                pass
        window.close()
    return result


def caption_micro() -> dict[str, Any]:
    """Component microbench: legacy caption (4-line tail) vs v0.21 autofit on a ~3.7k-char answer."""
    out: dict[str, Any] = {}
    try:
        import tkinter as tk

        from bemtevi.config import Config
        from bemtevi.core.skydive_ui import CaptionOverlay

        root = tk.Tk()
        root.withdraw()
    except Exception as exc:
        return {"error": f"Tk indisponível: {type(exc).__name__}: {exc}"}
    try:
        paragraphs = [
            "Resumo simples do que importa para o script e para ganhar Legacy Coins sem gastar dinheiro real. "
            "A caçada rende cerca de treze a dezessete mil moedas por hora e cura e revive consomem quase todo o loot; "
            "o Mercado Global vende Legacy Coins por volta de um milhão de moedas cada, então junte moedas primeiro.",
            "Restrinja a captura automática a shinies, pseudo-lendários e Pokémon novos para cortar custos e deixe o "
            "Poke Helper trocar de bola sozinho. Venda o excedente da mochila (Revives, Ultra Balls e poções) quando "
            "passar de um limite combinado, porque o NPC paga pouco mas compra tudo na hora.",
            "Rotina diária: recompensa diária, missão diária, votos extras, passe Legacy e ginásios Legacy rendem "
            "itens e boosts de graça. Anote os preços em Legacy Coins na aba Preços antes de vender qualquer drop raro "
            "e lembre que o mercado cobra dez por cento de taxa do vendedor e retém o item anunciado.",
            "Próximo passo: acumular moedas, comparar os preços em queda e só então comprar as moedas ou os itens "
            "baratos para revender com calma, sempre conferindo o saldo líquido por hora no painel Analisador.",
        ]
        unit = "\n\n".join(paragraphs)
        text = (unit + "\n\n" + unit)
        while len(text) < 3700:
            text += "\n\n" + unit
        text = text.strip()
        # Simulated streaming: target slices growing up to the full answer.
        steps = [text[: max(40, int(len(text) * (i + 1) / 50))] for i in range(50)]
        for mode, autofit in (("before_legacy_caption", False), ("after_autofit_caption", True)):
            cfg = Config({"popup": {
                "caption_width": 545, "caption_font_px": 26, "caption_max_lines": 4, "caption_autofit": autofit,
            }})
            cap = CaptionOverlay(root, tk, cfg=cfg, bounds_fn=lambda: (0, 0, 1920, 1040), anchor_fn=lambda: (1405, 526))
            cap._ensure_win()
            try:
                cap.win.withdraw()
            except Exception:
                pass
            t0 = time.perf_counter()
            for s in steps:
                cap._buf.set_text(s)
                cap._redraw()
            sim_ms = (time.perf_counter() - t0) * 1000.0
            cap._buf.set_text(text)
            for _ in range(400):
                cap._buf.advance(0.25)
            t0 = time.perf_counter()
            cap._redraw()
            final_ms = (time.perf_counter() - t0) * 1000.0
            root.update_idletasks()
            shown = str(cap.cv.itemcget(cap._text_item, "text") or "")
            norm_shown = " ".join(shown.split())
            norm_full = " ".join(text.split())
            fit = getattr(cap, "_fit", None)
            shown_lines = len([ln for ln in shown.split("\n")]) if shown else 0
            font_px = int(getattr(fit, "font_px", 0) or cap._font_px) if (fit is not None and getattr(fit, "big", False)) else int(cap._font_px)
            if fit is not None and getattr(fit, "big", False):
                layout_w, line_h = int(fit.width), int(fit.line_h)
            else:
                layout_w = int(cap._width)
                line_h = int(cap._line_h_at(cap._font_px))
            out[mode] = {
                "text_chars": len(text),
                "visible_chars": len(norm_shown),
                "visible_text_ratio": round(len(norm_shown) / max(1, len(norm_full)), 3),
                "full_answer_visible": norm_shown == norm_full,
                "visible_lines": shown_lines,
                "layout_width_px": layout_w,
                "layout_height_px": shown_lines * line_h + 2 * 11,
                "simulated_streaming_redraws": len(steps),
                "simulated_streaming_ms_per_redraw": round(sim_ms / max(1, len(steps)), 2),
                "final_redraw_ms": round(final_ms, 2),
                "final_font_px": font_px,
                "autofit": bool(autofit),
            }
            cap.destroy()
        return out
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def cursor_micro() -> dict[str, Any]:
    """Measure the persistent agent cursor: FPS, single Toplevel across moves, continuity."""
    out: dict[str, Any] = {}
    try:
        import tkinter as tk

        from bemtevi.core.annotations import AnnotationLayer

        root = tk.Tk()
        root.withdraw()
    except Exception as exc:
        return {"error": f"Tk indisponível: {type(exc).__name__}: {exc}"}
    layer = None
    try:
        layer = AnnotationLayer(root, tk)

        def _toplevels() -> int:
            return sum(1 for w in root.winfo_children() if isinstance(w, tk.Toplevel))

        def _pump(seconds: float, until_pos: tuple[float, float] | None = None, tol: float = 3.0) -> int:
            sprite = layer.cursor_sprite
            start_frames = int(getattr(sprite, "frames", 0))
            deadline = time.perf_counter() + seconds
            while time.perf_counter() < deadline:
                root.update()
                if until_pos is not None and sprite is not None:
                    px, py = sprite.pos
                    if abs(px - until_pos[0]) <= tol and abs(py - until_pos[1]) <= tol and sprite._glide is None:
                        break
                time.sleep(0.001)
            root.update()
            return int(getattr(sprite, "frames", 0)) - start_frames

        # Move 1: first placement is the only one allowed to come from from_x/from_y (human pointer).
        layer.show([{"kind": "cursor", "x": 260, "y": 180, "from_x": 1500, "from_y": 820, "ms": 140, "label": "clique"}], 1.0)
        t0 = time.perf_counter()
        frames1 = _pump(0.8, until_pos=(260, 180))
        dur1 = time.perf_counter() - t0
        sp = layer.cursor_sprite
        pos1 = tuple(round(v, 1) for v in sp.pos)
        top1 = _toplevels()

        # Move 2: no from_x/from_y — must continue from the previous target with no new window.
        layer.show([{"kind": "cursor", "x": 980, "y": 520, "ms": 160, "label": "digitando"}], 1.0)
        pos_start2 = tuple(round(v, 1) for v in sp.pos)  # sampled before pumping events: no jump allowed
        root.update()
        t0 = time.perf_counter()
        frames2 = _pump(0.8, until_pos=(980, 520))
        dur2 = time.perf_counter() - t0
        pos2 = tuple(round(v, 1) for v in sp.pos)
        top2 = _toplevels()

        # 3 more quick moves (including one mid-flight retarget) must reuse the same single window.
        for k, (tx, ty, ms) in enumerate(((300, 700, 130), (1200, 300, 130), (700, 420, 130))):
            layer.show([{"kind": "cursor", "x": tx, "y": ty, "ms": ms, "label": f"passo {k + 1}"}], 1.0)
            _pump(0.04)  # let it start, then retarget next move while still in flight
        layer.show([{"kind": "cursor", "x": 760, "y": 470, "ms": 100, "label": "fim"}], 1.0)
        _pump(0.6, until_pos=(760, 470))
        top_final = _toplevels()
        pos_final = tuple(round(v, 1) for v in sp.pos)
        start_cont = abs(pos_start2[0] - 260.0) <= 4.0 and abs(pos_start2[1] - 180.0) <= 4.0

        # Loaded measurement: a Tk busy callback every 6 ms (~simulating caption/typewriter/control work)
        # while the cursor animates; verifies FPS holds under main-thread load.
        loaded_frames = 0
        loaded_dur = 0.0
        try:
            busy_cv = tk.Canvas(root, width=400, height=60)
            busy_item = busy_cv.create_text(0, 0, anchor="nw", text="x", font=("Segoe UI", 14))
            busy_flag = {"on": True}

            def _busy() -> None:
                if not busy_flag["on"]:
                    return
                for j in range(6):
                    busy_cv.itemconfigure(busy_item, text=("carregando " * 30)[: 30 + j * 40])
                    busy_cv.update_idletasks()
                try:
                    root.after(6, _busy)
                except Exception:
                    pass

            root.after(2, _busy)
            layer.show([{"kind": "cursor", "x": 1100, "y": 200, "ms": 160, "label": "carregando"}], 1.0)
            t0 = time.perf_counter()
            loaded_frames = _pump(0.8, until_pos=(1100, 200))
            loaded_dur = time.perf_counter() - t0
            busy_flag["on"] = False
            busy_cv.destroy()
        except Exception:
            pass

        out = {
            "motion_profile": "human_fast_minimum_jerk",
            "loaded_move_frames": loaded_frames,
            "loaded_move_elapsed_ms": round(loaded_dur * 1000.0, 1),
            "loaded_move_fps": round(loaded_frames / loaded_dur, 1) if loaded_dur > 0 else None,
            "move1_ms_window": 140,
            "move1_elapsed_ms": round(dur1 * 1000.0, 1),
            "move1_frames": frames1,
            "move1_fps": round(frames1 / dur1, 1) if dur1 > 0 else None,
            "move1_end_pos": pos1,
            "move2_ms_window": 160,
            "move2_elapsed_ms": round(dur2 * 1000.0, 1),
            "move2_frames": frames2,
            "move2_fps": round(frames2 / dur2, 1) if dur2 > 0 else None,
            "move2_start_pos": pos_start2,
            "move2_continues_from_previous_target": bool(start_cont),
            "move2_end_pos": pos2,
            "toplevels_after_1_move": int(top1),
            "toplevels_after_2_moves": int(top2),
            "toplevels_after_6_moves": int(top_final),
            "moves_total": int(getattr(sp, "moves", 0)),
            "final_pos": pos_final,
        }
        return out
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}", **(out or {})}
    finally:
        try:
            if layer is not None:
                layer.destroy()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass


def _summary(runs: list[dict[str, Any]], profiles: list[str], task_ids: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in profiles:
        rs = [r for r in runs if r["profile"] == p]
        ok = [r for r in rs if r["success"]]
        ar = [v for r in rs for v in (r.get("action_response_ms") or [])]
        ttft = [v for r in rs for v in (r.get("ttft_ms") or [])]
        reasoning = [v for r in rs for v in (r.get("reasoning_ms") or [])]
        tool = [v for r in rs for v in (r.get("tool_ms") or [])]
        tok = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
        for r in rs:
            t = r.get("tokens") or {}
            for k in tok:
                tok[k] += int(t.get(k) or 0)
        out[p] = {
            "runs": len(rs),
            "successes": len(ok),
            "success_rate": round(len(ok) / len(rs), 3) if rs else None,
            "task_time_s": _stat_block([r["task_time_s"] for r in ok if r.get("task_time_s") is not None]),
            "engine_s": _stat_block([r["engine_s"] for r in rs if r.get("engine_s") is not None]),
            "action_response_ms": _stat_block(ar),
            "ttft_ms": _stat_block(ttft),
            "reasoning_ms": _stat_block(reasoning),
            "tool_ms": _stat_block(tool),
            "steps_mean": round(statistics.fmean([r["steps"] for r in rs]), 2) if rs else None,
            "tool_calls_mean": round(statistics.fmean([r["tool_calls"] for r in rs]), 2) if rs else None,
            "tokens_total": tok,
            "reasoning_tokens_total": int(tok["reasoning"]),
            "output_tokens_total": int(tok["output"]),
            "context_end_tokens_p50": _pct([r.get("context_end_tokens") for r in rs if r.get("context_end_tokens")], 0.5),
            "per_task": {
                t: {
                    "success": [bool(r["success"]) for r in rs if r["task"] == t],
                    "task_time_s": [r.get("task_time_s") for r in rs if r["task"] == t],
                    "steps": [r.get("steps") for r in rs if r["task"] == t],
                    "action_response_ms": _stat_block(
                        [v for r in rs if r["task"] == t for v in (r.get("action_response_ms") or [])]
                    ),
                }
                for t in task_ids
            },
        }
    return out


def _print_summary(summary: dict[str, Any]) -> None:
    print("\n===== Reflex Bench — resumo =====")
    for p, s in summary.items():
        print(
            f"[{p}] sucesso {s['successes']}/{s['runs']} | tarefa p50 {s['task_time_s']['p50']}s "
            f"| resposta-ação p50 {s['action_response_ms']['p50']} ms (média {s['action_response_ms']['mean']}) "
            f"| passos {s['steps_mean']} | ferramentas {s['tool_calls_mean']} "
            f"| raciocínio {s['reasoning_ms']['p50']} ms | tokens raciocínio {s['reasoning_tokens_total']} "
            f"| contexto final p50 {s['context_end_tokens_p50']}"
        )
        for t, ts in s["per_task"].items():
            print(
                f"    {t}: sucesso={ts['success']} tempo={ts['task_time_s']} passos={ts['steps']} "
                f"resposta-ação p50={ts['action_response_ms']['p50']} ms"
            )


def render_markdown(payload: dict[str, Any]) -> str:
    """Human-readable summary (pt-BR) generated from the raw JSON."""
    s = payload.get("summary") or {}
    lines = [
        f"# Reflex Bench {payload.get('version')} — {payload.get('date')}",
        "",
        f"Modelo: `{payload.get('model')}` · OpenCode {payload.get('environment', {}).get('opencode', '?')} · "
        f"monitor {payload.get('environment', {}).get('monitor', {}).get('width')}x"
        f"{payload.get('environment', {}).get('monitor', {}).get('height')} · "
        f"tarefas {', '.join(payload.get('tasks', {}).keys())}",
        "",
        "| Perfil | Sucesso | Tempo/tarefa p50 (s) | Resposta-ação p50 (ms) | Média (ms) | Passos (média) | "
        "Ferramentas (média) | Raciocínio p50 (ms) | Tokens raciocínio | Contexto final p50 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p, v in s.items():
        lines.append(
            f"| {p} | {v['successes']}/{v['runs']} | {v['task_time_s']['p50']} | "
            f"{v['action_response_ms']['p50']} | {v['action_response_ms']['mean']} | {v['steps_mean']} | "
            f"{v['tool_calls_mean']} | {v['reasoning_ms']['p50']} | {v['reasoning_tokens_total']} | "
            f"{v['context_end_tokens_p50']} |"
        )
    lines += ["", "## Por tarefa", "", "| Perfil | Tarefa | Sucesso | Tempo (s) | Passos | Resposta-ação p50 (ms) |", "|---|---|---|---|---|---:|"]
    for p, v in s.items():
        for t, tv in v.get("per_task", {}).items():
            lines.append(
                f"| {p} | {t} | {tv['success']} | {tv['task_time_s']} | {tv['steps']} | {tv['action_response_ms']['p50']} |"
            )
    micro = payload.get("micro_caption") or {}
    if micro and "before_legacy_caption" in micro:
        lines += [
            "", "## Microbenchmark da legenda (resposta de ~4,3 mil caracteres)", "",
            "| Legenda | Texto visível | Texto inteiro? | Linhas | Largura×altura | Fonte | Redraw no streaming (ms) |",
            "|---|---:|---|---:|---|---:|---:|",
        ]
        b, a = micro["before_legacy_caption"], micro["after_autofit_caption"]
        lines.append(
            f"| v0.20.2 (4 últimas linhas) | {b['visible_text_ratio'] * 100:.1f}% | {b['full_answer_visible']} | "
            f"{b['visible_lines']} | {b['layout_width_px']}x{b['layout_height_px']} | {b['final_font_px']} px | "
            f"{b['simulated_streaming_ms_per_redraw']} |"
        )
        lines.append(
            f"| v0.21.0 (autofit) | {a['visible_text_ratio'] * 100:.1f}% | {a['full_answer_visible']} | "
            f"{a['visible_lines']} | {a['layout_width_px']}x{a['layout_height_px']} | {a['final_font_px']} px | "
            f"{a['simulated_streaming_ms_per_redraw']} |"
        )
    cur = payload.get("micro_cursor") or {}
    if cur and "move1_fps" in cur:
        lines += [
            "", "## Microbenchmark do cursor persistente", "",
            "| Métrica | Valor |", "|---|---:|",
            f"| FPS medido (movimento 1 de {cur.get('move1_ms_window')} ms) | {cur.get('move1_fps')} fps ({cur.get('move1_frames')} quadros em {cur.get('move1_elapsed_ms')} ms) |",
            f"| FPS medido (movimento 2 de {cur.get('move2_ms_window')} ms) | {cur.get('move2_fps')} fps ({cur.get('move2_frames')} quadros em {cur.get('move2_elapsed_ms')} ms) |",
            f"| Janelas Toplevel após 1 / 2 / 6 movimentos | {cur.get('toplevels_after_1_move')} / {cur.get('toplevels_after_2_moves')} / {cur.get('toplevels_after_6_moves')} |",
            f"| Movimento 2 parte do alvo anterior | {cur.get('move2_continues_from_previous_target')} (início {cur.get('move2_start_pos')}; anterior {cur.get('move1_end_pos')}) |",
            f"| FPS sob carga do Tk (callback a cada 6 ms) | {cur.get('loaded_move_fps')} fps ({cur.get('loaded_move_frames')} quadros em {cur.get('loaded_move_elapsed_ms')} ms) |",
            f"| Posição final após 6 movimentos | {cur.get('final_pos')} |",
        ]
    lines += ["", "## Execuções", "", "| # | Tarefa | Perfil | Trial | Sucesso | Tempo (s) | Motor (s) | Passos | Ferramentas | Resposta-ação p50 (ms) | Erro |", "|---:|---|---|---:|---|---:|---:|---:|---:|---:|---|"]
    for i, r in enumerate(payload.get("runs") or [], 1):
        p50 = _pct(r.get("action_response_ms") or [], 0.5)
        lines.append(
            f"| {i} | {r.get('task')} | {r.get('profile')} | {r.get('trial')} | {r.get('success')} | "
            f"{r.get('task_time_s')} | {r.get('engine_s')} | {r.get('steps')} | {r.get('tool_calls')} | {p50} | "
            f"{r.get('error') or ''} |"
        )
    lines += ["", f"_{payload.get('notes', '')}_", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import platform

    from bemtevi import __version__
    from bemtevi.config import Config

    ap = argparse.ArgumentParser(description="Reflex Bench — A/B local benchmark for bemtevi")
    ap.add_argument(
        "--profiles", default="before,after",
        help="perfis separados por vírgula: before,after,fast,dive (fast = after + modelo flash-fast; dive = loop Dive embutido via `bemtevi run --json`)",
    )
    ap.add_argument("--tasks", default="seq,form,pick", help="tarefas: seq,form,pick")
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--model", default="", help="spec do planejador (padrão: roles.planner da config)")
    ap.add_argument("--timeout", type=float, default=180.0, help="timeout por execução (s)")
    ap.add_argument("--out", default="", help="arquivo JSON de saída")
    ap.add_argument("--md", default="", help="arquivo Markdown de resumo (opcional)")
    ap.add_argument("--no-micro", action="store_true")
    args = ap.parse_args(argv)

    profiles = parse_profiles(args.profiles)
    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip() in TASKS]
    if not profiles or not task_ids:
        print("nada para rodar (perfis: before,after,fast,dive; tarefas: seq,form,pick)")
        return 2
    from bemtevi.engines import find_exe as _find_exe

    opencode_exe = _find_exe("opencode") or ""
    if any(p != "dive" for p in profiles) and not opencode_exe:
        print("opencode CLI não encontrado no PATH")
        return 2
    browser = find_browser()
    if not browser:
        print("navegador (Brave/Chrome/Edge) não encontrado")
        return 2
    cfg = Config.load()
    planner_spec = args.model.strip() or str(cfg.get("roles.planner") or "opencode-go:deepseek-v4.1-flash")
    db_path = find_opencode_db()
    root = Path(tempfile.mkdtemp(prefix="bemtevi-reflex-bench-"))
    server = BenchServer()
    monitor = pick_bench_monitor()
    runs: list[dict[str, Any]] = []
    t_start = time.time()
    try:
        prof = prepare_profiles(profiles, root, planner_spec)
        model_label = (prof.get(profiles[-1]) or {}).get("model") or planner_spec or "dive"
        profile_models = {p: (prof.get(p) or {}).get("model") or (planner_spec if p in ("before", "after") else p) for p in profiles}
        print(f"Reflex Bench {__version__} · modelo {model_label} · perfis {profiles} · tarefas {task_ids} · trials {args.trials}")
        print(f"perfis/modelos: {profile_models}")
        print(f"monitor do teste: {monitor.get('left')},{monitor.get('top')} {monitor.get('width')}x{monitor.get('height')}")
        for trial in range(args.trials):
            for task_id in task_ids:
                for profile in profiles:
                    print(f"[t{trial}] {task_id} · {profile} ...", end=" ", flush=True)
                    r = run_one(
                        server=server, task_id=task_id, profile=profile, trial=trial, browser=browser,
                        monitor=monitor, root=root, opencode_exe=opencode_exe, planner_spec=planner_spec,
                        profiles=prof, db_path=db_path, timeout_s=args.timeout,
                    )
                    runs.append(r)
                    print(
                        f"{'OK' if r['success'] else 'FALHOU'} · tarefa {r['task_time_s']}s · "
                        f"passos {r['steps']} · resposta-ação p50 {_pct(r['action_response_ms'], 0.5)} ms · "
                        f"erro {r['error'] or '-'}"
                    )
        micro = None if args.no_micro else caption_micro()
        micro_cursor = None if args.no_micro else cursor_micro()
        summary = _summary(runs, profiles, task_ids)
        payload = {
            "benchmark": "bemtevi-reflex-bench",
            "version": __version__,
            "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "model": model_label,
            "planner_spec": planner_spec,
            "profile_models": profile_models,
            "profiles": dict(PROFILE_DESCRIPTIONS),
            "tasks": {t: {"title": TASKS[t]["title"], "goal": TASKS[t]["goal"]} for t in task_ids},
            "environment": {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "opencode": _engine_version(opencode_exe),
                "browser": os.path.basename(browser),
                "monitor": monitor,
                "opencode_db": str(db_path) if db_path else "",
                "duration_s": round(time.time() - t_start, 1),
            },
            "runs": runs,
            "summary": summary,
            "micro_caption": micro,
            "micro_cursor": micro_cursor,
            "notes": (
                "Small local A/B (same model, same deterministic tasks, fresh session per run). "
                "action_response_ms = previous tool result end -> next tool call start (model sees new screen info and acts); "
                "task_time_s = engine launch -> local app verifies completion; "
                "not directly comparable to OpenAI's closed OSWorld 2.1/Skydive numbers. "
                "The dive profile runs bemtevi's embedded Dive loop (`python -m bemtevi run --json`) and is measured "
                "from the run journal plus server-verified completion (metrics_source='dive_journal'): "
                "task_time_s is still server done_at - launch; steps/tool_calls/tool_ms/tokens/ttft_ms come from "
                "planner_turn/command events; action_response_ms approximates new-screen -> first action with each "
                "planner_turn.first_action_ms (from the turn's request start; first turn excluded, reported as "
                "first_action_ms); reasoning_ms is not separately logged (empty); tokens come from run_end usage when "
                "present, otherwise summed from planner_turn usage."
            ),
        }
        out_path = Path(args.out) if args.out else (
            ROOT / "docs" / "benchmarks" / f"{time.strftime('%Y-%m-%d')}-reflex-v{__version__}.json"
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.md:
            md_path = Path(args.md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(render_markdown(payload), encoding="utf-8")
        _print_summary(summary)
        if micro:
            print("micro legenda:", json.dumps(micro, ensure_ascii=False))
        if micro_cursor:
            print("micro cursor:", json.dumps(micro_cursor, ensure_ascii=False))
        print(f"JSON: {out_path}")
        return 0 if any(r["success"] for r in runs) else 1
    finally:
        server.close()
        for _ in range(3):
            shutil.rmtree(root, ignore_errors=True)
            if not root.exists():
                break
            time.sleep(0.4)


if __name__ == "__main__":
    raise SystemExit(main())
