"""Hermes dashboard/plugin backend for bemtevi: opens the floating app bound to this profile.

Mounted by the Hermes gateway under /api/plugins/bemtevi/. The desktop plugin button calls
POST /open (via ctx.rest) with the current workspace cwd; we spawn `bemtevi popup --engine hermes
--hermes-home <this profile>` detached and console-less, so bemtevi creates an internal Hermes
session in this profile and the user only sees the bemtevi bar on screen.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter

router = APIRouter()

_DETACHED = 0x00000008 | 0x00000200 | 0x08000000 if sys.platform == "win32" else 0  # DETACHED|NEW_GROUP|NO_WINDOW


def _find_bemtevi() -> str | None:
    for var in ("BEMTEVI_BIN", "BEMTEVI_CLI"):
        path = os.environ.get(var)
        if path and os.path.isfile(path):
            return path
    try:
        path = json.loads((Path(__file__).resolve().parents[1] / "launcher.json").read_text(encoding="utf-8"))["gui"]
        if os.path.isabs(path) and os.path.isfile(path):
            return path
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for name in ("bemteviw", "bemtevi"):
        exe = shutil.which(name)
        if exe:
            return exe
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, ".local", "bin", "bemteviw.exe"),
        os.path.join(home, ".local", "bin", "bemtevi.exe"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def _hermes_home() -> str:
    # <HERMES_HOME>/plugins/bemtevi/dashboard/plugin_api.py -> parents[3] is the profile home.
    try:
        cand = Path(__file__).resolve().parents[3]
        if (cand / "config.yaml").exists() or cand.name.lower() == "hermes":
            return str(cand)
    except Exception:
        pass
    env = os.environ.get("HERMES_HOME")
    if env:
        return env
    return os.path.expanduser("~/.hermes")


@router.get("/ping")
async def ping():
    return {"ok": True, "plugin": "bemtevi"}


@router.post("/open")
async def open_bemtevi(payload: dict | None = None):
    try:
        body = payload if isinstance(payload, dict) else {}
        cwd = str(body.get("cwd") or "").strip()
        exe = _find_bemtevi()
        if not exe:
            return {"ok": False, "error": "bemtevi não encontrado (instale o bemtevi ou defina BEMTEVI_BIN)"}
        home = _hermes_home()
        args = [exe, "popup", "--show", "--quiet", "--engine", "hermes", "--hermes-home", home]
        if cwd and os.path.isdir(cwd):
            args += ["--cwd", cwd]
        env = dict(os.environ)
        for key in list(env):
            if key.startswith("PYTHON") or key in ("VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__"):
                env.pop(key, None)
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            env=env,
            creationflags=_DETACHED,
        )
        return {"ok": True, "hermes_home": home, "cwd": cwd if os.path.isdir(cwd) else ""}
    except Exception as exc:  # plugin handlers never raise to the client
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
