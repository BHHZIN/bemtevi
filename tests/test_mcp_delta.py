import asyncio
import re
from dataclasses import replace

import pytest

from bemtevi.config import Config
from bemtevi.core.delta import ObservationDelta
from bemtevi.core.fake import FakeDesktop
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def token(summary):
    return re.search(r"snapshot=([0-9a-f]{32})", summary).group(1)


def test_only_exactly_identical_images_and_elements_are_omitted():
    cache = ObservationDelta()
    obs = FakeDesktop().observe()
    first, full = cache.render(obs, "start")
    assert first.image and " full" in full
    second, diff = cache.render(obs, token(full))
    assert not second.image and not second.elements and "Image unchanged" in diff
    assert obs.image and len(obs.elements) == 6
    changed = replace(obs, image=obs.image + b"!", elements=obs.elements[:-1])
    changed.elements[1] = replace(changed.elements[1], focused=False)
    third, update = cache.render(changed, token(diff))
    assert third.image == changed.image and [e.id for e in third.elements] == [2]
    assert "Removed: #6" in update and "#2 Edit" in update
    assert "Salvar" not in update
    assert "Editor de texto" not in repr(cache._last) and "Bloco" not in repr(cache._last)


@pytest.mark.parametrize("reason", ["window", "monitor", "geometry", "miss", "rebind", "expiry", "private", "full"])
def test_context_changes_invalidate_delta(reason, monkeypatch):
    cache = ObservationDelta()
    obs = FakeDesktop().observe()
    _, full = cache.render(obs, "start")
    since = token(full)
    if reason == "window":
        obs.foreground.hwnd += 1
    elif reason == "monitor":
        obs.monitor = (-1280, 0, 1280, 720)
    elif reason == "geometry":
        obs.image_size = (640, 360)
    elif reason == "miss":
        since = "another-client"
    elif reason == "expiry":
        expired = cache._last.at + 31
        monkeypatch.setattr("bemtevi.core.delta.time.monotonic", lambda: expired)
    elif reason in ("private", "full"):
        private = replace(obs, private=reason == "private")
        public, text = cache.render(private, since if private.private else "")
        assert public is private and "snapshot=" not in text and cache._last is None
    response, summary = cache.render(obs, since, rebind=reason == "rebind")
    assert response is obs and " full" in summary


def test_delta_never_reuses_old_references_for_execution():
    desktop = FakeDesktop()
    rt = Runtime(Config(), desktop=desktop, headless=True, no_hooks=True, fake=True)
    server = build_server(rt)

    async def flow():
        first = await server.call_tool("bemtevi_observe", {"since": "start"})
        assert any(c.type == "image" for c in first.content)
        since = token(first.content[0].text)
        desktop._elements[1].password = True
        result = await server.call_tool("bemtevi_act", {"since": since, "commands": 'type #2 "private value"'})
        assert len(result.content) == 1
        text = result.content[0].text
        assert "DENIED" in text and "private value" not in text and "Image unchanged" in text
        assert "#2 Edit" in text and "PASSWORD" in text and not desktop.text
        fresh = await server.call_tool("bemtevi_observe", {})
        assert any(c.type == "image" for c in fresh.content)
        assert "snapshot=" not in fresh.content[0].text

    asyncio.run(flow())


def test_private_summary_does_not_expose_other_window_titles():
    obs = FakeDesktop().observe(private=True)
    human = replace(obs.foreground, title="private customer", hwnd=202)
    obs.pinned, obs.human_foreground = True, human
    obs.windows.append(human)
    obs.elements[4].name = "private field"
    text = obs.text_summary()
    assert "private customer" not in text and "private field" not in text
    assert "PASSWORD" in text and "Bloco de Notas" in text
