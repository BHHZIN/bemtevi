from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.affinity import MonitorAffinity
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode, WindowInfo

A = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
B = {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}


class RecHUD(NullHUD):
    def __init__(self):
        super().__init__()
        self.calls: list[tuple[list[dict], float]] = []

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.calls.append(([dict(i) for i in items], float(ttl_s)))


def _two_mon_desktop(cls=FakeDesktop) -> FakeDesktop:
    desk = cls(monitors=[A, B])
    desk.windows = [
        WindowInfo(
            hwnd=101,
            title="Demo — Bloco de Notas",
            process="fakeapp.exe",
            class_name="FakeWindow",
            rect=(100, 100, 1100, 800),
            foreground=False,
        ),
        WindowInfo(
            hwnd=202,
            title="Brave",
            process="brave.exe",
            class_name="Chrome_WidgetWin_1",
            rect=(-1820, 60, -100, 980),
            foreground=True,
        ),
    ]
    desk.foreground_hwnd = 202
    return desk


def _env(desk=None, affinity=None, **cfg_overrides):
    cfg = Config()
    for k, v in cfg_overrides.items():
        cfg.set(k, v)
    desk = desk or _two_mon_desktop()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor(), affinity=affinity)
    obs = desk.observe(include_image=False, target_hwnd=101)
    return cfg, desk, hud, ex, obs


def test_own_type_in_cowork_uses_background_typing_without_focus_steal():
    cfg, desk, hud, ex, obs = _env()
    assert obs.pinned and obs.human_foreground is not None and obs.human_foreground.hwnd == 202
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert res.ok and "sem roubar foco" in res.detail
    assert ("bg_type", 101, "oi", 2) in desk.calls and desk.text == "oi"
    assert not any(c[0] in ("focus", "type", "click", "bg_click", "restore_fg") for c in desk.calls)
    assert desk.foreground_hwnd == 202 and desk.cursor == (640, 360)


class NoTypeBg(FakeDesktop):
    def type_background(self, hwnd, text, element=None, abort_check=None):
        self.calls.append(("bg_type_attempt", int(hwnd)))
        return False, "sem digitação background"


class NoTypeBgNoClickBg(FakeDesktop):
    def type_background(self, hwnd, text, element=None, abort_check=None):
        self.calls.append(("bg_type_attempt", int(hwnd)))
        return False, "sem digitação background"

    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        self.calls.append(("bg_click_attempt", int(hwnd), int(x), int(y)))
        return False, "sem clique background"


class ShortType(FakeDesktop):
    def type_background(self, hwnd, text, element=None, abort_check=None):
        return False, "sem digitação background"

    def type_text(self, text, interval_s=None, abort_check=None) -> int:
        self.calls.append(("type", str(text)))
        return 2


def test_own_type_cowork_fallback_focuses_types_and_restores_human_window():
    desk = _two_mon_desktop(NoTypeBg)
    cfg, desk, _hud, ex, obs = _env(desk)
    ex.config.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert res.ok and "2 caracteres" in res.detail
    calls = desk.calls
    assert ("bg_type_attempt", 101) in calls
    assert ("bg_click", 101, 640, 355, "left", 1) in calls
    assert ("focus", 101) in calls and ("type", "oi") in calls and ("restore_fg", 202) in calls
    assert desk.text == "oi"
    assert desk.foreground_hwnd == 202  # human's window on the other monitor got focus back
    assert desk.cursor == (640, 360)  # physical pointer never moved


def test_own_type_cowork_defers_physical_borrow_by_default_but_allows_always():
    desk = _two_mon_desktop(NoTypeBgNoClickBg)
    cfg, desk, _hud, ex, obs = _env(desk)
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert not res.ok and "adiado" in res.detail and "mouse e teclado" in res.detail
    assert not any(c[0] in ("focus", "type", "click") for c in desk.calls)
    assert desk.text == "" and desk.foreground_hwnd == 202
    # Opt-in legacy borrow: clicks, types, and gives focus back to the human's window.
    desk.calls.clear()
    ex.config.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert res.ok
    assert ("click", 640, 355, "left", 1) in desk.calls
    assert ("focus", 101) in desk.calls and ("type", "oi") in desk.calls and ("restore_fg", 202) in desk.calls
    assert desk.text == "oi" and desk.foreground_hwnd == 202


class NoClickBg(FakeDesktop):
    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        self.calls.append(("bg_click_attempt", int(hwnd)))
        return False, "sem clique background"


def test_own_click_cowork_defers_mouse_borrow_by_default():
    desk = _two_mon_desktop(NoClickBg)
    cfg, desk, _hud, ex, obs = _env(desk)
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not res.ok and "adiado" in res.detail
    assert not any(c[0] in ("click", "move") for c in desk.calls)
    assert desk.cursor == (640, 360)
    ex.config.set("desktop.own_cursor_fallback", "always")
    desk.calls.clear()
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert res.ok and ("click", 1040, 637, "left", 1) in desk.calls


def test_no_implicit_shared_input_even_without_pin_or_on_same_monitor(monkeypatch):
    for pinned, human in ((False, 101), (True, 101), (True, 202)):
        cfg, desk, _hud, ex, obs = _env(_two_mon_desktop())
        cfg.set("desktop.own_cursor_fallback", "auto")  # user config from older versions
        cfg.set("desktop.background_typing", False)
        cfg.set("desktop.background_fallback", True)
        desk.foreground_hwnd = human
        obs.pinned = pinned
        for method in ("click_background", "drag_background", "scroll_background",
                       "type_background", "press_background"):
            monkeypatch.setattr(desk, method, lambda *a, **kw: (False, "unsupported"))
        for command in ("click #3", "drag 10 20 140 250", "scroll 50 50 0 1",
                        'type #2 "texto"', 'type "texto"', "press ctrl+s"):
            for lane in (None, True):
                _, result = ex.execute(parse_line(command), obs, Mode.AUTO, background=lane)
                assert not result.ok and "unsupported" in result.detail
        assert desk.foreground_hwnd == human and not desk.calls and not desk.text
        assert ex._physical_actions == 0


def test_own_press_cowork_restores_human_foreground():
    cfg, desk, _hud, ex, obs = _env()
    ex.config.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line("press ctrl+s"), obs, Mode.AUTO)
    assert res.ok and res.detail == "ctrl+s"
    assert ("focus", 101) in desk.calls and ("press", "ctrl+s") in desk.calls and ("restore_fg", 202) in desk.calls
    assert desk.foreground_hwnd == 202


def test_partial_type_is_reported_honestly():
    cfg, desk, _hud, ex, obs = _env(_two_mon_desktop(ShortType))
    ex.config.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line('type #2 "olá mundo"'), obs, Mode.AUTO)
    assert not res.ok and "interrompida após 2 de 9 caracteres" in res.detail


def test_focus_and_open_update_the_affinity_pin():
    class OpenDesktop(FakeDesktop):
        def open(self, target: str):
            ok, detail = super().open(target)
            self.windows.append(
                WindowInfo(
                    hwnd=303,
                    title="Notepad",
                    process="notepad.exe",
                    class_name="Notepad",
                    rect=(150, 150, 950, 750),
                    foreground=True,
                )
            )
            self.foreground_hwnd = 303
            return ok, detail

    desk = _two_mon_desktop(OpenDesktop)
    affinity = MonitorAffinity(True, monitor_lister=lambda: [A, B])
    cfg, desk, _hud, ex, obs = _env(desk, affinity=affinity)
    _d, res = ex.execute(parse_line('focus "Brave"'), obs, Mode.AUTO)
    assert res.ok
    assert affinity.pin is not None and affinity.pin.hwnd == 202
    assert res.target["hwnd"] == 202
    assert affinity.pin.monitor == (-1920, 0, 1920, 1080)
    _d, res = ex.execute(parse_line('focus "Demo — Bloco de Notas"'), obs, Mode.AUTO)
    assert res.ok and affinity.pin is not None and affinity.pin.hwnd == 101
    _d, res = ex.execute(parse_line('open "notepad"'), obs, Mode.AUTO)
    assert res.ok and affinity.pin is not None and affinity.pin.hwnd == 303
    assert res.target == {"window_verified": True, "hwnd": 303}
    assert affinity.pin.monitor == (0, 0, 1920, 1080)


def test_pending_open_preserves_pin_and_does_not_target_human_foreground(monkeypatch):
    from bemtevi.core import executor

    affinity = MonitorAffinity(True, monitor_lister=lambda: [A, B])
    _, desk, _, ex, obs = _env(affinity=affinity)
    original = affinity.pin_window(101, desk.windows[0], source="focus")
    # No elapsed desktop time. Simulate delayed launch and an unrelated new foreground.
    for unrelated in (False, True):
        ticks = iter(range(100))
        monkeypatch.setattr(executor, "time", type("Clock", (), {"perf_counter": ticks.__next__}))
        if unrelated:
            def open_other(target):
                desk.windows.append(WindowInfo(303, "Outra", "other.exe", "Other", (-800, 0, -10, 600)))
                desk.foreground_hwnd = 303
                return True, "ok"

            monkeypatch.setattr(desk, "open", open_other)
        _, result = ex.execute(parse_line('open "notepad"'), obs, Mode.AUTO)
        assert not result.ok and result.target == {"window_verified": False}
        assert affinity.pin == original


def test_global_input_during_last_key_hold_cancels_action(monkeypatch):
    _, desk, _, ex, obs = _env()
    ex.config.set("desktop.own_cursor_fallback", "always")
    events = []
    monkeypatch.setattr(ex.monitor, "global_input_since", lambda ts: bool(events), raising=False)

    def press(keys, abort):
        assert not abort()
        events.append(keys)

    monkeypatch.setattr(desk, "press_guarded", press, raising=False)
    _, result = ex.execute(parse_line("press ctrl+s"), obs, Mode.AUTO)
    assert events == ["ctrl+s"] and not result.ok and "interrompida" in result.detail
    assert ex._physical_actions == 0 and not any(c[0] == "restore_fg" for c in desk.calls)


def test_global_input_during_last_physical_scroll_step_cancels_action(monkeypatch):
    _, desk, _, ex, obs = _env()
    monkeypatch.setattr(ex.monitor, "global_input_since", lambda ts: bool(desk.calls), raising=False)
    _, result = ex.execute(parse_line("scroll 640 360 0 1"), obs, Mode.AUTO, background=False)
    assert desk.calls == [("scroll", 640, 360, 0, 1)]
    assert not result.ok and "interrompida" in result.detail and ex._physical_actions == 0


def test_restore_refused_or_ineffective_fails_after_keyboard_dispatch(monkeypatch):
    for command in ("press ctrl+s", 'type "ok"'):
        for claimed in (False, True):
            _, desk, _, ex, obs = _env(_two_mon_desktop(NoTypeBg))
            ex.config.set("desktop.own_cursor_fallback", "always")
            monkeypatch.setattr(desk, "restore_foreground", lambda hwnd, result=claimed: result)
            _, result = ex.execute(parse_line(command), obs, Mode.AUTO)
            assert not result.ok and "restaurar o foco" in result.detail
            assert desk.foreground_hwnd == 101 and ex._physical_actions == 0
            assert len([c for c in desk.calls if c[0] in ("press", "type")]) == 1


def test_voluntary_focus_change_is_not_undone_or_reported_as_restore_failure(monkeypatch):
    _, desk, _, ex, obs = _env()
    ex.config.set("desktop.own_cursor_fallback", "always")
    desk.windows.append(WindowInfo(303, "Outra", "other.exe", "Other", (-800, 0, -10, 600)))
    monkeypatch.setattr(desk, "press", lambda keys: setattr(desk, "foreground_hwnd", 303))
    _, result = ex.execute(parse_line("press ctrl+s"), obs, Mode.AUTO)
    assert result.ok and desk.foreground_hwnd == 303
    assert not any(c[0] == "restore_fg" for c in desk.calls)


def test_uncertain_scroll_never_reposts_or_falls_back(monkeypatch):
    from bemtevi.core import background

    _, desk, _, ex, obs = _env()
    ex.config.set("desktop.own_cursor_fallback", "always")
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_mouse_target", lambda *args: (101, 0))
    monkeypatch.setattr(desk, "scroll_background", background.scroll_background)
    for dx, dy, count in ((0, 3, 2), (3, 0, 1), (2, 1, 2)):
        sent, posted = [], []

        def send(*args, expected=count, calls=sent):
            calls.append(args)
            return len(calls) < expected

        monkeypatch.setattr(background, "_sendmsg", send)
        monkeypatch.setattr(background, "_post", lambda *args, calls=posted: calls.append(args) or False)
        _, result = ex.execute(parse_line(f"scroll 640 360 {dx} {dy}"), obs, Mode.AUTO)
        assert not result.ok and not posted and len(sent) == count
        assert not any(c[0] in ("scroll", "set_cursor") for c in desk.calls)


def test_failed_or_ineffective_focus_never_dispatches_physical_keys(monkeypatch):
    for claimed in (False, True):
        _, desk, _, ex, obs = _env(_two_mon_desktop(NoTypeBg))
        ex.config.set("desktop.own_cursor_fallback", "always")
        monkeypatch.setattr(desk, "focus_hwnd", lambda hwnd, result=claimed: result)
        for command in ('type "oi"', 'type #2 "oi"', "press ctrl+s"):
            _, result = ex.execute(parse_line(command), obs, Mode.AUTO)
            assert not result.ok
        assert desk.foreground_hwnd == 202 and ex._physical_actions == 0
        assert not any(c[0] in ("type", "press", "restore_fg") for c in desk.calls)


def test_lost_focus_stops_typing_and_preserves_new_foreground():
    class Redirect(NoTypeBg):
        def type_text(self, text, interval_s=None, abort_check=None):
            assert not abort_check()
            self.text += text[0]
            self.foreground_hwnd = 303
            assert abort_check()
            return 1

    _, desk, _, ex, obs = _env(_two_mon_desktop(Redirect))
    ex.config.set("desktop.own_cursor_fallback", "always")
    desk.windows.append(WindowInfo(303, "Outra", "other.exe", "Other", (-800, 0, -10, 600)))
    _, result = ex.execute(parse_line('type "abc"'), obs, Mode.AUTO)
    assert not result.ok and "1 de 3" in result.detail
    assert desk.text == "a" and desk.foreground_hwnd == 303
    assert not any(c[0] == "restore_fg" for c in desk.calls)


def test_changed_pin_and_covered_target_block_input(monkeypatch):
    _, desk, _, ex, obs = _env(_two_mon_desktop(NoClickBg))
    ex.config.set("desktop.own_cursor_fallback", "always")
    monkeypatch.setattr(desk, "matches_target", lambda target: False, raising=False)
    _, result = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not result.ok and not desk.calls
    monkeypatch.setattr(desk, "matches_target", lambda target: True)
    monkeypatch.setattr(desk, "point_on_target", lambda *args: False, raising=False)
    _, result = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not result.ok and desk.calls == [("bg_click_attempt", 101)]


def test_human_switched_monitors_after_observation_blocks_borrow():
    desk = _two_mon_desktop(NoClickBg)
    desk.foreground_hwnd = 101
    _, desk, _, ex, obs = _env(desk)
    desk.foreground_hwnd = 202
    _, result = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not result.ok and "adiado" in result.detail
    assert desk.calls == [("bg_click_attempt", 101)]


def test_physical_input_elsewhere_only_interrupts_shared_input(monkeypatch):
    from bemtevi.core import hooks

    monkeypatch.setattr(hooks, "foreground_hwnd", lambda: 202)
    monitor = hooks.InputMonitor(mouse_takeover=False)
    monitor.scope_fn = lambda point, fg: False
    _, desk, _, ex, obs = _env(_two_mon_desktop(NoClickBg))
    ex.monitor = monitor
    ex.config.set("desktop.own_cursor_fallback", "always")

    def takeover(x, y, button, count, duration, abort):
        desk.cursor = (x + 1, y)
        monitor._on_mouse(hooks.WM_LBUTTONDOWN, -700, 300, False)
        assert abort()
        return False

    monkeypatch.setattr(desk, "click", takeover)
    _, result = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert not result.ok and desk.cursor == (1041, 637)
    assert not any(c[0] in ("set_cursor", "restore_fg") for c in desk.calls)
    assert not monitor.physical_activity_since(0)
    _, result = ex.execute(parse_line('type "ok"'), obs, Mode.AUTO)
    assert result.ok and desk.text == "ok" and desk.foreground_hwnd == 202


def test_failed_foreground_click_and_partial_unqualified_typing(monkeypatch):
    _, desk, _, ex, obs = _env(_two_mon_desktop(ShortType))
    desk.foreground_hwnd = 101
    monkeypatch.setattr(desk, "click", lambda *args: False)
    _, result = ex.execute(parse_line('type #2 "abc"'), obs, Mode.AUTO, background=False)
    assert not result.ok and not any(c[0] == "type" for c in desk.calls)
    _, result = ex.execute(parse_line('type "abc"'), obs, Mode.AUTO, background=False)
    assert not result.ok and "2 de 3" in result.detail


def test_live_password_after_click_blocks_stale_observation_in_all_lanes():
    for lane in (None, True, False):
        _, desk, _, ex, obs = _env()
        if lane is False:
            desk.foreground_hwnd = 101
        _, click = ex.execute(parse_line("click #5"), obs, Mode.AUTO, background=lane)
        assert click.ok and desk.focused_id == 5 and obs.element(2).focused
        _, result = ex.execute(parse_line('type "fixture-text"'), obs, Mode.AUTO, background=lane)
        assert result.denied and not result.ok and "senha" in result.detail
        assert "fixture-text" not in repr((desk.calls, result)) and not desk.text
        assert not any(c[0] in ("type", "bg_type", "focus", "restore_fg") for c in desk.calls)


def test_redirected_ref_after_background_click_blocks_physical_typing(monkeypatch):
    for redirected in (5, 3):
        _, desk, _, ex, obs = _env(_two_mon_desktop(NoTypeBg))
        ex.config.set("desktop.own_cursor_fallback", "always")

        def redirect(*args, field=redirected, desktop=desk, **kwargs):
            desktop.focused_id = field
            return True, "ok"

        monkeypatch.setattr(desk, "click_background", redirect)
        _, result = ex.execute(parse_line('type #2 "fixture-text"'), obs, Mode.AUTO)
        assert result.denied and not result.ok and desk.foreground_hwnd == 202
        assert "fixture-text" not in repr((desk.calls, result)) and not desk.text


def test_live_explicit_background_target_checked_independently_of_focus():
    _, desk, _, ex, obs = _env()
    desk.focused_id = 5
    _, result = ex.execute(parse_line('type #2 "ok"'), obs, Mode.AUTO)
    assert result.ok and desk.text == "ok" and desk.foreground_hwnd == 202
    desk._elements[1].password = True
    _, result = ex.execute(parse_line('type #2 "fixture-text"'), obs, Mode.AUTO)
    assert result.denied and "fixture-text" not in repr((desk.calls, result))


def test_batch_stop_stops_wait_and_next_input():
    from threading import Event

    _, desk, _, ex, obs = _env()
    ex.batch_stop = Event()
    ex.batch_stop.set()
    for line in ("wait 100", "click #2"):
        _, result = ex.execute(parse_line(line), obs, Mode.AUTO)
        assert not result.ok and "interrompida" in result.detail
    assert not desk.calls
