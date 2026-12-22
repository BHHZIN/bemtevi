from __future__ import annotations

from bemtevi import bar_ui
from bemtevi.config import Config
from bemtevi.core import act
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.skydive_ui import (
    TypewriterBuffer,
    bubble_surface,
    dwell_seconds,
    orb_frame,
    tail_lines,
    wrap_lines,
)
from bemtevi.core.types import Mode
from bemtevi.popup import PopupChat
from bemtevi.ui import palette


def test_typewriter_reveals_gradually_and_catches_up():
    b = TypewriterBuffer(cps=100, catchup_cps=1000)
    b.set_text("abcdefghij" * 5)
    assert b.shown == 0 and not b.done
    n = b.advance(0.033)
    assert n >= 1 and 0 < b.shown < 20
    assert b.revealed == b.target[: b.shown]
    b.append("x" * 500)
    assert b.advance(0.1) > 50  # big backlog catches up fast
    for _ in range(30):
        b.advance(0.1)
    assert b.done


def test_typewriter_append_reset_and_newline():
    b = TypewriterBuffer()
    b.append("Olá")
    b.advance(1.0)
    assert b.revealed == "Olá"
    b.append("mundo", newline=True)
    assert b.target == "Olá\nmundo"
    b.reset()
    assert b.target == "" and b.done


def test_wrap_lines_tail_and_dwell_are_pure():
    def measure(s: str) -> int:
        return len(s) * 10

    lines = wrap_lines("um dois tres quatro cinco", measure, 100)
    assert all(len(ln) <= 10 for ln in lines)
    assert " ".join(lines) == "um dois tres quatro cinco"
    assert wrap_lines("a\nb", measure, 100) == ["a", "b"]
    assert all(len(ln) <= 5 for ln in wrap_lines("palavra_muito_longa", measure, 50))
    assert tail_lines(["a", "b", "c", "d"], 2) == ["c", "d"]
    assert tail_lines(["a"], 0) == ["a"]
    assert dwell_seconds("oi") == 4.2
    assert dwell_seconds("x" * 500) == 12.0
    assert dwell_seconds("x" * 60) > dwell_seconds("x" * 5)


def test_bubble_and_presence_orb_surfaces():
    pal = palette("midnight")
    img = bubble_surface(160, 48)
    assert img.size == (160, 48) and img.mode == "RGB"
    assert img.getpixel((0, 0)) == (1, 2, 3)  # transparent key corners
    orb_a = orb_frame(46, pal, phase=0.0, state="working")
    orb_b = orb_frame(46, pal, phase=0.5, state="working")
    assert orb_a.size == (46, 46) and orb_a.getpixel((0, 0)) == (1, 2, 3)
    assert orb_a.tobytes() != orb_b.tobytes()


def test_pill_surface_renders_and_caches():
    pal = palette("midnight")
    a = bar_ui.pill_surface("OpenCode", pal, chevron=True, height=28)
    b = bar_ui.pill_surface("OpenCode", pal, chevron=True, height=28)
    assert a is b and a.size[1] == 28 and a.mode == "RGB"
    assert bar_ui.pill_surface("OpenCode", pal, kind="hover", chevron=True, height=28).tobytes() != a.tobytes()
    inp = bar_ui.input_surface(420, 48, pal, focus=True)
    assert inp is bar_ui.input_surface(420, 48, pal, focus=True)
    card = bar_ui.card_surface(780, 122, 24, pal)
    assert card is bar_ui.card_surface(780, 122, 24, pal)


def test_glide_duration_is_adaptive_and_capped():
    assert act.glide_duration_ms(0) == 70
    assert 70 <= act.glide_duration_ms(100, 190) <= 190
    assert act.glide_duration_ms(100, 190) < act.glide_duration_ms(600, 190) <= 190
    assert act.glide_duration_ms(5000, 190) == 190


def test_click_holds_button_between_down_and_up(monkeypatch):
    monkeypatch.setattr(act, "smooth_move", lambda *a, **k: True)
    monkeypatch.setattr(act, "_mouse_input", lambda flags, *a, **k: ("mouse", flags))
    monkeypatch.setattr(act, "_send", lambda *inputs: sent.extend(inputs))
    sleeps: list[float] = []
    monkeypatch.setattr(act.time, "sleep", lambda s: sleeps.append(s))
    sent = []
    assert act.click_at(10, 20, count=2) is True
    vals = [item[1] for item in sent]
    assert vals == [
        act.MOUSEEVENTF_LEFTDOWN, act.MOUSEEVENTF_LEFTUP,
        act.MOUSEEVENTF_LEFTDOWN, act.MOUSEEVENTF_LEFTUP,
    ]
    assert sleeps == [0.012, 0.045, 0.012]


def test_type_text_honors_interval_and_aborts(monkeypatch):
    sent: list[tuple] = []
    sleeps: list[float] = []
    monkeypatch.setattr(act, "_key_input", lambda *args: ("key", args))
    monkeypatch.setattr(act, "_send", lambda *inputs: sent.extend(inputs))
    monkeypatch.setattr(act.time, "sleep", lambda s: sleeps.append(s))
    act.type_text("ab", interval_s=0.01)
    assert len(sent) == 4 and sleeps == [0.01, 0.01]
    sent.clear()
    sleeps.clear()
    calls = {"n": 0}

    def abort():
        calls["n"] += 1
        return calls["n"] > 1

    act.type_text("abc", interval_s=0.01, abort_check=abort)
    assert len(sent) == 2 and sleeps == [0.01]


def test_press_combo_has_short_hold(monkeypatch):
    sends: list[tuple] = []
    sleeps: list[float] = []
    monkeypatch.setattr(act, "_key_input", lambda *args: ("key", args))
    monkeypatch.setattr(act, "_send", lambda *inputs: sends.extend(inputs))
    monkeypatch.setattr(act.time, "sleep", lambda s: sleeps.append(s))
    act.press_combo("ctrl+s")
    assert len(sends) == 4
    assert 0.018 in sleeps


class _OrderHUD(NullHUD):
    def __init__(self, log: list):
        super().__init__()
        self.log = log

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.log.append(("annotate", tuple(str(i.get("kind")) for i in items)))

    def say(self, text: str, ttl_s: float = 6.0) -> None:
        self.log.append(("say", text))


class _OrderDesk(FakeDesktop):
    def __init__(self, log: list):
        super().__init__()
        self.log = log

    def click(self, x, y, button="left", count=1, duration_ms=140, abort_check=None):
        self.log.append(("desktop.click", int(x), int(y)))
        return super().click(x, y, button, count, duration_ms, abort_check)

    def type_text(self, text, interval_s=None, abort_check=None):
        self.log.append(("desktop.type_text", text))
        return super().type_text(text, interval_s, abort_check)


def test_pre_action_huds_are_emitted_before_actions_and_cursor_has_verb_label():
    log: list = []
    cfg = Config()
    desk = _OrderDesk(log)
    hud = _OrderHUD(log)
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    log.clear()
    res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)[1]
    assert res.ok
    kinds = [e[1] for e in log if e[0] == "annotate"]
    assert kinds and kinds[0] == ("halo",)
    assert log.index(("annotate", ("halo",))) < next(i for i, e in enumerate(log) if e[0] == "desktop.click")
    log.clear()
    res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)[1]
    assert res.ok
    ann = [e for e in log if e[0] == "annotate"]
    assert ("annotate", ("type",)) in ann and ("annotate", ("halo",)) in ann
    type_pos = log.index(("desktop.type_text", "oi"))
    assert log.index(("annotate", ("halo",))) < type_pos
    assert log.index(("annotate", ("type",))) < type_pos


def test_cursor_verb_label_in_background():
    class CaptureHUD(NullHUD):
        def __init__(self):
            super().__init__()
            self.items: list[dict] = []

        def annotate(self, items, ttl_s: float = 2.5) -> None:
            self.items.extend([dict(i) for i in items])

    cfg = Config()
    cfg.set("desktop.background", True)
    desk = FakeDesktop()
    hud = CaptureHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    assert ex.execute(parse_line("click #3"), obs, Mode.AUTO)[1].ok
    cur = [it for it in hud.items if it.get("kind") == "cursor"]
    assert cur and cur[0]["label"] == "clique em Salvar"
    hud.items.clear()
    assert ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)[1].ok
    cur = [it for it in hud.items if it.get("kind") == "cursor"]
    assert cur and cur[0]["label"] == "digitando"


def test_add_stream_keeps_turn_text_across_tool_chips():
    p = object.__new__(PopupChat)
    p._stream_open = False
    p._turn_text = ""
    p._append_raw = lambda *a, **k: None
    p._add_stream("Vou ")
    p._end_stream()
    p._add_stream("abrir.")
    assert p._turn_text == "Vou abrir."


def test_mini_mode_defaults_and_no_auto_expand():
    cfg = Config()
    assert cfg.get("popup.mini") is False
    assert cfg.get("popup.mini_width") == 420 and cfg.get("popup.mini_height") == 64
    p = object.__new__(PopupChat)
    p.cfg = cfg
    p.engine = "dive"
    p.mini = True
    p.expanded = False
    assert p._should_expand_on_send() is False
    p.mini = False
    assert p._should_expand_on_send() is True
