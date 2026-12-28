"""Regression checks for the local studios' nonblocking UI paths."""

from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageTk

from bemtevi import agents_ui, trace_ui
from bemtevi.console import ConsoleApp


def test_agent_table_updates_only_changed_rows():
    tree = Mock()
    tree.get_children.return_value = ("a", "b")
    tree.item.side_effect = lambda iid, key: {"a": ("Codex", "Running"), "b": ("Hermes", "Queued")}[iid]
    unchanged = {"a": ("Codex", "Running"), "b": ("Hermes", "Queued")}
    agents_ui._sync_rows(tree, unchanged)
    tree.insert.assert_not_called()
    tree.delete.assert_not_called()
    tree.move.assert_not_called()
    tree.selection_set.assert_not_called()
    tree.focus.assert_not_called()
    tree.item.reset_mock()
    tree.item.side_effect = None
    tree.item.return_value = ("Codex", "Running")
    agents_ui._sync_rows(tree, {"a": ("Codex", "Done")})
    tree.delete.assert_called_once_with("b")
    tree.item.assert_called_with("a", values=("Codex", "Done"))
    tree.selection_set.assert_not_called()


def test_manual_agent_refresh_during_poll_gets_one_new_read(monkeypatch):
    studio = agents_ui.AgentsStudio.__new__(agents_ui.AgentsStudio)
    studio.closed = False
    studio.timer = None
    studio.window = Mock()
    studio.tab = "demonstrations"
    studio.indicator_window = None
    studio._record_status = Mock()
    studio._controls = Mock()
    studio._show_agents = Mock()
    studio._list_agents = Mock()
    studio.agent_status = Mock()
    studio.manual_refresh = studio.refresh_again = False
    previous, fresh = Future(), Future()
    studio.jobs = {"agents": (previous, studio._show_agents, studio.agent_status)}
    work = Mock(return_value=fresh)
    monkeypatch.setattr(agents_ui, "_worker", work)
    studio.refresh_agents()
    assert studio.refresh_again
    work.assert_not_called()
    previous.set_result(["old"])
    studio._tick()
    work.assert_called_once_with(studio._list_agents)
    assert not studio.refresh_again and studio.jobs["agents"][0] is fresh
    fresh.set_result(["new"])
    studio._tick()
    assert studio._show_agents.call_args.args == (["new"],)
    assert not studio.jobs and not studio.manual_refresh


def test_trace_drops_stale_preview_and_only_runs_one_worker(monkeypatch):
    studio = trace_ui.TraceStudio.__new__(trace_ui.TraceStudio)
    studio.closed = False
    studio.window = Mock()
    studio.canvases = [Mock(), Mock()]
    studio.canvas_items = [(1, 2), (1, 2)]
    studio._extent = Mock(return_value=(600, 400))
    studio._layout_pictures = Mock()
    studio._schedule_paint = Mock()
    studio.previews = [object(), object()]
    studio.photos = []
    studio.tile = 10
    studio.center = (.5, .5)
    studio.zoom = 2
    studio.render_job = studio.rendered_key = studio.render_timer = studio.resize_timer = None
    old, new = Future(), Future()
    worker = Mock(side_effect=[old, new])
    monkeypatch.setattr(trace_ui, "_worker", worker)
    tk_photo = Mock(side_effect=lambda image, **_: image)
    monkeypatch.setattr(ImageTk, "PhotoImage", tk_photo)

    studio._paint()
    studio.center = (.4, .5)
    studio._paint()
    worker.assert_called_once()
    old.set_result(("old-left", "old-right"))
    studio._poll_render()
    tk_photo.assert_not_called()
    assert studio.render_job is None and studio.rendered_key is None
    studio._schedule_paint.assert_called_once()

    studio._paint()
    new.set_result(("fresh-left", "fresh-right"))
    studio._poll_render()
    assert studio.photos == ["fresh-left", "fresh-right"]
    assert studio.rendered_key == studio._render_key()


def test_cached_trace_mat_is_not_mutated_by_preview():
    trace_ui._mat.cache_clear()
    image = Image.new("RGBA", (32, 32), "red")
    trace_ui._preview(image, 96, 96, 8)
    preview = trace_ui._preview(Image.new("RGBA", (32, 32)), 96, 96, 8)
    assert preview.getpixel((0, 0)) != (255, 0, 0)
    assert trace_ui._mat.cache_info().hits == 1


def test_console_refresh_keeps_latest_selection_without_waiting(monkeypatch):
    app = ConsoleApp.__new__(ConsoleApp)
    app._closed = False
    app.window = app.root = Mock()
    app._history_future = app._history_timer = app._pending_select_id = None
    app.refresh_btn = app.empty_action = Mock()
    app.runs = [{"id": "existing"}]
    app.base_dir = None
    app._apply_search = Mock()
    app._thumbnail_epoch = 0
    app._thumbnail_cache = {}
    job = Future()
    background = Mock(return_value=job)
    monkeypatch.setattr("bemtevi.console._background", background)
    app.refresh("first")
    app.refresh("latest")
    background.assert_called_once()
    assert app._history_future is job
    app._apply_search.assert_not_called()
    app._history_ready()
    app._apply_search.assert_not_called()
    job.set_result([{"id": "latest"}])
    app._history_ready()
    assert app.runs == [{"id": "latest"}]
    app._apply_search.assert_called_once_with(select_id="latest")
    assert app._thumbnail_epoch == 1


def test_console_thumbnail_epoch_invalidates_pending_frame(monkeypatch):
    app = ConsoleApp.__new__(ConsoleApp)
    app.root = Mock()
    app._closed = False
    app._thumbnail_epoch = 1
    app._thumbnail_cache = {}
    app._thumbnail_job = app._thumbnail_request = app._thumbnail_timer = None
    app._schedule_preview = Mock()
    old, new = Future(), Future()
    worker = Mock(side_effect=[old, new])
    monkeypatch.setattr("bemtevi.console._background", worker)
    monkeypatch.setattr(ImageTk, "PhotoImage", lambda img, **_: img)
    assert app._request_thumbnail("local.png", (600, 400)) is None
    app._thumbnail_epoch += 1
    assert app._request_thumbnail("local.png", (600, 400)) is None
    worker.assert_called_once()
    old.set_result("old frame")
    app._thumbnail_ready()
    assert not app._thumbnail_cache
    assert app._request_thumbnail("local.png", (600, 400)) is None
    assert worker.call_count == 2
    new.set_result("new frame")
    app._thumbnail_ready()
    # A hit moves the item to the end of the LRU.
    assert app._thumbnail_cache[app._thumbnail_request] == "new frame"

def test_cancel_receipt_discards_older_agents_snapshot(monkeypatch):
    studio = agents_ui.AgentsStudio.__new__(agents_ui.AgentsStudio)
    studio.closed = False
    studio.timer = None
    studio.window = Mock()
    studio.tab = "demonstrations"
    studio.indicator_window = None
    studio._record_status = Mock()
    studio._controls = Mock()
    studio._show_agents = Mock()
    studio._list_agents = Mock()
    studio.agent_status = Mock()
    studio.pal = {"DIM": "#888888"}
    studio.agents = {"a": {"id": "a", "state": "running"}}
    studio._cancel_agent_id = "a"
    studio.manual_refresh = studio.refresh_again = False
    previous, fresh = Future(), Future()
    studio.jobs = {"agents": (previous, studio._show_agents, studio.agent_status)}
    monkeypatch.setattr(agents_ui, "_worker", Mock(return_value=fresh))
    studio._agent_stopped(True)
    assert studio.agents["a"]["state"] == "cancelling"
    studio._show_agents.reset_mock()
    previous.set_result([{"id": "a", "state": "running"}])
    studio._tick()
    studio._show_agents.assert_not_called()
    fresh.set_result([{"id": "a", "state": "cancelled"}])
    studio._tick()
    studio._show_agents.assert_called_once_with([{"id": "a", "state": "cancelled"}])


def test_trace_destroy_cancels_timers_and_rejects_new_render():
    studio = trace_ui.TraceStudio.__new__(trace_ui.TraceStudio)
    studio.window = Mock()
    studio.closed = False
    studio.timer = "operation"
    studio.resize_timer = "resize"
    studio.render_timer = "render"
    studio.photos = [object()]
    studio.render_job = object()
    studio._destroyed(SimpleNamespace(widget=studio.window))
    assert studio.closed
    assert studio.render_job is None and not studio.photos
    assert studio.window.after_cancel.call_count == 3
    studio._schedule_paint()
    studio.close()
    studio.window.after.assert_not_called()
    assert studio.window.after_cancel.call_count == 3
