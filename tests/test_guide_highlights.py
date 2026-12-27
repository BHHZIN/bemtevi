"""Guide mode: automatic section highlights (annotation-only, model-free heuristics)."""

from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.annotations import clip_rect, merge_overlapping_rects, rect_iou
from bemtevi.core.executor import Executor, guide_highlight_items
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import ElementInfo, Mode, Observation


class RecHUD(NullHUD):
    def __init__(self, answers=None):
        super().__init__(answers=answers)
        self.calls: list[tuple[list[dict], float]] = []

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.calls.append(([dict(i) for i in items], float(ttl_s)))

    def items(self, kind: str) -> list[dict]:
        return [it for items, _ttl in self.calls for it in items if it.get("kind") == kind]


def _env():
    cfg = Config()
    desk = FakeDesktop()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    return desk, hud, ex, obs


def _obs(elements, capture=(0, 0, 1280, 720), image_size=None):
    return Observation(
        created_at=0.0,
        monitor=capture,
        capture=capture,
        image_size=image_size or (capture[2], capture[3]),
        elements=list(elements),
    )


def _rects(items) -> list[tuple[int, int, int, int]]:
    return [(it["l"], it["t"], it["r"], it["b"]) for it in items]


# ---------------------------------------------------------------------------
# executor integration: guide mode annotates, never acts
# ---------------------------------------------------------------------------

def test_guide_mode_emits_highlights_and_zero_input_calls():
    desk, hud, ex, obs = _env()
    _decision, res = ex.execute(parse_line("click #4"), obs, Mode.GUIDE, request="enviar mensagem")
    assert not res.ok and res.denied  # guide refuses acting
    assert desk.calls == []  # no desktop input method was called
    items = hud.items("highlight")
    assert len(items) == 1
    assert _rects(items) == [(1100, 615, 1190, 660)]  # the "Enviar" button
    assert "label" not in items[0]


def test_guide_callout_keeps_callout_and_adds_section_highlights():
    desk, hud, ex, obs = _env()
    _decision, res = ex.execute(parse_line('callout #3 "Aqui você salva"'), obs, Mode.GUIDE)
    assert res.ok and desk.calls == []
    # the explicit callout is still the last annotation; automatic highlights came before it
    assert hud.calls[-1][0][0]["kind"] == "callout"
    highlights = [it for items, _ttl in hud.calls[:-1] for it in items if it.get("kind") == "highlight"]
    assert (1000, 615, 1080, 660) in _rects(highlights)  # "Salvar"


def test_guide_highlights_never_stack_for_the_same_observation_and_request():
    _desk, hud, ex, obs = _env()
    ex.execute(parse_line('say "salvar"'), obs, Mode.GUIDE, request="salvar")
    n = len(hud.calls)
    assert n == 1
    ex.execute(parse_line('say "salvar de novo"'), obs, Mode.GUIDE, request="salvar")
    assert len(hud.calls) == n  # deduped
    ex.execute(parse_line('say "enviar"'), obs, Mode.GUIDE, request="enviar")
    assert len(hud.calls) == n + 1  # a different request may annotate again
    ex.execute(parse_line("clear"), obs, Mode.GUIDE)
    ex.execute(parse_line('say "salvar"'), obs, Mode.GUIDE, request="salvar")
    assert len(hud.calls) == n + 3  # clear + fresh highlight


def test_non_guide_modes_emit_no_automatic_rects():
    for mode in (Mode.REVIEW, Mode.AUTO, Mode.DRY_RUN):
        _desk, hud, ex, obs = _env()
        ex.execute(parse_line('say "salvar"'), obs, mode, request="salvar")
        assert hud.items("highlight") == [], mode
        assert hud.items("rect") == [], mode
    # guide_request attribute is only honoured in guide mode
    _desk, hud, ex, obs = _env()
    ex.guide_request = "salvar"
    ex.execute(parse_line('say "salvar"'), obs, Mode.REVIEW)
    assert hud.items("highlight") == []


def test_guide_highlights_fall_back_to_the_command_target():
    # #N target: the referenced element's own name/role seeds the ranking
    _desk, hud, ex, obs = _env()
    ex.execute(parse_line("click #2"), obs, Mode.GUIDE)
    assert (80, 110, 1200, 600) in _rects(hud.items("highlight"))
    # coordinate target: resolved through the current observation
    _desk, hud, ex, obs = _env()
    ex.execute(parse_line("click 1040 637"), obs, Mode.GUIDE)
    assert (1000, 615, 1080, 660) in _rects(hud.items("highlight"))


# ---------------------------------------------------------------------------
# ranking / geometry heuristics (pure)
# ---------------------------------------------------------------------------

def test_empty_request_or_no_elements_is_a_noop():
    _desk, hud, ex, obs = _env()
    assert guide_highlight_items("", obs) == []
    assert guide_highlight_items("   ", obs) == []
    assert guide_highlight_items("salvar", _obs([])) == []
    assert guide_highlight_items("salvar", None) == []
    hud.calls.clear()
    ex.execute(parse_line("move 1 2"), obs, Mode.GUIDE, request="")
    assert hud.calls == []


def test_cap_at_five_rects():
    elements = [
        ElementInfo(i, "ButtonControl", f"Botão {i}", (10 + i * 20, 10, 60 + i * 20, 50))
        for i in range(1, 11)
    ]
    items = guide_highlight_items("botão", _obs(elements))
    assert len(items) == 5


def test_overlapping_boxes_merge_into_one():
    elements = [
        ElementInfo(1, "ButtonControl", "Salvar", (100, 100, 220, 150)),
        ElementInfo(2, "TextControl", "Salvar texto", (102, 101, 218, 149)),
        ElementInfo(3, "ButtonControl", "Salvar cópia", (600, 300, 700, 340)),
    ]
    items = guide_highlight_items("salvar", _obs(elements))
    # smaller boxes win ties, and the two overlapping "Salvar" boxes are unioned
    assert _rects(items) == [(600, 300, 700, 340), (100, 100, 220, 150)]


def test_tiny_huge_degenerate_and_outside_boxes_are_skipped():
    elements = [
        ElementInfo(1, "ButtonControl", "Salvar micro", (100, 100, 102, 102)),  # tiny
        ElementInfo(2, "ButtonControl", "Salvar tela", (0, 0, 1280, 720)),  # huge
        ElementInfo(3, "ButtonControl", "Salvar vazio", (300, 300, 300, 400)),  # degenerate
        ElementInfo(4, "ButtonControl", "Salvar fora", (2000, 2000, 2100, 2100)),  # outside capture
        ElementInfo(5, "ButtonControl", "Salvar ok", (400, 300, 520, 360)),
    ]
    assert _rects(guide_highlight_items("salvar", _obs(elements))) == [(400, 300, 520, 360)]


def test_boxes_are_clipped_to_the_observation_capture():
    capture = (100, 100, 300, 200)
    elements = [ElementInfo(1, "ButtonControl", "Salvar", (50, 50, 250, 150))]
    assert _rects(guide_highlight_items("salvar", _obs(elements, capture=capture))) == [
        (100, 100, 250, 150)
    ]


def test_role_keywords_rank_but_do_not_flood_the_request():
    obs = FakeDesktop().observe(include_image=False)
    # "botão" alone matches every button; "salvar" narrows it to the best hit
    assert _rects(guide_highlight_items("botão salvar", obs)) == [(1000, 615, 1080, 660)]
    # "texto" matches the EditControl role, but the strong name hit keeps only the editor
    assert _rects(guide_highlight_items("editor de texto", obs)) == [(80, 110, 1200, 600)]
    # accent/case folding
    assert _rects(guide_highlight_items("BOTÃO ENVIAR", obs)) == [(1100, 615, 1190, 660)]


def test_highlight_items_are_plain_rects_without_labels():
    _desk, _hud, _ex, obs = _env()
    for it in guide_highlight_items("salvar enviar editor", obs):
        assert it["kind"] in ("highlight", "rect")
        assert "label" not in it


def test_rect_helpers_iou_clip_and_merge():
    assert rect_iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert rect_iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert clip_rect((0, 0, 10, 10), (5, 5, 20, 20)) == (5, 5, 10, 10)
    assert clip_rect((0, 0, 4, 4), (5, 5, 20, 20)) is None
    assert merge_overlapping_rects([(0, 0, 10, 10), (1, 1, 11, 11), (50, 50, 60, 60)]) == [
        (0, 0, 11, 11),
        (50, 50, 60, 60),
    ]


def test_annotation_layer_accepts_highlight_items(monkeypatch):
    from bemtevi.core import annotations as ann

    made: list[dict] = []
    monkeypatch.setattr(
        ann.AnnotationLayer, "_make_rect", lambda self, it: made.append(dict(it)) or object()
    )

    class _Root:
        def after(self, _ms, _fn):
            return "job"

        def after_cancel(self, _job):
            pass

    layer = ann.AnnotationLayer(_Root(), None)
    layer.show([{"kind": "highlight", "l": 10, "t": 20, "r": 60, "b": 50}], ttl_s=5)
    assert made and made[0]["kind"] == "highlight"
