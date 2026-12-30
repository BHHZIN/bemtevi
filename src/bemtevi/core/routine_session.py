"""Carry verified, declarative notebook routines across one Windows popup conversation.

There is a single volatile slot owned by the popup, never a settings file or
user-facing tool parameter. The CLI may open a fresh stdio server each turn.
The worker can return only its checked routine table, never its JS state here.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from contextlib import closing
from multiprocessing.shared_memory import SharedMemory

ENV = "BEMTEVI_ROUTINE_SESSION"
_CAPACITY = 65536
_HEADER = 4 + 32


def _name(token: str) -> str:
    return "bemtevi-routines-" + hashlib.sha256(bytes.fromhex(token)).hexdigest()[:32]


class ConversationRoutines:
    """The owner handle outlives a server, but never outlives the conversation."""

    def __init__(self):
        self.token = secrets.token_hex(32)
        self._slot = SharedMemory(name=_name(self.token), create=True, size=_CAPACITY)

    def close(self):
        if self._slot is not None:
            slot, self._slot = self._slot, None
            slot.buf[:] = bytes(_CAPACITY)
            slot.unlink()
            slot.close()


def session_token() -> str:
    token = os.environ.get(ENV, "") if os.name == "nt" else ""
    return token if re.fullmatch("[0-9a-f]{64}", token) else ""


def _tag(token, identity, body):
    scope = json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hmac.digest(bytes.fromhex(token), scope + b"\0" + body, "sha256")


def read_routines(token, identity):
    if not token or identity is None:
        return {}
    try:
        with closing(SharedMemory(name=_name(token))) as slot:
            frame = bytes(slot.buf[:_CAPACITY])
        size = int.from_bytes(frame[:4], "little")
        if not 0 < size <= _CAPACITY - _HEADER:
            return {}
        body = frame[_HEADER:_HEADER + size]
        if not hmac.compare_digest(frame[4:_HEADER], _tag(token, identity, body)):
            return {}
        value = json.loads(body)
        if isinstance(value, dict) and len(value) <= 12:
            return value
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    return {}


def write_routines(token, identity, routines):
    if not token or identity is None:
        return
    try:
        body = json.dumps(routines, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
        with closing(SharedMemory(name=_name(token))) as slot:
            # Publish length last. Torn or stale reads fail authentication.
            slot.buf[:_CAPACITY] = bytes(_CAPACITY)
            if not routines or len(body) > _CAPACITY - _HEADER:
                return
            slot.buf[_HEADER:_HEADER + len(body)] = body
            slot.buf[4:_HEADER] = _tag(token, identity, body)
            slot.buf[:4] = len(body).to_bytes(4, "little")
    except (OSError, ValueError, TypeError):
        # A closing panel may already have disposed its mapping.
        return
