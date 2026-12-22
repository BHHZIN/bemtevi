from __future__ import annotations

import io
from typing import Any

from bemtevi.brain.loop import DiveRunner
from bemtevi.brain.prompts import build_turn_messages
from bemtevi.config import Config, runs_dir
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.journal import new_run
from bemtevi.core.overlay import NullHUD
from bemtevi.core.types import Mode
from bemtevi.runtime import Runtime


def _alt_jpeg() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (220, 40, 40)).save(buf, format="JPEG", quality=70)
    return buf.getvalue()


class ChangingDesktop(FakeDesktop):
    def click(self, x, y, button="left", count=1, duration_ms=140, abort_check=None) -> bool:
        ok = super().click(x, y, button, count, duration_ms, abort_check)
        if ("saved", self.text) in self.calls:
            self._img = _alt_jpeg()
        return ok


class ScriptProvider:
    spec, model, session_id = "test:script", "script", "ses_script"

    def __init__(self, scripts: list[list[str]]):
        self.scripts = scripts
        self.calls = 0
        self.messages_log: list[list[dict[str, Any]]] = []
        self.last_stats: dict[str, Any] = {}

    def stream_chat(self, messages, **_: Any):
        self.messages_log.append(messages)
        script = self.scripts[min(self.calls, len(self.scripts) - 1)]
        self.calls += 1
        for line in script:
            yield line + "\n"


def _runner(cfg, desk, scripts):
    cfg.set("desktop.own_cursor", False)  # screenshot-change tests use the classic click path
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    prov = ScriptProvider(scripts)
    journal = new_run(runs_dir(), "motion-strip", {"goal": "salvar", "mode": "review", "planner": "test:script"})
    runner = DiveRunner(
        "salvar", desktop=desk, executor=rt.executor, config=cfg, mode=Mode.REVIEW, provider=prov,
        hud=rt.hud, max_turns=4, journal=journal,
    )
    return runner, prov


def _image_parts(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    user = messages[1]["content"]
    return [p for p in user if isinstance(p, dict) and p.get("type") == "image_url"]


def test_motion_strip_is_attached_to_next_planner_turn_after_screen_change():
    cfg = Config()  # planner.motion_strip defaults to True
    desk = ChangingDesktop()
    runner, prov = _runner(cfg, desk, [["click #3", "click 300 300", 'done "antigo"'], ['done "ok"']])
    res = runner.run()
    assert res["status"] == "done" and prov.calls == 2
    # turn 1: only the screenshot
    assert len(_image_parts(prov.messages_log[0])) == 1
    # turn 2: screenshot + composed motion strip (before/after)
    parts2 = _image_parts(prov.messages_log[1])
    assert len(parts2) == 2
    text2 = prov.messages_log[1][1]["content"][0]["text"]
    assert "MOTION STRIP" in text2 and "Δ=" in text2
    from PIL import Image

    strip = parts2[1]["image_url"]["url"].split(",", 1)[1]
    import base64

    im = Image.open(io.BytesIO(base64.b64decode(strip)))
    assert im.width == 2 * 360 + 4  # two tiles side by side + gap
    # the blind follow-up click was cancelled by reactivity as usual
    assert ("click", 300, 300, "left", 1) not in desk.calls


def test_motion_strip_can_be_disabled():
    cfg = Config()
    cfg.set("planner.motion_strip", False)
    desk = ChangingDesktop()
    runner, prov = _runner(cfg, desk, [["click #3", "click 300 300", 'done "antigo"'], ['done "ok"']])
    res = runner.run()
    assert res["status"] == "done" and prov.calls == 2
    assert len(_image_parts(prov.messages_log[1])) == 1
    assert "MOTION STRIP" not in prov.messages_log[1][1]["content"][0]["text"]


def test_build_turn_messages_accepts_extra_images_and_motion_note():
    desk = FakeDesktop()
    obs = desk.observe(include_image=True)
    strip = _alt_jpeg()
    msgs = build_turn_messages(
        "salvar", 2, 5, "review", obs, [], None, 14, extra_images=[strip], motion_note="MOTION STRIP anexado: teste"
    )
    user = msgs[1]["content"]
    assert user[0]["type"] == "text"
    assert [p["type"] for p in user if isinstance(p, dict) and p.get("type") == "image_url"] == ["image_url", "image_url"]
    assert "MOTION STRIP anexado: teste" in user[0]["text"]
    assert "MOTION STRIP" in msgs[0]["content"]  # system prompt teaches the model to read it
    # backwards compatible: no extra images → single screenshot and text only
    msgs2 = build_turn_messages("salvar", 2, 5, "review", obs, [], None, 14)
    assert len(msgs2[1]["content"]) == 2
