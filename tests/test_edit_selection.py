"""Foreground-free selection inside the exact native edit target."""
import sys
from types import SimpleNamespace

import pytest

from bemtevi.core import background


@pytest.fixture()
def native_edit(monkeypatch):
    cfg = SimpleNamespace(visible=True, enabled=True, protected=False, current=23, cls="Edit",
                          replies={0xE: 7, 0xB1: 0, 0xB0: 7 << 16}, messages=[], checked=[], stop=False)
    gui = SimpleNamespace(
        GetClassName=lambda h: cfg.cls,
        IsWindowEnabled=lambda h: cfg.enabled,
        IsWindowVisible=lambda h: cfg.visible,
        GetWindowLong=lambda h, attr: 0x20 if cfg.protected else 0,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda owner: cfg.current)
    monkeypatch.setattr(background, "_belongs_to", lambda owner, child: owner == 12 and child == 23)
    monkeypatch.setattr(background, "check_typing_focus", lambda owner, child: cfg.checked.append((owner, child)))

    def result(h, msg, wparam=0, lparam=0, timeout_ms=260):
        cfg.messages.append((h, msg, wparam, lparam))
        if getattr(cfg, "switch", False) and msg == 0xB1:
            cfg.current = 24
        return cfg.replies[msg]

    monkeypatch.setattr(background, "_message_result", result)
    monkeypatch.setattr(background, "_post", lambda *a: pytest.fail("must not repeat selection by posting keys"))
    return cfg


@pytest.mark.parametrize("length", [0, 1, 7, 65535])
def test_select_all_reads_only_length_and_selection_bounds(native_edit, length):
    c = native_edit
    c.replies[0xE] = length
    c.replies[0xB0] = length << 16
    assert background._select_all_edit(12, 23)[0] is True
    assert c.checked == [(12, 23)]
    assert c.messages == [(23, 0xE, 0, 0), (23, 0xB1, 0, -1), (23, 0xB0, 0, 0), (23, 0xE, 0, 0)]


@pytest.mark.parametrize("event", ["hidden", "disabled", "password", "switched", "cancelled", "overlong",
                                    "unconfirmed", "hung", "wrong_start", "wrong_end", "changed_after_select"])
def test_selection_must_be_verified_before_batch_can_continue(native_edit, event):
    c = native_edit
    if event == "hidden":
        c.visible = False
    elif event == "disabled":
        c.enabled = False
    elif event == "password":
        c.protected = True
    elif event == "switched":
        c.current = 24
    elif event == "cancelled":
        c.stop = True
    elif event == "overlong":
        c.replies[0xE] = 65536
    elif event == "unconfirmed":
        c.replies[0xB0] = None
    elif event == "hung":
        c.replies[0xB1] = None
    elif event == "wrong_start":
        c.replies[0xB0] |= 1
    elif event == "wrong_end":
        c.replies[0xB0] = 5 << 16
    else:
        c.switch = True
    assert background._select_all_edit(12, 23, lambda: c.stop)[0] is False
    assert sum(msg == 0xB1 for _, msg, _, _ in c.messages) <= 1
    if event in {"hidden", "disabled", "password", "switched", "cancelled"}:
        assert not c.messages


def test_other_controls_keep_ordinary_shortcuts(native_edit):
    native_edit.cls = "Chrome_WidgetWin_1"
    assert background._select_all_edit(12, 23) is None
    assert not native_edit.messages


def test_ctrl_a_dispatch(native_edit, monkeypatch):
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    from bemtevi.core import act

    monkeypatch.setattr(act, "parse_key_combo", lambda value: ["ctrl", "a"])
    assert background.press_background(12, "ctrl+a")[0] is True
    assert len(native_edit.messages) == 4
