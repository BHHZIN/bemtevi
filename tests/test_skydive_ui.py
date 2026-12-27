from __future__ import annotations

from types import SimpleNamespace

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
    monkeypatch.setattr(act, "user32", SimpleNamespace(VkKeyScanW=lambda code: {ord("s"): 0x53}[code]))
    monkeypatch.setattr(act, "_key_input", lambda *args: ("key", args))
    monkeypatch.setattr(act, "_send", lambda *inputs: sends.extend(inputs))
    monkeypatch.setattr(act.time, "sleep", lambda s: sleeps.append(s))
    act.press_combo("ctrl+s")
    assert [args for _, args in sends] == [
        (0x11, 0), (0x53, 0), (0x53, act.KEYEVENTF_KEYUP), (0x11, act.KEYEVENTF_KEYUP),
    ]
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


def test_no_automatic_pre_action_huds_before_actions():
    log: list = []
    cfg = Config()
    cfg.set("desktop.own_cursor", False)  # classic foreground lane
    desk = _OrderDesk(log)
    hud = _OrderHUD(log)
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    log.clear()
    res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)[1]
    assert res.ok
    assert [e for e in log if e[0] == "annotate"] == []  # no pre-action halo/ring/wave
    assert any(e[0] == "desktop.click" for e in log)
    log.clear()
    res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)[1]
    assert res.ok
    assert [e for e in log if e[0] == "annotate"] == []  # no halo or live typing HUD
    assert any(e[0] == "desktop.type_text" for e in log)


def test_background_cursor_has_no_label_or_auto_feedback():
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
    assert cur and all("label" not in it for it in cur)
    assert {it.get("kind") for it in hud.items} == {"cursor"}
    hud.items.clear()
    assert ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)[1].ok
    cur = [it for it in hud.items if it.get("kind") == "cursor"]
    assert cur and all("label" not in it for it in cur)
    assert {it.get("kind") for it in hud.items} == {"cursor"}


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
    assert cfg.get("popup.mini") is True
    assert cfg.get("popup.mini_width") == 420 and cfg.get("popup.mini_height") == 88
    assert cfg.get("overlay.presence") == "off" and cfg.get("overlay.annotations") == "off"
    assert cfg.get("overlay.cursor_ttl_s") == 1.2
    assert cfg.get("popup.caption_font_px") == 15
    assert cfg.get("popup.caption_cps") == 100 and cfg.get("popup.caption_catchup_cps") == 1400
    p = object.__new__(PopupChat)
    p.cfg = cfg
    p.engine = "dive"
    p.mini = True
    p.expanded = False
    assert p._should_expand_on_send() is False
    p.mini = False
    assert p._should_expand_on_send() is True


def test_fit_caption_layout_spreads_big_text_across_screen():
    from bemtevi.core.skydive_ui import fit_caption_layout

    def measure_at(font: int, s: str) -> float:
        return len(s) * font * 0.55

    def line_h_at(font: int) -> int:
        return int(round(font * 1.34))

    kw = dict(
        measure_at=measure_at, line_h_at=line_h_at, base_font_px=26, base_width=545, base_max_lines=4,
        avail_w=1896, avail_h=984,
    )
    short = fit_caption_layout("Oi, tudo bem?", **kw)
    assert short.big is False and short.font_px == 26 and short.width == 545 and not short.clipped

    medium = ("Mensagem média para caber melhor na tela. " * 10).strip()
    mid = fit_caption_layout(medium, **kw)
    assert mid.big is True and mid.font_px == 26 and mid.width > 545 and mid.width <= 1896
    assert len(mid.lines) <= 4 and " ".join(mid.lines) == medium

    long_text = ("Resumo do que importa para o script. " * 120).strip()
    big = fit_caption_layout(long_text, **kw)
    assert big.big is True and not big.clipped and big.width <= 1896
    assert big.font_px < 26 and big.font_px >= 11
    assert len(big.lines) * big.line_h + 2 * 11 <= 984
    assert " ".join(big.lines) == long_text  # whole answer preserved, only wrapped

    # Explicit short lines aren't stretched to the whole monitor just because there are 5 of them.
    bullets = "um\ndois\ntres\nquatro\ncinco"
    b = fit_caption_layout(bullets, measure_at=measure_at, line_h_at=line_h_at, base_font_px=15,
                           base_width=460, base_max_lines=4, avail_w=1896, avail_h=984)
    assert b.big is True and len(b.lines) == 5 and b.width < 1000

    # Pathological length: smallest font at full width and clipped=True (caller shows the newest lines).
    huge = fit_caption_layout(("palavra " * 6000).strip(), **kw)
    assert huge.big is True and huge.clipped is True and huge.font_px == 11 and huge.width == 1896


def test_caption_overlay_autofit_shows_whole_big_answer_without_truncating():
    import tkinter as tk

    import pytest

    try:
        root = tk.Tk()
        root.withdraw()
    except Exception:
        pytest.skip("Tk sem display")
    cap = None
    try:
        from bemtevi.core.skydive_ui import CaptionOverlay

        cfg = Config({
            "popup": {
                "caption_width": 545, "caption_font_px": 26, "caption_max_lines": 4, "caption_autofit": True,
            }
        })
        cap = CaptionOverlay(
            root, tk, cfg=cfg, bounds_fn=lambda: (0, 0, 1920, 1040), anchor_fn=lambda: (900, 700),
        )
        bullets = [
            f"Ponto {i}: o jogo rende cerca de 13 a 17 mil por hora e o custo de cura consome quase tudo."
            for i in range(1, 31)
        ]
        text = "Resumo simples do jogo:\n\n" + "\n".join(f"- {b}" for b in bullets) + "\n\nPróximo passo: vender o excedente."
        assert len(text) > 2000 and "\n" in text
        # Streamed answer (OpenCode engine path): line breaks stay intact while it grows.
        cap.append_stream(text)
        for _ in range(400):
            cap._buf.advance(0.25)
        cap._redraw()
        root.update_idletasks()
        assert cap._fit is not None and cap._fit.big is True
        assert cap._fit.width >= 545 and cap._fit.width <= 1896
        shown = cap.cv.itemcget(cap._text_item, "text")
        assert shown == text  # the whole answer is on screen (no tail truncation, bullets kept)
        # The window geometry matches the chosen fit and stays inside the monitor.
        assert int(cap.win.winfo_width()) == cap._fit.width
        assert int(cap.win.winfo_height()) == len(cap._fit.lines) * cap._fit.line_h + 2 * 11
        assert int(cap.win.winfo_width()) <= 1920 and int(cap.win.winfo_height()) <= 1040
        x0, y0 = int(cap.win.winfo_x()), int(cap.win.winfo_y())
        assert x0 >= 0 and y0 >= 0 and x0 + int(cap.win.winfo_width()) <= 1920
        assert y0 + int(cap.win.winfo_height()) <= 1040
        # Big captions go top-center (ignore the low mini anchor) so the whole answer fits on screen.
        assert y0 == 74
    finally:
        if cap is not None:
            cap.destroy()
        root.destroy()


def test_caption_style_helpers_and_idle_orb():
    from bemtevi.core.skydive_ui import clamp_caption_style, orb_frame
    from bemtevi.ui import palette

    assert clamp_caption_style(9999, 99) == (1100, 28)
    assert clamp_caption_style(10, 1) == (240, 11)
    assert clamp_caption_style(520, 20) == (520, 20)
    pal = palette("midnight")
    img = orb_frame(32, pal, phase=0.25, state="idle", bg=pal["BAR"])
    assert img.size == (32, 32)
    assert img.getpixel((1, 1))[:3] == tuple(int(pal["BAR"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def test_legacy_config_migration_preserves_custom_values(tmp_path, monkeypatch):
    from bemtevi.config import Config

    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        '[overlay]\npresence = "auto"\ncursor_ttl_s = 4.0\n[popup]\nmini = false\nbar_width = 900\n',
        encoding="utf-8",
    )
    cfg = Config.load()
    assert cfg.get("overlay.presence") == "off"
    assert cfg.get("overlay.cursor_ttl_s") == 1.2
    assert cfg.get("overlay.annotations") == "off"
    assert cfg.get("popup.mini") is True
    assert cfg.get("popup.bar_width") == 900
    assert cfg.get("popup.mini_height") == 88
    assert cfg.get("meta.schema") == 16
    # once saved with the new schema, an explicit "bar" choice stays put after reload
    cfg.set("popup.mini", False)
    cfg.save()
    assert Config.load().get("popup.mini") is False
    # explicit legacy custom values are never overwritten by the migration
    (tmp_path / "config.toml").write_text(
        '[overlay]\npresence = "always"\ncursor_ttl_s = 2.5\n[popup]\nmini = true\n', encoding="utf-8"
    )
    cfg3 = Config.load()
    assert cfg3.get("overlay.presence") == "always" and cfg3.get("overlay.cursor_ttl_s") == 2.5
    assert cfg3.get("popup.mini") is True
    # schema-13 file (v0.13 dev): only mini_height is migrated; explicit mini=false is respected
    (tmp_path / "config.toml").write_text(
        '[meta]\nschema = 13\n[overlay]\npresence = "auto"\n[popup]\nmini = false\nmini_height = 100\n',
        encoding="utf-8",
    )
    cfg4 = Config.load()
    assert cfg4.get("popup.mini") is False
    assert cfg4.get("overlay.presence") == "auto"
    assert cfg4.get("popup.mini_height") == 88
    assert cfg4.get("meta.schema") == 16
    # schema-14 file (v0.13.1): only the slimmer mini_height migration runs
    (tmp_path / "config.toml").write_text(
        '[meta]\nschema = 14\n[overlay]\npresence = "off"\n[popup]\nmini = true\nmini_height = 90\n',
        encoding="utf-8",
    )
    cfg5 = Config.load()
    assert cfg5.get("popup.mini_height") == 88 and cfg5.get("meta.schema") == 16
    # schema-15 file with old caption speeds: migrated to the snappier defaults
    (tmp_path / "config.toml").write_text(
        '[meta]\nschema = 15\n[popup]\ncaption_cps = 85\ncaption_catchup_cps = 620\n', encoding="utf-8"
    )
    cfg6 = Config.load()
    assert cfg6.get("popup.caption_cps") == 100 and cfg6.get("popup.caption_catchup_cps") == 1400
    assert cfg6.get("meta.schema") == 16
    # custom speeds survive the migration
    (tmp_path / "config.toml").write_text(
        '[meta]\nschema = 15\n[popup]\ncaption_cps = 70\ncaption_catchup_cps = 900\n', encoding="utf-8"
    )
    cfg7 = Config.load()
    assert cfg7.get("popup.caption_cps") == 70 and cfg7.get("popup.caption_catchup_cps") == 900


def test_pinned_annotations_off_routes_callout_to_caption_and_drops_markers():
    from bemtevi.popup import PopupChat

    p = object.__new__(PopupChat)
    p.cfg = Config({"overlay": {"annotations": "off"}})
    shown: list = []
    captions: list[str] = []

    class _Layer:
        def show(self, items, ttl):
            shown.append((list(items), ttl))

    p._ann_layer = _Layer()
    p._show_subtitle = lambda t, *a, **k: captions.append(str(t))
    p._apply_annotate(
        [
            {"kind": "callout", "text": "botão Salvar", "x": 1, "y": 2},
            {"kind": "point", "x": 3, "y": 4},
            {"kind": "rect", "l": 0, "t": 0, "r": 10, "b": 10},
            {"kind": "ripple", "x": 5, "y": 6},
        ],
        3.0,
    )
    assert captions == ["botão Salvar"]
    assert shown and [it["kind"] for it in shown[0][0]] == ["ripple"]
    # pinned annotations can be re-enabled explicitly
    p.cfg.set("overlay.annotations", "on")
    shown.clear()
    p._apply_annotate([{"kind": "point", "x": 1, "y": 1}], 2.0)
    assert shown and shown[0][0][0]["kind"] == "point"


def test_caption_attaches_under_mini_pill_and_recenters_when_free():
    from bemtevi.core.skydive_ui import CaptionOverlay

    c = object.__new__(CaptionOverlay)
    c.bounds_fn = lambda: (0, 0, 1920, 1080)
    c._top_offset = 74
    c.anchor_fn = lambda: (900, 700)
    assert c._place(320, 60) == (740, 700)
    # clamps to the right edge when the mini pill is near the screen border
    c.anchor_fn = lambda: (1880, 300)
    assert c._place(320, 60) == (1920 - 320 - 4, 300)
    # no anchor (bar mode): classic centered top bubble
    c.anchor_fn = lambda: None
    assert c._place(320, 60) == ((1920 - 320) // 2, 74)


def test_caption_anchor_under_mini_chat():
    from bemtevi.popup import PopupChat

    class _Root:
        def __init__(self, x, y):
            self._x, self._y = x, y

        def winfo_x(self):
            return self._x

        def winfo_y(self):
            return self._y

    p = object.__new__(PopupChat)
    p.mini = True
    p._mini_w = 184
    p._mini_h = 90
    p._mini_orb_size = 40
    p._mini_open = False
    p._pos = (940, 936)
    p.root = _Root(0, 0)  # logical _pos wins over winfo_x/y (which lag during drags)
    # collapsed orb: caption hangs directly under the 40px orb badge, centered on it
    assert p._caption_anchor() == (940 + 20, 936 + 40 + 6)
    p.mini = False
    assert p._caption_anchor() is None


def test_caption_stream_skips_when_expanded_drawer_visible():
    from bemtevi.popup import PopupChat

    class _Cap:
        def append_stream(self, chunk):
            raise AssertionError("caption should stay hidden while the big drawer is open")

    p = object.__new__(PopupChat)
    p.expanded = True
    p.mini = False
    p._caption = _Cap()
    p._turn_text = "resposta"
    p._engine_caption_stream("resposta")
    # mini is never expanded -> guard does not apply
    assert (p.expanded and not p.mini) is True


def test_mini_pill_width_hugs_the_input():
    from bemtevi.popup import (
        MINI_CHROME_W,
        MINI_MIN_HEIGHT,
        MINI_ORB_GAP,
        MINI_ORB_SIZE,
        MINI_PILL_H,
        mini_width_for_px,
    )

    # slimmer pill, a little longer, with a small air gap under the orb badge
    assert (MINI_ORB_SIZE, MINI_ORB_GAP, MINI_PILL_H, MINI_MIN_HEIGHT) == (40, 8, 40, 88)
    empty = mini_width_for_px(46)            # placeholder "Digite…"
    short = mini_width_for_px(18)            # "oi"
    medium = mini_width_for_px(120)          # a short sentence
    long = mini_width_for_px(2000)           # capped at popup.mini_width
    voice = mini_width_for_px(0, voice=True)
    # 4 icons now: mic + send + conversation + settings gear (26 px each, plus paddings)
    assert MINI_CHROME_W == 148
    assert empty == 228 and short == 228     # base pill still long enough for the placeholder + 4 icon buttons
    assert medium == MINI_CHROME_W + 136 and medium > empty
    assert long == 420 and voice == 204
    assert mini_width_for_px(400, 520) > mini_width_for_px(400)  # max width is configurable


def test_orb_badge_frame_flattens_edges_on_key():
    from bemtevi.core.skydive_ui import orb_badge_frame
    from bemtevi.ui import palette

    key = "#04060a"
    img = orb_badge_frame(40, palette("midnight"), phase=0.25, state="idle", bg=key)
    assert img.size == (40, 40)
    for xy in ((0, 0), (39, 0), (0, 39), (39, 39)):
        assert img.getpixel(xy) == (4, 6, 10)   # exact transparent key, no dark fringe
    assert img.getpixel((20, 20)) != (4, 6, 10)
    # The new taskbar mark has a dark wing against the sun, with a separate state ring.
    row = [img.getpixel((x, 20)) for x in range(40)]
    assert any(r > 180 and g > 110 and b < 60 for r, g, b in row[:8])   # amber rim near the outer edge
    assert any(r > 220 and g > 180 and b > 60 for r, g, b in (img.getpixel((x, 12)) for x in range(14, 26)))
    assert max(img.getpixel((20, 21))) < 85
    assert orb_badge_frame(40, palette("midnight"), state="error", bg=key).tobytes() != img.tobytes()


def test_mini_collapses_to_orb_and_reveals_on_hover_or_click():
    from bemtevi.popup import PopupChat

    p = object.__new__(PopupChat)
    p.mini = True
    p._mini_w, p._mini_h, p._mini_orb_size = 184, 90, 40
    p._mini_open = False
    assert p._mini_visible_size() == (40, 40)
    p._mini_open = True
    assert p._mini_visible_size() == (184, 90)

    # caption hangs below the orb when collapsed and below the pill when revealed
    class _Root:
        def winfo_x(self):
            return 0

        def winfo_y(self):
            return 0

    p.root = _Root()
    p._mini_open = False
    p._pos = (940, 936)
    assert p._caption_anchor() == (960, 936 + 40 + 6)
    p._mini_open = True
    p._pos = (868, 936)
    assert p._caption_anchor() == (960, 936 + 90 + 6)

    # open-state decision: hover, click-pin, voice or typed text reveal it
    p._mini_open = False
    p._mini_voice_on = lambda: False
    p._mini_has_text = lambda: False
    calls = []
    p._set_mini_open = lambda flag: calls.append(bool(flag))
    p._mini_hover, p._mini_pinned = True, False
    p._mini_eval_open()
    p._mini_hover, p._mini_pinned = False, True
    p._mini_eval_open()
    p._mini_hover, p._mini_pinned = False, False
    p._mini_eval_open()
    assert calls == [True, True]
    p._mini_has_text = lambda: True
    p._mini_eval_open()
    assert calls == [True, True, True]


def test_two_modes_only_mini_or_expanded_no_compact_bar():
    from bemtevi.popup import PopupChat

    p = object.__new__(PopupChat)
    p.compact_style = "bar"
    calls: list = []
    p._enter_mini = lambda first=False: calls.append(("mini", first))
    p._update_drawer_header = lambda: calls.append("drawer")
    p._update_mini_ui = lambda: calls.append("mini_ui")
    p._place = lambda: calls.append("place")

    # collapsing the expanded Conversa goes straight to the mini unit (never to a compact bar)
    p.mini, p.expanded = False, True
    p._set_expanded(False)
    assert calls[0] == ("mini", False)

    # _set_mini(False) (control verb "bar") opens the expanded Conversa; _set_mini(True) returns to mini
    calls.clear()
    p.mini, p.expanded = False, True
    p._set_mini(False)                     # already expanded -> no-op
    assert calls == []
    p.mini, p.expanded = True, False
    p._set_mini(True)                      # already mini -> no-op
    assert calls == []
    p._set_expanded = lambda flag, first=False: calls.append(("exp", flag))
    p._set_mini(False)
    assert calls == [("exp", True)]
    calls.clear()
    p.mini, p.expanded = False, True
    p._set_mini(True)
    assert calls == [("mini", False)]
    assert p.btn_mini is None if hasattr(p, "btn_mini") else True


def test_enter_mini_restores_orb_anchor_when_bar_not_dragged():
    from bemtevi.popup import PopupChat

    p = object.__new__(PopupChat)
    p.compact_style = "bar"
    p.expanded = True
    p.mini = False
    p._mini_orb_size = 40
    p._mini_anchor = (994, 118)
    p._pos = (604, 6)              # bar placed by _place at this spot
    p._bar_placed_pos = (604, 6)   # and not dragged since
    p._last_mode = "bar"
    calls: list = []
    for name in ("_apply_mini_layout", "_update_drawer_header", "_update_mini_ui"):
        setattr(p, name, lambda _n=name: calls.append(_n))
    p._place = lambda: calls.append("place")
    p.btn_expand = None
    p._set_pill = lambda *a, **k: None
    p._enter_mini()
    assert p.mini is True and p.expanded is False
    assert p._mini_open is False and p._mini_hover is False and p._mini_pinned is False
    assert p._pos == (994 - 20, 118)   # orb returns to its exact pre-expand spot (no drift)
    assert p._last_mode is None         # tells _place to use _pos verbatim
    assert "place" in calls
    # if the user dragged the big chat elsewhere, the orb follows the bar instead of the old anchor
    p2 = object.__new__(PopupChat)
    p2.compact_style = "bar"
    p2.expanded = True
    p2.mini = False
    p2._mini_orb_size = 40
    p2._mini_anchor = (994, 118)
    p2._pos = (300, 200)
    p2._bar_placed_pos = (604, 6)
    p2._last_mode = "bar"
    for name in ("_apply_mini_layout", "_update_drawer_header", "_update_mini_ui"):
        setattr(p2, name, lambda: None)
    p2._place = lambda: None
    p2.btn_expand = None
    p2._set_pill = lambda *a, **k: None
    p2._enter_mini()
    assert p2._pos == (300, 200) and p2._last_mode == "bar"   # _place then re-anchors from the bar rect
