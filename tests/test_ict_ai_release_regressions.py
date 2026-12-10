"""Release-review reproductions: real isolated SQLite, no provider traffic."""
import multiprocessing
import sqlite3

import pytest

from services.ai import runtime
from services.storage import sqlite_store
from services.storage.sqlite_store import SQLiteStore


def _reserve_process(path, stamp, limits, ready, proceed, results):
    store = SQLiteStore(path)
    ready.set()
    if not proceed.wait(20):
        raise RuntimeError("reservation test coordinator did not release worker")
    try:
        store.reserve_ai_attempt(arm="a", model="a", base_url="https://test.invalid",
                                 source="offline", now_epoch=stamp, **limits)
        results.put("reserved")
    except ValueError as error:
        results.put(str(error))


@pytest.mark.parametrize("limit,error", [
    ("daily_limit", "daily_limit"),
    ("hourly_limit", "hourly_limit"),
    ("per_arm_limit", "arm_daily_limit"),
])
def test_processes_with_inverted_timestamps_cannot_overspend(tmp_path, limit, error):
    """Dropping committed later reservations from a cap query must fail this."""
    path = tmp_path / "contended.sqlite"
    store = SQLiteStore(path)
    context = multiprocessing.get_context("spawn")
    ready = [context.Event(), context.Event()]
    proceed = [context.Event(), context.Event()]
    results = context.Queue()
    limits = {"daily_limit": 0, "hourly_limit": 0, "per_arm_limit": 0, limit: 1}
    stamps = [1796118496.1, 1796118496.9]
    workers = [context.Process(target=_reserve_process,
               args=(path, stamps[i], limits, ready[i], proceed[i], results)) for i in range(2)]
    try:
        for worker in workers:
            worker.start()
        assert all(event.wait(20) for event in ready)
        proceed[1].set()  # later timestamp acquires and commits first
        assert results.get(timeout=20) == "reserved"
        proceed[0].set()
        assert results.get(timeout=20) == error
        for worker in workers:
            worker.join(20)
            assert worker.exitcode == 0
        snapshot = store.ai_budget_snapshot(now_epoch=1796118497)
        assert snapshot["client_calls_today"] == snapshot["calls_last_hour"] == 1
        assert snapshot["calls_by_arm"] == {"a": 1}
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            if worker.pid is not None:
                worker.join(10)
        results.close()
        results.join_thread()


def test_reservation_uses_clock_after_begin_immediate(tmp_path, monkeypatch):
    """Capturing the runtime clock before the write-lock must fail this."""
    store = SQLiteStore(tmp_path / "clock.sqlite")
    clock = [1796118496.1]
    connect = store._connect

    def traced_connection():
        connection = connect()
        def trace(statement):
            if statement == "BEGIN IMMEDIATE":
                clock[0] = 1796118496.9
        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(sqlite_store.time, "time", lambda: clock[0])
    monkeypatch.setattr(store, "_connect", traced_connection)
    attempt = runtime.reserve_attempt(arm="a", model="a", base_url="https://test.invalid",
                                      source="offline", daily_limit=1, hourly_limit=1,
                                      per_arm_limit=1, store=store)
    with sqlite3.connect(store.path) as connection:
        row = connection.execute("SELECT started_at_epoch FROM ai_call_attempts WHERE attempt_id=?", (attempt,)).fetchone()
    assert row == (1796118496.9,)


def _schema12(path):
    """Build the actual predecessor, not a current DB with markers deleted."""
    with sqlite3.connect(path, isolation_level=None) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        for version in range(1, 13):
            connection.executescript(sqlite_store._MIGRATIONS[version])
            connection.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00')", (version,))


@pytest.mark.parametrize("boundary", range(1, 7))
def test_partial_schema13_recovers_without_erasing_records(tmp_path, boundary):
    """Restarting after any committed schema13 prefix must preserve its data."""
    path = tmp_path / "partial.sqlite"
    _schema12(path)
    statements = [s.strip() for s in sqlite_store._MIGRATIONS[13].split(";") if s.strip()]
    with sqlite3.connect(path, isolation_level=None) as connection:
        for statement in statements[:boundary]:
            connection.execute(statement)
        connection.execute("INSERT INTO ai_call_attempts(attempt_id,arm,model,base_url,source,started_at_epoch,status,tokens) "
                           "VALUES ('keep','a','a','https://test.invalid','offline',1796118496,'success',17)")
        if boundary >= 5:
            connection.execute("UPDATE ai_runtime_metadata SET value=12345 WHERE key='coverage_started_at'")
        if boundary >= 6:
            connection.execute("INSERT INTO ai_circuits VALUES ('https://test.invalid','a',4,1796119400,1796120000)")
    SQLiteStore(path)
    SQLiteStore(path)  # recovery must remain idempotent
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT attempt_id,status,tokens FROM ai_call_attempts").fetchall() == [("keep", "success", 17)]
        assert connection.execute("SELECT version FROM schema_migrations WHERE version>=13 ORDER BY version").fetchall() == [(13,), (14,), (15,), (16,)]
        coverage = connection.execute("SELECT value FROM ai_runtime_metadata WHERE key='coverage_started_at'").fetchone()[0]
        assert coverage == 12345 if boundary >= 5 else coverage > 0
        if boundary >= 6:
            assert connection.execute("SELECT failures,open_until,probe_until FROM ai_circuits").fetchall() == [(4, 1796119400, 1796120000)]


@pytest.mark.parametrize("action,name", [
    (sqlite3.SQLITE_CREATE_INDEX, "idx_ai_attempts_time"),
    (sqlite3.SQLITE_CREATE_INDEX, "idx_ai_attempts_arm"),
    (sqlite3.SQLITE_CREATE_TABLE, "ai_runtime_metadata"),
    (sqlite3.SQLITE_INSERT, "ai_runtime_metadata"),
    (sqlite3.SQLITE_CREATE_TABLE, "ai_circuits"),
    (sqlite3.SQLITE_INSERT, "schema_migrations"),
])
def test_schema13_interruption_rolls_back_ddl_and_marker(tmp_path, monkeypatch, action, name):
    """Without an encompassing transaction, a denied later statement leaves DDL."""
    path = tmp_path / "atomic.sqlite"
    _schema12(path)
    connect = SQLiteStore._connect
    denied = []

    def interrupted_connect(self):
        connection = connect(self)
        def authorize(operation, target, *unused):
            if not denied and (operation, target) == (action, name):
                denied.append(target)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        connection.set_authorizer(authorize)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(SQLiteStore, "_connect", interrupted_connect)
        with pytest.raises(sqlite3.DatabaseError):
            SQLiteStore(path)
    assert denied == [name]
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE name IN ('ai_call_attempts','ai_runtime_metadata','ai_circuits')").fetchall() == []
        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone() == (12,)
    SQLiteStore(path)


def _initialize_process(path, barrier, results):
    connect = sqlite3.connect
    class CoordinatedConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            cursor = super().execute(sql, *args, **kwargs)
            if sql == "SELECT version FROM schema_migrations":
                # Both processes read the same schema12 marker before either
                # advances; all subsequent statements/locks are real SQLite.
                rows = cursor.fetchall()
                barrier.wait(20)
                return rows
            return cursor
    def coordinated_connect(*args, **kwargs):
        return connect(*args, **kwargs, factory=CoordinatedConnection)
    sqlite_store.sqlite3.connect = coordinated_connect
    try:
        SQLiteStore(path)
        results.put("initialized")
    except Exception as error:
        results.put(f"{type(error).__name__}: {error}")


def test_concurrent_schema12_initializers_recheck_marker_under_lock(tmp_path):
    """A stale pre-lock migration list must not execute schema13 twice."""
    path = tmp_path / "parallel-migration.sqlite"
    _schema12(path)
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    workers = [context.Process(target=_initialize_process, args=(path, barrier, results)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        assert [results.get(timeout=30) for _ in workers] == ["initialized", "initialized"]
        for worker in workers:
            worker.join(20)
            assert worker.exitcode == 0
        with sqlite3.connect(path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=13").fetchone() == (1,)
        SQLiteStore(path)
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            if worker.pid is not None:
                worker.join(10)
        results.close()
        results.join_thread()
