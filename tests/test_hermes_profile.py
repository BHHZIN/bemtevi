from __future__ import annotations

import json
import os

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
