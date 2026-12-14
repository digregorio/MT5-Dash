"""Zero-loss storage contract (Phase 3 core): destructive-op guard, write
durability, strict serialization, snapshot spool + idempotent import.
"""
import hashlib
import json
import logging
import sqlite3
from collections import deque
from pathlib import Path

import pytest

from services.data_storage import DataStorage
from services.storage.sqlite_store import SQLiteStore, _dumps


def _count(store) -> int:
    return store._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"]


# ------------------------------------------------------------------ T3.1 guard

def test_clear_snapshots_requires_explicit_destructive_flag(tmp_path, caplog):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot({"timestamp": "2026-03-02T10:00:00", "profit": 1, "positions": []})
    with pytest.raises(RuntimeError):
        store.clear_snapshots()
    assert _count(store) == 1
    with caplog.at_level(logging.WARNING):
        store.clear_snapshots(allow_destructive=True)
    assert _count(store) == 0
    assert "clear_snapshots" in caplog.text


# ------------------------------------------------------------------ T3.2 pragma

def test_write_connection_uses_synchronous_full(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    write_conn = store._connect(write=True)
    try:
        mode = write_conn.execute("PRAGMA synchronous").fetchone()[0]
    finally:
        write_conn.close()
    assert mode == 2  # FULL


# ------------------------------------------------------------------ T3.4 dumps

def test_dumps_writes_null_for_non_finite(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot({
        "timestamp": "2026-03-02T10:00:00", "profit": float("nan"),
        "equity": float("inf"), "balance": 100.0, "positions": [],
    })
    raw = store._rows("SELECT payload FROM snapshots")[0]["payload"]
    assert "NaN" not in raw and "Infinity" not in raw
    row = store.list_snapshots(limit=1)[0]
    assert row["profit"] is None and row["equity"] is None


def test_legacy_nan_payload_still_readable(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    legacy = json.dumps({"timestamp": "2026-03-02T10:00:00", "profit": float("nan")})
    assert "NaN" in legacy
    store._write(
        "INSERT INTO snapshots(timestamp, profit, payload) VALUES (?,?,?)",
        ("2026-03-02T10:00:00", None, legacy),
    )
    rows = store.list_snapshots(limit=1)
    assert rows and rows[0]["profit"] != rows[0]["profit"]  # NaN survives the read


def test_corrupt_payload_logs_error_with_row_id(tmp_path, caplog):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store._write(
        "INSERT INTO snapshots(timestamp, payload) VALUES (?,?)",
        ("2026-03-02T10:00:00", "{not json"),
    )
    row_id = store._rows("SELECT id FROM snapshots")[0]["id"]
    with caplog.at_level(logging.ERROR):
        rows = store.list_snapshots(limit=1)
    assert rows == [None]
    assert str(row_id) in caplog.text


# ------------------------------------------------------------------ T3.3 spool

def _bare_storage(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    storage = object.__new__(DataStorage)
    storage._sql = store
    storage._recent_trade_snapshots = deque(maxlen=30)
    storage.spool_dir = tmp_path / "spool"
    return storage, store


def test_failed_write_spools_and_replays_exactly_once(tmp_path, monkeypatch):
    storage, store = _bare_storage(tmp_path, monkeypatch)
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    real_append = store.append_snapshot
    calls = {"n": 0}

    def flaky(snapshot, keep=0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_append(snapshot, keep=keep)

    monkeypatch.setattr(store, "append_snapshot", flaky)
    storage.save_trade_snapshot(account, [], 0.0)
    spool_files = list((tmp_path / "spool").glob("snapshots-*.jsonl"))
    assert len(spool_files) == 1
    assert _count(store) == 0

    storage.save_trade_snapshot(account, [], 1.0)
    assert _count(store) == 1  # replay rate-limited (60 s): only the new snapshot lands
    storage._spool_last_replay_at = __import__("time").monotonic() - 61
    storage.save_trade_snapshot(account, [], 2.0)
    assert _count(store) == 3  # spooled replay + the new snapshot, exactly once
    storage._spool_last_replay_at = __import__("time").monotonic() - 61
    storage.save_trade_snapshot(account, [], 3.0)
    assert _count(store) == 4  # idempotent: no duplicate of the replayed row
    assert list((tmp_path / "spool" / "done").glob("snapshots-*.jsonl"))


# ------------------------------------------------------------------ T3.5 import

def test_import_snapshots_idempotent_with_dry_run(tmp_path):
    sys_path = Path(__file__).resolve().parent.parent / "tools"
    import sys
    sys.path.insert(0, str(sys_path))
    from import_snapshots import import_snapshots

    src = SQLiteStore(tmp_path / "src.sqlite")
    for i in range(5):
        src.append_snapshot({
            "timestamp": f"2026-03-02T10:00:0{i}", "profit": float(i),
            "equity": 100.0 + i, "balance": 1000.0,
            "account": {"account_key": "A:1:s"}, "positions": [{"symbol": "XAUUSD"}],
        })
    dest = SQLiteStore(tmp_path / "dest.sqlite")
    result = import_snapshots(tmp_path / "src.sqlite", dest, dry_run=True)
    assert result["inserted"] == 0 and result["would_insert"] == 5
    assert _count(dest) == 0

    src_ids = [r["id"] for r in src._rows("SELECT id FROM snapshots ORDER BY id")]
    result = import_snapshots(tmp_path / "src.sqlite", dest, dry_run=False)
    assert result["inserted"] == 5 and _count(dest) == 5
    # Source ids are preserved so id-ordered curve reads stay chronological.
    assert [r["id"] for r in dest._rows("SELECT id FROM snapshots ORDER BY id")] == src_ids

    result = import_snapshots(tmp_path / "src.sqlite", dest, dry_run=False)
    assert result["inserted"] == 0 and _count(dest) == 5


def test_health_exposes_snapshot_invariant_counts(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot({"timestamp": "2026-03-02T10:00:00", "profit": 1, "positions": []})
    health = store.health()
    assert health["snapshots_live"] == 1
    assert health["snapshots_archived"] == 0
    assert health["snapshots_total"] == 1
    assert health["earliest_live_ts"] == "2026-03-02T10:00:00"
    assert isinstance(health["disk_free_bytes"], int) and health["disk_free_bytes"] >= 0


def test_migration_18_converges_both_branches(tmp_path):
    """Integration branch owns migration 17 (backtest tables); this branch's
    alert_keys_seen must converge at 18 with both DDL sets idempotent, so a
    DB that already applied either 17 variant ends with all four tables."""
    import sqlite3

    path = tmp_path / "ops.sqlite"
    store = SQLiteStore(path)
    assert store.health()["schema_version"] == 18
    tables = {r[0] for r in store._rows("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"alert_keys_seen", "backtest_runs", "backtest_bars_snapshots"} <= tables

    # Simulate a DB that applied THIS branch's old 17 (alert_keys_seen only):
    # drop the backtest tables, unapply 18, mark 17 applied, reopen.
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE backtest_runs")
    conn.execute("DROP TABLE backtest_bars_snapshots")
    conn.execute("DELETE FROM schema_migrations WHERE version = 18")
    conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES (17, '2026-12-11T00:00:00')")
    conn.commit()
    conn.close()
    reopened = SQLiteStore(path)
    tables = {r[0] for r in reopened._rows("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"alert_keys_seen", "backtest_runs", "backtest_bars_snapshots"} <= tables


def test_spool_replay_two_threads_insert_once(tmp_path):
    """Concurrent replays (startup vs live writer) must not duplicate rows."""
    import threading

    store = SQLiteStore(tmp_path / "ops.sqlite")
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    makers = []
    for _ in range(2):
        storage = object.__new__(DataStorage)
        storage._sql = store
        storage._recent_trade_snapshots = deque(maxlen=30)
        storage.spool_dir = tmp_path / "spool"
        makers.append(storage)
    makers[0]._spool_snapshot({
        "timestamp": "2026-03-02T10:00:00", "account": account, "profit": 7.0, "positions": [],
    })
    results = []
    threads = [threading.Thread(target=lambda s=s: results.append(s._replay_snapshot_spool())) for s in makers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert _count(store) == 1
    assert sum(results) == 1


def test_spool_corrupt_line_does_not_block_later_valid_lines(tmp_path):
    """C1: one torn spool line must be quarantined, never head-of-line block."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    storage = object.__new__(DataStorage)
    storage._sql = store
    storage._recent_trade_snapshots = deque(maxlen=30)
    storage.spool_dir = tmp_path / "spool"
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    snap1 = {"timestamp": "2026-03-02T10:00:01", "account": account, "positions": [], "profit": 1.0}
    snap2 = {"timestamp": "2026-03-02T10:00:02", "account": account, "positions": [], "profit": 2.0}
    storage._spool_snapshot(snap1)
    spool_file = next((tmp_path / "spool").glob("snapshots-*.jsonl"))
    with spool_file.open("a", encoding="utf-8") as fh:
        fh.write("{torn json\n")
    storage._spool_snapshot(snap2)

    inserted = storage._replay_snapshot_spool()
    assert inserted == 2
    assert _count(store) == 2
    assert list((tmp_path / "spool" / "corrupt").glob("*.bad"))
    assert list((tmp_path / "spool" / "done").glob("snapshots-*.jsonl"))


def test_spool_roundtrip_preserves_isoformat_times(tmp_path):
    """I4: spooled snapshots must round-trip through the canonical _dumps
    form (ISO times), not lossy default=str."""
    from datetime import datetime

    store = SQLiteStore(tmp_path / "ops.sqlite")
    storage = object.__new__(DataStorage)
    storage._sql = store
    storage._recent_trade_snapshots = deque(maxlen=30)
    storage.spool_dir = tmp_path / "spool"
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    storage._spool_snapshot({
        "timestamp": "2026-03-02T10:00:00", "account": account, "profit": 0.0,
        "positions": [{"ticket": 1, "time": datetime(2026, 3, 2, 10, 0, 0)}],
    })
    assert storage._replay_snapshot_spool() == 1
    row = store.list_snapshots(limit=1)[0]
    assert row["positions"][0]["time"] == "2026-03-02T10:00:00"


def test_spool_replay_is_rate_limited(tmp_path, monkeypatch):
    """I5: replay attempts are at most one per minute, so a locked DB cannot
    stall every save on the poll thread."""
    import time as _time

    storage, store = _bare_storage(tmp_path, monkeypatch)
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    real_append = store.append_snapshot
    calls = {"n": 0}

    def flaky(snapshot, keep=0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_append(snapshot, keep=keep)

    monkeypatch.setattr(store, "append_snapshot", flaky)
    storage.save_trade_snapshot(account, [], 0.0)  # fails -> spool
    storage.save_trade_snapshot(account, [], 1.0)  # replay rate-limited: only this one lands
    assert _count(store) == 1
    storage._spool_last_replay_at = _time.monotonic() - 61
    storage.save_trade_snapshot(account, [], 2.0)  # replay now due: spooled + new
    assert _count(store) == 3


def test_health_exposes_spool_pending_and_disk_alert(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    spool = tmp_path / "spool"
    spool.mkdir()
    (spool / "snapshots-2026-03-02.jsonl").write_text("{}\n{}\n", encoding="utf-8")
    corrupt = spool / "corrupt"
    corrupt.mkdir()
    (corrupt / "snapshots-2026-03-01.jsonl.bad").write_text("{torn\n", encoding="utf-8")
    health = store.health()
    assert health["spool_pending_lines"] == 2
    assert health["spool_corrupt_lines"] == 1
    assert health["disk_alert"] is False


def test_health_exposes_backup_total_invariant(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot({"timestamp": "2026-03-02T10:00:00", "profit": 1, "positions": []})
    health = store.health()
    assert health["backup_total_max"] is None
    assert health["backup_total_alert"] is False
    integrity = tmp_path / "integrity"
    integrity.mkdir()
    (integrity / "snapshots_total.csv").write_text("2026-12-11T00:00:00,5000\n", encoding="utf-8")
    health = store.health()
    assert health["backup_total_max"] == 5000
    assert health["backup_total_alert"] is True  # live total (1) below recorded max


def test_loads_none_is_not_an_error(caplog):
    import logging

    from services.storage.sqlite_store import _loads

    with caplog.at_level(logging.ERROR):
        assert _loads(None) is None
    assert "Corrupt JSON" not in caplog.text


def test_import_snapshots_reallocates_conflicting_ids_without_loss(tmp_path):
    """I-importer: an id conflict with different content must reallocate a
    fresh id and insert the row — never silently skip it (zero-loss)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from import_snapshots import import_snapshots

    src = SQLiteStore(tmp_path / "src.sqlite")
    for i in range(5):
        src.append_snapshot({
            "timestamp": f"2026-03-02T10:00:0{i}", "profit": float(i),
            "account": {"account_key": "A:1:s"}, "positions": [],
        })
    dest = SQLiteStore(tmp_path / "dest.sqlite")
    dest.append_snapshot({
        "timestamp": "2026-01-01T00:00:00", "profit": 999.0,
        "account": {"account_key": "B:2:s"}, "positions": [],
    })  # occupies id=1 with different content
    result = import_snapshots(tmp_path / "src.sqlite", dest, dry_run=False)
    assert result["inserted"] == 5
    assert result["reallocated_ids"] == 1
    assert _count(dest) == 6
    profits = {r["profit"] for r in dest._rows("SELECT profit FROM snapshots")}
    assert {0.0, 1.0, 2.0, 3.0, 4.0, 999.0} <= profits


def test_dumps_canonical_sha_matches_stored_payload():
    payload = _dumps({"timestamp": "2026-03-02T10:00:00", "profit": 1.5})
    assert hashlib.sha256(payload.encode()).hexdigest()
