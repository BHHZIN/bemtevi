from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace

from bemtevi.agent_hub import AgentHub


def _wait(predicate, timeout=2.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate()


def _state(hub, session):
    return next(row["state"] for row in hub.list_agents() if row["id"] == session.id)


def test_prepare_server_has_no_client_or_target_and_closes_unused_connection(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite")
    with hub.prepare_server():
        _wait(lambda: hub._initialized)
        db = hub._connection
        assert db is not None and hub.list_agents() == []
        with hub._transaction() as conn:
            assert conn.execute("SELECT count(*) FROM generations").fetchone()[0] == 0
            assert conn.execute("SELECT count(*) FROM batches").fetchone()[0] == 0
    assert hub._connection is None and hub._sessions == 0


def test_preparation_overlaps_handshake_and_first_client_waits_for_schema(tmp_path, monkeypatch):
    hub = AgentHub(tmp_path / "hub.sqlite")
    started, resume = threading.Event(), threading.Event()
    opened = []
    original = hub._open

    def slow_open():
        started.set()
        assert resume.wait(3)
        opened.append(original())
        return opened[-1]

    monkeypatch.setattr(hub, "_open", slow_open)
    registering = threading.Event()

    def register():
        registering.set()
        return hub.register()

    with hub.prepare_server(), ThreadPoolExecutor(max_workers=1) as pool:
        assert started.wait(1)
        future = pool.submit(register)
        try:
            assert registering.wait(1)
            assert not future.done()
        finally:
            resume.set()
        session = future.result(timeout=3)
        assert opened == [hub._connection]
    try:
        assert session.observe(12, 8) == 0 and hub._sessions == 1
    finally:
        session.close()
    assert hub._connection is None


def test_preparation_failure_is_retried_by_real_registration(tmp_path, monkeypatch):
    hub = AgentHub(tmp_path / "hub.sqlite")
    failed = threading.Event()
    original = hub._open

    def fail_once():
        if not failed.is_set():
            failed.set()
            raise sqlite3.OperationalError("initial failure")
        return original()

    monkeypatch.setattr(hub, "_open", fail_once)
    with hub.prepare_server():
        assert failed.wait(2)
        session = hub.register()
        try:
            assert session.observe(11, 12) == 0
        finally:
            session.close()
    assert hub._connection is None


def test_first_registration_uses_single_connection_and_reads_its_generation(tmp_path, monkeypatch):
    monkeypatch.setattr("bemtevi.agent_hub._local_windows_database", lambda path: True)
    connect = sqlite3.connect
    opened = []

    def track(*args, **kwargs):
        opened.append(connect(*args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(sqlite3, "connect", track)
    hub = AgentHub(tmp_path / "hub.sqlite")
    session = hub.register("Codex")
    try:
        assert session.observe(11, 22) == 0
        assert hub._initialized and opened == [hub._connection]
    finally:
        session.close()
    assert hub._connection is None and len(opened) == 1


def test_failed_first_registration_retries_schema_and_releases_handle(tmp_path, monkeypatch):
    hub = AgentHub(tmp_path / "hub.sqlite")

    def deny(db):
        raise sqlite3.OperationalError("test register")

    with monkeypatch.context() as patch:
        patch.setattr(hub, "_prune", deny)
        try:
            hub.register("Codex")
        except sqlite3.OperationalError:
            pass
        else:
            raise AssertionError("failed registration accepted")
    assert not hub._initialized and hub._sessions == 0 and hub._connection is None
    assert hub.list_agents() == []
    assert hub._initialized and hub._connection is None
    session = hub.register("Hermes")
    try:
        assert session.observe(1, 10) == 0
    finally:
        session.close()


def test_local_wal_connection_reused_and_closed_with_last_session(tmp_path, monkeypatch):
    monkeypatch.setattr("bemtevi.agent_hub._local_windows_database", lambda path: True)
    hub = AgentHub(tmp_path / "hub.sqlite")
    first, second = hub.register("Codex"), hub.register("Hermes")
    try:
        generation = first.observe(1, 10)
        connection = hub._connection
        assert connection is not None
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1
        with first.batch(1, 10, generation, 3) as batch:
            for _ in range(3):
                assert batch.mark_started()
                batch.progress("drag")
            assert hub._connection is connection
            assert second.observe(1, 10) is None
        first.close()
        assert hub._connection is connection
    finally:
        first.close()
        second.close()
    assert hub._connection is None
    assert hub.list_agents() == []


def test_reused_connection_rolls_back_failed_transaction(tmp_path, monkeypatch):
    monkeypatch.setattr("bemtevi.agent_hub._local_windows_database", lambda path: True)
    hub = AgentHub(tmp_path / "hub.sqlite")
    session = hub.register("Codex")
    try:
        session.observe(1, 10)
        try:
            with hub._transaction() as db:
                db.execute("UPDATE agents SET state = 'cancelling' WHERE id = ?", (session.id,))
                raise RuntimeError("test rollback")
        except RuntimeError:
            pass
        assert _state(hub, session) == "idle"
    finally:
        session.close()


def test_uncontended_batch_acquires_in_enqueue_transaction(tmp_path, monkeypatch):
    hub = AgentHub(tmp_path / "hub.sqlite", heartbeat_interval=10, stale_after=60)
    session = hub.register("Codex")
    original = hub._transaction
    transactions = []

    @contextmanager
    def counted():
        transactions.append(1)
        with original() as db:
            yield db

    try:
        generation = session.observe(1, 10)
        monkeypatch.setattr(hub, "_transaction", counted)
        with session.batch(1, 10, generation) as batch:
            assert len(transactions) == 1
            assert batch.mark_started()
        assert len(transactions) == 3
    finally:
        session.close()


def test_notification_never_grants_lease_and_fallback_polling_works(tmp_path, monkeypatch):
    hub = AgentHub(tmp_path / "hub.sqlite", heartbeat_interval=0.02)
    waiter_hub = AgentHub(hub.path, heartbeat_interval=0.02)
    holder = hub.register("Codex")
    waiter = waiter_hub.register("Hermes")
    results = []
    entered = threading.Event()

    def claim(generation):
        with waiter.batch(1, 10, generation) as batch:
            results.append((batch.stale, batch.mark_started()))
            entered.set()

    try:
        generation = waiter.observe(1, 10)
        with holder.batch(1, 10, holder.observe(1, 10)) as active:
            # Force unavailable notification APIs: the fallback still respects FIFO.
            monkeypatch.setattr(waiter_hub, "_queue_event", lambda *args: None)
            thread = threading.Thread(target=claim, args=(generation,))
            thread.start()
            _wait(lambda: _state(hub, waiter) == "waiting")
            # A notification can only prompt a new queue check, never acquire the target.
            hub._wake_target(1, 10)
            assert not entered.wait(0.04)
            assert active.mark_started()
        thread.join(2)
        assert not thread.is_alive()
        assert results == [(True, False)]
    finally:
        holder.close()
        waiter.close()


def test_fifo_rejects_stale_observations_but_other_target_runs(tmp_path):
    db = tmp_path / "hub.sqlite"
    hubs = [AgentHub(db, heartbeat_interval=0.02) for _ in range(4)]
    first, second, third, independent = [hub.register(name) for hub, name in zip(
        hubs, ("Codex", "Hermes", "OpenCode", "Claude"), strict=True,
    )]
    order = []
    errors = []

    def wait_turn(session, generation):
        try:
            with session.batch(1, 10, generation, 1) as batch:
                order.append((session.id, batch.stale))
                assert not batch.mark_started()
        except BaseException as exc:
            errors.append(exc)

    with ExitStack() as sessions:
        for session in (first, second, third, independent):
            sessions.callback(session.close)
        one = first.observe(1, 10)
        two = second.observe(1, 10)
        three = third.observe(1, 10)
        other = independent.observe(2, 10)
        with first.batch(1, 10, one, 1) as active:
            threads = []
            for session, generation in ((second, two), (third, three)):
                thread = threading.Thread(target=wait_turn, args=(session, generation))
                thread.start()
                threads.append(thread)
                _wait(lambda session=session: _state(hubs[0], session) == "waiting")
            assert second.observe(1, 10) is None
            assert active.mark_started()
            active.progress("click")
            assert first.observe(1, 10) == active.generation
            with independent.batch(2, 10, other) as unrelated:
                assert unrelated.mark_started()
            assert not order
        for thread in threads:
            thread.join(2)
            assert not thread.is_alive()
        assert not errors
        assert order == [(second.id, True), (third.id, True)]
        generation = second.observe(1, 10)
        with second.batch(1, 10, generation) as fresh:
            assert fresh.mark_started()


def test_cancel_waiting_and_running_without_affecting_other_agent(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite", heartbeat_interval=0.02)
    watcher = AgentHub(hub.path, heartbeat_interval=0.02)
    runner, waiting, other = [hub.register(name) for name in ("Codex", "Hermes", "Claude")]
    event = threading.Event()
    done = threading.Event()
    outcomes = []

    def queued(generation):
        with waiting.batch(1, 10, generation, cancel_event=event) as batch:
            outcomes.append((batch.cancelled, batch.mark_started()))
        done.set()

    with ExitStack() as sessions:
        for session in (runner, waiting, other):
            sessions.callback(session.close)
        generation = waiting.observe(1, 10)
        own_event = threading.Event()
        with runner.batch(1, 10, runner.observe(1, 10), cancel_event=own_event) as active:
            assert active.mark_started()
            thread = threading.Thread(target=queued, args=(generation,))
            thread.start()
            _wait(lambda: _state(hub, waiting) == "waiting")
            assert watcher.cancel(waiting.id)
            assert event.wait(2)
            assert done.wait(2)
            thread.join()
            assert outcomes == [(True, False)]
            assert not own_event.is_set()
            with other.batch(2, 10, other.observe(2, 10)) as unrelated:
                assert unrelated.mark_started()
                assert watcher.cancel(runner.id)
                assert own_event.wait(2)
                assert active.cancelled
                assert not active.mark_started()
                assert not unrelated.cancelled
        assert _state(hub, runner) == "cancelled"
        assert _state(hub, waiting) == "cancelled"
        with runner.batch(1, 10, active.generation) as blocked:
            assert blocked.cancelled
        fresh = runner.observe(1, 10)
        with runner.batch(1, 10, fresh) as allowed:
            assert allowed.mark_started()
    assert hub.list_agents() == []


def test_local_stop_and_privacy(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite", heartbeat_interval=0.02)
    session = hub.register("private title token and secret")
    stop = threading.Event()
    try:
        with session.batch(456, 123, session.observe(456, 123), 3, cancel_event=stop) as active:
            assert active.mark_started()
            active.progress("type")
            active.progress("typing actual private text")
            stop.set()
            assert not active.mark_started()
        row = hub.list_agents()[0]
        assert row["host"] == "Bemtevi"
        assert row["state"] == "cancelled"
        assert row["completed_actions"] == 2
        assert row["action_count"] == 3
        assert row["last_action"] is None
        assert row["hwnd"] == 456 and row["pid"] == 123
        assert b"private" not in hub.path.read_bytes()
    finally:
        session.close()


def test_expired_running_lease_releases_queue_and_invalidates_observation(tmp_path, monkeypatch):
    # Age only the orphan's database row. A slow CI runner must not expire the
    # healthy follower while the test is waiting for SQLite or the other thread.
    monkeypatch.setattr("bemtevi.agent_hub.time", SimpleNamespace(time=lambda: 1000.0))
    hub = AgentHub(tmp_path / "hub.sqlite")
    orphan = hub.register("Hermes")
    follower = hub.register("Codex")
    try:
        observation = follower.observe(1, 10)
        with orphan.batch(1, 10, orphan.observe(1, 10)) as active:
            assert active.mark_started()
            # Model an abruptly terminated process without a real desktop.
            orphan._stop.set()
            orphan._thread.join(1)
            assert not orphan._thread.is_alive()
            with sqlite3.connect(hub.path) as db:
                db.execute("UPDATE agents SET heartbeat_at = 0 WHERE id = ?", (orphan.id,))
            assert {row["id"] for row in hub.list_agents()} == {follower.id}
            assert follower.generation(1, 10) == active.generation + 1
            with follower.batch(1, 10, observation) as stale:
                assert stale.stale
                assert not stale.cancelled
            with follower.batch(1, 10, follower.observe(1, 10)) as fresh:
                assert fresh.mark_started()
            assert not active.mark_started()
            assert active.cancelled
    finally:
        orphan.close()
        follower.close()


def test_observing_during_other_batch_cannot_be_accepted(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite")
    first = hub.register("Codex")
    second = hub.register("Hermes")
    try:
        generation = second.observe(1, 10)
        with first.batch(1, 10, first.observe(1, 10)) as active:
            assert second.observe(1, 10) is None
            assert active.mark_started()
            assert second.observe(1, 10) is None
        assert second.observe(1, 10) != generation
        with second.batch(1, 10, None) as stale:
            assert stale.stale
            assert not stale.mark_started()
    finally:
        first.close()
        second.close()


def test_exception_and_close_release_lease(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite")
    first = hub.register("Codex")
    second = hub.register("Hermes")
    try:
        with first.batch(1, 10, first.observe(1, 10)) as active:
            first.close()
            assert active.cancelled
            assert not active.mark_started()
            assert second.observe(1, 10) is None
        assert [row["id"] for row in hub.list_agents()] == [second.id]
        try:
            with second.batch(1, 10, second.observe(1, 10)) as active:
                assert active.mark_started()
                raise ValueError("synthetic")
        except ValueError:
            pass
        assert _state(hub, second) == "failed"
    finally:
        first.close()
        second.close()



def test_cancel_idle_during_capture_invalidates_generation(tmp_path):
    hub = AgentHub(tmp_path / "hub.sqlite", heartbeat_interval=0.02)
    session = hub.register("Codex")
    try:
        previous = session.observe(1, 10)
        assert previous == 0
        assert hub.cancel(session.id)
        assert session.generation(1, 10) is None
        with session.batch(1, 10, previous) as batch:
            assert batch.cancelled
        fresh = session.observe(1, 10)
        assert fresh == session.generation(1, 10)
        with session.batch(1, 10, fresh) as batch:
            assert batch.mark_started()
    finally:
        session.close()
