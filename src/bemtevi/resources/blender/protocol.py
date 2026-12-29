"""Private JSON message format shared by the Blender launcher and its UI bridge."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path

PROTOCOL = 1
MAX_MESSAGE = 768 * 1024
MAX_EVENTS = 4098


def _encode(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def seal(value: dict, token: str) -> dict:
    mac = hmac.new(bytes.fromhex(token), _encode(value), hashlib.sha256).hexdigest()
    return {"body": value, "mac": mac}


def unseal(value: dict, token: str) -> dict:
    if not isinstance(value, dict) or set(value) != {"body", "mac"} or not isinstance(value["body"], dict):
        raise ValueError("Invalid Blender event message.")
    expected = seal(value["body"], token)["mac"]
    if not isinstance(value["mac"], str) or not hmac.compare_digest(expected, value["mac"]):
        raise ValueError("Blender event authentication failed.")
    return value["body"]


def read(path: Path, token: str) -> dict:
    if path.is_symlink():
        raise ValueError("Unexpected Blender event path.")
    with path.open("rb") as stream:
        payload = stream.read(MAX_MESSAGE + 1)
    if len(payload) > MAX_MESSAGE:
        raise ValueError("Blender event message is too large.")
    return unseal(json.loads(payload), token)


def write(path: Path, body: dict, token: str) -> None:
    encoded = _encode(seal(body, token))
    if len(encoded) > MAX_MESSAGE:
        raise ValueError("Blender event message is too large.")
    if path.is_symlink():
        raise ValueError("Unexpected Blender event path.")
    tmp = path.with_name(f".{path.name}-{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(encoded)
        # Windows can deny replacement while the other process has this
        # small file open for reading. Retry only the uncommitted rename,
        # not any UI event or any already-published request.
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(.005)
    finally:
        tmp.unlink(missing_ok=True)
