"""Identify externally visible sends and reserve attempts across executor processes."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import PureWindowsPath

from ..config import data_dir
from .types import Command, ElementInfo, Observation

SEND_KEYS = frozenset({"enter", "ctrl+enter", "ctrl+shift+enter", "alt+s"})
_APPS = frozenset({"whatsapp", "telegram", "signal", "slack", "discord", "outlook", "olk", "thunderbird", "ms-teams", "teams", "skype"})
_SERVICES = re.compile(r"^(?:whatsapp(?: web)?|telegram(?: web)?|signal|slack|discord|outlook(?: mail)?|gmail|thunderbird|microsoft teams|skype|messenger)$")
_SEND_LABELS = frozenset({"send", "enviar", "send message", "enviar mensagem", "enviar mensaje", "send email", "send mail", "enviar e-mail", "enviar email", "enviar correo", "send now", "enviar agora", "enviar ahora"})
_SEND_IDS = frozenset({"send", "sendbutton", "sendmessage", "sendmessagebutton", "sendmail", "sendemail", "sendemailbutton", "compose-send-button"})
_BUTTON_ROLES = frozenset({"buttoncontrol", "button", "menuitemcontrol", "splitbuttoncontrol", "hyperlinkcontrol"})
_DESTINATION_IDS = re.compile(r"(?:recipient|destinatari|conversationheader|chatheader|channelheader|contactheader|chattitle|conversationtitle|channelname|recipientfield|^tofield$)")
_HISTORY_S = 180.0
_PENDING_S = 900.0


def _fold(value: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)).casefold().split())


def _keys(value: str) -> str:
    parts = value.lower().replace(" ", "").replace("control+", "ctrl+").replace("return", "enter").split("+")
    return "+".join(sorted(parts[:-1]) + parts[-1:])


def _send_button(el: ElementInfo) -> bool:
    if el.role.casefold() not in _BUTTON_ROLES or not el.enabled:
        return False
    label = _fold(el.name.partition("\t")[0]).replace("&", "").rstrip(".").strip()
    label = re.sub(r"\s*\((?:ctrl\+enter|alt\+s|enter)\)$", "", label)
    return label in _SEND_LABELS or el.automation_id.casefold() in _SEND_IDS


def _element_key(el: ElementInfo) -> tuple:
    return (el.role, el.name, el.automation_id, el.runtime_id, el.rect)


@dataclass(frozen=True)
class SendTarget:
    # The tuples are only used in memory. SQLite receives keyed digests exclusively.
    scope: tuple
    destination: tuple
    control: tuple
    label: str
    explicit_destination: bool

    def history_key(self) -> tuple:
        # A second window can show the same conversation. Keep HWND, title and
        # control identity in the confirmation check, but not in that history.
        _, title, recipients = self.destination
        if not self.explicit_destination or not recipients:
            return self.destination
        process = PureWindowsPath(self.scope[1]).stem
        services = [re.sub(r"^\(\d+\)\s*", "", s.strip())
                    for s in re.split(r"\s[-–—|•]\s", _fold(title))]
        service = process if process in _APPS else next(
            (s for s in services if _SERVICES.fullmatch(s)), process,
        )
        return service.removesuffix(" web"), tuple(sorted({_fold(name) for _, name in recipients}))


def identify_send(cmd: Command, obs: Observation | None, *, screen_point=None) -> SendTarget | None:
    if obs is None or obs.foreground is None:
        return None
    win = obs.foreground
    process = PureWindowsPath(win.process.casefold()).stem
    title = _fold(win.title)
    # Browser tabs normally expose the service as one title segment. Avoid triggering
    # on unrelated document/article titles merely mentioning a communication product.
    sections = [re.sub(r"^\(\d+\)\s*", "", section.strip()) for section in re.split(r"\s[-–—|•]\s", title)]
    communication = process in _APPS or any(_SERVICES.fullmatch(section) for section in sections)
    # Document applications may include a service name in the document's filename.
    if win.class_name == "SALFRAME" or process in {"soffice", "soffice.bin", "winword", "excel", "notepad", "wordpad"}:
        communication = False
    if cmd.kind in {"click", "double"} and cmd.args.get("button", "left") == "left":
        if screen_point is None:
            if "ref" in cmd.args:
                el = obs.element(int(cmd.args["ref"]))
                if el is None:
                    return None
                screen_point = el.center
            else:
                screen_point = obs.map_to_screen(float(cmd.args.get("x", 0)), float(cmd.args.get("y", 0)))
        x, y = screen_point
        # Include a labelled button when the clicked ref is a child icon/text.
        buttons = [e for e in obs.elements if e.rect[0] <= x < e.rect[2] and e.rect[1] <= y < e.rect[3] and _send_button(e)]
        if not buttons:
            return None
        control = _element_key(min(buttons, key=lambda e: e.area))
    elif cmd.kind in {"press", "type"}:
        focused = obs.element(int(cmd.args["ref"])) if "ref" in cmd.args else next((e for e in obs.elements if e.focused and not e.password), None)
        if focused is not None and focused.password:
            return None
        button = focused is not None and _send_button(focused)
        if not communication and not button:
            return None
        # Enter in a search box or a non-composing field is ordinary navigation.
        if focused is not None and re.search(r"\b(?:search|pesquisar|buscar|find|address bar|barra de enderecos)\b", _fold(focused.name)):
            return None
        if cmd.kind == "press":
            keys = _keys(str(cmd.args.get("keys", "")))
            if keys not in SEND_KEYS and not (button and keys == "space"):
                return None
            if keys == "enter" and (process in {"outlook", "olk", "thunderbird"} or re.search(r"\b(?:gmail|outlook|thunderbird)\b", title)) and not (focused and _send_button(focused)):
                return None
            if keys == "enter" and focused is not None and focused.role.casefold() not in {
                "edit", "editcontrol", "document", "documentcontrol", "text", "textcontrol",
            } and not _send_button(focused):
                return None
        elif not button and not any(c in str(cmd.args.get("text", "")) for c in "\r\n"):
            return None
        control = _element_key(focused) if focused else ()
    else:
        return None
    # The conversation header and recipient field, when exposed, distinguish same-window destinations.
    recipients = tuple(sorted({
        (e.automation_id, e.name) for e in obs.elements
        if e.name and not e.password and _DESTINATION_IDS.search(e.automation_id.casefold())
    }))
    scope = (win.hwnd, win.process.casefold(), win.class_name)
    destination = (scope, win.title, recipients)
    label = win.title or win.process
    if recipients:
        label = " / ".join(name for _, name in recipients) + " · " + label
    return SendTarget(scope, destination, control, label[:100], communication)


class SendGuard:
    """A reservation is recorded before asking for confirmation or attempting input.

    A pending reservation blocks competing sends to the same destination. Once any
    dispatch may have happened, subsequent unknown or identical drafts are blocked
    for the recent-history window; a denied confirmation blocks the same attempt too.
    """

    def __init__(self, path=None):
        self.path = path

    def _connect(self):
        path = self.path or data_dir() / "send-attempts.sqlite3"
        return sqlite3.connect(path, timeout=3)

    @staticmethod
    def _digest(key: bytes, value) -> str:
        return hmac.new(key, json.dumps(value, ensure_ascii=False).encode("utf-8"), hashlib.sha256).hexdigest()

    def reserve(self, target: SendTarget, draft: str, *, now=None) -> tuple[str | None, bool]:
        now = time.time() if now is None else now
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS secret (key BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS attempts (token TEXT PRIMARY KEY, scope TEXT NOT NULL, destination TEXT NOT NULL, draft TEXT NOT NULL, expires REAL NOT NULL, pending INTEGER NOT NULL)")
            row = db.execute("SELECT key FROM secret").fetchone()
            if row is None:
                key = secrets.token_bytes(32)
                db.execute("INSERT INTO secret VALUES (?)", (key,))
            else:
                key = row[0]
            scope = self._digest(key, target.scope)
            destination = self._digest(key, target.history_key())
            fingerprint = self._digest(key, draft) if draft else ""
            db.execute("DELETE FROM attempts WHERE expires <= ?", (now,))
            # Only one send may await human review at a time, even on different
            # windows: multiple processes may share the same confirmation HUD.
            if db.execute("SELECT 1 FROM attempts WHERE pending = 1 LIMIT 1").fetchone():
                return None, False
            rows = db.execute(
                "SELECT destination, draft FROM attempts WHERE scope = ? OR destination = ?",
                (scope, destination),
            ).fetchall()
            for dest, prior in rows:
                if dest == destination and (not fingerprint or not prior or fingerprint == prior):
                    return None, False
            token = secrets.token_hex(24)
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, 1)", (token, scope, destination, fingerprint, now + _PENDING_S))
            return token, bool(rows)

    def valid(self, token: str) -> bool:
        """A stale confirmation cannot authorize input after its reservation expires."""
        with closing(self._connect()) as db:
            row = db.execute("SELECT expires, pending FROM attempts WHERE token = ?", (token,)).fetchone()
            return bool(row and row[1] and row[0] > time.time())

    def finish(self, token: str, *, uncertain: bool = False) -> None:
        # Unknown/failed dispatch and explicit denial are intentionally retained.
        with closing(self._connect()) as db, db:
            db.execute("UPDATE attempts SET pending = 0, expires = ?, draft = CASE WHEN ? THEN '' ELSE draft END WHERE token = ?", (time.time() + _HISTORY_S, uncertain, token))
