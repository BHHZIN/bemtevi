from __future__ import annotations

import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from bemtevi.config import Config, data_dir
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.send_guard import SendGuard, identify_send
from bemtevi.core.types import ElementInfo, Mode, Verdict


def chat():
    desk = FakeDesktop()
    desk.windows[0].title = "WhatsApp — conversa sintética"
    desk.windows[0].process = "WhatsApp.exe"
    desk._elements[1].name = "Mensagem"
    desk._elements.append(ElementInfo(10, "TextControl", "destinatário sintético A", (85, 45, 500, 80), automation_id="chatHeader"))
    return desk


def executor(desk, hud=None):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    return Executor(desk, PolicyEngine(cfg), cfg, hud or NullHUD())


def run(ex, line, mode=Mode.AUTO):
    return ex.execute(parse_line(line), ex.desktop.observe(include_image=False), mode)


def test_message_requires_confirmation_and_repeated_other_route_is_denied():
    desk = chat()
    hud = NullHUD(answers=[True, True])
    ex = executor(desk, hud)
    assert run(ex, 'type "mensagem sintética privada"')[1].ok
    assert run(ex, "click #4")[1].ok
    assert "destinatário sintético A" in hud.confirmations[0]
    # Each executor instance uses the same durable history, including cross-tool shortcuts.
    another = executor(desk, hud)
    assert run(another, "press enter")[1].denied
    assert run(another, "click 1145 637")[1].denied
    assert desk.calls.count(("sent", "mensagem sintética privada")) == 1
    assert len(hud.confirmations) == 1
    ledger = (data_dir() / "send-attempts.sqlite3").read_bytes()
    assert b"WhatsApp" not in ledger and "destinatário sintético A".encode() not in ledger
    assert "mensagem sintética privada".encode() not in ledger


def test_target_change_during_confirmation_blocks_dispatch():
    desk = chat()

    def switch(_):
        desk._elements[-1].name = "destinatário sintético B"
        return True

    ex = executor(desk, NullHUD(on_confirm=switch))
    assert run(ex, "click 1145 637")[1].denied
    assert desk.calls == []
    hud = NullHUD(answers=[True])
    assert run(executor(desk, hud), "click #4")[1].ok
    assert "destinatário sintético B" in hud.confirmations[0]


def test_same_recipient_in_a_second_window_and_changed_unread_counter():
    first, second = chat(), chat()
    second.windows[0].hwnd += 30
    second.foreground_hwnd = second.windows[0].hwnd
    second.windows[0].title = "(2) " + second.windows[0].title
    guard = SendGuard()

    def target(desk):
        return identify_send(parse_line("click #4"), desk.observe(include_image=False))

    assert target(first) != target(second)
    token, _ = guard.reserve(target(first), "olá")
    assert token
    guard.finish(token)
    assert guard.reserve(target(second), "olá") == (None, False)
    second._elements[-1].name = "contato B"
    assert guard.reserve(target(second), "olá")[0]


def test_denied_confirmation_does_not_authorize_next_attempt():
    desk = chat()
    assert run(executor(desk), "click #4", Mode.REVIEW)[1].denied
    assert run(executor(desk, NullHUD(answers=[True])), "click #4")[1].denied
    assert run(executor(desk, NullHUD(answers=[True])), "press ctrl+enter")[1].denied
    assert desk.calls == []


def test_background_failure_never_replays_via_foreground():
    desk = chat()
    # Simulate a timeout after the remote end might have acted.
    calls = []
    desk.click_background = lambda *a, **kw: (calls.append((a, kw)) or False, "timeout")
    ex = executor(desk, NullHUD(answers=[True, True]))
    ex.config.set("desktop.background_fallback", True)
    obs = desk.observe(include_image=False)
    result = ex.execute(parse_line("click #4"), obs, Mode.AUTO, background=True)[1]
    assert not result.ok and len(calls) == 1 and desk.calls == []
    assert run(ex, "click #4")[1].denied


def test_ledger_reservations_are_atomic_for_concurrent_processes_and_threads():
    desk = chat()
    target = identify_send(parse_line("click #4"), desk.observe(include_image=False))
    assert target is not None
    barrier = threading.Barrier(2)

    def reserve():
        barrier.wait(timeout=5)
        return SendGuard().reserve(target, "mensagem sintética")

    with ThreadPoolExecutor(2) as pool:
        left, right = pool.submit(reserve), pool.submit(reserve)
        reservations = (left.result(timeout=5), right.result(timeout=5))
    assert sum(token is not None for token, _ in reservations) == 1
    script = '''
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.send_guard import SendGuard, identify_send
from bemtevi.core.types import ElementInfo
desk = FakeDesktop()
desk.windows[0].title = "WhatsApp — conversa sintética"
desk.windows[0].process = "WhatsApp.exe"
desk._elements[1].name = "Mensagem"
desk._elements.append(ElementInfo(10, "TextControl", "destinatário sintético A", (85, 45, 500, 80), automation_id="chatHeader"))
target = identify_send(parse_line("press enter"), desk.observe(include_image=False))
assert SendGuard().reserve(target, "mensagem sintética") == (None, False)
'''
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=10)


def test_document_enter_and_search_are_ordinary_actions():
    desk = chat()
    desk.windows[0].title = "Slack notes - LibreOffice Writer"
    desk.windows[0].process = "soffice.bin"
    desk.windows[0].class_name = "SALFRAME"
    ex = executor(desk)
    assert run(ex, 'type "texto longo para documento normal de teste"')[1].ok
    assert run(ex, "press enter")[1].ok
    desk.windows[0].title = "WhatsApp"
    desk.windows[0].process = "WhatsApp.exe"
    desk.windows[0].class_name = "FakeWindow"
    desk._elements[1].name = "Pesquisar mensagens"
    desk.focused_id = 2
    assert run(ex, "press enter")[0].verdict == Verdict.ALLOW
    assert not (data_dir() / "send-attempts.sqlite3").exists()


def test_multiple_clicks_never_dispatch_send():
    desk = chat()
    ex = executor(desk, NullHUD(answers=[True]))
    assert run(ex, "click #4 x2")[1].denied
    assert run(ex, "double #4")[1].denied
    assert not desk.calls


def test_dry_run_and_guide_do_not_reserve():
    desk = chat()
    ex = executor(desk)
    for mode in (Mode.DRY_RUN, Mode.GUIDE):
        run(ex, "click #4", mode)
    assert not desk.calls
    assert not (data_dir() / "send-attempts.sqlite3").exists()


def test_newline_send_does_not_carry_old_draft_into_a_retry():
    desk = chat()
    hud = NullHUD(answers=[True, True])
    ex = executor(desk, hud)
    line = 'type "mensagem sintética\\n"'
    assert run(ex, line)[1].ok
    assert run(ex, line)[1].denied
    assert len(hud.confirmations) == 1


def test_distinct_new_draft_still_requires_new_confirmation():
    desk = chat()
    hud = NullHUD(answers=[True, True])
    ex = executor(desk, hud)
    assert run(ex, 'type "primeira mensagem"')[1].ok
    assert run(ex, "click #4")[1].ok
    assert run(ex, 'type "segunda mensagem"')[1].ok
    assert run(ex, "click #4")[1].ok
    assert len(hud.confirmations) == 2
