from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.history import (
    build_steps,
    filter_steps,
    find_run_history,
    format_run_text,
    format_step_line,
    human_step,
    list_run_history,
    load_run,
    map_to_canvas,
    run_matches,
    run_title,
    search_runs,
    step_capture,
)
from bemtevi.core.journal import new_run
from bemtevi.core.overlay import NullHUD
from bemtevi.runtime import Runtime


def _sample_events():
    return [
        {"type": "observation", "capture": [-1920, 0, 1920, 1080], "monitor": [-1920, 0, 1920, 1080],
         "foreground": "opencode.exe", "foreground_title": "OpenCode"},
        {"type": "command", "turn": 1, "kind": "click", "raw": "click #3", "args": {"ref": 3},
         "decision": {"verdict": "allow", "risk": "low", "reason": ""},
         "action": {"ok": True, "ms": 120, "detail": "UIA Invoke", "target": {"kind": "point", "x": -1000, "y": 500, "rect": [-1050, 480, -950, 520], "label": "Salvar"}}},
        {"type": "command", "turn": 1, "kind": "type", "raw": 'type #2 "olá"', "args": {"ref": 2, "text": "olá"},
         "decision": {"verdict": "allow", "risk": "low", "reason": ""},
         "action": {"ok": True, "ms": 60, "detail": "3 caracteres", "target": {"kind": "point", "x": -900, "y": 400, "label": "Editor"}}},
        {"type": "command", "turn": 1, "kind": "click", "raw": "click #9", "args": {"ref": 9},
         "decision": {"verdict": "deny", "risk": "low", "reason": "elemento #9 não existe"},
         "action": {"ok": False, "denied": True, "ms": 0, "detail": "elemento #9 não existe"}},
        {"type": "replan", "turn": 1, "after": "click #9", "score": 0.42},
        {"type": "command", "turn": 2, "kind": "callout", "raw": 'callout 500 300 "Aqui oh"', "args": {"x": 500, "y": 300, "text": "Aqui oh"},
         "decision": {"verdict": "allow", "risk": "low", "reason": ""},
         "action": {"ok": True, "ms": 0, "detail": "anotado", "target": {"kind": "callout", "tx": 500, "ty": 300, "text": "Aqui oh"}}},
        {"type": "error", "message": "provedor caiu"},
        {"type": "run_end", "status": "done", "summary": "Feito", "duration_ms": 1500},
    ]


def test_build_steps_human_labels_states_and_capture_context():
    steps = build_steps(_sample_events())
    assert [s["type"] for s in steps] == ["command", "command", "command", "replan", "command", "error", "run_end"]
    assert steps[0]["title"] == 'Clicou em "Salvar"' and steps[0]["state"] == "ok"
    assert steps[0]["capture"] == [-1920, 0, 1920, 1080] and steps[0]["foreground"] == "OpenCode"
    assert steps[0]["target"]["label"] == "Salvar"
    assert steps[1]["title"] == 'Digitou "olá" em "Editor"'
    assert steps[2]["title"] == 'Clicou em "Salvar"' or "Clicou" in steps[2]["title"]
    assert steps[2]["state"] == "negado" and steps[2]["detail"] == "elemento #9 não existe"
    assert steps[3]["type"] == "replan" and "Replanejou" in steps[3]["title"] and "0.42" in steps[3]["title"]
    assert steps[4]["title"] == 'Escreveu na tela: "Aqui oh"' and steps[4]["target"]["text"] == "Aqui oh"
    assert steps[5]["title"].startswith("Erro:") and steps[5]["state"] == "falhou"
    assert steps[6]["type"] == "run_end" and "Fim (concluído)" in steps[6]["title"] and steps[6]["detail"] == "Feito"
    line = format_step_line(steps[0])
    assert line.startswith(" 1 ✓ Clicou") and "120ms" in line


def test_human_step_covers_all_commands():
    def hs(kind, args=None, action=None):
        return human_step(kind, args or {}, action or {})

    assert hs("click", {"x": 10, "y": 20}) == "Clicou em (10, 20)"
    assert hs("double", {"x": 10, "y": 20}) == "Clicou duas vezes em (10, 20)"
    assert hs("right", {"x": 10, "y": 20}) == "Clicou com botão direito em (10, 20)"
    assert hs("press", {"keys": "ctrl+shift+s"}) == "Pressionou Ctrl + Shift + S"
    assert hs("drag", {}, {"target": {"x": 1, "y": 2, "x2": 30, "y2": 40}}) == "Arrastou de (1, 2) até (30, 40)"
    assert hs("scroll", {"dx": 0, "dy": 3}) == "Rolou a tela (↓ 3)"
    assert hs("scroll", {"dx": -2, "dy": 0}) == "Rolou a tela (← 2)"
    assert hs("open", {"target": "notepad"}) == 'Abriu "notepad"'
    assert hs("focus", {"title": "Calculadora"}) == 'Focou "Calculadora"'
    assert hs("wait", {"ms": 400}) == "Aguardou 400 ms"
    assert hs("say", {"text": "oi"}) == 'Falou: "oi"'
    assert hs("callout", {"text": "olha"}) == 'Escreveu na tela: "olha"'
    assert hs("point", {"label": "aqui"}) == 'Apontou: "aqui"'
    assert hs("circle", {}, {"target": {"label": "Salvar"}}) == 'Circulou em "Salvar"'
    assert hs("highlight", {}) == "Destacou uma área"
    assert hs("clear") == "Limpou as anotações da tela"
    assert hs("done", {"text": "ok"}) == 'Concluiu: "ok"'
    assert hs("fail", {"text": "nao"}) == 'Falhou: "nao"'
    assert hs("unknown") == "unknown"


def test_map_to_canvas_and_step_capture():
    cap = (-1920, 0, 1920, 1080)
    box = (10, 20, 960, 540)
    assert map_to_canvas(-1920, 0, cap, box) == (10.0, 20.0)
    assert map_to_canvas(0, 1080, cap, box) == (970.0, 560.0)
    assert map_to_canvas(-960, 540, cap, box) == (490.0, 290.0)
    assert step_capture({"capture": [1, 2, 3, 4]}) == [1, 2, 3, 4]
    assert step_capture({"monitor": [0, 0, 800, 600]}) == [0, 0, 800, 600]
    assert step_capture({}) == [0, 0, 1920, 1080]


def test_run_history_disk_load_search_filter_and_text(tmp_path):
    j = new_run(tmp_path, "tarefa teste", {"goal": "Abra o Bloco de Notas e salve", "mode": "review", "planner": "fake:callout"})
    for ev in _sample_events():
        if ev["type"] == "run_end":
            j.finish(ev["status"], summary=ev["summary"], duration_ms=ev["duration_ms"])
        elif ev["type"] == "observation":
            j.add("observation", **{k: v for k, v in ev.items() if k != "type"})
        elif ev["type"] == "command":
            j.add("command", **{k: v for k, v in ev.items() if k != "type"})
        else:
            j.add(ev["type"], **{k: v for k, v in ev.items() if k != "type"})
    runs = list_run_history(tmp_path)
    assert len(runs) == 1
    run = runs[0]
    assert run["status"] == "done" and run["goal"].startswith("Abra o Bloco") and run["summary"] == "Feito"
    assert run["turns"] == 0 and run["commands"] == 4 and run["denied"] == 1
    assert run_matches(run, "salvar") and run_matches(run, "bloco de notas")
    assert run_matches(run, "Aqui oh") and run_matches(run, "provedor caiu")
    assert not run_matches(run, "inexistente")
    assert search_runs(runs, "salvar") == runs and search_runs(runs, "zzz") == []
    steps = filter_steps(run, "callout")
    assert len(steps) == 1 and steps[0]["kind"] == "callout"
    assert len(filter_steps(run, "")) == len(run["steps"])
    title = run_title(run)
    assert "✓" in title and "Abra o Bloco" in title
    text = format_run_text(run)
    assert "bemtevi · tarefa teste" in text and "Clicou" in text and "comando: click #3" in text
    assert find_run_history(runs, run["id"][:10])["id"] == run["id"]
    assert find_run_history(runs, str(tmp_path)) is None  # tmp_path itself has no events.jsonl
    assert find_run_history(runs, str(j.run_dir))["id"] == run["id"]
    assert find_run_history(runs, None)["id"] == run["id"]
    assert find_run_history([], "nada") is None
    # reload from disk gives the same steps
    again = load_run(j.run_dir)
    assert again["steps"] == run["steps"]


def test_runtime_fake_callout_run_has_targets_and_console_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path / "home"))
    rt = Runtime(Config(), desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    res = rt.run_goal("mostra", planner="fake:callout", interactive=False)
    assert res["status"] == "done" and res.get("run_dir")
    run = load_run(res["run_dir"])
    titles = [s["title"] for s in run["steps"]]
    assert any("Escreveu na tela" in t for t in titles)
    obs_events = [e for e in run["events"] if e["type"] == "observation"]
    assert obs_events and obs_events[0]["capture"] == [0, 0, 1280, 720] and obs_events[0]["monitor"] == [0, 0, 1280, 720]
    callout_steps = [s for s in run["steps"] if s["kind"] == "callout"]
    assert callout_steps and callout_steps[0]["target"].get("tx") is not None and callout_steps[0]["target"].get("text")
    assert any(s["type"] == "run_end" for s in run["steps"])
