from __future__ import annotations

import json
import os

from bemtevi.config import Config
from bemtevi.core import hermes_profile
from bemtevi.popup import PopupChat


def _mk_profile(root, name: str, *, mtime: float | None = None):
    d = root / "profiles" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text("model:\n  default: x\n", encoding="utf-8")
    (d / "profile.yaml").write_text("description: x\n", encoding="utf-8")
    if mtime is not None:
        os.utime(d / "config.yaml", (mtime, mtime))
    return d


def _env(tmp_path):
    local = tmp_path / "Local"
    roaming = tmp_path / "Roaming"
    root = local / "hermes"
    root.mkdir(parents=True, exist_ok=True)
    return {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}, root, roaming


def test_popup_displays_foreign_profile_names_without_rewriting_workspace():
    p = object.__new__(PopupChat)
    p.engine = "hermes"
    p.hermes_session = None
    for path in ("C:\\work\\profiles\\qa\\", "/home/example/profiles/qa/"):
        p.cwd = p.hermes_home = path
        assert hermes_profile.profile_name_for_home(path) == "qa"
        assert p._context_detail().startswith("qa · qa · ")
        assert p._context_detail(full=True).startswith(f"{path} · qa · ")


def test_detect_hermes_profile_priority_from_desktop_env_and_sticky(tmp_path):
    env, root, roaming = _env(tmp_path)
    op = _mk_profile(root, "operator")
    en = _mk_profile(root, "entrack-coder")
    (root / "config.yaml").write_text("model: {}\n", encoding="utf-8")
    active_file = roaming / "Hermes" / "active-profile.json"
    active_file.parent.mkdir(parents=True, exist_ok=True)
    active_file.write_text(json.dumps({"profile": "operator", "connectionProfiles": {"local": "operator"}}), encoding="utf-8")

    # 1) Hermes Desktop active-profile.json wins over the profiles root
    assert hermes_profile.detect_hermes_home(None, env=env) == (str(op.resolve()), "operator")

    # 2) explicit --hermes-home always wins
    assert hermes_profile.detect_hermes_home(str(en), env=env) == (str(en.resolve()), "entrack-coder")

    # 3) a concrete profile in HERMES_HOME wins; HERMES_HOME pointing at the root still prefers desktop active
    env2 = dict(env, HERMES_HOME=str(en))
    assert hermes_profile.detect_hermes_home(None, env=env2) == (str(en.resolve()), "entrack-coder")
    env3 = dict(env, HERMES_HOME=str(root))
    assert hermes_profile.detect_hermes_home(None, env=env3) == (str(op.resolve()), "operator")

    # 4) without desktop active file: sticky active_profile file, then default root, then newest profile
    active_file.unlink()
    (root / "active_profile").write_text("entrack-coder\n", encoding="utf-8")
    assert hermes_profile.detect_hermes_home(None, env=env) == (str(en.resolve()), "entrack-coder")
    (root / "active_profile").unlink()
    assert hermes_profile.detect_hermes_home(None, env=env) == (str(root.resolve()), "default")
    # desktop active "default" also resolves to the root profile
    active_file.write_text(json.dumps({"profile": "default"}), encoding="utf-8")
    assert hermes_profile.detect_hermes_home(None, env=env) == (str(root.resolve()), "default")
    # no root config nor active hints -> most recently modified profile wins
    (root / "config.yaml").unlink()
    active_file.unlink()
    assert hermes_profile.detect_hermes_home(None, env=env) == (str(en.resolve()), "entrack-coder")
    assert hermes_profile.list_profiles(root) == ["entrack-coder", "operator"]
    assert hermes_profile.profile_name_for_home(op, root) == "operator"
    assert hermes_profile.profile_name_for_home(root, root) == "default"


def test_popup_auto_detects_hermes_profile_and_resets_session_on_switch(tmp_path, monkeypatch):
    env, root, _roaming = _env(tmp_path)
    op = _mk_profile(root, "operator")
    en = _mk_profile(root, "entrack-coder")

    p = object.__new__(PopupChat)
    p.hermes_home = ""
    p._hermes_home_explicit = False
    p.hermes_profile = ""
    p.hermes_session = "ses_old"
    p.hermes_continue = True

    monkeypatch.setattr(hermes_profile, "detect_hermes_home", lambda explicit=None, env=None: (str(op), "operator"))
    p._refresh_hermes_profile()
    assert p.hermes_home == str(op) and p.hermes_profile == "operator"
    assert p.hermes_session is None and p.hermes_continue is False   # changed profile -> fresh Hermes session

    # same active profile on the next turn keeps the running internal Hermes session
    p.hermes_session = "ses_keep"
    p._refresh_hermes_profile()
    assert p.hermes_session == "ses_keep"

    # switching the Hermes Desktop active profile is followed automatically and resets the session
    monkeypatch.setattr(hermes_profile, "detect_hermes_home", lambda explicit=None, env=None: (str(en), "entrack-coder"))
    p._refresh_hermes_profile()
    assert p.hermes_profile == "entrack-coder" and p.hermes_session is None

    # explicit --hermes-home is never overridden by auto-detection
    p._hermes_home_explicit = True
    p.hermes_home = str(op)
    p.hermes_session = "ses_bound"
    monkeypatch.setattr(hermes_profile, "detect_hermes_home", lambda explicit=None, env=None: (str(en), "entrack-coder"))
    p._refresh_hermes_profile()
    assert p.hermes_home == str(op) and p.hermes_profile == "operator" and p.hermes_session == "ses_bound"


def test_home_for_profile_and_profile_choices(tmp_path):
    env, root, _roaming = _env(tmp_path)
    op = _mk_profile(root, "operator")
    _en = _mk_profile(root, "entrack-coder")
    (root / "config.yaml").write_text("model: {}\n", encoding="utf-8")
    assert hermes_profile.home_for_profile("operator", env=env) == (str(op.resolve()), "operator")
    assert hermes_profile.home_for_profile("default", env=env) == (str(root.resolve()), "default")
    assert hermes_profile.home_for_profile("nao-existe", env=env) == ("", "")
    active_file = _roaming / "Hermes" / "active-profile.json"
    active_file.parent.mkdir(parents=True, exist_ok=True)
    active_file.write_text(json.dumps({"profile": "operator"}), encoding="utf-8")
    cfg = Config({"popup": {"hermes_profile": "entrack-coder"}})
    info = hermes_profile.profile_choices(cfg, env=env)
    assert info["active"] == "operator" and info["configured"] == "entrack-coder"
    assert info["profiles"][0] == "operator" and "entrack-coder" in info["profiles"]


def test_sync_hermes_profile_preference_from_disk(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[popup]\nhermes_profile = "operator"\n', encoding="utf-8")
    cfg = Config({"popup": {"hermes_profile": ""}})
    assert hermes_profile.sync_preference_from_disk(cfg, path=path) == "operator"
    assert cfg.get("popup.hermes_profile") == "operator"
    path.write_text('[popup]\nhermes_profile = "entrack-coder"\n', encoding="utf-8")
    assert hermes_profile.sync_preference_from_disk(cfg, path=path) == "entrack-coder"
    assert cfg.get("popup.hermes_profile") == "entrack-coder"
    path.write_text('[popup]\nhermes_profile = ""\n', encoding="utf-8")
    assert hermes_profile.sync_preference_from_disk(cfg, path=path) == ""
    assert cfg.get("popup.hermes_profile") == ""


def test_popup_hermes_profile_priority_explicit_config_auto(monkeypatch):
    from bemtevi import popup as popup_mod

    p = object.__new__(PopupChat)
    p.cfg = Config({"popup": {"hermes_profile": ""}})
    p.hermes_home = ""
    p._hermes_home_explicit = False
    p.hermes_profile = ""
    p.hermes_session = None
    p.hermes_continue = False
    monkeypatch.setattr(popup_mod.hermes_profile_mod, "home_for_profile", lambda name: (r"C:\h\profiles\operator", "operator"))
    monkeypatch.setattr(popup_mod.hermes_profile_mod, "detect_hermes_home", lambda explicit=None: (r"C:\h\profiles\entrack-coder", "entrack-coder"))
    # Settings choice (config.toml popup.hermes_profile) overrides auto-detection
    monkeypatch.setattr(popup_mod.hermes_profile_mod, "sync_preference_from_disk", lambda cfg: "operator")
    hh, nm = p._refresh_hermes_profile()
    assert nm == "operator" and hh.endswith("operator") and p._hermes_profile_source == "config"
    # Auto mode (empty preference) follows the active profile detection
    monkeypatch.setattr(popup_mod.hermes_profile_mod, "sync_preference_from_disk", lambda cfg: "")
    hh, nm = p._refresh_hermes_profile()
    assert nm == "entrack-coder" and p._hermes_profile_source == "auto"
    # Explicit --hermes-home / button handoff always wins and is not overridden by config
    p._hermes_home_explicit = True
    p.hermes_home = r"C:\bound\profiles\qa"
    hh, nm = p._refresh_hermes_profile()
    assert hh == r"C:\bound\profiles\qa" and nm == "qa" and p._hermes_profile_source == "explicit"


def test_apply_onboarding_persists_hermes_profile_choice(tmp_path, monkeypatch):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    from bemtevi.onboard import apply_onboarding

    cfg = Config()
    cfg.path = tmp_path / "config.toml"
    res = apply_onboarding(cfg, planner_spec="fake:demo", hermes_profile="operator", integrations=())
    assert res["config_path"] == str(tmp_path / "config.toml")
    assert 'hermes_profile = "operator"' in (tmp_path / "config.toml").read_text(encoding="utf-8")
    # choosing "Automático" clears the fixed profile back to empty (auto-detect)
    apply_onboarding(cfg, planner_spec="fake:demo", hermes_profile="", integrations=())
    assert 'hermes_profile = ""' in (tmp_path / "config.toml").read_text(encoding="utf-8")
