"""Synthetic native Edit controls for decimal selection and readback checks."""

import ctypes
import sys
from types import SimpleNamespace

import pytest

from bemtevi.core import background
from bemtevi.core.uia import TypingBlocked

OWNER, EDIT = 101, 202
WM_GETTEXTLENGTH, WM_GETTEXT, EM_GETSEL, EM_SETSEL = 0x000E, 0x000D, 0x00B0, 0x00B1


class NativeEdit:
    def __init__(self):
        self.value = "678.90"
        self.selection = (0, len(self.value))
        self.style = 0
        self.enabled = True
        self.visible = True
        self.belongs = True
        self.focus = EDIT
        self.class_name = "Edit"
        self.clock = 0.0
        self.messages = []
        self.posts = []
        self.fail_post = None
        self.fail_message = None
        self.display_override = None
        self.after_message = None
        self.after_post = None
        self.element = SimpleNamespace(runtime_id="7.8")
        self.control = SimpleNamespace(
            IsPassword=False, NativeWindowHandle=EDIT, ControlTypeName="EditControl",
            GetRuntimeId=lambda: [7, 8], GetValuePattern=lambda: pytest.fail("replayed into ValuePattern"),
        )

    def sleep(self, seconds):
        self.clock += seconds

    def displayed(self):
        if self.posts and self.display_override is not None:
            return self.display_override
        return self.value

    def post(self, hwnd, msg, wparam=0, lparam=0):
        assert hwnd == EDIT and msg == background.WM_CHAR
        self.posts.append(wparam)
        if len(self.posts) == self.fail_post:
            return False
        start, end = self.selection
        self.value = self.value[:start] + chr(wparam) + self.value[end:]
        self.selection = (start + 1, start + 1)
        if self.after_post is not None:
            self.after_post()
        return True

    def message(self, hwnd, msg, wparam=0, lparam=0, timeout_ms=260):
        assert hwnd == EDIT
        self.messages.append((msg, wparam, timeout_ms))
        if self.fail_message == msg:
            return None
        if msg == WM_GETTEXTLENGTH:
            result = len(self.displayed())
        elif msg == EM_GETSEL:
            result = self.selection[0] | self.selection[1] << 16
        elif msg == EM_SETSEL:
            assert (wparam, lparam) == (0, -1)
            self.selection = (0, len(self.value))
            result = 0
        elif msg == WM_GETTEXT:
            assert self.posts, "read original contents before typing"
            # Model the bounded native text marshalling into the provided buffer.
            text = self.displayed()[:wparam - 1]
            content = ctypes.create_unicode_buffer(text)
            ctypes.memmove(lparam, ctypes.addressof(content), ctypes.sizeof(content))
            result = len(text)
        else:
            pytest.fail(f"unexpected native message {msg}")
        if self.after_message is not None:
            self.after_message(msg)
        return result

    def type(self, text="12.50", *, qualified=False, abort_check=None):
        return background.type_background(
            OWNER, text, self.element if qualified else None, abort_check=abort_check,
        )

    @property
    def posted(self):
        return "".join(map(chr, self.posts))

    @property
    def contents_reads(self):
        return [(size, timeout) for msg, size, timeout in self.messages if msg == WM_GETTEXT]


@pytest.fixture
def native(monkeypatch):
    edit = NativeEdit()
    gui = SimpleNamespace(
        GetClassName=lambda hwnd: edit.class_name,
        GetWindowLong=lambda hwnd, index: edit.style,
        IsWindowEnabled=lambda hwnd: edit.enabled,
        IsWindowVisible=lambda hwnd: edit.visible,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: edit.focus)
    monkeypatch.setattr(background, "_belongs_to", lambda owner, child: owner == OWNER and child == EDIT and edit.belongs)
    monkeypatch.setattr(background, "check_typing_focus", lambda *args: None)
    monkeypatch.setattr(background, "_uia_find", lambda *args: edit.control)
    monkeypatch.setattr(background, "_message_result", edit.message)
    monkeypatch.setattr(background, "_post", edit.post)
    monkeypatch.setattr(background, "time", SimpleNamespace(monotonic=lambda: edit.clock, sleep=edit.sleep))
    return edit


@pytest.mark.parametrize("qualified", [False, True])
@pytest.mark.parametrize("initial", ["678.90", ""])
@pytest.mark.parametrize("text", ["-12.50", "+12,50"])
def test_full_or_empty_native_selection_verifies_exact_decimal(native, qualified, initial, text):
    native.value = initial
    native.selection = (0, len(initial))
    assert native.type(text, qualified=qualified) == (True, "Verified numeric replacement")
    assert native.value == native.posted == text
    assert native.contents_reads == [(len(text) + 2, 90)]
    assert [msg for msg, _, _ in native.messages[:3]] == [WM_GETTEXTLENGTH, EM_GETSEL, WM_GETTEXTLENGTH]


@pytest.mark.parametrize("selection", [(1, 4), (0, 4), (6, 6)])
@pytest.mark.parametrize("qualified", [False, True])
def test_partial_selection_never_reads_existing_contents(native, selection, qualified):
    native.selection = selection
    ok, detail = native.type(qualified=qualified)
    assert ok and "Verified" not in detail
    assert native.posted == "12.50"
    assert native.contents_reads == []


def test_native_select_all_is_verified_without_reading_or_typing(native, monkeypatch):
    from bemtevi.core import act

    # Keep the real shortcut parser, but supply the Windows keyboard mapping
    # even when the synthetic edit control runs on Linux or macOS.
    monkeypatch.setattr(act, "user32", SimpleNamespace(VkKeyScanW=lambda code: ord("A") if code == ord("a") else -1))
    native.selection = (2, 4)
    assert background.press_background(OWNER, "ctrl+a") == (True, "Verified native edit selection")
    assert native.selection == (0, len(native.value))
    assert not native.posts and not native.contents_reads
    assert native.type() == (True, "Verified numeric replacement")


@pytest.mark.parametrize("unexpected", ["1250", "12.5", "12,50", "92.50", "12.500"])
@pytest.mark.parametrize("qualified", [False, True])
def test_changed_decimal_normalization_is_terminal_and_never_replayed(native, unexpected, qualified):
    native.display_override = unexpected
    with pytest.raises(RuntimeError, match="Numeric input did not match") as failure:
        native.type(qualified=qualified)
    assert unexpected not in str(failure.value) and "12.50" not in str(failure.value)
    assert native.posted == "12.50"
    if len(unexpected) != len("12.50"):
        assert not native.contents_reads
    else:
        assert native.contents_reads and all(size == len("12.50") + 2 for size, _ in native.contents_reads)


def test_selection_length_race_removes_readback_authority(native):
    def selection_race(msg):
        if msg == EM_GETSEL:
            native.value += "9"

    native.after_message = selection_race
    ok, detail = native.type(qualified=True)
    assert ok and "Verified" not in detail
    assert native.posted == "12.50" and not native.contents_reads


@pytest.mark.parametrize("qualified", [False, True])
def test_password_style_blocks_before_metadata_or_dispatch(native, qualified):
    native.style = 0x20
    with pytest.raises(TypingBlocked) as failure:
        native.type(qualified=qualified)
    assert failure.value.password
    assert not native.messages and not native.posts


def test_uia_password_blocks_before_any_native_read(native):
    native.control.IsPassword = True
    with pytest.raises(TypingBlocked):
        native.type(qualified=True)
    assert not native.posts and not native.messages


@pytest.mark.parametrize("trigger", [WM_GETTEXTLENGTH, EM_GETSEL])
def test_password_flip_during_selection_prevents_further_messages(native, trigger):
    def protect(msg):
        if msg == trigger:
            native.style = 0x20

    native.after_message = protect
    with pytest.raises(TypingBlocked) as failure:
        native.type(qualified=True)
    assert failure.value.password
    assert native.messages[-1][0] == trigger
    assert not native.posts and not native.contents_reads


def test_password_flip_during_character_dispatch_stops_remaining_units(native):
    native.after_post = lambda: setattr(native, "style", 0x20)
    with pytest.raises(TypingBlocked):
        native.type(qualified=True)
    assert native.posted == "1" and not native.contents_reads


def test_native_password_flip_during_readback_cannot_verify(native):
    def protect(msg):
        if msg == WM_GETTEXT:
            native.style = 0x20

    native.after_message = protect
    with pytest.raises(TypingBlocked) as failure:
        native.type(qualified=True)
    assert failure.value.password
    assert native.posted == "12.50" and len(native.contents_reads) == 1


@pytest.mark.parametrize("qualified", [False, True])
@pytest.mark.parametrize("after_chars", [1, 5])
def test_cancellation_during_typing_or_before_readback_never_replays(native, qualified, after_chars):
    with pytest.raises(InterruptedError):
        native.type(qualified=qualified, abort_check=lambda: len(native.posts) >= after_chars)
    assert native.posted == "12.50"[:after_chars]
    assert not native.contents_reads


@pytest.mark.parametrize("qualified", [False, True])
@pytest.mark.parametrize(("failed_post", "message"), [(1, "Numeric replacement dispatch failed"), (3, "WM_CHAR")])
def test_dispatch_failure_stops_even_when_valuepattern_is_available(native, qualified, failed_post, message):
    native.fail_post = failed_post
    with pytest.raises(RuntimeError, match=message):
        native.type(qualified=qualified)
    assert native.posted == "12.50"[:failed_post] and not native.contents_reads


@pytest.mark.parametrize("qualified", [False, True])
def test_readback_message_timeout_never_replays_text(native, qualified):
    native.fail_message = WM_GETTEXT
    with pytest.raises(RuntimeError, match="Numeric input did not match"):
        native.type(qualified=qualified)
    assert native.posted == "12.50" and len(native.contents_reads) == 1


def test_focus_loss_before_readback_prevents_content_access(native):
    def move_focus():
        if len(native.posts) == len("12.50"):
            native.focus = 303

    native.after_post = move_focus
    with pytest.raises(TypingBlocked) as failure:
        native.type()
    assert not failure.value.password
    assert native.posted == "12.50" and not native.contents_reads

@pytest.mark.parametrize("failed_message", [WM_GETTEXTLENGTH, EM_GETSEL])
def test_unavailable_selection_metadata_never_authorizes_contents_read(native, failed_message):
    native.fail_message = failed_message
    ok, detail = native.type(qualified=True)
    assert ok and "Verified" not in detail
    assert native.posted == "12.50" and not native.contents_reads


@pytest.mark.parametrize("text", ["abc", "9" * 49])
def test_noncomparable_text_does_not_perform_native_readback(native, text):
    ok, detail = native.type(text, qualified=True)
    assert ok and "Verified" not in detail
    assert native.posted == text and not native.messages


def test_delayed_update_is_observed_without_a_second_delivery(native):
    native.display_override = "9"

    def settled(msg):
        if native.posts and msg == WM_GETTEXTLENGTH:
            native.display_override = None

    native.after_message = settled
    assert native.type() == (True, "Verified numeric replacement")
    assert native.posted == "12.50"
    assert len(native.contents_reads) == 1


@pytest.mark.parametrize("failure", ["first_post", "mismatch"])
def test_executor_cannot_fallback_to_foreground_after_decimal_failure(native, monkeypatch, failure):
    from bemtevi.config import Config
    from bemtevi.core.executor import Executor
    from bemtevi.core.fake import FakeDesktop
    from bemtevi.core.grammar import parse_line
    from bemtevi.core.hooks import NullMonitor
    from bemtevi.core.overlay import NullHUD
    from bemtevi.core.policy import PolicyEngine
    from bemtevi.core.types import Mode

    if failure == "first_post":
        native.fail_post = 1
        expected = "Numeric replacement dispatch failed"
    else:
        native.display_override = "12,50"
        expected = "Numeric input did not match"
    cfg = Config()
    cfg.set("desktop.background", True)
    cfg.set("desktop.background_fallback", True)
    desk = FakeDesktop()

    def type_background(hwnd, text, element=None, abort_check=None):
        return native.type(text, qualified=element is not None, abort_check=abort_check)

    monkeypatch.setattr(desk, "type_background", type_background)
    monkeypatch.setattr(desk, "type_text", lambda *args, **kwargs: pytest.fail("foreground fallback after decimal failure"))
    executor = Executor(desk, PolicyEngine(cfg), cfg, NullHUD(), NullMonitor())
    _, result = executor.execute(parse_line('type "12.50"'), desk.observe(include_image=False), Mode.REVIEW, background=True)
    assert not result.ok and expected in result.detail
    assert native.posted == ("1" if failure == "first_post" else "12.50")

@pytest.mark.parametrize("qualified", [False, True])
@pytest.mark.parametrize("selection_metadata_failed", [False, True])
def test_partial_or_unverified_decimal_dispatch_failure_never_reads_or_falls_back(native, qualified, selection_metadata_failed):
    native.selection = (1, 4)
    if selection_metadata_failed:
        native.fail_message = EM_GETSEL
    native.fail_post = 1
    with pytest.raises(RuntimeError, match="Numeric replacement dispatch failed"):
        native.type(qualified=qualified)
    assert native.posted == "1" and not native.contents_reads
