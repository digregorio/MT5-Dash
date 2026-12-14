"""list_curve: column-only snapshot reads for /api/history (A-02).

The curve endpoint must never read/parse the full payload blobs (which embed
position rows); it selects timestamp/account_key/profit/equity/balance only.
"""
import math

import services.storage.sqlite_store as sqlite_module
from services.storage.sqlite_store import SQLiteStore


def _seed(store):
    for i in range(5):
        store.append_snapshot({
            "timestamp": f"2026-03-02T10:00:0{i}",
            "profit": float(i), "equity": 100.0 + i, "balance": 1000.0 + i,
            "account": {"account_key": "A:1:s"},
            "positions": [{"symbol": "XAUUSD", "ticket": i}] * 3,
        })


def test_list_curve_returns_only_columns_newest_first(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store)
    rows = store.list_curve(limit=3)
    assert [r["profit"] for r in rows] == [4.0, 3.0, 2.0]
    assert rows[0] == {
        "timestamp": "2026-03-02T10:00:04", "account_key": "A:1:s",
        "profit": 4.0, "equity": 104.0, "balance": 1004.0,
    }


def test_list_curve_filters_match_list_snapshots_semantics(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store)
    rows = store.list_curve(limit=10, start="2026-03-02T10:00:02", end="2026-03-02T10:00:03")
    assert [r["profit"] for r in rows] == [3.0, 2.0]
    assert len(store.list_curve(limit=2)) == 2


def test_list_curve_never_parses_payloads(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store)

    def _boom(_payload):
        raise AssertionError("list_curve must not deserialize payload blobs")

    monkeypatch.setattr(sqlite_module, "_loads", _boom)
    assert len(store.list_curve(limit=5)) == 5


def test_daily_summary_uses_curve_columns(tmp_path):
    """get_daily_summary over list_curve matches the payload-based result."""
    from services.data_storage import DataStorage

    store = SQLiteStore(tmp_path / "ops.sqlite")
    for i, (profit, equity) in enumerate([(10.0, 110.0), (None, 90.0), (-5.0, 95.0)]):
        snap = {
            "timestamp": f"2026-03-02T10:00:0{i}", "equity": equity,
            "account": {"account_key": "A:1:s"},
            "positions": [{"symbol": "XAUUSD"}] * 2,
        }
        if profit is not None:
            snap["profit"] = profit
        store.append_snapshot(snap)
    storage = object.__new__(DataStorage)
    storage._sql = store
    summary = storage.get_daily_summary("2026-03-02")
    assert summary == {
        "date": "2026-03-02", "snapshots_count": 3,
        "max_profit": 10.0, "min_profit": -5.0, "final_profit": -5.0,
        "max_equity": 110.0, "min_equity": 90.0,
    }


def test_list_curve_converts_non_finite_numbers_to_none(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.append_snapshot({
        "timestamp": "2026-03-02T10:00:00", "profit": math.nan,
        "equity": math.inf, "balance": 100.0,
        "account": {"account_key": "A:1:s"}, "positions": [],
    })
    row = store.list_curve(limit=1)[0]
    assert row["profit"] is None
    assert row["equity"] is None
    assert row["balance"] == 100.0
