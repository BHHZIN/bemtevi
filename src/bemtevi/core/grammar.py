"""Command language (one command per line) and instant, model-free voice/typed commands."""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Any

from .curves import MAX_CURVE_SEGMENTS
from .types import Command, CommandParseError

MAX_TYPE_CHARS = 2000
MAX_TEXT_CHARS = 600


def tokenize(line: str) -> list[str]:
    """Split on spaces, honoring double-quoted strings with backslash escapes."""
    tokens: list[str] = []
    buf: list[str] = []
    in_quote = False
    i = 0
    has_token = False
    while i < len(line):
        ch = line[i]
        if in_quote:
            if ch == "\\" and i + 1 < len(line):
                nxt = line[i + 1]
                buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
                i += 2
                continue
            if ch == '"':
                in_quote = False
                i += 1
                continue
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_quote = True
            has_token = True
            i += 1
            continue
        if ch.isspace():
            if buf or has_token:
                tokens.append("".join(buf))
                buf = []
                has_token = False
            i += 1
            continue
        buf.append(ch)
        has_token = True
        i += 1
    if in_quote:
        raise CommandParseError("aspas não fechadas na linha")
    if buf or has_token:
        tokens.append("".join(buf))
    return tokens


def _int(tok: str, what: str) -> int:
    try:
        return int(tok)
    except (TypeError, ValueError):
        raise CommandParseError(f"{what} inválido: {tok!r}") from None


def _ref(tok: str) -> int | None:
    if tok.startswith("#") and tok[1:].isdigit():
        return int(tok[1:])
    return None


def _target(tok: str) -> dict[str, Any]:
    ref = _ref(tok)
    if ref is not None:
        return {"ref": ref}
    raise CommandParseError(f"alvo inválido (use X Y ou #N): {tok!r}")


def parse_line(line: str) -> Command:
    """Parse one planner/agent command line into a Command. Raises CommandParseError."""
    raw = (line or "").strip()
    if not raw:
        raise CommandParseError("linha vazia")
    # Strip markdown bullets/fences the model may add despite instructions.
    cleaned = re.sub(r"^[-*•]\s+", "", raw).strip().strip("`").strip()
    if not cleaned:
        raise CommandParseError("linha vazia")
    try:
        tokens = tokenize(cleaned)
    except CommandParseError:
        raise
    if not tokens:
        raise CommandParseError("linha vazia")
    head = tokens[0].lower()
    head = {
        "double_click": "double",
        "doubleclick": "double",
        "dblclick": "double",
        "right_click": "right",
        "rightclick": "right",
        "key": "press",
        "keys": "press",
        "sleep": "wait",
        "click_on": "click",
        "launch": "open",
        "goto": "open",
        "finish": "done",
    }.get(head, head)
    args: list[str] = tokens[1:]

    def need(n: int) -> None:
        if len(args) < n:
            raise CommandParseError(f"{head}: faltam argumentos")

    if head == "move":
        need(2)
        return Command(head, {"x": _int(args[0], "x"), "y": _int(args[1], "y")}, cleaned)

    if head in ("click", "double", "right"):
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            cmd_args: dict[str, Any] = {"ref": ref}
            rest = args[1:]
        else:
            need(2)
            cmd_args = {"x": _int(args[0], "x"), "y": _int(args[1], "y")}
            rest = args[2:]
        button = "left"
        count = 2 if head == "double" else 1
        for tok in rest:
            low = tok.lower()
            if low in ("left", "right", "middle"):
                if head == "right":
                    button = "right"
                elif head == "click":
                    button = low
            elif re.fullmatch(r"x\d+", low):
                count = max(1, min(4, int(low[1:])))
        if head == "right":
            button = "right"
            count = 1
        kind = "double" if head == "double" else ("right" if head == "right" else "click")
        if kind == "click":
            cmd_args.update({"button": button, "count": count})
        return Command(kind, cmd_args, cleaned)

    if head == "stroke":
        if not 4 <= len(args) <= 2048 or len(args) % 2:
            raise CommandParseError("stroke exige de 2 a 1024 pares X Y")
        points = [(_int(x, "x"), _int(y, "y")) for x, y in zip(args[::2], args[1::2], strict=True)]
        return Command("drag", {
            "x1": points[0][0], "y1": points[0][1], "x2": points[-1][0], "y2": points[-1][1],
            "via": points[1:-1],
        }, cleaned)

    if head == "curve":
        # Start followed by one or more cubic control1, control2, end triples.
        if not 8 <= len(args) <= 2 + 6 * MAX_CURVE_SEGMENTS or (len(args) - 2) % 6:
            raise CommandParseError("curve exige X0 Y0 e de 1 a 64 trios C1X C1Y C2X C2Y X Y")
        points = [(_int(x, "x"), _int(y, "y")) for x, y in zip(args[::2], args[1::2], strict=True)]
        if any(abs(value) > 65535 for point in points for value in point):
            raise CommandParseError("curve: coordenada fora do limite")
        # Reuse drag policy, queue, cancellation and the path-only transport.
        # `via` also lets existing batch guards recognise a continuous path.
        return Command("drag", {
            "x1": points[0][0], "y1": points[0][1], "x2": points[-1][0], "y2": points[-1][1],
            "via": [], "curve": points[1:],
        }, cleaned)

    if head == "drag":
        need(4)
        return Command(
            head,
            {
                "x1": _int(args[0], "x1"),
                "y1": _int(args[1], "y1"),
                "x2": _int(args[2], "x2"),
                "y2": _int(args[3], "y2"),
            },
            cleaned,
        )

    if head == "scroll":
        need(4)
        return Command(
            head,
            {
                "x": _int(args[0], "x"),
                "y": _int(args[1], "y"),
                "dx": max(-30, min(30, _int(args[2], "dx"))),
                "dy": max(-30, min(30, _int(args[3], "dy"))),
            },
            cleaned,
        )

    if head == "type":
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            text = " ".join(args[1:])
        else:
            text = " ".join(args)
        if len(text) > MAX_TYPE_CHARS:
            raise CommandParseError(f"type: texto longo demais ({len(text)} > {MAX_TYPE_CHARS})")
        out_args: dict[str, Any] = {"text": text}
        if ref is not None:
            out_args["ref"] = ref
        return Command(head, out_args, cleaned)

    if head == "press":
        need(1)
        combo = args[0].lower().replace(" ", "")
        if not combo or len(combo) > 40:
            raise CommandParseError("press: combo inválido")
        return Command(head, {"keys": combo}, cleaned)

    if head == "focus":
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            return Command(head, {"ref": ref}, cleaned)
        title = " ".join(args).strip()
        if not title:
            raise CommandParseError("focus: título vazio")
        return Command(head, {"title": title[:120]}, cleaned)

    if head == "open":
        need(1)
        target = " ".join(args).strip()
        if not target or len(target) > 500:
            raise CommandParseError("open: alvo inválido")
        return Command(head, {"target": target}, cleaned)

    if head == "wait":
        need(1)
        ms = max(0, min(30000, _int(args[0].rstrip("ms"), "ms")))
        return Command(head, {"ms": ms}, cleaned)

    if head == "say":
        need(1)
        text = " ".join(args)[:MAX_TEXT_CHARS]
        return Command(head, {"text": text}, cleaned)

    if head == "done":
        return Command(head, {"text": " ".join(args)[:MAX_TEXT_CHARS]}, cleaned)

    if head == "fail":
        return Command(head, {"text": " ".join(args)[:MAX_TEXT_CHARS] or "tarefa falhou"}, cleaned)

    if head == "callout":
        need(2)
        ref = _ref(args[0])
        if ref is not None:
            text = " ".join(args[1:])[:240]
            if not text:
                raise CommandParseError("callout: texto vazio")
            return Command(head, {"ref": ref, "text": text}, cleaned)
        text = " ".join(args[2:])[:240]
        if not text:
            raise CommandParseError("callout: texto vazio")
        return Command(head, {"x": _int(args[0], "x"), "y": _int(args[1], "y"), "text": text}, cleaned)

    if head == "point":
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            label = " ".join(args[1:])[:120]
            return Command(head, {"ref": ref, "label": label}, cleaned)
        need(2)
        label = " ".join(args[2:])[:120]
        return Command(
            head, {"x": _int(args[0], "x"), "y": _int(args[1], "y"), "label": label}, cleaned
        )

    if head == "circle":
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            radius = _int(args[1], "r") if len(args) > 1 else 40
            return Command(head, {"ref": ref, "r": max(8, min(600, radius))}, cleaned)
        need(2)
        radius = _int(args[2], "r") if len(args) > 2 else 40
        return Command(
            head,
            {"x": _int(args[0], "x"), "y": _int(args[1], "y"), "r": max(8, min(600, radius))},
            cleaned,
        )

    if head == "highlight":
        need(1)
        ref = _ref(args[0])
        if ref is not None:
            return Command(head, {"ref": ref}, cleaned)
        need(4)
        return Command(
            head,
            {
                "x": _int(args[0], "x"),
                "y": _int(args[1], "y"),
                "w": max(4, _int(args[2], "w")),
                "h": max(4, _int(args[3], "h")),
            },
            cleaned,
        )

    if head == "clear":
        return Command(head, {}, cleaned)

    raise CommandParseError(f"comando desconhecido: {head!r}")


# ---------------------------------------------------------------------------
# Instant commands (no model call)
# ---------------------------------------------------------------------------


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = re.sub(r"[!?.,;:]+$", "", s)
    return re.sub(r"\s+", " ", s)


_WORD_NUM = {
    "um": 1, "uma": 1, "one": 1, "dois": 2, "duas": 2, "two": 2, "tres": 3, "three": 3,
    "quatro": 4, "four": 4, "cinco": 5, "five": 5, "seis": 6, "six": 6, "sete": 7, "seven": 7,
    "oito": 8, "eight": 8, "nove": 9, "nine": 9, "dez": 10, "ten": 10,
}


class InstantGrammar:
    """Model-free fast path for common voice/typed commands (PT-BR + English)."""

    def __init__(self, repeat_window_s: float = 60.0):
        self.repeat_window_s = repeat_window_s
        self._last_scroll: dict[str, Any] | None = None
        self._last_scroll_at = 0.0

    def _scroll(self, pointer: tuple[int, int], dx: int, dy: int, now: float) -> list[Command]:
        x, y = pointer
        self._last_scroll = {"x": x, "y": y, "dx": dx, "dy": dy}
        self._last_scroll_at = now
        return [Command("scroll", {"x": x, "y": y, "dx": dx, "dy": dy}, f"scroll {x} {y} {dx} {dy}")]

    def match(
        self,
        text: str,
        pointer: tuple[int, int] | None = None,
        screen_size: tuple[int, int] | None = None,
        now: float | None = None,
    ) -> list[Command] | None:
        """Return commands for an instant match, or None to hand off to the planner model."""
        now = time.time() if now is None else now
        raw = (text or "").strip()
        s = _norm(raw)
        if not s:
            return None
        if pointer is None and screen_size is not None:
            pointer = (screen_size[0] // 2, screen_size[1] // 2)

        # Repeat last scroll.
        if s in ("de novo", "denovo", "again", "repete", "repetir", "repita", "mais uma vez"):
            if self._last_scroll and now - self._last_scroll_at <= self.repeat_window_s:
                sc = self._last_scroll
                return [Command("scroll", dict(sc), f"scroll {sc['x']} {sc['y']} {sc['dx']} {sc['dy']}")]
            return None
        if s in ("um pouco mais", "mais um pouco", "a little more", "a bit more", "scroll a bit more"):
            if self._last_scroll and now - self._last_scroll_at <= self.repeat_window_s:
                sc = self._last_scroll
                dy = sc["dy"] if abs(sc["dy"]) <= 1 else int(sc["dy"] / abs(sc["dy"]))
                dx = sc["dx"] if abs(sc["dx"]) <= 1 else int(sc["dx"] / abs(sc["dx"]))
                return self._scroll((sc["x"], sc["y"]), dx, dy, now)
            return None

        # Scroll.
        m = re.match(r"^(rolar|rola|role|scroll|descer|desce|desca|subir|sobe|suba|pagina|page)\b(.*)$", s)
        if m and not _has_clause(s):
            rest = m.group(2)
            down = any(w in s for w in ("baixo", "down", "desce", "desca", "descendo", "para baixo"))
            up = any(w in s for w in ("cima", "up", "sobe", "suba", "subindo", "para cima"))
            if down == up:  # neither or both
                return None
            if pointer is None:
                return None
            n = None
            num = re.search(r"\b(\d{1,2})\b", rest)
            if num:
                n = int(num.group(1))
            else:
                for w in rest.split():
                    if w in _WORD_NUM:
                        n = _WORD_NUM[w]
                        break
            if "pagina" in s or "page" in s:
                n = n or 1
                notches = max(3, min(15, n * 7))
            elif "pouco" in rest or "pouquinho" in rest or "a bit" in rest or "um pouco" in rest:
                notches = 1
            else:
                notches = n or 3
            notches = max(1, min(20, notches))
            return self._scroll(pointer, 0, notches if down else -notches, now)

        if s in ("proxima aba", "next tab", "aba seguinte"):
            return [Command("press", {"keys": "ctrl+tab"}, raw)]
        if s in ("aba anterior", "previous tab", "prev tab", "voltar aba"):
            return [Command("press", {"keys": "ctrl+shift+tab"}, raw)]
        if s in ("fechar aba", "close tab"):
            return [Command("press", {"keys": "ctrl+w"}, raw)]

        if s in ("aumentar zoom", "aumentar o zoom", "zoom in", "dar zoom", "dar um zoom", "aumenta o zoom", "mais zoom"):
            return [Command("press", {"keys": "ctrl+="}, raw)]
        if s in ("diminuir zoom", "diminuir o zoom", "zoom out", "tirar zoom", "tirar o zoom", "menos zoom", "reduzir zoom", "reduzir o zoom"):
            return [Command("press", {"keys": "ctrl+-"}, raw)]
        if s in ("zoom normal", "reset zoom", "tamanho normal"):
            return [Command("press", {"keys": "ctrl+0"}, raw)]

        m = re.match(r"^(pressionar|pressione|press|apertar|aperte|tecle|teclar)\s+(.+)$", s)
        if m and not _has_clause(s):
            words = [w for w in m.group(2).split() if w]
            words = ["ctrl" if w == "control" else w for w in words]
            combo = "+".join(words)
            if len(words) <= 4 and re.fullmatch(r"[a-z0-9_+\-=]+", combo) and len(combo) <= 40:
                return [Command("press", {"keys": combo}, raw)]

        if s in ("clicar", "click", "clique", "click aqui", "clicar aqui"):
            if pointer is None:
                return None
            return [Command("click", {"x": pointer[0], "y": pointer[1], "button": "left", "count": 1}, raw)]
        if s in ("clicar duas vezes", "duplo clique", "double click", "clicar 2 vezes"):
            if pointer is None:
                return None
            return [Command("double", {"x": pointer[0], "y": pointer[1]}, raw)]
        if s in ("botao direito", "right click", "clicar com o botao direito", "clique direito"):
            if pointer is None:
                return None
            return [Command("right", {"x": pointer[0], "y": pointer[1]}, raw)]

        m = re.match(r"^(digitar|digite|type|escrever|escreva|escreve)\s+(.+)$", s)
        if m:
            # Keep original casing/punctuation from the raw text, not the normalized one.
            raw_m = re.match(
                r"^\s*(digitar|digite|type|escrever|escreva|escreve)\s+(.+)$", raw, flags=re.IGNORECASE | re.DOTALL
            )
            body = (raw_m.group(2) if raw_m else m.group(2)).strip()
            if len(body) >= 2 and body[0] == body[-1] and body[0] in "\"'":
                body = body[1:-1]
            if body and len(body) <= MAX_TYPE_CHARS and not _has_followup_action(s):
                return [Command("type", {"text": body}, raw)]

        m = re.match(r"^(abrir|abra|open|iniciar|inicie|inicia)\s+(.+)$", s)
        if m:
            raw_m = re.match(
                r"^\s*(abrir|abra|open|iniciar|inicie|inicia)\s+(.+)$", raw, flags=re.IGNORECASE | re.DOTALL
            )
            target = (raw_m.group(2) if raw_m else m.group(2)).strip()
            target = target.strip("\"'").rstrip(".!").strip()
            # Only short, single-purpose targets are instant; sentences like
            # "abra o bloco de notas e escreva ..." must go to the planner.
            if (
                target
                and len(target) <= 60
                and len(target.split()) <= 6
                and not _has_clause(s)
                and not re.search(r"\b(escrev|digit|clic|pression|tecl|procur|pesquis|salv|fech|renome|apag|delet|envie|enviar|baix|maximiz|minimiz|esper|aguard)\w*", s)
            ):
                return [Command("open", {"target": target}, raw)]

        return None


_CLAUSE_RE = re.compile(r"(?:^|\s)(e|and|then|depois|entao|tambem|also|mas|but)(?:\s|$)")
_FOLLOWUP_RE = re.compile(r"\b(e|and|depois|then)\s+(abra|abrir|open|clique|click|pressione|press|feche|fechar|salve|salvar|digite|escreva)\b")


def _has_clause(s: str) -> bool:
    return bool(_CLAUSE_RE.search(s)) or "," in s or ";" in s or "?" in s


def _has_followup_action(s: str) -> bool:
    return bool(_FOLLOWUP_RE.search(s))
