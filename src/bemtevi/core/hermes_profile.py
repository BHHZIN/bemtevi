"""Auto-detect the active Hermes Agent profile so the popup's Hermes engine lands in the right place.

Priority:
1. explicit ``--hermes-home`` / profile path bound by the caller (Hermes Desktop button handoff);
2. ``HERMES_HOME`` env var when it names a concrete profile (not the profiles root);
3. Hermes Desktop ``%APPDATA%\\Hermes\\active-profile.json`` (``profile`` / ``connectionProfiles.local``);
4. sticky ``<root>/active_profile`` file (``hermes profile use <name>``);
5. default profile root itself (``<root>/config.yaml``);
6. most recently modified profile under ``<root>/profiles/<name>``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path, PureWindowsPath


def hermes_default_root(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    suffix = str(env.get("HERMES_DATA_DIR_SUFFIX", "") or "")
    if sys.platform == "win32" or env.get("LOCALAPPDATA"):
        local = str(env.get("LOCALAPPDATA", "") or "").strip()
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / ("hermes" + suffix)
    return Path.home() / (".hermes" + suffix)


def _profiles_root(root: Path) -> Path:
    return root / "profiles"


def _valid_home(home: Path) -> bool:
    try:
        return (home / "config.yaml").is_file()
    except Exception:
        return False


def profile_name_for_home(home: str | Path, root: Path | None = None) -> str:
    """Human profile name for a Hermes home path (``operator``, ``default`` or the folder name)."""
    raw = str(home or "").strip()
    if not raw:
        return ""
    try:
        hp = Path(os.path.expandvars(os.path.expanduser(raw))).resolve()
    except Exception:
        hp = Path(raw)
    root = root or hermes_default_root()
    try:
        root_r = root.resolve()
        if hp == root_r:
            return "default"
        if hp.parent == _profiles_root(root_r).resolve():
            return hp.name
    except Exception:
        pass
    # A Windows path from Hermes Desktop is not a local POSIX path under WSL.
    if os.name != "nt" and PureWindowsPath(raw).is_absolute():
        return PureWindowsPath(raw).name or "custom"
    return hp.name or "custom"


def home_for_profile(name: str, *, env: dict[str, str] | None = None) -> tuple[str, str]:
    """Resolve a chosen profile name (``operator``, ``default``) to its HERMES_HOME path."""
    nm = str(name or "").strip()
    if not nm:
        return "", ""
    root = hermes_default_root(env)
    cand = root if nm.lower() == "default" else _profiles_root(root) / nm
    try:
        if cand.is_dir():
            return str(cand.resolve()), ("default" if nm.lower() == "default" else cand.name)
    except Exception:
        pass
    return "", ""


_pref_cache: tuple[object, str] | None = None


def sync_preference_from_disk(cfg: object, *, path: Path | None = None) -> str:
    """Reload ``popup.hermes_profile`` from config.toml when the file changed (settings live sync)."""
    global _pref_cache
    try:
        if path is None:
            from ..config import config_path

            path = config_path()
        path = Path(path)
        st = path.stat()
        key = (str(path), int(st.st_mtime_ns), int(st.st_size))
        if _pref_cache is None or _pref_cache[0] != key:
            import tomllib

            data = tomllib.loads(path.read_text(encoding="utf-8"))
            pop = data.get("popup") if isinstance(data, dict) else None
            raw = (pop or {}).get("hermes_profile", "") if isinstance(pop, dict) else ""
            val = str(raw or "").strip()
            _pref_cache = (key, val)
        val = _pref_cache[1]
    except Exception:
        try:
            return str(cfg.get("popup.hermes_profile", "") or "").strip() if cfg is not None else ""
        except Exception:
            return ""
    try:
        if cfg is not None and str(cfg.get("popup.hermes_profile", "") or "").strip() != val:
            cfg.set("popup.hermes_profile", val)
    except Exception:
        pass
    return val


def profile_choices(cfg: object = None, *, env: dict[str, str] | None = None) -> dict[str, object]:
    """Options for the Settings UI: {'profiles': [names], 'active': name, 'configured': name}."""
    root = hermes_default_root(env)
    active_home, active_name = detect_hermes_home(None, env=env)
    _ = active_home
    configured = ""
    if cfg is not None:
        try:
            configured = str(cfg.get("popup.hermes_profile", "") or "").strip()
        except Exception:
            configured = ""
    names = list_profiles(root)
    if active_name and active_name not in ("default", "custom") and active_name not in names:
        names.append(active_name)
    names = sorted(set(names), key=lambda n: (n.lower() != (active_name or "").lower(), n.lower()))
    return {"profiles": names, "active": active_name, "configured": configured, "root": str(root)}


def list_profiles(root: Path | None = None) -> list[str]:
    root = root or hermes_default_root()
    out: list[str] = []
    try:
        for d in sorted(_profiles_root(root).iterdir(), key=lambda p: p.name.lower()):
            if d.is_dir() and _valid_home(d):
                out.append(d.name)
    except Exception:
        pass
    return out


def _desktop_active_profile(env: dict[str, str]) -> str:
    appdata = str(env.get("APPDATA", "") or "").strip()
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    p = base / "Hermes" / "active-profile.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return ""
    if not isinstance(d, dict):
        return ""
    name = str(d.get("profile") or "").strip()
    if not name:
        cp = d.get("connectionProfiles")
        if isinstance(cp, dict):
            name = str(cp.get("local") or cp.get("primary") or "").strip()
    return name


def detect_hermes_home(explicit: str | None = None, *, env: dict[str, str] | None = None) -> tuple[str, str]:
    """Return ``(home_path, profile_name)`` for the active Hermes profile ('' when unavailable)."""
    env = os.environ if env is None else env
    root = hermes_default_root(env)
    prof_root = _profiles_root(root)

    exp = str(explicit or "").strip()
    if exp:
        hp = Path(os.path.expandvars(os.path.expanduser(exp)))
        try:
            hp_s = str(hp.resolve()) if hp.exists() else str(hp)
        except Exception:
            hp_s = str(hp)
        return hp_s, profile_name_for_home(hp_s, root)

    # 1) concrete profile in HERMES_HOME env; keep a root value only as a fallback so the
    #    Hermes Desktop active profile still wins when HERMES_HOME points at the profiles root.
    env_root_fallback: tuple[str, str] | None = None
    hh = str(env.get("HERMES_HOME", "") or "").strip()
    if hh:
        cand = Path(os.path.expandvars(os.path.expanduser(hh)))
        try:
            exists = cand.is_dir()
        except Exception:
            exists = False
        if exists and _valid_home(cand):
            nm = profile_name_for_home(cand, root)
            if nm != "default":
                return str(cand.resolve()), nm
            env_root_fallback = (str(cand.resolve()), "default")
        elif exists:
            try:
                is_profile_dir = cand.parent.name.lower() == "profiles" or (cand / "profile.yaml").is_file()
            except Exception:
                is_profile_dir = False
            if is_profile_dir:
                return str(cand.resolve()), cand.name

    # 2) Hermes Desktop active-profile.json (what the desktop app is currently using)
    active = _desktop_active_profile(env)
    if active:
        if active == "default":
            if _valid_home(root):
                return str(root.resolve()), "default"
        else:
            cand = prof_root / active
            if cand.is_dir():
                return str(cand.resolve()), active

    # 3) sticky `hermes profile use <name>` file
    for fname in ("active_profile", "active-profile.txt"):
        fp = root / fname
        try:
            if fp.is_file():
                nm = fp.read_text(encoding="utf-8-sig").strip()
                if nm:
                    cand = root if nm == "default" else prof_root / nm
                    if cand.is_dir():
                        return str(cand.resolve()), nm
        except Exception:
            pass

    # 4) HERMES_HOME root / default profile root
    if env_root_fallback is not None:
        return env_root_fallback
    if _valid_home(root):
        return str(root.resolve()), "default"

    # 5) last resort: most recently modified valid profile
    names = list_profiles(root)
    if names:
        def _mtime(name: str) -> float:
            try:
                return (_profiles_root(root) / name / "config.yaml").stat().st_mtime
            except Exception:
                return 0.0

        best = max(names, key=_mtime)
        return str((prof_root / best).resolve()), best
    return "", ""
