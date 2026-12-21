from __future__ import annotations

import pytest

from bemtevi.core.grammar import InstantGrammar, parse_line, tokenize
from bemtevi.core.types import Command, CommandParseError, format_command

# ---------------------------------------------------------------------------
# line command language
# ---------------------------------------------------------------------------

def test_parse_click_ref_and_coords():
    c = parse_line("click #12")
    assert c.kind == "click" and c.args["ref"] == 12 and c.args["count"] == 1 and c.args["button"] == "left"
    c = parse_line("click 640 360 right x2")
    assert c.kind == "click" and c.args["x"] == 640 and c.args["y"] == 360 and c.args["button"] == "right" and c.args["count"] == 2
    c = parse_line("click #7 left x9")
    assert c.args["count"] == 4  # clamped


def test_parse_double_right_move_drag():
    assert parse_line("double #3").kind == "double"
    assert parse_line("double 10 20").args == {"x": 10, "y": 20}
    assert parse_line("right #4").kind == "right"
    assert parse_line("right_click 5 6").args == {"x": 5, "y": 6}
    assert parse_line("move 1 2").args == {"x": 1, "y": 2}
    d = parse_line("drag 1 2 30 40")
    assert d.kind == "drag" and d.args == {"x1": 1, "y1": 2, "x2": 30, "y2": 40}


def test_parse_type_variants():
    assert parse_line('type "olá mundo"').args == {"text": "olá mundo"}
    assert parse_line('type "diz \\"oi\\"\\nlinha 2"').args == {"text": 'diz "oi"\nlinha 2'}
    assert parse_line('type #7 "abc def"').args == {"ref": 7, "text": "abc def"}
    assert parse_line("type texto sem aspas").args == {"text": "texto sem aspas"}
    assert parse_line("type #9 oi tudo bem").args == {"ref": 9, "text": "oi tudo bem"}


def test_parse_type_limits():
    with pytest.raises(CommandParseError):
        parse_line("type " + '"' + "a" * 2500 + '"')


def test_parse_scroll_wait_press():
    c = parse_line("scroll 100 200 99 -99")
    assert c.args == {"x": 100, "y": 200, "dx": 30, "dy": -30}
    assert parse_line("wait 500").args == {"ms": 500}
    assert parse_line("wait 250ms").args == {"ms": 250}
    assert parse_line("press ctrl+shift+s").args == {"keys": "ctrl+shift+s"}
    assert parse_line("key alt+tab").args == {"keys": "alt+tab"}


def test_parse_focus_open_say_done_fail():
    assert parse_line("focus #5").args == {"ref": 5}
    assert parse_line('focus "Minha Janela"').args == {"title": "Minha Janela"}
    assert parse_line("open notepad").args == {"target": "notepad"}
    assert parse_line('open "https://example.com/a b"').args == {"target": "https://example.com/a b"}
    assert parse_line('say "olá!"').args == {"text": "olá!"}
    assert parse_line("done").args == {"text": ""}
    assert parse_line("done tudo pronto").args == {"text": "tudo pronto"}
    assert parse_line("fail").args["text"]
    assert parse_line("fail motivo x").args == {"text": "motivo x"}


def test_parse_annotations():
    assert parse_line('point #3 "botão"').args == {"ref": 3, "label": "botão"}
    assert parse_line('point 10 20 "aqui"').args == {"x": 10, "y": 20, "label": "aqui"}
    assert parse_line("circle #4").args == {"ref": 4, "r": 40}
    assert parse_line("circle 10 20 80").args == {"x": 10, "y": 20, "r": 80}
    assert parse_line("highlight #6").args == {"ref": 6}
    assert parse_line("highlight 1 2 30 40").args == {"x": 1, "y": 2, "w": 30, "h": 40}
    assert parse_line("clear").kind == "clear"


def test_parse_errors_and_cleanup():
    for bad in ("", "   ", "fly to the moon", "click", "click #x", "click a b", "scroll 1 2 3", 'type "aberto'):
        with pytest.raises(CommandParseError):
            parse_line(bad)
    c = parse_line("- click #3")
    assert c.kind == "click" and c.args["ref"] == 3
    c = parse_line('`type "ok"`')
    assert c.kind == "type" and c.args["text"] == "ok"


def test_tokenize():
    assert tokenize('say "a b" c') == ["say", "a b", "c"]
    assert tokenize('type "a\\"b"') == ["type", 'a"b']
    assert format_command(Command("click", {"x": 1, "y": 2, "button": "left", "count": 1})).startswith("click 1 2")


# ---------------------------------------------------------------------------
# instant commands (no model)
# ---------------------------------------------------------------------------

def test_instant_scroll_pt_en():
    g = InstantGrammar()
    c = g.match("Rolar para baixo", pointer=(500, 400))[0]
    assert c.kind == "scroll" and c.args == {"x": 500, "y": 400, "dx": 0, "dy": 3}
    c = g.match("scroll up 2", pointer=(10, 20))[0]
    assert c.args["dy"] == -2 and c.args["x"] == 10
    c = g.match("desça 1 página", pointer=(10, 20))[0]
    assert c.args["dy"] == 7
    c = g.match("descer um pouco", pointer=(10, 20))[0]
    assert c.args["dy"] == 1
    # no pointer → uses screen center
    c = g.match("scroll down", pointer=None, screen_size=(1920, 1080))[0]
    assert c.args["x"] == 960 and c.args["y"] == 540


def test_instant_repeat_scroll():
    g = InstantGrammar(repeat_window_s=60)
    assert g.match("de novo", pointer=(1, 2)) is None  # nothing to repeat yet
    g.match("rolar para baixo 2", pointer=(300, 200), now=1000.0)
    c = g.match("de novo", pointer=(999, 999), now=1010.0)[0]
    assert c.args == {"x": 300, "y": 200, "dx": 0, "dy": 2}
    c = g.match("um pouco mais", pointer=(1, 1), now=1020.0)[0]
    assert c.args["dy"] == 1
    assert g.match("de novo", pointer=(1, 1), now=1100.0) is None  # window expired


def test_instant_tabs_zoom_press():
    g = InstantGrammar()
    assert g.match("próxima aba")[0].args == {"keys": "ctrl+tab"}
    assert g.match("aba anterior")[0].args == {"keys": "ctrl+shift+tab"}
    assert g.match("aumentar o zoom")[0].args == {"keys": "ctrl+="}
    assert g.match("zoom out")[0].args == {"keys": "ctrl+-"}
    assert g.match("pressionar ctrl t")[0].args == {"keys": "ctrl+t"}
    assert g.match("pressione control s")[0].args == {"keys": "ctrl+s"}
    assert g.match("Pressionar alt+F4")[0].args == {"keys": "alt+f4"}


def test_instant_pointer_commands():
    g = InstantGrammar()
    assert g.match("clicar", pointer=(100, 200))[0].args == {"x": 100, "y": 200, "button": "left", "count": 1}
    assert g.match("double click", pointer=(5, 6))[0].kind == "double"
    assert g.match("botão direito", pointer=(5, 6))[0].kind == "right"
    assert g.match("clicar") is None  # no pointer, no screen size


def test_instant_type_and_open_preserve_raw_text():
    g = InstantGrammar()
    c = g.match("Digitar Olá, mundo!")[0]
    assert c.kind == "type" and c.args["text"] == "Olá, mundo!"
    c = g.match('type "bem te vi"')[0]
    assert c.args["text"] == "bem te vi"
    c = g.match("abrir calculadora")[0]
    assert c.kind == "open" and c.args["target"] == "calculadora"
    c = g.match("open https://example.com.")[0]
    assert c.args["target"] == "https://example.com"


def test_instant_rejects_full_sentences_for_planner():
    g = InstantGrammar()
    p = (100, 100)
    for text in (
        "Abra o Bloco de Notas e escreva a frase: olá, sou o bemtevi",
        "abrir calculadora e digitar 7 vezes 6",
        "open notepad and type hello",
        "rolar para baixo e depois abrir o bloco de notas",
        "pressionar ctrl t e depois fechar",
        "digitar oi e abra a calculadora",
        "abra a calculadora, por favor",
    ):
        assert g.match(text, pointer=p) is None, text
    # short single-purpose commands still match instantly
    assert g.match("abrir o bloco de notas", pointer=p)[0].kind == "open"
    assert g.match("abrir calculadora", pointer=p)[0].args["target"] == "calculadora"
    assert g.match("rolar para baixo", pointer=p)[0].kind == "scroll"
    assert g.match("pressionar ctrl t", pointer=p)[0].args["keys"] == "ctrl+t"


def test_instant_unknown_returns_none():
    g = InstantGrammar()
    for text in ("faça um resumo deste texto", "", "   ", "qual a previsão do tempo?", "me explique física quântica"):
        assert g.match(text, pointer=(1, 1)) is None
