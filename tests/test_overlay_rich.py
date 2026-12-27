from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.annotations import (
    _callout_layout,
    _clamp_to_bounds,
    _pretty_keys,
    anchored_pill_position,
)
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode
from bemtevi.voice.intents import confirm_intent


class RecHUD(NullHUD):
    def __init__(self, *, confirm: bool = False):
        super().__init__(answers=[confirm])
        self.statuses: list[tuple[str, str]] = []
        self.annotations: list[tuple[list[dict], float]] = []
        self.anchors: list[tuple[str, object]] = []

    def status(self, text: str, state: str = "info") -> None:
        self.statuses.append((text, state))

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.annotations.append((items, ttl_s))

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor=None) -> bool:
        self.anchors.append((text, anchor))
        return super().ask_confirm(text, timeout_s, anchor)

    def items(self) -> list[dict]:
        return [it for batch, _ttl in self.annotations for it in batch]

    def kinds(self) -> list[str]:
        return [it.get("kind") for it in self.items()]


def _setup(confirm: bool = False, cfg: Config | None = None):
    cfg = cfg or Config()
    cfg.set("desktop.own_cursor", False)  # these tests exercise the classic foreground lane
    desk = FakeDesktop()
    hud = RecHUD(confirm=confirm)
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    return ex, desk, hud, obs, cfg


def test_anchored_pill_position_places_above_below_and_clamps():
    bounds_left = (-1920, 0, 1920, 1080)
    # Enough room below: pill goes below the anchor, horizontally centered.
    x, y = anchored_pill_position((-1000, 200), bounds_left, 300, 80, gap=18)
    assert (x, y) == (-1150, 218)
    # Near the bottom: pill flips above the anchor and stays inside the LEFT monitor.
    x, y = anchored_pill_position((-1910, 1000), bounds_left, 300, 80, gap=18)
    assert x == -1920 + 6  # clamped at the left edge of the left monitor (not primary!)
    assert y == 1000 - 18 - 80
    # No anchor: top-center of the given monitor.
    x, y = anchored_pill_position(None, bounds_left, 300, 80)
    assert x == -1920 + (1920 - 300) // 2 and y == 18
    # Pill wider than the monitor: pinned to the left margin instead of negative coordinates.
    x, y = anchored_pill_position((-1000, 300), bounds_left, 3000, 80)
    assert x == -1920 + 6


def test_clamp_to_bounds_and_pretty_keys():
    b = (-1920, 0, 1920, 1080)
    assert _clamp_to_bounds(-5000, -50, 100, 40, b) == (-1914, 6)
    assert _clamp_to_bounds(500, 5000, 100, 40, b) == (-106, 1034)
    assert _pretty_keys("ctrl+shift+s") == "Ctrl + Shift + S"
    assert _pretty_keys("enter") == "Enter"
    assert _pretty_keys("alt+f4") == "Alt + F4"
    assert _pretty_keys("win+e") == "Win + E"
    assert _pretty_keys("") == ""


def test_confirm_intent_words():
    for word in ("sim", "pode", "confirmado", "confirmo", "ok", "claro", "positivo", "manda", "aprovado"):
        assert confirm_intent(word) is True, word
    for word in ("nao", "não", "cancela", "cancelar", "esc", "negativo", "recuso", "para", "pare"):
        assert confirm_intent(word) is False, word
    for word in ("talvez", "espera", "", "o que é isso"):
        assert confirm_intent(word) is None, word


def test_executor_click_keeps_target_and_emits_no_automatic_feedback():
    ex, _desk, hud, obs, _cfg = _setup()
    decision, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW)
    assert res.ok and res.detail == "" and decision.verdict.value == "allow"
    # Foreground classic lane: no auto halo/ring/ripple/wave/label annotations at all.
    assert hud.annotations == []
    assert res.target == {
        "kind": "point", "x": 1040, "y": 637, "rect": [1000, 615, 1080, 660], "label": "Salvar", "role": "ButtonControl",
    }
    assert res.to_dict()["target"]["label"] == "Salvar"


def test_dry_run_does_not_emit_overlay_feedback():
    ex, _desk, hud, obs, _cfg = _setup()
    _dec, res = ex.execute(parse_line("click #3"), obs, Mode.DRY_RUN)
    assert res.dry_run and res.ok and hud.annotations == []


def test_executor_type_press_scroll_drag_keep_target_metadata_without_auto_huds():
    ex, _desk, hud, obs, _cfg = _setup()
    _d, r = ex.execute(parse_line('type #2 "olá"'), obs, Mode.REVIEW)
    assert r.ok and r.detail == "3 caracteres"
    assert r.target["label"] == "Editor de texto" and r.target["text"] == "olá"
    assert hud.annotations == []  # no live "digitando" HUD / halo / ring / ripple

    _d, r = ex.execute(parse_line("press ctrl+s"), obs, Mode.REVIEW)
    assert r.ok and r.target["text"] == "ctrl+s"
    assert hud.annotations == []  # no key-cap HUD

    _d, r = ex.execute(parse_line("scroll 640 360 0 3"), obs, Mode.REVIEW)
    assert r.ok and r.target == {"kind": "point", "x": 640, "y": 360, "dx": 0, "dy": 3}
    assert hud.annotations == []  # no scroll HUD

    _d, r = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.REVIEW)
    assert r.ok and r.target["kind"] == "path" and r.target["rect"] == [10, 20, 300, 400]
    assert hud.annotations == []  # no drag trail/ripple


def test_executor_confirm_anchor_and_no_feedback_when_denied():
    ex, _desk, hud, obs, _cfg = _setup(confirm=False)
    _d, res = ex.execute(parse_line("click #4"), obs, Mode.REVIEW)  # Enviar → risk confirmation
    assert res.denied and not res.ok
    assert hud.anchors and hud.anchors[0][1] == (1145, 637)
    assert hud.annotations == []  # nothing is drawn while confirmation is denied
    assert any("confirmação" in text for text, _state in hud.statuses)


def test_executor_say_sets_info_status_and_callout_target():
    ex, _desk, hud, obs, _cfg = _setup()
    _d, res = ex.execute(parse_line('say "olá pessoal"'), obs, Mode.REVIEW)
    assert res.ok and hud.statuses[-1] == ("olá pessoal", "info")
    _d, res = ex.execute(parse_line('callout #2 "Aqui é o editor"'), obs, Mode.REVIEW)
    assert res.ok and res.target["kind"] == "callout" and res.target["tx"] == 640 and res.target["text"] == "Aqui é o editor"
    _d, res = ex.execute(parse_line('point #3 "Salvar"'), obs, Mode.REVIEW)
    assert res.ok and res.target["kind"] == "point" and res.target["x"] == 1040 and res.target["label"] == "Salvar"


def test_callout_layout_still_uses_negative_monitor_bounds():
    bl, bt, above = _callout_layout(-1500, 600, 300, 60, (-1920, 0, 1920, 1080))
    assert above and -1920 <= bl and bl + 300 <= 0 and bt == 510


def test_annotation_layer_renders_explicit_kinds_and_ignores_retired_feedback():
    import tkinter as tk

    from bemtevi.core.annotations import AnnotationLayer

    try:
        root = tk.Tk()
        root.withdraw()
    except Exception:
        return
    layer = AnnotationLayer(root, tk)
    try:
        layer.show(
            [
                {"kind": "halo", "x": 5, "y": 5},
                {"kind": "ripple", "x": 5, "y": 5},
                {"kind": "trail", "x1": 1, "y1": 1, "x2": 9, "y2": 9},
                {"kind": "scroll", "x": 1, "y": 1, "dx": 0, "dy": 1},
                {"kind": "key", "x": 1, "y": 1, "text": "ctrl+s"},
                {"kind": "type", "x": 1, "y": 1, "text": "oi"},
                {"kind": "ring", "x": 1, "y": 1},
            ],
            ttl_s=0.05,
        )
        assert layer.windows == [] and layer.jobs == []
        layer.show(
            [
                {"kind": "point", "x": 20, "y": 20, "label": "P"},
                {"kind": "rect", "l": 10, "t": 10, "r": 60, "b": 40, "label": "R"},
                {"kind": "callout", "tx": 80, "ty": 80, "text": "Olha"},
            ],
            ttl_s=5.0,
        )
        assert len(layer.windows) == 3
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass
