import json

import pytest

from bemtevi.config import Config
from bemtevi.core.batches import parse_batch
from bemtevi.core.grammar import MAX_TYPE_CHARS
from bemtevi.core.policy import PolicyContext, PolicyEngine
from bemtevi.core.safe_html import validate_html
from bemtevi.core.types import CommandParseError, Mode, Verdict


def test_passive_document_json_escapes_preserved_in_batch():
    page = (
        '<!DOCTYPE html><HTML><head><title>R&amp;D</title></head>\r\n'
        '<body><h2>"Água" &amp; ar 🐦</h2><ul><li>C:\\tmp</li>'
        "<li>d'água &lt; 5%</li></ul></body></HTML>"
    )
    commands = parse_batch(["click 80 90", "type_html " + json.dumps(page), "keys 2 left"])
    assert [cmd.kind for cmd in commands] == ["click", "type", "press", "press"]
    assert commands[1].args == {"text": page}
    assert page not in commands[1].raw


def test_literal_lines_are_one_ordinary_action_subject_to_policy():
    commands = parse_batch(['type_html "<p>  ', "press enter", "", '  </p>"', "press down"])
    typed, arrow = commands
    assert typed.args == {"text": "<p>  \npress enter\n\n  </p>"}
    assert arrow.args["keys"] == "down"
    policy = PolicyEngine(Config())
    assert policy.evaluate(typed, PolicyContext(mode=Mode.REVIEW)).verdict == Verdict.CONFIRM
    assert policy.evaluate(typed, PolicyContext(mode=Mode.GUIDE)).verdict == Verdict.DENY


@pytest.mark.parametrize("value", [
    '<p>x</p>', '"<p>unfinished</p>', '"<p>a</p>" press enter', '"<p>"x"</p>"',
    r'"<p>\q</p>"', r'"<p>\u0000</p>"', r'"<p>\t</p>"', r'"<p>\ud800</p>"',
    r'"\u003cscript>alert(1)</script>"', '"<p onclick=foo>text</p>"',
    '"<img src=x>"', '"<svg></svg>"', '"<p><b></p></b>"', '"<p>"', '"</p>"',
    '"<!DOCTYPE html>"', '"<p><!--</p>"', '"<p><style></style></p>"',
    '"<p><ScRiPt></sCrIpT></p>"', '"<p>foo<</p>"', '"<p>ok</p><"',
])
def test_bad_markup_rejects_whole_batch_without_echoing_payload(value):
    with pytest.raises(CommandParseError, match="linha 2") as error:
        parse_batch(["click 80 90", "type_html " + value])
    assert value not in str(error.value)


def test_bounded_source_and_output():
    page = "<p>" + "a" * (MAX_TYPE_CHARS - 7) + "</p>"
    assert validate_html(page) == page
    with pytest.raises(CommandParseError):
        validate_html(page + "x")
    with pytest.raises(CommandParseError):
        validate_html("<p>" + "\n" * 128 + "</p>")
    with pytest.raises(CommandParseError):
        parse_batch(['type_html "' + "a" * 25000])
    with pytest.raises(CommandParseError):
        parse_batch(["keys 24 up", 'type_html "<p>ok</p>"'])
