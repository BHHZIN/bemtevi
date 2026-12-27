"""Unit tests for the local A/B Reflex Bench harness (no model/browser needed)."""

from __future__ import annotations

import json
import os
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _bench():
    evals_dir = str(ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import reflex_bench

    return reflex_bench


def test_reflex_bench_tasks_are_graded_locally():
    rb = _bench()

    # seq: correct ascending clicks, wrong click doesn't advance, done only after all 8.
    st = rb.BenchState()
    rid = st.new_run("seq")
    expected = sorted(rb.TASKS["seq"]["values"])
    first = st.apply(rid, {"type": "click", "value": expected[1]})
    assert first["wrong"] == expected[1] and not first["done"] and first["picked"] == []
    for i, v in enumerate(expected):
        res = st.apply(rid, {"type": "click", "value": v})
        assert res["wrong"] is None and len(res["picked"]) == i + 1
        if i < len(expected) - 1:
            assert res["all_done"] is False
    assert res["all_done"] is True
    done = st.apply(rid, {"type": "done"})
    assert done["done"] is True and done["success"] is True

    # pick: only the exact fruit set passes; wrong confirm keeps state for a retry.
    st2 = rb.BenchState()
    r2 = st2.new_run("pick")
    fruits = rb.TASKS["pick"]["fruits"]
    st2.apply(r2, {"type": "toggle", "item": "Cenoura"})
    bad = st2.apply(r2, {"type": "confirm"})
    assert bad["done"] is False and bad["just_confirmed"] is True
    st2.apply(r2, {"type": "toggle", "item": "Cenoura"})
    for f in fruits:
        st2.apply(r2, {"type": "toggle", "item": f})
    good = st2.apply(r2, {"type": "confirm"})
    assert good["done"] is True and good["success"] is True

    # form: values are trimmed, then must match exactly.
    st3 = rb.BenchState()
    r3 = st3.new_run("form")
    trimmed = st3.apply(r3, {"type": "submit", "nome": "Bemtevi", "codigo": "4821", "cidade": "Curitiba "})
    assert trimmed["done"] is True and trimmed["success"] is True
    r3b = st3.new_run("form")
    bad = st3.apply(r3b, {"type": "submit", "nome": "Bem te vi", "codigo": "4821", "cidade": "Curitiba"})
    assert bad["done"] is False
    ok = st3.apply(r3b, {"type": "submit", "nome": "Bemtevi", "codigo": "4821", "cidade": "Curitiba"})
    assert ok["done"] is True and ok["success"] is True


def test_reflex_bench_profiles_and_baseline_prompt():
    rb = _bench()

    cmd_before = rb.build_engine_cmd("opencode.cmd", "before", "prompt", Path("C:/work"))
    cmd_after = rb.build_engine_cmd("opencode.cmd", "after", "prompt", Path("C:/work"))
    assert "--variant" not in cmd_before
    assert cmd_after[cmd_after.index("--variant") + 1] == "low"
    assert cmd_before[-1] == "prompt" and cmd_after[-1] == "prompt"

    env_before = rb.build_engine_env("before", "X:/cfg")
    env_after = rb.build_engine_env("after", "X:/cfg")
    assert env_before["XDG_CONFIG_HOME"] == "X:/cfg"
    assert env_before["BEMTEVI_CONTEXT_SLIM"] == "0" and env_before["BEMTEVI_LEGACY_HINTS"] == "1"
    assert env_after["BEMTEVI_CONTEXT_SLIM"] == "1" and "BEMTEVI_LEGACY_HINTS" not in env_after
    assert env_before["BEMTEVI_REMOTE_HUD"] == "0" == env_after["BEMTEVI_REMOTE_HUD"]
    assert env_before["BEMTEVI_NO_VOICE"] == "1" == env_after["BEMTEVI_NO_VOICE"]

    old = rb._baseline_prompt("fazer algo")
    assert old.startswith("[MODO BEMTEVI ATIVADO]") and old.endswith("Pedido do usuário: fazer algo")
    assert "\n" not in old and "REFLEXO RÁPIDO" not in old and "ELI5" not in old
    # The real v0.20.2 example collapsed command newlines to spaces (the bug the v0.21 prompt fixed).
    assert "press ctrl+t press ctrl+l" in old

    page = rb.render_page("seq", "rid123", "n1")
    assert "<title>Reflex Bench — Ordem crescente</title>" in page and "CONCLUIR" in page
    assert "rid123" in page


def test_reflex_bench_fast_profile_and_preobs_attachment(tmp_path, monkeypatch):
    rb = _bench()
    assert "fast" in rb.VALID_PROFILES
    assert rb.FAST_PLANNER == "opencode-go:deepseek-v4.1-flash-fast"
    assert rb.parse_profiles("fast,before,dive") == ["fast", "before", "dive"]

    cmd = rb.build_engine_cmd("opencode.cmd", "after", "prompt", Path("C:/work"), files=["C:/work/preobs.jpg"])
    assert "-f" in cmd and cmd[cmd.index("-f") + 1] == "C:/work/preobs.jpg"
    assert cmd[cmd.index("--") + 1] == "prompt"  # yargs would swallow the prompt without "--"
    assert cmd[cmd.index("--variant") + 1] == "low"
    assert "--variant" not in rb.build_engine_cmd("opencode.cmd", "before", "prompt", Path("C:/work"))

    seen: dict = {}

    def fake_prepare(cfg, planner=None):
        seen["planner"] = planner
        seen["variant"] = cfg.get("popup.opencode_variant")
        return {"XDG_CONFIG_HOME": str(tmp_path / "eng")}

    monkeypatch.setattr("bemtevi.engines.prepare_opencode_engine", fake_prepare)
    oc = tmp_path / "eng" / "opencode"
    oc.mkdir(parents=True)
    (oc / "opencode.json").write_text('{"model": "opencode-go/deepseek-v4.1-flash-fast"}', encoding="utf-8")
    info = rb.prepare_profile("fast", tmp_path / "root", "opencode-go:deepseek-v4.1-flash")
    assert seen == {"planner": rb.FAST_PLANNER, "variant": "low"}
    assert info["preobserve"] is True and info["model"] == "opencode-go/deepseek-v4.1-flash-fast"


def test_reflex_bench_percentile_helper():
    rb = _bench()
    assert rb._pct([], 0.5) is None
    assert rb._pct([10.0], 0.5) == 10.0
    assert rb._pct([10.0, 20.0, 30.0], 0.5) == 20.0
    assert rb._pct([10.0, 20.0, 30.0, 40.0], 0.5) == 25.0


def test_reflex_bench_page_ready_handshake_state_and_server():
    rb = _bench()

    page = rb.render_page("pick", "rid-ready", "n1")
    assert "<title>Reflex Bench — Marque as frutas</title>" in page
    assert 'post({type: "ready"})' in page
    assert 'addEventListener("load"' in page
    assert rb.bench_title("pick") == "Reflex Bench — Marque as frutas"

    st = rb.BenchState()
    rid = st.new_run("seq")
    snap0 = st.snapshot(rid)
    assert snap0["ready"] is False and snap0["ready_at"] is None
    res = st.apply(rid, {"type": "ready"})
    assert res["ready"] is True and res["done"] is False and res["success"] is False
    snap = st.snapshot(rid)
    assert snap["ready"] is True and isinstance(snap["ready_at"], float)
    assert snap["done"] is False and snap["success"] is False and snap["mistakes"] == 0
    # Handshake is recorded as an event but does not affect grading.
    first = sorted(rb.TASKS["seq"]["values"])[0]
    after = st.apply(rid, {"type": "click", "value": first})
    assert after["wrong"] is None and after["picked"] == [first]

    srv = rb.BenchServer()
    try:
        r2 = srv.state.new_run("form")
        t0 = time.monotonic()
        assert srv.wait_ready(r2, timeout_s=0.06, poll_s=0.01) is False
        assert time.monotonic() - t0 < 1.0
        srv.state.apply(r2, {"type": "ready"})
        assert srv.wait_ready(r2, timeout_s=0.2, poll_s=0.01) is True
        assert srv.wait_ready("desconhecido", timeout_s=0.02, poll_s=0.01) is False
    finally:
        srv.close()


def test_reflex_bench_window_matching_is_exact_and_tree_aware():
    rb = _bench()
    expected = rb.bench_title("pick")
    stale_other = types.SimpleNamespace(hwnd=11, title="Reflex Bench — Ordem crescente")
    exact_unrelated = types.SimpleNamespace(hwnd=22, title="Reflex Bench — Marque as frutas")
    partial_title = types.SimpleNamespace(hwnd=33, title="Reflex Bench — Marque as frutas (aviso)")

    assert rb.window_title_matches("Reflex Bench — Marque as frutas", expected) is True
    assert rb.window_title_matches("Reflex Bench — Ordem crescente", expected) is False
    assert rb.window_title_matches("Reflex Bench — Marque as frutas (aviso)", expected) is False
    assert rb.window_title_matches("reflex bench", expected) is False

    # Exact title owned by an unrelated PID is ignored when the process tree is known.
    assert rb.find_bench_hwnd(
        [stale_other, exact_unrelated, partial_title], expected,
        tree_pids={500, 501}, root_pid=500, pid_of={11: 999, 22: 777, 33: 777}.get, require_tree=True,
    ) == 0
    # Same exact title owned by a descendant of the launched browser is accepted.
    assert rb.find_bench_hwnd(
        [stale_other, exact_unrelated], expected,
        tree_pids={500, 777}, root_pid=500, pid_of={11: 999, 22: 777}.get, require_tree=True,
    ) == 22
    # Best-effort fallback still requires a positive PID and exact title.
    assert rb.find_bench_hwnd([exact_unrelated], expected, pid_of=lambda _h: 0) == 0
    assert rb.find_bench_hwnd([exact_unrelated], expected, pid_of=lambda _h: 700) == 22

    # Watcher logic: original hwnd wins; vanished hwnd gets grace only from a same-title tree window.
    assert rb.window_visible([exact_unrelated], 22) is True
    assert rb.window_visible([exact_unrelated], 99) is False
    assert rb.bench_window_alive([exact_unrelated], 22, expected) == 22
    replacement = types.SimpleNamespace(hwnd=44, title=expected)
    assert rb.bench_window_alive(
        [replacement], 22, expected, tree_pids={500, 502}, root_pid=500, pid_of={44: 502}.get,
    ) == 44
    assert rb.bench_window_alive(
        [replacement], 22, expected, tree_pids={500}, root_pid=500, pid_of={44: 999}.get,
    ) == 0
    assert rb.bench_window_alive([stale_other], 22, expected) == 0


class _FakeProc:
    def __init__(self, pid: int = 4242, alive: bool = True) -> None:
        self.pid = pid
        self.alive = alive
        self.returncode = None if alive else 1
        self.waits = 0

    def poll(self):
        return None if self.alive else self.returncode

    def wait(self, timeout=None):
        self.waits += 1
        self.alive = False
        self.returncode = 0
        return 0

    def kill(self):
        self.alive = False


def _fake_windows_env(monkeypatch, rb, *, proc, window_rows, pids, children=None):
    from types import SimpleNamespace

    from bemtevi.core import proctree
    from bemtevi.core import windows as win_mod

    state: dict = {"windows": list(window_rows), "fg": None}
    killed: list[int] = []

    def fake_kill_tree(root, **kwargs):
        root = int(root)
        killed.append(root)
        if root == int(proc.pid):
            proc.alive = False
            proc.returncode = 1
        if children is not None:
            dead = {root}
            for child in children.get(root, []):
                dead.add(int(child))
            state["windows"] = [
                w for w in state["windows"] if int(pids.get(int(w.hwnd), 0)) not in dead
            ]
        return [root]

    monkeypatch.setattr(win_mod, "list_windows", lambda limit=60: list(state["windows"]))
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: int(pids.get(int(hwnd), 0)))
    monkeypatch.setattr(win_mod, "foreground_window", lambda: state["fg"])
    monkeypatch.setattr(win_mod, "bring_to_front", lambda hwnd, wait_s=0.5: state.__setitem__(
        "fg", SimpleNamespace(hwnd=int(hwnd))
    ) or True)
    monkeypatch.setattr(proctree, "kill_tree", fake_kill_tree)
    if children is not None:
        monkeypatch.setattr(proctree, "_windows_children", lambda: children)
    return state, killed


def test_reflex_bench_window_open_requires_exact_title_and_cleans_up_on_early_exit(tmp_path, monkeypatch):
    rb = _bench()
    expected = rb.bench_title("pick")
    monitor = {"left": 0, "top": 0, "width": 1280, "height": 900}

    # Exact title match ignores a stale window from another task (even if it visits it first).
    proc = _FakeProc(pid=4242)
    stale = types.SimpleNamespace(hwnd=11, title="Reflex Bench — Ordem crescente")
    match = types.SimpleNamespace(hwnd=22, title=expected)
    rows = [stale]
    state, killed = _fake_windows_env(
        monkeypatch, rb, proc=proc, window_rows=rows,
        pids={11: 999, 22: 4242}, children={4242: []},
    )
    scans = {"n": 0}

    def list_then_match(limit=60):
        scans["n"] += 1
        if scans["n"] == 1:
            return list(state["windows"])
        return [stale, match]

    from bemtevi.core import windows as win_mod

    monkeypatch.setattr(win_mod, "list_windows", list_then_match)
    monkeypatch.setattr(rb.subprocess, "Popen", lambda args, **kw: proc)
    win = rb.BenchWindow(
        "brave.exe", "http://127.0.0.1:1/task/pick?run=x", tmp_path / "profile-ok", monitor,
        expected_title=expected,
    )
    assert win.open(timeout_s=1.0, poll_s=0.005, settle_s=0, focus_timeout_s=0.2, focus_poll_s=0.005) is True
    assert win.hwnd == 22 and scans["n"] >= 2 and killed == []

    # Browser exits before a window appears: fail promptly and clean up profile/process tree.
    dead_proc = _FakeProc(pid=5252, alive=False)
    state2, killed2 = _fake_windows_env(
        monkeypatch, rb, proc=dead_proc, window_rows=[stale], pids={11: 999}, children={5252: []},
    )
    monkeypatch.setattr(rb.subprocess, "Popen", lambda args, **kw: dead_proc)
    profile2 = tmp_path / "profile-dead"
    win2 = rb.BenchWindow("brave.exe", "http://127.0.0.1:1/task/pick?run=y", profile2, monitor, expected_title=expected)
    t0 = time.monotonic()
    assert win2.open(timeout_s=5.0, poll_s=0.005, settle_s=0, focus_timeout_s=0.2, focus_poll_s=0.005) is False
    assert time.monotonic() - t0 < 1.0
    assert "encerrou" in win2.error
    assert profile2.exists() is False
    assert killed2 == [5252]

    # Only a stale same-title window owned by another PID exists: ignored, then cleaned up.
    other_proc = _FakeProc(pid=6262)
    other_match = types.SimpleNamespace(hwnd=33, title=expected)
    state3, killed3 = _fake_windows_env(
        monkeypatch, rb, proc=other_proc, window_rows=[other_match],
        pids={33: 999}, children={6262: []},
    )
    monkeypatch.setattr(rb.subprocess, "Popen", lambda args, **kw: other_proc)
    posted3: list[int] = []

    def fake_post3(hwnd, msg, w, l):
        posted3.append(int(hwnd))
        state3["windows"] = [x for x in state3["windows"] if int(x.hwnd) != int(hwnd)]

    monkeypatch.setitem(sys.modules, "win32gui", types.SimpleNamespace(PostMessage=fake_post3))
    monkeypatch.setitem(sys.modules, "win32con", types.SimpleNamespace(WM_CLOSE=0x10))
    profile3 = tmp_path / "profile-other"
    win3 = rb.BenchWindow("brave.exe", "http://127.0.0.1:1/task/pick?run=z", profile3, monitor, expected_title=expected)
    assert win3.open(timeout_s=0.05, poll_s=0.005, settle_s=0, focus_timeout_s=0.1, focus_poll_s=0.005) is False
    assert win3.hwnd == 0 and "não apareceu" in win3.error
    assert profile3.exists() is False
    assert 6262 in killed3 and 999 not in killed3
    assert posted3 == [33]  # graceful close only; unrelated PID was never killed


def test_reflex_bench_window_close_matches_only_own_tree_and_profile(tmp_path, monkeypatch):
    rb = _bench()
    expected = rb.bench_title("pick")
    monitor = {"left": 0, "top": 0, "width": 1280, "height": 900}
    profile = tmp_path / "profile-close"
    profile.mkdir()
    (profile / "file").write_text("x", encoding="utf-8")
    proc = _FakeProc(pid=4242)
    ours = types.SimpleNamespace(hwnd=22, title=expected)
    our_child = types.SimpleNamespace(hwnd=23, title=expected)
    other_task = types.SimpleNamespace(hwnd=33, title="Reflex Bench — Ordem crescente")
    unrelated = types.SimpleNamespace(hwnd=44, title="YouTube")
    pids = {22: 4242, 23: 4243, 33: 999, 44: 888}
    state, killed = _fake_windows_env(
        monkeypatch, rb, proc=proc, window_rows=[ours, our_child, other_task, unrelated],
        pids=pids, children={4242: [4243], 4243: []},
    )
    posted: list[int] = []
    fake_gui = types.SimpleNamespace(PostMessage=lambda hwnd, msg, w, l: posted.append(int(hwnd)))
    monkeypatch.setitem(sys.modules, "win32gui", fake_gui)
    monkeypatch.setitem(sys.modules, "win32con", types.SimpleNamespace(WM_CLOSE=0x10))

    win = rb.BenchWindow("brave.exe", "http://127.0.0.1:1/task/pick?run=x", profile, monitor, expected_title=expected)
    win.proc = proc
    win.hwnd = 22
    win.close(settle_s=0, window_wait_s=0.05, profile_tries=2, profile_retry_s=0.001)

    assert profile.exists() is False
    assert 999 not in killed and 888 not in killed
    assert set(killed) <= {4242, 4243} and 4242 in killed
    assert 33 not in posted and 44 not in posted
    assert set(posted) <= {22, 23}
    assert all(int(w.hwnd) not in (22, 23) for w in state["windows"])


def test_reflex_bench_run_one_gates_engine_on_ready_and_foreground(tmp_path, monkeypatch):
    rb = _bench()
    srv = rb.BenchServer()
    launched: list[bool] = []
    closes: list[bool] = []

    class FakeWindow:
        emit_ready = False
        fg_result = False

        def __init__(self, browser, url, profile_dir, monitor, expected_title=None):
            self.url = url
            self.profile_dir = profile_dir
            self.expected_title = expected_title
            self.hwnd = 22
            self.proc = None
            self.error = ""

        def open(self, *a, **k):
            if self.emit_ready:
                from urllib.parse import parse_qs, urlparse

                rid = parse_qs(urlparse(self.url).query).get("run", [""])[0]
                srv.state.apply(rid, {"type": "ready"})
            return True

        def ensure_foreground(self, *a, **k):
            return self.fg_result

        def close(self):
            closes.append(True)

    class FakeEngineProc:
        pid = 777
        returncode = 0

        def communicate(self, timeout=None):
            return "", ""

        def poll(self):
            return None

        def kill(self):
            pass

    def fail_popen(*a, **k):
        launched.append(True)
        raise AssertionError("engine should not launch before page ready + foreground")

    monkeypatch.setattr(rb, "BenchWindow", FakeWindow)
    monkeypatch.setattr(rb, "PAGE_READY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(rb.subprocess, "Popen", fail_popen)
    common = dict(
        server=srv, task_id="pick", profile="before", trial=0, browser="brave.exe",
        monitor={"left": 0, "top": 0, "width": 1280, "height": 900}, root=tmp_path,
        opencode_exe="opencode.cmd", planner_spec="m",
        profiles={"before": {"engine_base": str(tmp_path)}}, db_path=None, timeout_s=5.0,
    )
    try:
        # Page never sends ready -> clean abort, no engine launch.
        r = rb.run_one(**common)
        assert r["success"] is False and r["page_ready"] is False and r["window_foreground_at_start"] is False
        assert r["error"] == "janela do benchmark não ficou pronta/em primeiro plano"
        assert r["engine_s"] is None and launched == [] and len(closes) == 1

        # Page ready but window lost foreground -> still aborts before engine launch.
        FakeWindow.emit_ready = True
        FakeWindow.fg_result = False
        r2 = rb.run_one(**common)
        assert r2["page_ready"] is True and r2["window_foreground_at_start"] is False
        assert r2["error"] == "janela do benchmark não ficou pronta/em primeiro plano"
        assert r2["engine_s"] is None and launched == [] and len(closes) == 2

        # Ready + foreground -> engine launches; missing task completion is reported as such.
        FakeWindow.fg_result = True
        monkeypatch.setattr(rb.subprocess, "Popen", lambda *a, **k: FakeEngineProc())
        r3 = rb.run_one(**common)
        assert r3["page_ready"] is True and r3["window_foreground_at_start"] is True
        assert r3["success"] is False and r3["engine_s"] is not None
        assert r3["error"] == "tarefa não concluída"
        assert "timeout" not in r3["error"]
    finally:
        srv.close()


def test_reflex_bench_parse_dive_output_tolerates_logs_and_garbage():
    rb = _bench()
    payload = {"status": "done", "summary": "feito {ok}", "run_dir": "C:/tmp/run-1", "turns": 2}
    assert rb.parse_dive_output(json.dumps(payload)) == payload
    noisy = "aviso: algo\nlinha antes\n" + json.dumps(payload, indent=2) + "\ntrailing log\n"
    assert rb.parse_dive_output(noisy) == payload
    assert rb.parse_dive_output("") == {}
    assert rb.parse_dive_output("sem json aqui") == {}
    assert rb.parse_dive_output('{"status": "failed"') == {}


def test_reflex_bench_dive_metrics_from_journal(tmp_path):
    rb = _bench()
    from bemtevi.core.journal import load_events

    run_dir = tmp_path / "dive-run"
    run_dir.mkdir()
    events = [
        {"type": "run_start", "label": "seq", "planner": "opencode-go:deepseek-v4.1-flash"},
        {"type": "observation", "turn": 0, "capture_ms": 120, "uia_ms": 35},
        {
            "type": "planner_turn", "turn": 1, "ttft_ms": 110, "total_ms": 900,
            "first_action_ms": 340, "lines": 2,
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50,
                      "prompt_tokens_details": {"cached_tokens": 600},
                      "completion_tokens_details": {"reasoning_tokens": 20}},
        },
        {"type": "command", "turn": 1, "action": {"ok": True, "ms": 45}},
        {"type": "command", "turn": 1, "action": {"ok": True, "ms": 30}},
        {
            "type": "planner_turn", "turn": 2, "ttft_ms": 80, "total_ms": 700,
            "first_action_ms": 160, "lines": 1,
            "usage": {"prompt_tokens": 1500, "completion_tokens": 30},
        },
        {
            "type": "planner_turn", "turn": 3, "ttft_ms": None, "total_ms": 300,
            "first_action_ms": 210, "lines": 1, "usage": {},
        },
        {"type": "run_end", "status": "done", "summary": "Concluído!", "duration_ms": 2500},
    ]
    (run_dir / "events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    m = rb.dive_metrics(load_events(run_dir))
    assert m["steps"] == 3 and m["tool_calls"] == 2
    assert m["first_action_ms"] == 340.0
    # First turn's first_action_ms is reported separately; later turns approximate action response.
    assert m["action_response_ms"] == [160.0, 210.0]
    assert m["ttft_ms"] == [110.0, 80.0]
    assert m["reasoning_ms"] == []
    assert m["tool_ms"] == [45.0, 30.0]
    assert m["tokens"] == {"input": 2500, "output": 80, "reasoning": 20, "cache_read": 600, "cache_write": 0}
    assert m["context_end_tokens"] == 1500
    assert len(m["step_rows"]) == 3
    assert m["status"] == "done" and m["summary"] == "Concluído!"

    # run_end.usage wins when present (OpenAI-style keys mapped to bench keys).
    end_usage = [{
        "type": "planner_turn", "turn": 1, "first_action_ms": 200,
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }, {
        "type": "run_end", "status": "done", "summary": "ok",
        "usage": {"prompt_tokens": 3000, "completion_tokens": 90,
                  "prompt_tokens_details": {"cached_tokens": 100},
                  "completion_tokens_details": {"reasoning_tokens": 40}},
    }]
    m2 = rb.dive_metrics(end_usage)
    assert m2["tokens"] == {"input": 3000, "output": 90, "reasoning": 40, "cache_read": 100, "cache_write": 0}
    assert m2["context_end_tokens"] == 3000

    # Empty journal is safe (zero samples, no crash in summary helpers).
    empty = rb.dive_metrics([])
    assert empty["steps"] == 0 and empty["action_response_ms"] == [] and empty["first_action_ms"] is None
    assert empty["tokens"]["input"] == 0 and empty["context_end_tokens"] == 0
    assert rb._pct(empty["action_response_ms"], 0.5) is None
    assert rb._stat_block(empty["action_response_ms"])["n"] == 0


def test_reflex_bench_dive_command_and_env(tmp_path, monkeypatch):
    rb = _bench()
    cmd = rb.build_dive_cmd("opencode-go:deepseek-v4.1-flash", "fazer algo", python_exe="py.exe")
    assert cmd[:5] == ["py.exe", "-m", "bemtevi", "run", "fazer algo"]
    assert cmd[cmd.index("--model") + 1] == "opencode-go:deepseek-v4.1-flash"
    assert cmd[cmd.index("--decider") + 1] == "local"
    assert cmd[cmd.index("--mode") + 1] == "auto"
    for flag in ("--yes", "--json", "--no-hud", "--no-hooks"):
        assert flag in cmd
    assert "XDG_CONFIG_HOME" not in cmd
    default_cmd = rb.build_dive_cmd("spec", "goal")
    assert default_cmd[0] == sys.executable

    existing = str(tmp_path / "existing")
    monkeypatch.setenv("PYTHONPATH", existing)
    monkeypatch.setenv("BEMTEVI_NO_POPUP", "0")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    env = rb.build_dive_env()
    parts = env["PYTHONPATH"].split(os.pathsep)
    assert str(rb.ROOT / "src") in parts and existing in parts
    assert parts.index(str(rb.ROOT / "src")) < parts.index(existing)
    assert env["BEMTEVI_NO_AUTOSTART"] == "1" and env["BEMTEVI_NO_POPUP"] == "1"
    assert env["BEMTEVI_NO_VOICE"] == "1" and env["BEMTEVI_REMOTE_HUD"] == "0"
    assert "XDG_CONFIG_HOME" not in env


def test_reflex_bench_profile_validation_and_prepare_skips_dive(tmp_path, monkeypatch):
    rb = _bench()
    assert rb.parse_profiles("before,after,dive,bogus") == ["before", "after", "dive"]
    assert rb.parse_profiles(" dive ") == ["dive"]
    assert rb.parse_profiles("") == []

    calls: list[str] = []

    def fake_prepare(profile, root, planner_spec):
        calls.append(profile)
        return {"engine_base": f"X:/{profile}", "model": f"model-{profile}"}

    monkeypatch.setattr(rb, "prepare_profile", fake_prepare)
    prof = rb.prepare_profiles(["before", "dive", "after"], tmp_path, "spec")
    assert calls == ["before", "after"]
    assert set(prof) == {"before", "after"}
    calls.clear()
    assert rb.prepare_profiles(["dive"], tmp_path, "spec") == {}
    assert calls == []


def test_reflex_bench_main_prepares_only_opencode_profiles_and_payload_includes_dive(tmp_path, monkeypatch):
    rb = _bench()
    from bemtevi import config as config_mod

    prepared: list[str] = []

    def fake_prepare(profile, root, planner_spec):
        prepared.append(profile)
        return {"engine_base": f"X:/{profile}", "model": f"model-{profile}"}

    def fake_run_one(*, server, task_id, profile, trial, **kw):
        return {
            "task": task_id, "profile": profile, "trial": trial, "success": True,
            "task_time_s": 1.2, "engine_s": 1.3, "steps": 2, "tool_calls": 1,
            "action_response_ms": [140.0], "ttft_ms": [90.0], "reasoning_ms": [],
            "tool_ms": [25.0], "first_action_ms": 300.0,
            "tokens": {"input": 100, "output": 10, "reasoning": 0, "cache_read": 0, "cache_write": 0},
            "context_end_tokens": 100, "error": "", "session_id": "",
            "metrics_source": "dive_journal" if profile == "dive" else "",
            "dive_status": "done" if profile == "dive" else "", "dive_summary": "", "run_dir": "",
        }

    class FakeConfig:
        def get(self, key, default=None):
            return "fake:planner" if key == "roles.planner" else default

    monkeypatch.setattr(config_mod.Config, "load", classmethod(lambda cls: FakeConfig()))
    monkeypatch.setattr(rb, "prepare_profile", fake_prepare)
    monkeypatch.setattr(rb, "run_one", fake_run_one)
    monkeypatch.setattr(rb, "find_browser", lambda: "brave.exe")
    monkeypatch.setattr(rb, "find_opencode_db", lambda: None)
    monkeypatch.setattr(rb, "pick_bench_monitor", lambda: {"left": 0, "top": 0, "width": 1280, "height": 720})
    monkeypatch.setattr(rb, "_engine_version", lambda exe: "test" if exe else "")

    # Dive-only: no OpenCode CLI needed, prepare_profile never called, payload mentions dive.
    monkeypatch.setattr(rb.shutil, "which", lambda name: None)
    out_dive = tmp_path / "dive.json"
    rc = rb.main([
        "--profiles", "dive", "--tasks", "seq", "--trials", "1", "--timeout", "5",
        "--no-micro", "--out", str(out_dive),
    ])
    assert rc == 0 and prepared == []
    payload = json.loads(out_dive.read_text(encoding="utf-8"))
    assert payload["model"] == "fake:planner"
    assert payload["planner_spec"] == "fake:planner"
    assert "dive" in payload["profiles"] and "dive" in payload["notes"].lower()
    assert payload["runs"][0]["profile"] == "dive" and payload["runs"][0]["success"] is True
    assert payload["summary"]["dive"]["successes"] == 1

    # Mixed with OpenCode profile: only `before` is prepared.
    monkeypatch.setattr(rb.shutil, "which", lambda name: "opencode.cmd" if name == "opencode" else None)
    out_mixed = tmp_path / "mixed.json"
    rc2 = rb.main([
        "--profiles", "before,dive", "--tasks", "seq", "--trials", "1", "--timeout", "5",
        "--no-micro", "--out", str(out_mixed),
    ])
    assert rc2 == 0 and prepared == ["before"]
    payload2 = json.loads(out_mixed.read_text(encoding="utf-8"))
    assert [r["profile"] for r in payload2["runs"]] == ["before", "dive"]


def test_reflex_bench_run_one_dive_uses_journal_and_server_completion(tmp_path, monkeypatch):
    rb = _bench()
    from urllib.parse import parse_qs, urlparse

    srv = rb.BenchServer()
    closes: list[bool] = []
    holder: dict = {}
    run_dir = tmp_path / "dive-run"
    run_dir.mkdir()
    events = [
        {"type": "planner_turn", "turn": 1, "ttft_ms": 100, "total_ms": 500,
         "first_action_ms": 300, "lines": 2,
         "usage": {"prompt_tokens": 500, "completion_tokens": 20}},
        {"type": "command", "action": {"ok": True, "ms": 25}},
        {"type": "planner_turn", "turn": 2, "ttft_ms": 80, "total_ms": 400,
         "first_action_ms": 140, "lines": 1,
         "usage": {"prompt_tokens": 700, "completion_tokens": 15}},
        {"type": "run_end", "status": "done", "summary": "form enviado", "duration_ms": 1200},
    ]
    (run_dir / "events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    launched: dict = {}

    class FakeWindow:
        def __init__(self, browser, url, profile_dir, monitor, expected_title=None):
            self.url = url
            self.hwnd = 22
            self.proc = None
            self.expected_title = expected_title
            self.error = ""

        def open(self, *a, **k):
            rid = parse_qs(urlparse(self.url).query)["run"][0]
            holder["rid"] = rid
            srv.state.apply(rid, {"type": "ready"})
            return True

        def ensure_foreground(self, *a, **k):
            return True

        def _tree_pids(self):
            return set(), False

        def close(self):
            closes.append(True)

    class DiveProc:
        pid = 888
        returncode = 0

        def communicate(self, timeout=None):
            rid = holder["rid"]
            srv.state.apply(rid, {"type": "submit", "nome": "Bemtevi", "codigo": "4821", "cidade": "Curitiba"})
            return json.dumps({"status": "done", "summary": "form enviado", "run_dir": str(run_dir)}), ""

        def poll(self):
            return None

        def kill(self):
            pass

    def fake_popen(args, **kw):
        launched["cmd"] = list(args)
        launched["env"] = dict(kw.get("env") or {})
        launched["cwd"] = kw.get("cwd")
        return DiveProc()

    monkeypatch.setattr(rb, "BenchWindow", FakeWindow)
    monkeypatch.setattr(rb.subprocess, "Popen", fake_popen)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    try:
        r = rb.run_one(
            server=srv, task_id="form", profile="dive", trial=0, browser="brave.exe",
            monitor={"left": 0, "top": 0, "width": 1280, "height": 900}, root=tmp_path,
            opencode_exe="", planner_spec="opencode-go:deepseek-v4.1-flash",
            profiles={}, db_path=None, timeout_s=5.0,
        )
    finally:
        srv.close()
    assert r["success"] is True and r["timed_out"] is False
    assert r["task_time_s"] is not None and r["engine_s"] is not None
    assert r["metrics_source"] == "dive_journal"
    assert r["dive_status"] == "done" and r["dive_summary"] == "form enviado"
    assert r["run_dir"] == str(run_dir)
    assert r["steps"] == 2 and r["tool_calls"] == 1
    assert r["action_response_ms"] == [140.0] and r["ttft_ms"] == [100.0, 80.0]
    assert r["first_action_ms"] == 300.0 and r["reasoning_ms"] == []
    assert r["tokens"]["input"] == 1200 and r["tokens"]["output"] == 35
    assert r["context_end_tokens"] == 700
    assert r["error"] == "" and r["returncode"] == 0
    assert closes == [True]
    assert launched["cmd"][:5] == [sys.executable, "-m", "bemtevi", "run", rb.TASKS["form"]["goal"]]
    assert launched["cmd"][launched["cmd"].index("--model") + 1] == "opencode-go:deepseek-v4.1-flash"
    assert "--json" in launched["cmd"] and "--no-hud" in launched["cmd"]
    env = launched["env"]
    assert env["BEMTEVI_NO_AUTOSTART"] == "1" and env["BEMTEVI_NO_POPUP"] == "1"
    assert env["BEMTEVI_NO_VOICE"] == "1" and env["BEMTEVI_REMOTE_HUD"] == "0"
    assert "XDG_CONFIG_HOME" not in env
