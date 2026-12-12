"""Review round 2 regressions: curve ordering, backup invariant, DB-level
failures in the snapshot spool, and the replay-rate-limit sentinel.

Each test failed on 40ce6e2 (RED) and passes with the round-2 patch.
"""
import sqlite3
import sys
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from services.data_storage import DataStorage
from services.storage.sqlite_store import SQLiteStore


def _count(store) -> int:
    return store._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"]


def _snap(ts: str, profit: float, equity: float = 100.0) -> dict:
    return {
        "timestamp": ts, "profit": profit, "equity": equity, "balance": 1000.0,
        "account": {"account_key": "A:1:s"}, "positions": [],
    }


def _bare_storage(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    storage = object.__new__(DataStorage)
    storage._sql = store
    storage._recent_trade_snapshots = deque(maxlen=30)
    storage.spool_dir = tmp_path / "spool"
    return storage, store


# ---------------------------------------------------------------- 1. ordering

def test_list_curve_orders_by_timestamp_not_insertion_id(tmp_path):
    """Spool replay / importer insert OLD timestamps with NEWER ids. The curve
    and the daily summary must still be chronological."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot(_snap("2026-03-02T10:00:05", 5.0))  # id 1, latest ts
    store.append_snapshot(_snap("2026-03-02T10:00:01", 1.0))  # id 2, replayed late
    store.append_snapshot(_snap("2026-03-02T10:00:03", 3.0))  # id 3
    rows = store.list_curve(limit=3)
    assert [r["profit"] for r in rows] == [5.0, 3.0, 1.0]  # newest timestamp first
    # limit must keep the NEWEST BY TIMESTAMP, not the highest ids.
    assert [r["profit"] for r in store.list_curve(limit=1)] == [5.0]
    assert [s["profit"] for s in store.list_snapshots(limit=1)] == [5.0]


def test_daily_summary_final_profit_survives_late_replayed_rows(tmp_path):
    storage = object.__new__(DataStorage)
    store = SQLiteStore(tmp_path / "ops.sqlite")
    storage._sql = store
    store.append_snapshot(_snap("2026-03-02T10:00:05", 50.0))  # truly last
    store.append_snapshot(_snap("2026-03-02T10:00:01", 10.0))  # replayed later
    summary = storage.get_daily_summary("2026-03-02")
    assert summary["final_profit"] == 50.0


def test_curve_query_uses_timestamp_index_without_sort(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot(_snap("2026-03-02T10:00:00", 1.0))
    conn = store._connect()
    try:
        plan = " ".join(
            str(r[3]) for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT timestamp, profit FROM snapshots "
                "ORDER BY timestamp DESC, id DESC LIMIT 10"
            )
        )
    finally:
        conn.close()
    assert "idx_snapshots_ts" in plan
    assert "TEMP B-TREE" not in plan.upper()


# ---------------------------------------------------------------- 2. backup

def test_backup_invariant_csv_lives_next_to_the_live_db_even_with_other_dest(tmp_path):
    """health() reads <live dir>/integrity; a --dest-dir elsewhere used to
    write the CSV somewhere health() never looks (alert silently off)."""
    from backup_ops_db import backup_db

    live_dir = tmp_path / "data"
    live_dir.mkdir()
    store = SQLiteStore(live_dir / "ops.sqlite")
    store.append_snapshot(_snap("2026-03-02T10:00:00", 1.0))
    result = backup_db(live_dir / "ops.sqlite", tmp_path / "external" / "backups")
    assert result["snapshots_total"] == 1
    assert (live_dir / "integrity" / "snapshots_total.csv").exists()
    assert store.health()["backup_total_max"] == 1


def test_health_reports_backup_age_and_stale_alert(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot(_snap("2026-03-02T10:00:00", 1.0))
    integrity = tmp_path / "integrity"
    integrity.mkdir()
    csv_path = integrity / "snapshots_total.csv"
    fresh = (datetime.now() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")
    csv_path.write_text(f"{fresh},1\n", encoding="utf-8")
    health = store.health()
    assert 1.5 < health["backup_age_hours"] < 2.5
    assert health["backup_stale_alert"] is False
    stale = (datetime.now() - timedelta(hours=40)).strftime("%Y-%m-%dT%H:%M:%S")
    csv_path.write_text(f"{stale},1\n", encoding="utf-8")
    health = store.health()
    assert health["backup_age_hours"] > 39
    assert health["backup_stale_alert"] is True


def test_health_without_any_backup_record_is_not_stale_alert(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    health = store.health()
    assert health["backup_last_ts"] is None
    assert health["backup_age_hours"] is None
    assert health["backup_stale_alert"] is False


def test_ack_loss_resets_baseline_and_is_auditable(tmp_path):
    from backup_ops_db import acknowledge_loss, backup_db

    live_dir = tmp_path / "data"
    live_dir.mkdir()
    store = SQLiteStore(live_dir / "ops.sqlite")
    for i in range(3):
        store.append_snapshot(_snap(f"2026-03-02T10:00:0{i}", float(i)))
    integrity = live_dir / "integrity"
    integrity.mkdir()
    csv_path = integrity / "snapshots_total.csv"
    csv_path.write_text("2026-11-15T00:00:00,9999\n", encoding="utf-8")
    assert store.health()["backup_total_alert"] is True  # known historical loss

    with pytest.raises(ValueError):
        acknowledge_loss(live_dir / "ops.sqlite", "   ")  # reason is mandatory

    ack = acknowledge_loss(live_dir / "ops.sqlite", "gap 16/11-10/12 accepted; recovered 12-16/11")
    assert ack["baseline"] == 3
    text = csv_path.read_text(encoding="utf-8")
    assert "ACK" in text and "gap 16/11-10/12 accepted" in text  # audit trail kept
    assert store.health()["backup_total_alert"] is False
    result = backup_db(live_dir / "ops.sqlite", live_dir / "backups")
    assert result["alert"] is False

    # A NEW drop below the acknowledged baseline alerts again.
    store._write("DELETE FROM snapshots WHERE id = 1")
    assert store.health()["backup_total_alert"] is True


# ---------------------------------------------------------------- 4. DatabaseError

def test_save_trade_snapshot_spools_on_database_error_not_only_operational(tmp_path, monkeypatch):
    storage, store = _bare_storage(tmp_path)
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}

    def corrupt(snapshot, keep=0):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(store, "append_snapshot", corrupt)
    storage.save_trade_snapshot(account, [], 1.0)  # must not raise
    assert list((tmp_path / "spool").glob("snapshots-*.jsonl"))


class _FailingSelectConn:
    """Proxy: real connection, but the dedupe SELECT raises a DB-level error."""

    def __init__(self, conn, exc):
        self._conn = conn
        self._exc = exc

    def execute(self, sql, params=()):
        if sql.lstrip().upper().startswith("SELECT PAYLOAD"):
            raise self._exc
        return self._conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_replay_database_error_aborts_file_untouched_never_quarantines(tmp_path, monkeypatch):
    storage, store = _bare_storage(tmp_path)
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    storage._spool_snapshot({"timestamp": "2026-03-02T10:00:00", "account": account, "profit": 1.0, "positions": []})
    real_connect = store._connect
    monkeypatch.setattr(
        store, "_connect",
        lambda write=False: _FailingSelectConn(real_connect(write=write), sqlite3.DatabaseError("database disk image is malformed")),
    )
    assert storage._replay_snapshot_spool() == 0
    spool = tmp_path / "spool"
    assert list(spool.glob("snapshots-*.jsonl")), "good spooled line must stay pending"
    assert not (spool / "corrupt").exists(), "a DB failure must not quarantine valid lines"
    assert not (spool / "done").exists(), "file must not be marked done when nothing was inserted"


def test_notification_throttle_counts_database_error(tmp_path):
    pytest.importorskip("pandas")
    from services.notification_service import NotificationService

    svc = object.__new__(NotificationService)

    class _Storage:
        def save_trade_snapshot(self, *_a, **_k):
            raise sqlite3.DatabaseError("file is not a database")

    svc._data_storage = _Storage()
    svc._last_trade_snapshot_time = 0.0
    svc._last_trade_snapshot_tickets = None
    svc._last_trade_snapshot_profit = None
    svc._is_valid_positions_snapshot = lambda: True
    svc._save_trade_snapshot_throttled({"equity": 1.0}, None, 0.0, snapshot_valid=True)  # must not raise
    assert svc._snapshot_write_errors == 1


# ---------------------------------------------------------------- 5. sentinel

def test_spool_replay_runs_on_first_call_even_right_after_boot(tmp_path, monkeypatch):
    """time.monotonic() is machine uptime: with a default of 0.0 the first
    replay was skipped for 60 s after boot (and on fresh CI VMs)."""
    storage, store = _bare_storage(tmp_path)
    account = {"equity": 100.0, "balance": 100.0, "account_key": "A:1:s"}
    storage._spool_snapshot({"timestamp": "2026-03-02T10:00:00", "account": account, "profit": 1.0, "positions": []})
    monkeypatch.setattr(time, "monotonic", lambda: 5.0)  # 5 s after boot
    assert storage._replay_snapshot_spool() == 1
    assert _count(store) == 1
