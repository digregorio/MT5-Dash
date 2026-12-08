"""F1 persistence: indexed runs + deduplicated bar snapshots."""
from __future__ import annotations

import random

from services.storage.sqlite_store import SQLiteStore


def _bars(n=30, seed=1):
    rng = random.Random(seed)
    bars = []
    price = 100.0
    for i in range(n):
        price += rng.uniform(-1, 1)
        bars.append({"time": f"t{i}", "open": price, "high": price + 1,
                     "low": price - 1, "close": price})
    return bars


def _envelope(run_id, input_hash, **over):
    env = {
        "run_id": run_id, "status": "succeeded", "strategy": "DST",
        "symbol": "EURUSD", "timeframe": "M15", "unit": "R",
        "created_at": f"2026-01-01T00:00:{run_id[-2:]}",
        "input_hash": input_hash, "canonical_stats": {"closed_trades": 1},
        "native_stats": {"trades": 1}, "trades": [{"profit_r": 1.0}],
        "versions": {"engine": "dst", "strategy": "1", "adapter": "1"},
        "data_quality": {"requested_bars": 30, "served_bars": 30, "truncated": False},
        "costs": {"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
        "params": {}, "execution": {}, "warnings": [], "error": None,
        "ranking_key": "DST|EURUSD|M15|both", "source": "fake",
    }
    env.update(over)
    return env


def test_save_snapshot_once_and_list_after_reopen(tmp_path):
    path = tmp_path / "ops.sqlite"
    store = SQLiteStore(path)
    bars = _bars()
    h1 = store.save_backtest_bars_snapshot(bars)
    h2 = store.save_backtest_bars_snapshot(bars)
    assert h1 == h2
    assert store.count_backtest_snapshots() == 1

    e1 = _envelope("run-01", h1)
    e2 = _envelope("run-02", h1)
    store.save_backtest_run(e1)
    store.save_backtest_run(e2)

    reopened = SQLiteStore(path)
    got = reopened.get_backtest_run("run-01")
    assert got["run_id"] == "run-01"
    assert got["input_hash"] == h1
    assert got["bars"] == bars

    listed = reopened.list_backtest_runs(strategy="DST", symbol="EURUSD",
                                          timeframe="M15", limit=1, offset=0)
    assert [r["run_id"] for r in listed] == ["run-02"]
    assert len(reopened.list_backtest_runs(strategy="DST", limit=10, offset=1)) == 1
    assert reopened.list_backtest_runs(symbol="XAUUSD", limit=10) == []


def test_legacy_inline_input_bars_remain_readable(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.set_value("backtest_run:legacy", {
        "run_id": "legacy", "strategy": "DST", "timeframe": "M15",
        "input_hash": "abc", "input_bars": _bars(5), "result": {"stats": {}},
    })
    got = store.get_backtest_run("legacy")
    assert got["legacy"] is True
    assert len(got["bars"]) == 5
    assert got["result"] == {"stats": {}}


def test_failed_run_is_persisted(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    env = _envelope("run-03", "h", status="failed",
                    error={"code": "DATA", "message": "no bars"})
    store.save_backtest_run(env)
    got = store.get_backtest_run("run-03")
    assert got["status"] == "failed"
    assert got["error"] == {"code": "DATA", "message": "no bars"}