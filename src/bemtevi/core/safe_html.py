"""Strict passive markup for typing. No rendering, file access or input dispatch."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator

from .grammar import MAX_TYPE_CHARS
from .types import Command, CommandParseError

# Deliberately small grammar. Match every literal '<' rather than relying on
# browser error recovery, which can interpret malformed markup as active tags.
_TAG = re.compile(r"<(/?)(html|head|body|title|h[1-6]|p|ul|li|strong|b|em)>", re.I | re.ASCII)
_DOCTYPE = "<!doctype html>"
_MAX_SOURCE = MAX_TYPE_CHARS * 12 + 2  # JSON surrogate pairs
_MAX_LINES = 128


def validate_html(text: str) -> str:
    """Accept a complete passive fragment, preserving the exact text for policy."""
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_TYPE_CHARS:
        raise CommandParseError(f"HTML requer de 1 a {MAX_TYPE_CHARS} caracteres")
    if any(not ch.isprintable() and ch not in "\r\n\u00a0" for ch in text):
        raise CommandParseError("HTML contém caractere de controle ou invisível")
    if len(text.splitlines()) > _MAX_LINES:
        raise CommandParseError(f"máximo de {_MAX_LINES} linhas de HTML")

    stack = []
    seen = False
    pos = text.find("<")
    if pos >= 0 and not text[:pos].strip() and text[pos:pos + len(_DOCTYPE)].lower() == _DOCTYPE:
        pos = text.find("<", pos + len(_DOCTYPE))
    while pos >= 0:
        tag = _TAG.match(text, pos)
        if not tag:
            raise CommandParseError("HTML aceita apenas tags passivas sem atributos. Use &lt; para <")
        name = tag[2].lower()
        if tag[1]:
            if not stack or stack.pop() != name:
                raise CommandParseError("fechamento HTML fora de ordem")
        else:
            seen = True
            stack.append(name)
        pos = text.find("<", tag.end())
    if stack or not seen:
        raise CommandParseError("informe HTML com tags completas e balanceadas")
    return text


def parse_html(argument: str, remaining: Iterator[tuple[int, str]]) -> Command:
    """Read a single JSON string, also permitting physical line breaks in it."""
    if not argument.startswith('"'):
        raise CommandParseError('use type_html "<p>texto</p>"')
    decoder = json.JSONDecoder(strict=False)
    for _ in range(_MAX_LINES):
        if len(argument) > _MAX_SOURCE:
            raise CommandParseError("argumento HTML longo demais")
        try:
            text = decoder.decode(argument)
        except json.JSONDecodeError as exc:
            if exc.msg != "Unterminated string starting at":
                raise CommandParseError("escape inválido ou texto extra após as aspas do HTML") from None
            following = next(remaining, None)
            if following is None:
                raise CommandParseError("aspas não fechadas no HTML") from None
            argument += "\n" + following[1]
        else:
            return Command("type", {"text": validate_html(text)}, "type [texto omitido]")
    raise CommandParseError(f"máximo de {_MAX_LINES} linhas de HTML")
