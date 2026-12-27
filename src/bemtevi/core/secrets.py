"""Local API-key storage protected by Windows DPAPI (current user), applied to env when absent."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from ..config import config_dir
from .winapi import IS_WINDOWS


def secrets_path() -> Path:
    return config_dir() / "secrets.dat"


def _protect(data: bytes) -> bytes:
    if IS_WINDOWS:
        try:
            import win32crypt  # type: ignore[import-not-found]

            return bytes(win32crypt.CryptProtectData(data, "bemtevi secrets", None, None, None, 0))
        except Exception as exc:
            raise RuntimeError("DPAPI indisponível. A chave não foi salva. Use a variável de ambiente.") from exc
    return data


def _unprotect(blob: bytes) -> bytes:
    if IS_WINDOWS:
        try:
            import win32crypt  # type: ignore[import-not-found]

            return bytes(win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1])
        except Exception:
            return b""
    return blob


def load_secrets() -> dict[str, str]:
    p = secrets_path()
    if not p.exists():
        return {}
    try:
        raw = _unprotect(p.read_bytes())
        obj = json.loads(raw.decode("utf-8")) if raw else {}
        if isinstance(obj, dict):
            return {str(k): str(v) for k, v in obj.items() if v}
    except Exception:
        pass
    return {}


def save_secret(name: str, value: str | None) -> Path:
    name = str(name or "").strip()
    p = secrets_path()
    cur = load_secrets()
    if p.exists() and not cur and _unprotect(p.read_bytes()).strip() != b"{}":
        raise RuntimeError("Não foi possível ler as chaves já salvas. O arquivo foi preservado.")
    if value is None or not str(value).strip():
        cur.pop(name, None)
    else:
        cur[name] = str(value).strip()
    blob = _protect(json.dumps(cur, ensure_ascii=False).encode("utf-8"))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=p.parent, delete=False)
    staging = Path(tmp.name)
    try:
        with tmp:
            tmp.write(blob)
        staging.replace(p)
    finally:
        staging.unlink(missing_ok=True)
    return p


def apply_secrets_to_env() -> dict[str, str]:
    """Populate missing environment variables from the DPAPI store (never overwrites the real env)."""
    loaded = load_secrets()
    for k, v in loaded.items():
        if v and not os.environ.get(k):
            os.environ[k] = v
    return loaded


__all__ = ["load_secrets", "save_secret", "apply_secrets_to_env", "secrets_path"]
