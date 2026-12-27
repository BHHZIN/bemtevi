from __future__ import annotations

import types

from bemtevi.config import Config
from bemtevi.core import speed
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.skydive_ui import CaptionOverlay, TypewriterBuffer
from bemtevi.core.types import Mode
from bemtevi.popup import PopupChat


def _exec(profile: str, desk=None):
    cfg = Config({"speed": {"profile": profile}})
    desk = desk or FakeDesktop()
    ex = Executor(desk, PolicyEngine(cfg), cfg, NullHUD(), NullMonitor())
    return cfg, desk, ex


def test_speed_normalize_aliases_and_labels():
    assert speed.normalize("fast") == "fast"
    assert speed.normalize("rápido") == "fast"
    assert speed.normalize("MEDIUM") == "normal"
    assert speed.normalize("lento") == "slow"
    assert speed.normalize("devagar") == "slow"
    assert speed.normalize("qualquer") == "fast"
    assert speed.normalize(None) == "fast"
    assert speed.display_name("slow") == "Slow"
    assert speed.short_label("fast").endswith("Fast")
    assert speed.ORDER == ("fast", "normal", "slow")


def test_speed_profiles_are_ordered_and_fast_matches_legacy_timings():
    f, n, s = speed.get("fast"), speed.get("normal"), speed.get("slow")
    # fast keeps the previous tuned constants exactly
    assert (f.move_pace, f.type_scale, f.click_hold_ms, f.key_hold_ms, f.caption_scale) == (1.0, 1.0, 12.0, 18.0, 1.0)
    assert f.scroll_step_ms == 16.0 and f.click_gap_ms == 45.0
    # normal/slow are progressively calmer for every pacing knob
    assert f.move_pace < n.move_pace < s.move_pace
    assert f.type_scale < n.type_scale < s.type_scale
    assert f.click_hold_ms < n.click_hold_ms < s.click_hold_ms
    assert f.drag_pace < n.drag_pace < s.drag_pace
    assert f.scroll_step_ms < n.scroll_step_ms < s.scroll_step_ms
    assert f.key_hold_ms < n.key_hold_ms < s.key_hold_ms
    assert f.caption_scale > n.caption_scale > s.caption_scale
    assert f.catchup_scale > n.catchup_scale > s.catchup_scale
    assert (n.type_scale * 12, s.type_scale * 12) == (21.6, 36.0)


def test_executor_scales_glide_cursor_and_typing_by_profile():
    _, _, ex_f = _exec("fast")
    _, _, ex_n = _exec("normal")
    _, _, ex_s = _exec("slow")
    glide_f, glide_n, glide_s = ex_f._move_ms_for(700, 500), ex_n._move_ms_for(700, 500), ex_s._move_ms_for(700, 500)
    assert glide_f < glide_n < glide_s and glide_s >= glide_f * 1.9
    cur_f, cur_n, cur_s = ex_f._cursor_default_ms(), ex_n._cursor_default_ms(), ex_s._cursor_default_ms()
    assert (cur_f, cur_n, cur_s) == (160, 232, 320)

    class RecordingDesk(FakeDesktop):
        def __init__(self):
            super().__init__()
            self.intervals: list[float] = []

        def type_text(self, text, interval_s=None, abort_check=None):
            self.intervals.append(float(interval_s))
            super().type_text(text, interval_s=interval_s, abort_check=abort_check)

    got = {}
    for name in ("fast", "normal", "slow"):
        desk = RecordingDesk()
        _cfg, _desk, ex = _exec(name, desk)
        obs = desk.observe(include_image=False)
        _dec, res = ex.execute(parse_line('type "ab"'), obs, Mode.AUTO, background=False)
        assert res.ok
        got[name] = desk.intervals[-1]
    assert abs(got["fast"] - 0.012) < 1e-6
    assert abs(got["normal"] - 0.022) < 1e-3
    assert abs(got["slow"] - 0.036) < 1e-6


def test_caption_reload_speed_follows_profile():
    c = object.__new__(CaptionOverlay)
    c.cfg = Config({"speed": {"profile": "fast"}})
    c._base_cps, c._base_catchup = 100.0, 1400.0
    c._buf = TypewriterBuffer(cps=100.0, catchup_cps=1400.0)
    c._cps = 100.0
    c.reload_speed()
    assert (c._buf.cps, c._buf.catchup_cps) == (100.0, 1400.0)
    c.cfg.set("speed.profile", "normal")
    c.reload_speed()
    assert abs(c._buf.cps - 82.0) < 1e-6 and abs(c._buf.catchup_cps - 910.0) < 1e-6
    c.cfg.set("speed.profile", "slow")
    c.reload_speed()
    assert abs(c._buf.cps - 62.0) < 1e-6 and abs(c._buf.catchup_cps - 630.0) < 1e-6


def test_sync_from_disk_updates_long_lived_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[speed]\nprofile = "slow"\n', encoding="utf-8")
    cfg = Config({"speed": {"profile": "fast"}})
    assert speed.sync_from_disk(cfg, path=path) == "slow"
    assert cfg.get("speed.profile") == "slow"
    path.write_text('[speed]\nprofile = "normal"\n', encoding="utf-8")
    assert speed.sync_from_disk(cfg, path=path) == "normal"
    assert cfg.get("speed.profile") == "normal"
    assert speed.resolve(cfg).name == "normal"


def test_popup_set_speed_profile_saves_updates_caption_and_cycles(tmp_path):
    p = object.__new__(PopupChat)
    cfg = Config()
    cfg.path = tmp_path / "config.toml"
    p.cfg = cfg
    p.speed_profile = "fast"
    p.busy = False
    p.expanded = False
    calls: list = []
    p._refresh_speed_ui = lambda: calls.append(("ui", p.speed_profile))
    p._caption = types.SimpleNamespace(reload_speed=lambda: calls.append(("caption", p.speed_profile)))
    p._set_status = lambda text, state="info": calls.append(("status", text, state))
    p._add_chip = lambda text, tag="chip": calls.append(("chip", text, tag))
    p._show_subtitle = lambda text, ttl_s=5.0: calls.append(("caption_say", text))
    p._schedule_idle_status = lambda ms=0: calls.append(("idle", ms))
    try:
        p._set_speed_profile("slow")
        assert p.speed_profile == "slow" and speed.active().name == "slow"
        assert 'profile = "slow"' in cfg.path.read_text(encoding="utf-8")
        assert ("caption", "slow") in calls and ("status", "velocidade: Slow", "info") in calls
        calls.clear()
        p._cycle_speed()  # slow -> fast
        assert p.speed_profile == "fast" and speed.active().name == "fast"
        p._cycle_speed()  # fast -> normal
        assert p.speed_profile == "normal" and speed.active().name == "normal"
        assert 'profile = "normal"' in cfg.path.read_text(encoding="utf-8")
    finally:
        speed.set_active("fast")
