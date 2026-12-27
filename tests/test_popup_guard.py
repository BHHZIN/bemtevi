"""Own-UI guard: agents ignore the bemtevi popup when observing/acting, and the popup never swallows clicks."""

from __future__ import annotations

from bemtevi.core import windows as win_mod
from bemtevi.core.types import WindowInfo


def test_app_foreground_window_skips_own_popup(monkeypatch):
    popup = WindowInfo(hwnd=700, title="bemtevi", process="pythonw.exe", class_name="TkTopLevel", rect=(0, 0, 400, 300), foreground=True)
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 4242 if hwnd == 700 else 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: popup)
    seen = {}

    def _next(skip):
        seen["skip"] = set(skip)
        return 999

    monkeypatch.setattr(win_mod, "_next_app_hwnd", _next)
    monkeypatch.setattr(win_mod, "_winfo", lambda hwnd: app if hwnd == 999 else popup)
    fg = win_mod.app_foreground_window()
    assert fg is app and seen["skip"] == {4242}


def test_app_foreground_window_returns_real_app_directly(monkeypatch):
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: app)
    monkeypatch.setattr(win_mod, "_app_candidate", lambda hwnd, skip: True)
    assert win_mod.app_foreground_window() is app


def test_app_window_below_popup_prefers_current_foreign_foreground(monkeypatch):
    app = WindowInfo(hwnd=999, title="Brave", process="brave.exe", class_name="Chrome_WidgetWin_1", rect=(10, 10, 900, 700), foreground=True)
    popup = WindowInfo(hwnd=700, title="bemtevi", process="pythonw.exe", class_name="TkTopLevel", rect=(0, 0, 400, 300), foreground=True)
    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "own_ui_pids", lambda: {4242})
    monkeypatch.setattr(win_mod, "window_pid", lambda hwnd: 4242 if hwnd == 700 else 555)
    monkeypatch.setattr(win_mod, "foreground_window", lambda: app)
    assert win_mod.app_window_below_popup() == 999
    # If the popup itself is foreground, hand focus back to the top app window underneath it.
    monkeypatch.setattr(win_mod, "foreground_window", lambda: popup)
    monkeypatch.setattr(win_mod, "_next_app_hwnd", lambda skip: 999)
    assert win_mod.app_window_below_popup() == 999


def test_desktop_actions_run_with_popup_clickthrough(monkeypatch):
    from bemtevi.core import desktop as desktop_mod

    calls: list[object] = []
    monkeypatch.setattr(desktop_mod.windows, "set_popup_clickthrough", lambda on: calls.append(bool(on)) or True)
    monkeypatch.setattr(desktop_mod.act, "click_at", lambda *a, **k: (calls.append("click"), True)[1])
    monkeypatch.setattr(desktop_mod.act, "type_text", lambda *a, **k: calls.append("type"))
    monkeypatch.setattr(desktop_mod.act, "press_combo", lambda keys: calls.append(("press", keys)))
    monkeypatch.setattr(desktop_mod.act, "smooth_move", lambda *a, **k: (calls.append("move"), True)[1])
    monkeypatch.setattr(desktop_mod.act, "scroll_at", lambda *a, **k: calls.append("scroll"))

    d = object.__new__(desktop_mod.WindowsDesktop)
    d.shared_input_locked = False  # explicit local foreground session with mocked physical APIs
    assert d.click(10, 20) is True
    d.type_text("oi")
    d.press("enter")
    d.move(5, 6)
    d.scroll(5, 6, 0, 3)
    assert calls == [
        True, "click", False,
        True, "type", False,
        True, ("press", "enter"), False,
        True, "move", False,
        True, "scroll", False,
    ]


def test_cmd_popup_show_expanded_reuses_running_popup(monkeypatch):
    import argparse

    from bemtevi import cli
    from bemtevi import popup as popup_mod

    calls: list[object] = []

    def ctl(cmd, timeout=2.0):
        calls.append(("ctl", cmd))
        return (cmd == "expand", "ok")

    def spawn(show=True, quiet=False, extra_args=None):
        calls.append(("spawn", show, list(extra_args or [])))
        return True, "bemtevi: popup aberto"

    monkeypatch.setattr(popup_mod, "popup_control", ctl)
    monkeypatch.setattr(popup_mod, "ensure_popup", spawn)
    ns = argparse.Namespace(
        quit=False, hide=False, transcript=False, ask="", ask_here=None, show=True, toggle=False,
        engine="", cwd="", hermes_home=None, model="", decider="", mode="", quiet=True, expanded=True,
        fake=False, no_hooks=False, no_listen=False, mute=False, orb=False, background=None, yes=False,
    )
    # A mini/orb popup is already running: the app shortcut must expand its Conversation, not just show the orb.
    assert cli.cmd_popup(ns) == 0
    assert calls == [("ctl", "expand")], calls
    # No popup running: spawn a new one asking for the expanded Conversation.
    calls.clear()
    monkeypatch.setattr(popup_mod, "popup_control", lambda cmd, timeout=2.0: (calls.append(("ctl", cmd)) or (False, "")))
    assert cli.cmd_popup(ns) == 0
    assert calls == [("ctl", "expand"), ("spawn", True, ["--expanded"])], calls


def test_desktop_action_restores_clickthrough_on_error(monkeypatch):
    from bemtevi.core import desktop as desktop_mod

    calls: list[bool] = []
    monkeypatch.setattr(desktop_mod.windows, "set_popup_clickthrough", lambda on: calls.append(bool(on)) or True)

    def boom(*a, **k):
        raise RuntimeError("falhou")

    monkeypatch.setattr(desktop_mod.act, "press_combo", boom)
    d = object.__new__(desktop_mod.WindowsDesktop)
    d.shared_input_locked = False  # explicit local foreground session with mocked physical APIs
    try:
        d.press("enter")
    except RuntimeError:
        pass
    assert calls == [True, False]


def test_cmd_settings_opens_in_running_app(monkeypatch, capsys):
    import argparse

    from bemtevi import cli
    from bemtevi import onboard as onboard_mod
    from bemtevi import popup as popup_mod

    calls: list[str] = []

    def ctl(cmd, timeout=1.5):
        calls.append(cmd)
        return True, "ok"

    def no_standalone(**_kw):
        raise AssertionError("não deveria abrir janela separada com o app rodando")

    monkeypatch.setattr(popup_mod, "popup_control", ctl)
    monkeypatch.setattr(onboard_mod, "run_setup_app", no_standalone)
    assert cli.cmd_settings(argparse.Namespace()) == 0
    assert calls == ["settings"]
    assert "configurações abertas no app" in capsys.readouterr().out

    # No popup running: falls back to the standalone wizard window.
    seen: dict = {}
    monkeypatch.setattr(popup_mod, "popup_control", lambda cmd, timeout=1.5: (False, "não está rodando"))
    monkeypatch.setattr(onboard_mod, "run_setup_app", lambda **kw: seen.update(kw) or 0)
    assert cli.cmd_settings(argparse.Namespace()) == 0
    assert seen == {"mode": "settings"}


def test_in_app_settings_from_gear_button_and_save(tmp_path, monkeypatch, pending_save, tk_display):
    import time

    from bemtevi import integrations as integ_mod
    from bemtevi.config import Config
    from bemtevi.popup import PopupChat

    # Never touch the real agent installs when saving inside the embedded Settings screen.
    monkeypatch.setattr(integ_mod, "setup_hermes", lambda **_k: (_ for _ in ()).throw(AssertionError("setup hermes")))
    monkeypatch.setattr(integ_mod, "setup_opencode", lambda **_k: (_ for _ in ()).throw(AssertionError("setup opencode")))
    monkeypatch.setattr(integ_mod, "setup_claude_code", lambda **_k: (_ for _ in ()).throw(AssertionError("setup claude")))

    p = PopupChat(Config(), engine="opencode", no_hooks=True, no_listen=True, expanded=True)
    try:
        p._setup_tk()
        p.root.update()
        assert p.btn_settings is not None and p.btn_settings.winfo_manager() == "pack"
        assert p.btn_settings._pill_text == "⚙"
        # The gear in the chat bar opens Settings inside the app (no separate window).
        p.btn_settings.event_generate("<Button-1>")
        p.root.update()
        assert p._settings_open and p._settings_app is not None
        app = p._settings_app
        assert app._embedded and app.root.master is p._settings_host
        assert p._composer.winfo_manager() == "" and p._drawer.winfo_manager() == ""
        # Walk the wizard with its own buttons (Modelo -> Segurança -> Integrações -> Pronto -> Salvar).
        for _ in range(2):
            app.btn_next.invoke()
            p.root.update()
        assert app.steps[app.step_idx] == "integrations"
        assert app._hermes_profile_map  # Hermes profile chooser exists in Integrations
        for var in app._integ_vars.values():
            var.set(False)  # avoid installing anything during tests
        app.btn_next.invoke()
        p.root.update()
        assert app.steps[app.step_idx] == "done"
        assert set(app._step_frames) == set(app.steps)
        app.btn_next.invoke()  # Salvar inside the app (async: UI must stay responsive)
        p.root.update()
        assert app._saving is True and str(app.btn_next.cget("state")) == "disabled"
        pending_save.set()
        t0 = time.time()
        while time.time() - t0 < 6.0 and app.result is None:
            p.root.update()
            time.sleep(0.03)
        p.root.update()
        assert app._saving is False and str(app.btn_next.cget("state")) == "normal"
        assert app.result is not None and "config_path" in app.result
        assert "Configuração salva" in app.status_lbl.cget("text")
        assert p.planner == app._chosen_planner()
        assert "Tema e idioma valem ao reabrir" in app.summary_lbl.cget("text")
        # Fechar returns to the chat in the same window.
        app.btn_close.invoke()
        p.root.update()
        assert not p._settings_open and p._settings_app is None
        assert p._composer.winfo_manager() == "pack" and p._drawer.winfo_manager() == "pack"
        # Reopening from the mini pill itself: the gear in the tiny chat bar opens Settings; expand returns to chat.
        p._enter_mini(first=True)
        p.root.update()
        assert p.mini_settings_btn is not None and p.mini_settings_btn.winfo_manager() == "pack"
        assert p.mini_settings_btn.winfo_reqwidth() == 26 and p.mini_settings_btn.winfo_reqheight() == 26
        p._set_mini_open(True)
        p.root.update()
        assert p._mini_open
        p.mini_settings_btn.event_generate("<Button-1>")
        p.root.update()
        assert p.expanded and not p.mini and p._settings_open
        p._show(expand=True)
        p.root.update()
        assert not p._settings_open
        assert p._composer.winfo_manager() == "pack" and p._drawer.winfo_manager() == "pack"
    finally:
        try:
            p._quit()
        except Exception:
            pass
