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


def test_scoped_continuation_is_single_use_and_resets_periodically():
    cache = ObservationDelta(allow_pinned_private=True)
    obs = replace(FakeDesktop().observe(), pinned=True, private=True)
    cache.render(obs, "start", allow_continuation=True)
    for _ in range(4):
        previous = cache.take_continuation()
        assert previous != "start"
        assert cache.take_continuation() == "start"
        response, _ = cache.render(obs, previous, allow_continuation=True)
        assert not response.image
    assert cache.take_continuation() == "start"
    cache.render(obs, "start", allow_continuation=True)
    cache.reset()
    assert cache.take_continuation() == "start"
    cache.render(replace(obs, image=None), "start", allow_continuation=True)
    assert cache.take_continuation() == "start"
    cache.render(obs, "start")
    assert cache.take_continuation() == "start"


def test_verified_metadata_never_renews_proof_or_supplies_an_implicit_token(monkeypatch):
    cache = ObservationDelta(allow_pinned_private=True)
    obs = replace(FakeDesktop().observe(), pinned=True, private=True)
    # Use an exactly representable baseline so the 30-second boundary is deterministic.
    monkeypatch.setattr("bemtevi.core.delta.time.monotonic", lambda: 100.0)
    cache.render(obs, "start", allow_continuation=True)
    original = cache._last.at
    monkeypatch.setattr("bemtevi.core.delta.time.monotonic", lambda: original + 29)
    for since in ("", "start"):
        assert cache.matches_presented_image(obs)
        cache.render(replace(obs, image=None), since, verified_metadata=True)
        assert cache.take_continuation() == "start"
    assert not cache.matches_presented_image(replace(obs, image_size=(1, 1)))
    assert not cache.matches_presented_image(replace(obs, image=b"changed"))
    monkeypatch.setattr("bemtevi.core.delta.time.monotonic", lambda: original + 30)
    assert not cache.matches_presented_image(obs)
    cache.render(obs, "start")
    assert cache.matches_presented_image(obs)
    cache.reset()
    assert not cache.matches_presented_image(obs)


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


def test_exact_pinned_private_window_can_deduplicate_without_reusing_pixels():
    cache = ObservationDelta(allow_pinned_private=True)
    obs = FakeDesktop().observe(private=True)
    obs.pinned = True
    first, full = cache.render(obs, "start")
    assert first.image and " full" in full
    second, text = cache.render(obs, token(full))
    assert second.image is None and "Image unchanged" in text
    assert cache._last.image != obs.image  # only the hash survives the response
    changed = replace(obs, image=obs.image + b"changed")
    result, _ = cache.render(changed, token(text))
    assert result.image == changed.image
    unbound = replace(obs, pinned=False)
    result, summary = cache.render(unbound, "start")
    assert result.image and "snapshot=" not in summary and cache._last is None


def test_compact_continuous_delta_keeps_fresh_timestamp_and_changed_notices():
    cache = ObservationDelta(allow_pinned_private=True)
    old = "Local perception frame 1, age 12 ms (MCP snapshot)."
    new = "Local perception frame 2, age 3 ms (MCP snapshot)."
    obs = replace(FakeDesktop().observe(private=True), pinned=True, notes=["Capabilities.", old])
    _, full = cache.render(obs, "start", compact=True)
    _, update = cache.render(replace(obs, notes=["Capabilities.", new]), token(full), compact=True)
    assert new in update and old not in update and "Capabilities." not in update
    warning = "Blocked by a dialog."
    _, changed = cache.render(replace(obs, notes=["Capabilities.", warning, new]), token(update), compact=True)
    assert new in changed and warning in changed and "Capabilities." in changed
    _, next_read = cache.render(obs, token(changed), compact=True)
    assert "Capabilities." in next_read and warning not in next_read


def test_compact_delta_omits_only_unchanged_geometry_and_notes():
    cache = ObservationDelta(allow_pinned_private=True)
    obs = replace(FakeDesktop().observe(private=True), pinned=True, notes=["Capabilities available."])
    _, full = cache.render(obs, "start", compact=True)
    assert "image:" in full and "Capabilities available." in full

    _, unchanged = cache.render(obs, token(full), compact=True)
    assert "Image geometry unchanged." in unchanged and "image:" not in unchanged
    assert "Notes unchanged." in unchanged and "Capabilities available." not in unchanged
    assert "foreground:" in unchanged and "Image unchanged" in unchanged

    changed = replace(obs, notes=["Capabilities available.", "Dialog opened; wait."])
    _, update = cache.render(changed, token(unchanged), compact=True)
    assert "Capabilities available." in update and "Dialog opened; wait." in update

    _, full = cache.render(changed, "start", compact=True)
    assert "image:" in full and "Dialog opened; wait." in full

    _, legacy = cache.render(changed, token(full))
    assert "image:" in legacy and "Dialog opened; wait." in legacy
