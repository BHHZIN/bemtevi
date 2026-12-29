"""Local MCP agent coordination, containing only session and target metadata."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import config

try:
    import win32event
    from pywintypes import error as _EventError
except ImportError:
    win32event = None
    _EventError = OSError

HOSTS = {
    "bemtevi": "Bemtevi",
    "claude": "Claude",
    "claude code": "Claude",
    "codex": "Codex",
    "hermes": "Hermes",
    "live": "Live",
    "rotina": "Rotina",
    "opencode": "OpenCode",
}
ACTION_TYPES = frozenset({
    "move", "click", "double", "right", "drag", "stroke", "scroll",
    "type", "type_html", "press", "grid", "seek_color", "focus", "open",
    "wait", "say", "done", "fail", "point", "circle", "highlight", "callout", "clear",
})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    host TEXT NOT NULL,
    process_id INTEGER NOT NULL,
    heartbeat_at REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'idle',
    hwnd INTEGER,
    pid INTEGER,
    action_count INTEGER NOT NULL DEFAULT 0,
    completed_actions INTEGER NOT NULL DEFAULT 0,
    last_action TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS batches (
    ticket INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT UNIQUE NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    hwnd INTEGER NOT NULL,
    pid INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS batches_target ON batches(hwnd, pid, ticket);
CREATE TABLE IF NOT EXISTS generations (
    hwnd INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    PRIMARY KEY (hwnd, pid)
);
"""


def _target(hwnd: int, pid: int) -> tuple[int, int]:
    if type(hwnd) is not int or type(pid) is not int or hwnd <= 0 or pid <= 0:
        raise ValueError("Janela inválida para a central de agentes.")
    return hwnd, pid


def _generation(db: sqlite3.Connection, hwnd: int, pid: int) -> int:
    row = db.execute(
        "SELECT generation FROM generations WHERE hwnd = ? AND pid = ?", (hwnd, pid)
    ).fetchone()
    return int(row[0]) if row else 0


def _local_windows_database(path: Path) -> bool:
    """WAL needs a shared-memory-capable local filesystem."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        return ctypes.windll.kernel32.GetDriveTypeW(path.resolve().anchor) == 3
    except (AttributeError, OSError):
        return False


class AgentHub:
    """Each operation uses a short transaction shared by the MCP processes."""

    def __init__(
        self, path: Path | None = None, *, stale_after: float = 15.0,
        heartbeat_interval: float = 0.25,
    ):
        if not 0 < heartbeat_interval < stale_after:
            raise ValueError("Intervalo de heartbeat inválido.")
        self.path = Path(path) if path is not None else config.data_dir() / "agent-hub.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stale_after = stale_after
        self.heartbeat_interval = heartbeat_interval
        self._db_lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._sessions = 0
        # Initialize the schema in the first real transaction. Opening and
        # closing SQLite between setup, registration and the first observation
        # checkpoints the WAL repeatedly on a cold Windows profile.
        self._initialized = False
        self._wal = False

    def _configure_wal(self, db: sqlite3.Connection) -> bool:
        if not _local_windows_database(self.path):
            return False
        try:
            return db.execute("PRAGMA journal_mode = WAL").fetchone()[0].casefold() == "wal"
        except sqlite3.OperationalError:
            # Another process may already be using the database. Keep its mode.
            return False

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=3, check_same_thread=False)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if not self._initialized:
                self._wal = self._configure_wal(db)
            if self._wal:
                # This database contains ephemeral leases, generations and progress, not
                # sensitive-send reservations. After an OS crash all live observations
                # are gone. WAL NORMAL retains transactional integrity without a disk
                # flush for each gesture; a slow disk must not block cancellation polling.
                db.execute("PRAGMA synchronous = NORMAL")
            return db
        except BaseException:
            db.close()
            raise

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._db_lock:
            if self._sessions and self._connection is None:
                self._connection = self._open()
            db = self._connection if self._connection is not None else self._open()
            try:
                db.execute("BEGIN IMMEDIATE")
                if not self._initialized:
                    for statement in _SCHEMA.split(";"):
                        if statement.strip():
                            db.execute(statement)
                yield db
                db.commit()
                self._initialized = True
            except BaseException:
                db.rollback()
                raise
            finally:
                if db is not self._connection:
                    db.close()

    @contextmanager
    def prepare_server(self) -> Iterator[None]:
        """Open the local queue during the MCP handshake, before the first read.

        No client, target, lease or observation exists until registration. The
        first real transaction waits on the same lock and retries setup if the
        speculative open failed. The extra reference also covers unused servers.
        """
        def prepare():
            try:
                with self._transaction():
                    pass
            except (sqlite3.Error, OSError):
                pass  # register() remains authoritative and fails closed.

        with self._db_lock:
            self._sessions += 1
        worker = threading.Thread(target=prepare, daemon=True, name="bemtevi-queue-prepare")
        try:
            try:
                worker.start()
            except RuntimeError:
                pass  # A regular registration can still initialize the queue.
            yield
        finally:
            if worker.ident is not None:
                worker.join()
            self._session_closed()

    def _session_closed(self) -> None:
        with self._db_lock:
            self._sessions -= 1
            if not self._sessions and self._connection is not None:
                db, self._connection = self._connection, None
                db.close()

    def _prune(self, db: sqlite3.Connection) -> None:
        # An expired running agent may have issued input immediately before dying.
        # Invalidate observations even when it never got to mark_started().
        cutoff = time.time() - self.stale_after
        db.execute(
            """
            INSERT INTO generations(hwnd, pid, generation)
            SELECT hwnd, pid, 1 FROM agents
            WHERE state IN ('running', 'cancelling') AND hwnd IS NOT NULL
              AND heartbeat_at < ?
            ON CONFLICT(hwnd, pid) DO UPDATE SET generation = generation + 1
            """, (cutoff,),
        )
        db.execute("DELETE FROM agents WHERE heartbeat_at < ?", (cutoff,))

    def _queue_event_name(self, hwnd: int, pid: int) -> str:
        identity = f"{os.path.normcase(str(self.path.resolve()))}\0{hwnd}\0{pid}"
        token = hashlib.blake2s(identity.encode(), digest_size=16).hexdigest()
        return f"Local\\Bemtevi.AgentQueue.{token}"

    def _queue_event(self, hwnd: int, pid: int):
        if self._wal and win32event is not None:
            try:
                return win32event.CreateEvent(None, True, False, self._queue_event_name(hwnd, pid))
            except (OSError, _EventError):
                pass
        return None

    def _wake_target(self, hwnd: int, pid: int) -> None:
        """Wake existing waiters after commit. The queue database still grants every lease."""
        if self._wal and win32event is not None:
            try:
                event = win32event.OpenEvent(win32event.EVENT_MODIFY_STATE, False, self._queue_event_name(hwnd, pid))
                try:
                    win32event.SetEvent(event)
                finally:
                    event.Close()
            except (OSError, _EventError):
                pass  # No waiter, or event unavailable. Timed queue polling remains active.

    def register(self, client_mode: str = "Bemtevi") -> AgentSession:
        host = HOSTS.get(client_mode.strip().lower(), "Bemtevi")
        agent_id = uuid.uuid4().hex
        with self._db_lock:
            self._sessions += 1
            try:
                with self._transaction() as db:
                    self._prune(db)
                    db.execute(
                        "INSERT INTO agents(id, host, process_id, heartbeat_at) VALUES (?, ?, ?, ?)",
                        (agent_id, host, os.getpid(), time.time()),
                    )
                return AgentSession(self, agent_id)
            except BaseException:
                self._session_closed()
                raise

    def list_agents(self) -> list[dict]:
        with self._transaction() as db:
            self._prune(db)
            rows = db.execute(
                """
                WITH queue AS (
                    SELECT agent_id,
                           ROW_NUMBER() OVER (PARTITION BY hwnd, pid ORDER BY ticket) AS queue_position,
                           COUNT(*) OVER (PARTITION BY hwnd, pid) AS queue_size
                    FROM batches
                )
                SELECT a.id, a.host, a.process_id, a.state, a.hwnd, a.pid, a.action_count,
                       a.completed_actions, a.last_action, a.heartbeat_at,
                       q.queue_position, q.queue_size
                FROM agents AS a LEFT JOIN queue AS q ON a.id = q.agent_id ORDER BY a.rowid
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def cancel(self, agent_id: str) -> bool:
        with self._transaction() as db:
            self._prune(db)
            result = db.execute(
                """
                UPDATE agents SET cancel_requested = 1,
                    state = CASE WHEN state IN ('running', 'waiting', 'cancelling')
                                 THEN 'cancelling' ELSE 'cancelled' END
                WHERE id = ?
                """, (agent_id,),
            )
            # An already-running batch retains its position until the executor
            # acknowledges cancellation. A queued batch keeps its place until
            # its waiting caller observes the cancellation.
            return result.rowcount == 1


class AgentSession:
    def __init__(self, hub: AgentHub, agent_id: str):
        self.hub = hub
        self.id = agent_id
        self._lock = threading.Lock()
        self._active: threading.Event | None = None
        self._closed = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._heartbeat, daemon=True, name="bemtevi-agent-heartbeat")
        self._thread.start()

    def _heartbeat(self) -> None:
        while not self._stop.wait(self.hub.heartbeat_interval):
            with self._lock:
                if self._stop.is_set():
                    return
                try:
                    with self.hub._transaction() as db:
                        self.hub._prune(db)
                        row = db.execute(
                            "SELECT cancel_requested FROM agents WHERE id = ?", (self.id,),
                        ).fetchone()
                        db.execute(
                            "UPDATE agents SET heartbeat_at = ? WHERE id = ?", (time.time(), self.id),
                        )
                    cancelled = row is None or bool(row[0])
                except sqlite3.Error:
                    cancelled = True
                if cancelled and self._active is not None:
                    self._active.set()

    def observe(self, hwnd: int, pid: int) -> int | None:
        """Begin an observation and return None while another agent owns the target."""
        return self._read_generation(hwnd, pid, observing=True)

    def generation(self, hwnd: int, pid: int) -> int | None:
        """Verify a completed capture without resetting an operator cancellation."""
        return self._read_generation(hwnd, pid, observing=False)

    def _read_generation(self, hwnd: int, pid: int, *, observing: bool) -> int | None:
        hwnd, pid = _target(hwnd, pid)
        with self._lock, self.hub._transaction() as db:
            self.hub._prune(db)
            row = db.execute(
                "SELECT state, cancel_requested FROM agents WHERE id = ?", (self.id,),
            ).fetchone()
            if self._closed or row is None:
                return None
            if row["cancel_requested"] and not observing:
                return None
            active = db.execute(
                """
                SELECT 1 FROM batches JOIN agents ON agents.id = batches.agent_id
                WHERE batches.hwnd = ? AND batches.pid = ? AND agent_id <> ?
                  AND agents.state IN ('running', 'cancelling')
                """, (hwnd, pid, self.id),
            ).fetchone()
            if active:
                return None
            if observing and row["state"] not in ("waiting", "running", "cancelling"):
                db.execute(
                    """
                    UPDATE agents SET hwnd = ?, pid = ?, last_action = 'observe',
                        state = 'idle', cancel_requested = 0 WHERE id = ?
                    """, (hwnd, pid, self.id),
                )
            return _generation(db, hwnd, pid)

    @contextmanager
    def batch(
        self, hwnd: int, pid: int, observed_generation: int | None, action_count: int = 0,
        *, cancel_event: threading.Event | None = None,
    ) -> Iterator[AgentBatch]:
        hwnd, pid = _target(hwnd, pid)
        if type(action_count) is not int or action_count < 0:
            raise ValueError("Contagem de ações inválida.")
        batch = AgentBatch(self, hwnd, pid, cancel_event if cancel_event is not None else threading.Event())
        with self._lock:
            if self._closed or self._active is not None:
                raise RuntimeError("Sessão de agente encerrada ou ocupada.")
            self._active = batch.cancel_event
        try:
            if not self._enqueue(batch, action_count, observed_generation):
                self._acquire(batch, observed_generation)
            yield batch
        except BaseException:
            batch.failed = True
            raise
        finally:
            try:
                self._finish(batch)
            finally:
                batch._acquired = False
                with self._lock:
                    self._active = None
                    if self._closed:
                        self._remove()

    def _enqueue(self, batch: AgentBatch, action_count: int, observed_generation: int | None) -> bool:
        """Enqueue and, if head of the queue, acquire in one transaction."""
        with self.hub._transaction() as db:
            self.hub._prune(db)
            row = db.execute(
                "SELECT cancel_requested FROM agents WHERE id = ?", (self.id,),
            ).fetchone()
            if row is None or row[0] or batch.cancelled:
                batch.cancel_event.set()
                return True
            db.execute(
                """
                UPDATE agents SET state = 'waiting', hwnd = ?, pid = ?,
                    action_count = ?, completed_actions = 0, last_action = NULL
                WHERE id = ?
                """, (batch.hwnd, batch.pid, action_count, self.id),
            )
            result = db.execute(
                "INSERT INTO batches(agent_id, hwnd, pid) VALUES (?, ?, ?)",
                (self.id, batch.hwnd, batch.pid),
            )
            batch._ticket = result.lastrowid
            return self._try_acquire(db, batch, observed_generation)

    def _try_acquire(self, db: sqlite3.Connection, batch: AgentBatch, observed_generation: int | None) -> bool:
        if batch.cancelled:
            return True
        head = db.execute(
            "SELECT ticket FROM batches WHERE hwnd = ? AND pid = ? ORDER BY ticket LIMIT 1",
            (batch.hwnd, batch.pid),
        ).fetchone()
        if head is None or batch._ticket != head[0]:
            return False
        batch.generation = _generation(db, batch.hwnd, batch.pid)
        batch.stale = type(observed_generation) is not int or batch.generation != observed_generation
        if not batch.stale:
            db.execute("UPDATE agents SET state = 'running' WHERE id = ?", (self.id,))
            batch._acquired = True
        return True

    def _acquire(self, batch: AgentBatch, observed_generation: int | None) -> None:
        interval = min(0.05, self.hub.heartbeat_interval)
        event = self.hub._queue_event(batch.hwnd, batch.pid)
        try:
            while not batch.cancelled:
                # Reset before inspecting the queue so that a commit between
                # inspection and wait can wake us. If another waiter resets
                # the signal first, bounded polling is still sufficient.
                if event is not None:
                    try:
                        win32event.ResetEvent(event)
                    except (OSError, _EventError):
                        event.Close()
                        event = None
                with self.hub._transaction() as db:
                    self.hub._prune(db)
                    row = db.execute("SELECT cancel_requested FROM agents WHERE id = ?", (self.id,)).fetchone()
                    if row is None or row[0]:
                        batch.cancel_event.set()
                        return
                    if self._try_acquire(db, batch, observed_generation):
                        return
                if event is not None:
                    try:
                        win32event.WaitForSingleObject(event, max(1, round(interval * 1000)))
                        continue
                    except (OSError, _EventError):
                        event.Close()
                        event = None
                batch.cancel_event.wait(interval)
        finally:
            if event is not None:
                event.Close()

    def _finish(self, batch: AgentBatch) -> None:
        has_waiter = False
        with self.hub._transaction() as db:
            row = db.execute("SELECT cancel_requested FROM agents WHERE id = ?", (self.id,)).fetchone()
            if row is None:
                return
            if row[0] or batch.cancelled:
                state = "cancelled"
                batch.cancel_event.set()
            elif batch.stale:
                state = "stale"
            elif batch.failed:
                state = "failed"
            else:
                state = "completed"
            db.execute("DELETE FROM batches WHERE agent_id = ?", (self.id,))
            db.execute("UPDATE agents SET state = ? WHERE id = ?", (state, self.id))
            if batch._ticket is not None and self.hub._wal and win32event is not None:
                has_waiter = db.execute(
                    "SELECT 1 FROM batches WHERE hwnd = ? AND pid = ? LIMIT 1", (batch.hwnd, batch.pid),
                ).fetchone() is not None
        if has_waiter:
            self.hub._wake_target(batch.hwnd, batch.pid)

    def _remove(self) -> None:
        self._stop.set()
        try:
            with self.hub._transaction() as db:
                db.execute("DELETE FROM agents WHERE id = ?", (self.id,))
        finally:
            self.hub._session_closed()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._active is not None:
                self._active.set()
            else:
                self._remove()


class AgentBatch:
    def __init__(self, session: AgentSession, hwnd: int, pid: int, cancel_event: threading.Event):
        self.session = session
        self.hwnd = hwnd
        self.pid = pid
        self.cancel_event = cancel_event
        self.stale = False
        self.failed = False
        self.generation: int | None = None
        self._ticket: int | None = None
        self._acquired = False
        self._started = False

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def mark_started(self) -> bool:
        """Record possible mutation before input; repeat calls check the cancellation lease."""
        if not self._acquired or self.cancelled:
            return False
        with self.session.hub._transaction() as db:
            self.session.hub._prune(db)
            row = db.execute(
                "SELECT state, cancel_requested FROM agents WHERE id = ?", (self.session.id,),
            ).fetchone()
            if row is None or row["state"] != "running" or row["cancel_requested"]:
                self.cancel_event.set()
                return False
            if not self._started:
                db.execute(
                    """
                    INSERT INTO generations(hwnd, pid, generation) VALUES (?, ?, 1)
                    ON CONFLICT(hwnd, pid) DO UPDATE SET generation = generation + 1
                    """, (self.hwnd, self.pid),
                )
                self.generation = _generation(db, self.hwnd, self.pid)
                self._started = True
            return not self.cancelled

    def progress(self, action_type: str) -> None:
        if not self._acquired:
            return
        safe_kind = action_type if isinstance(action_type, str) and action_type in ACTION_TYPES else None
        with self.session.hub._transaction() as db:
            db.execute(
                """
                UPDATE agents SET completed_actions = completed_actions + 1, last_action = ?
                WHERE id = ?
                """, (safe_kind, self.session.id),
            )

