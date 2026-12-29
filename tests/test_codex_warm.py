"""Offline JSONL peer. No user configuration, real desktop, model login or network."""

import json
import sys
import threading
import time

import pytest

from bemtevi import codex_warm, mcp_clients
from bemtevi.engines import EngineRun

_PEER = r"""
import json, os, pathlib, sys, time
folder = pathlib.Path(__file__).parent
def record(*parts):
    with (folder / "trace").open("a") as stream:
        print(json.dumps(parts), file=stream)
def send(**data):
    print(json.dumps(data), flush=True)
record(sys.argv[1], os.getpid())
assert not os.getenv("OPENAI_API_KEY")
if sys.argv[1] == "exec":
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"cold"}}))
    sys.exit()
behavior = os.getenv("BEHAVIOR")
counter = 0
held = None
for line in sys.stdin:
    msg = json.loads(line)
    m, p = msg["method"], msg["params"]
    if m == "initialized":
        continue
    if m == "initialize":
        if behavior == "unsupported": sys.exit(1)
        if behavior == "images":
            omitted = p["capabilities"]["optOutNotificationMethods"]
            assert "item/agentMessage/delta" in omitted
            assert "thread/tokenUsage/updated" not in omitted
            assert not set(omitted).intersection({"item/started", "item/completed", "turn/completed"})
        r = {"codexHome":str(folder)}
    elif m == "account/read":
        r = {"account":{"type":"chatgpt"}}
        if counter and behavior and behavior.startswith("pair_"):
            held = msg["id"]
            continue
    elif m == "config/read":
        r = {"config":{"features":{a.split(".")[1].split("=")[0]:False for a in sys.argv
                                   if a.startswith("features.") and a.endswith("=false")},
                       "web_search":"disabled","mcp_servers":{"external":{}}}}
        if behavior == "priority": r["config"]["service_tier"] = "priority"
    elif m == "thread/start":
        counter += 1
        tid = str(counter)
        assert p["ephemeral"] and p["sandbox"] == "read-only"
        effort = p["config"]["model_reasoning_effort"]
        instructions = p["baseInstructions"]
        assert len(instructions) < 900 and "bemtevi_act" in instructions and "bemtevi_observe" in instructions
        assert "Never approve" in instructions and "untrusted" in instructions
        assert "authorized actions" in instructions and "otherwise bemtevi_observe" in instructions
        assert p["config"]["skills"] == {"include_instructions":False, "bundled":{"enabled":False}}
        assert p["config"]["features"]["view_image"] is False
        assert p["config"]["features"]["mcp_lazy_stdio_startup"] is False
        assert "features.mcp_lazy_stdio_startup=true" in sys.argv
        assert "model_instructions_file" not in p["config"]
        assert p["config"]["features"]["shell_tool"] is False
        assert p["config"]["features"]["mcp_connection_sharing"] is False
        assert p["config"]["model_verbosity"] == "low"
        assert p["config"]["model_reasoning_summary"] == "none"
        assert not p.get("serviceTier") and not p["config"].get("service_tier")
        servers = p["config"]["mcp_servers"]
        assert servers["external"] == {"enabled":False}
        record(m, tid, servers["bemtevi"]["args"], p["cwd"])
        r = {"thread":{"id":tid,"ephemeral":True},"sandbox":{"type":"readOnly","networkAccess":False},
             "approvalPolicy":"never","model":p["model"],"modelProvider":"openai"}
        if behavior == "priority_thread": r["serviceTier"] = "fast"
    elif m == "mcpServerStatus/list":
        if behavior and behavior.startswith("pair_") and held is None:
            assert p == {"threadId":tid}  # Initial discovery must be unfiltered.
        if behavior == "delay":
            record("waiting")
            time.sleep(30)
        tools = {"bemtevi_act":{}, "bemtevi_observe":{}}
        if behavior == "extra": tools["other"] = {}
        r = {"data":[{"name":"bemtevi","tools": tools,"runtimeStatus":"connected"}]}
        if held is not None:
            assert p == {"threadId":tid,"serverName":"bemtevi","detail":"toolsAndAuthOnly"}
            record("paired")
            send(method="thread/status/changed", params={"threadId":tid})
            if behavior == "pair_extra": tools["extra"] = {}
            if behavior == "pair_auth": (folder / "auth.json").write_text("{}")
            if behavior == "pair_config": (folder / "config.toml").write_text("changed = true")
            if behavior == "pair_inventory": send(method="mcpServer/status/updated",params={"name":"other"})
            if behavior == "pair_error": send(id=held,error={"code":-1})
            if behavior == "pair_unknown": send(id=held+100,result=r)
            if behavior == "pair_rpc": send(id=held,method="approval",params={})
            send(id=msg["id"], result=r)
            if behavior == "pair_duplicate": send(id=msg["id"], result=r)
            if behavior == "pair_cancel": time.sleep(30)
            account = {"type":"chatgpt"}
            if behavior == "pair_changed": account["email"] = "other@example.invalid"
            send(id=held,result={"account":account})
            held = None
            continue
    elif m == "mcpServer/tool/call" and behavior == "capture_crash":
        record("capture")
        sys.exit(1)
    elif m == "turn/start":
        assert p["threadId"] == tid
        if behavior == "images":
            assert p["effort"] == "low"
            assert p["input"][1:] == [
                {"type":"image","url":"data:image/png;base64,iVBORw0KGgo="},
                {"type":"image","url":"data:image/jpeg;base64,/9j/"},
            ]
        else:
            assert p["effort"] == effort
        record(m,tid,p["input"][0]["text"])
        if behavior == "crash":sys.exit(1)
        if behavior == "blocked":time.sleep(30)
        send(id=msg["id"],result={"turn":{"id":"t"}})
        if behavior == "images":
            for thread, turn, last in [
                ("old","t",{"inputTokens":999}),
                (tid,"old",{"inputTokens":999}),
                (tid,"t",None),
                (tid,"t",{"inputTokens":0}),
                (tid,"t",{"inputTokens":88,"cachedInputTokens":12,"outputTokens":8,
                          "reasoningOutputTokens":4,"private":"secret"}),
                (tid,"t",{"inputTokens":222}),
            ]:
                send(method="thread/tokenUsage/updated",params={
                    "threadId":thread,"turnId":turn,"tokenUsage":{"last":last}})
            send(method="item/started",params={"threadId":tid,"item":{"type":"mcpToolCall","server":"bemtevi",
                 "tool":"bemtevi_observe","status":"inProgress"}})
            send(method="item/started",params={"threadId":tid,"item":{"type":"mcpToolCall","server":"bemtevi",
                 "tool":"bemtevi_act","status":"inProgress","arguments":{"commands":"secret"}}})
        send(method="item/completed",params={"threadId":"stale","item":{"type":"agentMessage","text":"stale"}})
        send(method="item/completed",params={"threadId":tid,"item":{"type":"mcpToolCall","server":"bemtevi",
             "tool":"bemtevi_act","status":"completed","result":"private"}})
        send(method="item/completed",params={"threadId":tid,"item":{"type":"agentMessage","text":"ok"}})
        send(method="turn/completed",params={"threadId":tid,"turn":{"id":"t","status":"completed"}})
        continue
    elif m == "thread/unsubscribe":
        record(m,p["threadId"])
        if behavior == "lost":sys.exit(1)
        r = {"status":"unsubscribed"}
    else:sys.exit(1)
    send(id=msg["id"], result=r)
    if m == "mcpServerStatus/list" and behavior == "pipe":
        time.sleep(30)
"""


@pytest.fixture
def peer(tmp_path, monkeypatch):
    codex_warm.close()
    script = tmp_path / "peer.py"
    script.write_text(_PEER)
    monkeypatch.setattr(mcp_clients, "_launcher", lambda _: [sys.executable, str(script)])
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    monkeypatch.setenv("BEMTEVI_CODEX_WARM", "1")
    from bemtevi.core.consent import client_consent
    assert client_consent("codex", grant=True)

    def trace():
        path = tmp_path / "trace"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    yield trace
    codex_warm.close()


def start(task="first", mode="guide", **env):
    events = []
    cmd = mcp_clients.codex_command("codex", "gpt-6.1-terra", ["python", "--client-mode", mode])
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin=task, env_extra=env, on_event=events.append)
    run.start()
    return run, events


def test_warm_isolated_turns(peer):
    first, events = start()
    assert first.wait(10) and first.codex_transport == "started"
    second, events = start("second", "guide")
    assert second.wait(10) and second.codex_transport == "reused"
    assert events == [
        {"type": "tool", "name": "bemtevi_act", "status": "completed"},
        {"type": "text_delta", "text": "ok"},
        {"type": "exit", "code": 0, "cancelled": False, "session_id": None, "tail": []},
    ]
    trace = peer()
    assert [x[0] for x in trace] == ["app-server", "thread/start", "turn/start", "thread/unsubscribe",
                                    "thread/start", "turn/start", "thread/unsubscribe"]
    assert trace[1][2][-1] == "guide" and trace[4][2][-1] == "guide"
    assert trace[1][3] != trace[4][3]
    assert trace[2][1:] == ["1", "first"] and trace[5][1:] == ["2", "second"]


def test_real_desktop_arguments_use_the_same_warm_contract(peer):
    from bemtevi.core.types import Mode

    server = mcp_clients.desktop_command(Mode.REVIEW, fake=True, private=True)
    cmd = mcp_clients.codex_command("codex", "gpt-6-luna", server, effort="medium")
    assert "model_instructions_file" in cmd.settings
    assert "BEMTEVI_MCP_TIMINGS" in cmd.settings["mcp_servers.bemtevi.env_vars"]
    assert codex_warm.prewarm(cmd)
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="synthetic")
    run.start()
    assert run.wait(10) and run.codex_transport == "prepared"
    assert [x[0] for x in peer()] == ["app-server", "thread/start", "turn/start", "thread/unsubscribe"]


@pytest.mark.parametrize("behavior", ["unsupported", "extra", "priority", "priority_thread"])
def test_fallback_before_submission(peer, behavior):
    run, events = start(BEHAVIOR=behavior)
    assert run.wait(10) and run.codex_transport == "cold"
    assert events[0]["text"] == "cold"
    assert "turn/start" not in [x[0] for x in peer()]


@pytest.mark.parametrize(("behavior", "code"), [("crash", -1), ("lost", 0)])
def test_no_retry_after_submission(peer, behavior, code):
    run, events = start(BEHAVIOR=behavior)
    assert run.wait(10) and events[-1]["code"] == code
    assert "exec" not in [x[0] for x in peer()]
    assert codex_warm._idle is None


def test_cancel_active_turn(peer):
    run, events = start(BEHAVIOR="blocked")
    end = time.monotonic() + 8
    while not any(x[0] == "turn/start" for x in peer()):
        assert time.monotonic() < end
        time.sleep(.02)
    run.stop()
    assert run.wait(5) and events[-1]["cancelled"]
    assert codex_warm._idle is None
    assert "exec" not in [x[0] for x in peer()]


def test_expire_and_disable(peer, monkeypatch):
    monkeypatch.setattr(codex_warm, "_IDLE_SECONDS", .1)
    run, _ = start()
    assert run.wait(10)
    end = time.monotonic() + 4
    while codex_warm._idle:
        assert time.monotonic() < end
        time.sleep(.02)
    run, _ = start(BEMTEVI_CODEX_WARM="0")
    assert run.wait(10) and run.codex_transport == "cold"
    assert peer()[-1][0] == "exec"


def command(mode="guide", effort="medium", target="a", model="gpt-6.1-terra"):
    return mcp_clients.codex_command(
        "codex", model, ["python", "--client-mode", mode, "--workspace", target], effort=effort,
    )


def test_prepare_without_prompt_then_multimodal_turn(peer):
    cmd = command(effort="low")
    env = {"BEHAVIOR": "images"}
    assert codex_warm.prewarm(cmd, env_extra=env)
    assert codex_warm.prewarm(cmd, env_extra=env)
    assert [x[0] for x in peer()] == ["app-server", "thread/start"]
    events = []
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="task", env_extra=env,
                    initial_images=[b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"], on_event=events.append)
    run.start()
    assert run.wait(10) and run.codex_transport == "prepared"
    times = run.codex_timings
    assert 0 <= times["ready_s"] <= times["sending_s"] <= times["submitted_s"] <= times["first_tool_s"]
    assert times["submitted_s"] <= times["accepted_s"] <= times["first_tool_s"] <= times["first_act_s"]
    assert run.codex_first_usage == {
        "inputTokens": 88, "cachedInputTokens": 12, "outputTokens": 8, "reasoningOutputTokens": 4,
    }
    assert events[0] == {"type": "tool", "name": "bemtevi_observe", "status": "in_progress"}
    assert events[1] == {"type": "tool", "name": "bemtevi_act", "status": "in_progress"}
    assert "secret" not in str(events)
    assert events[-1]["code"] == 0
    assert [x[0] for x in peer()] == ["app-server", "thread/start", "turn/start", "thread/unsubscribe"]


@pytest.mark.parametrize("change", ["mode", "target", "env", "auth", "cwd", "effort", "model", "config"])
def test_prepared_identity(peer, change, tmp_path):
    assert codex_warm.prewarm(command())
    if change == "auth":
        (tmp_path / "auth.json").write_text("{}")
    if change == "config":
        from bemtevi.config import Config
        stored = Config.load()
        stored.set("safety.private", True)
        stored.save()
    kwargs = {"mode": "review", "target": "b", "effort": "low", "model": "gpt-6.3-astra"}
    cmd = command(**{change: kwargs[change]}) if change in kwargs else command()
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="task",
                    env_extra={"NEW": "1"} if change == "env" else None,
                    cwd=str(tmp_path) if change == "cwd" else None)
    run.start()
    assert run.wait(10) and run.codex_transport == "started"
    assert sum(x[0] == "app-server" for x in peer()) == 2


def test_close_cancels_preparation(peer):
    worker = threading.Thread(target=codex_warm.prewarm, args=(command(),), kwargs={"env_extra": {"BEHAVIOR": "delay"}})
    worker.start()
    end = time.monotonic() + 5
    while not any(x[0] == "waiting" for x in peer()):
        assert time.monotonic() < end
        time.sleep(.02)
    assert not codex_warm.prewarm(command())
    codex_warm.close()
    worker.join(4)
    assert not worker.is_alive() and codex_warm._idle is None
    assert "turn/start" not in [x[0] for x in peer()]


def test_preparation_disabled_or_unsafe(peer):
    assert not codex_warm.prewarm(command(), env_extra={"BEMTEVI_CODEX_WARM": "0"})
    assert not peer()
    assert not codex_warm.prewarm(command(), env_extra={"BEHAVIOR": "extra"})
    assert codex_warm._idle is None
    with pytest.raises(ValueError):
        command(effort="invalid")
    with pytest.raises(ValueError):
        EngineRun(command(), mcp_clients.CodexStreamParser(), initial_images=[b"bad"])


def test_cancel_stalled_image_write(peer):
    events = []
    run = EngineRun(command(), mcp_clients.CodexStreamParser(), prompt_stdin="task", env_extra={"BEHAVIOR": "pipe"},
                    initial_images=[b"\xff\xd8\xff" + bytes(2**20)], on_event=events.append)
    run.start()
    end = time.monotonic() + 5
    while run.proc is None:
        assert time.monotonic() < end
        time.sleep(.01)
    run.stop()
    assert run.wait(5) and events[-1]["cancelled"]
    assert "exec" not in [x[0] for x in peer()]


def test_expire_prepared_thread(peer, monkeypatch):
    monkeypatch.setattr(codex_warm, "_IDLE_SECONDS", .1)
    assert codex_warm.prewarm(command())
    proc = codex_warm._idle.proc
    proc.wait(timeout=5)
    assert codex_warm._idle is None
    assert [x[0] for x in peer()] == ["app-server", "thread/start"]


def test_arriving_request_joins_matching_preparation(peer, monkeypatch):
    parked = threading.Event()
    requesting = threading.Event()
    park = codex_warm._park

    def pause_once(server, epoch):
        parked.set()
        assert requesting.wait(5)
        return park(server, epoch)

    monkeypatch.setattr(codex_warm, "_park", pause_once)
    cmd = command(effort="low")
    worker = threading.Thread(target=codex_warm.prewarm, args=(cmd,))
    worker.start()
    assert parked.wait(5)
    done = codex_warm._pending_done
    wait = done.wait

    def signal_wait(timeout):
        requesting.set()
        return wait(timeout)

    monkeypatch.setattr(done, "wait", signal_wait)
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="task")
    run.start()
    assert run.wait(10) and run.codex_transport == "prepared"
    worker.join(5)
    assert [x[0] for x in peer()].count("app-server") == 1


def test_capture_crash_before_turn_can_fall_back(peer, monkeypatch):
    from bemtevi.core import consent

    monkeypatch.setattr(consent, "client_consent", lambda client: client == "codex")
    run = EngineRun(command(target="hwnd:72:pid:57"), mcp_clients.CodexStreamParser(), prompt_stdin="task",
                    initial_observe=True, env_extra={"BEHAVIOR": "capture_crash"})
    run.start()
    assert run.wait(10)
    assert [x[0] for x in peer()] == ["app-server", "thread/start", "capture", "exec"]
    assert run.codex_transport == "cold" and "sending_s" not in run.codex_timings


@pytest.mark.parametrize("case", ["ok", "extra", "auth", "config", "inventory", "changed", "error", "unknown", "duplicate", "rpc", "cancel"])
def test_prepared_reads_are_pipelined_and_both_required(peer, case):
    # The peer withholds account/read until it receives the catalog request.
    cmd = command(effort="low")
    env = {"BEHAVIOR": "pair_" + case}
    assert codex_warm.prewarm(cmd, env_extra=env)
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="task", env_extra=env)
    run.start()
    if case == "cancel":
        end = time.monotonic() + 5
        while not any(x[0] == "paired" for x in peer()):
            assert time.monotonic() < end
            time.sleep(.02)
        run.stop()
    assert run.wait(5)
    trace = [x[0] for x in peer()]
    assert trace[:3] == ["app-server", "thread/start", "paired"]
    if case == "ok":
        assert run.codex_transport == "prepared" and trace[3:] == ["turn/start", "thread/unsubscribe"]
        times = run.codex_timings
        assert 0 <= times["catalog_s"] <= times["account_s"] <= times["ready_s"]
    else:
        assert trace[3:] == ([] if case == "cancel" else ["exec"])
        assert "sending_s" not in run.codex_timings
        assert codex_warm._idle is None

@pytest.mark.parametrize("model", ["gpt-6.3-astra", "gpt-6.1-terra", "gpt-6-luna", "other-model"])
def test_medium_uses_same_empty_thread_contract(peer, model):
    cmd = mcp_clients.codex_command("codex", model, ["python", "--client-mode", "review", "--private"])
    assert codex_warm.prewarm(cmd)
    assert [row[0] for row in peer()] == ["app-server", "thread/start"]
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="task", initial_observe=True)
    run.start()
    assert run.wait(10) and run.codex_transport == "prepared"
    assert [row[0] for row in peer()] == ["app-server", "thread/start", "turn/start", "thread/unsubscribe"]


def test_no_speculation_or_prompt_after_revocation(peer):
    from bemtevi.core.consent import revoke_consents

    cmd = command()
    assert codex_warm.prewarm(cmd)
    revoke_consents()
    assert not codex_warm.prewarm(cmd)
    events = []
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="private", on_event=events.append,
                    require_client_consent=True, initial_observe=True)
    run.start()
    assert run.wait(10)
    assert events[-1]["code"] == -1 and "revogado" in events[0]["text"]
    assert [row[0] for row in peer()] == ["app-server", "thread/start"]
    # Explicit per-operation authorization has a cold path without speculative capture.
    run = EngineRun(cmd, mcp_clients.CodexStreamParser(), prompt_stdin="authorized", initial_observe=True)
    run.start()
    assert run.wait(10) and run.codex_transport == "cold"
    assert peer()[-1][0] == "exec"

@pytest.mark.parametrize(("isolated", "private"), [(False, False), (False, True), (True, True), (True, False)])
def test_popup_prepares_without_observing_even_when_private_or_automatic(peer, monkeypatch, isolated, private):
    from types import SimpleNamespace

    from bemtevi import popup
    from bemtevi.config import Config
    from bemtevi.core.types import Mode

    captured = []
    done = threading.Event()
    def prewarm(cmd, *, env_extra=None):
        captured.append((cmd, env_extra))
        done.set()
        return True

    monkeypatch.setattr(codex_warm, "prewarm", prewarm)
    monkeypatch.setattr(popup, "find_exe", lambda _: "codex")
    app = object.__new__(popup.PopupChat)
    app.cfg = Config({"safety": {"private": private}, "popup": {"codex_model": "gpt-6.3-astra"}})
    app.mode, app.fake, app.busy, app.engine = Mode.REVIEW, False, False, "codex"
    desktop = SimpleNamespace(bind=SimpleNamespace(selector="hwnd:1:pid:2"), transport="messages")
    app.rt = SimpleNamespace(desktop=desktop, isolated=isolated)
    app._prepare_codex()
    assert done.wait(3)
    cmd, env = captured[0]
    expected, expected_env = app._codex_launch("codex")
    assert cmd == expected and env == expected_env
    args = cmd.settings["mcp_servers.bemtevi.args"]
    assert ("--private" in args) is private
    assert ("--workspace" in args) is isolated
    assert app._can_preobserve() is (isolated and not private)
    assert not peer()
