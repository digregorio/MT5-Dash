"""One-off repair for DEMA Supertrend trades orphaned by worker restarts."""
from __future__ import annotations

import copy
import json

import pytest

from scripts.repair_dst_ledger import repair
from services.dema_supertrend_tracker import compute_ranking, compute_ranking_full, overall_stats
from services.storage.sqlite_store import SQLiteStore


STATE_KEY = "dst_trades_state"


def _closed(*, trade_id="dst-closed", profit_r=2.0):
    return {
        "id": trade_id, "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
        "entry_time": "t000", "entry_price": 100.0, "stop": 98.0,
        "exit_time": "t001", "exit_price": 104.0, "exit_reason": "supertrend_exit",
        "profit_r": profit_r,
    }


def _open(trade_id, *, entry_time="t399", direction="long", stop=98.0):
    return {
        "id": trade_id, "symbol": "XAUUSD", "timeframe": "M15", "direction": direction,
        "entry_time": entry_time, "entry_price": 100.0, "stop": stop,
        "exit_time": None, "exit_price": None, "exit_reason": "open", "profit_r": 0.0,
    }


def _store_with(tmp_path, *, orphans, open_trades, closed):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    orphan_trades = [_open(f"dst-orphan-{n}", entry_time=f"t{n:03}") for n in range(orphans)]
    real_open = [_open(f"dst-open-{n}") for n in range(open_trades)]
    closed_trades = [_closed(trade_id=f"dst-closed-{n}") for n in range(closed)]
    store.set_value(STATE_KEY, {
        "trades": [*orphan_trades, *real_open, *closed_trades],
        "open": {f"XAUUSD|M15|{n}": trade for n, trade in enumerate(real_open)},
        "last_bar": {}, "seq": orphans + open_trades + closed,
    })
    return store


def _save_replay_store(tmp_path, *, direction="long", stop=98.0, close=90.0, low=97.5, high=100.5):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    trade = _open("dst-orphan", direction=direction, stop=stop)
    store.set_value(STATE_KEY, {"trades": [trade], "open": {}, "last_bar": {}, "seq": 1})
    bars = [
        {"time": f"t{i:03}", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
        for i in range(400)
    ]
    bars.append({"time": "t400", "open": 100.0, "high": high, "low": low, "close": close})
    store.upsert_bars("XAUUSD", "M15", bars, keep=0)
    return store


def _store_with_bars_hitting_stop(tmp_path):
    return _save_replay_store(tmp_path)


def test_dry_run_counts_orphans_and_writes_nothing(tmp_path):
    store = _store_with(tmp_path, orphans=2, open_trades=1, closed=1)
    before = json.dumps(store.get_value(STATE_KEY), sort_keys=True)
    def unexpected_write(key, value):
        raise AssertionError(f"dry run attempted to write {key}")

    store.set_value = unexpected_write
    report = repair(store)
    assert report == {"orphans": 2, "replayed": 0, "quarantined": 2, "backup_key": None}
    assert json.dumps(store.get_value(STATE_KEY), sort_keys=True) == before


def test_quarantine_marks_orphans_and_keeps_real_open_trades(tmp_path):
    store = _store_with(tmp_path, orphans=2, open_trades=1, closed=1)
    original = copy.deepcopy(store.get_value(STATE_KEY))
    report = repair(store, apply=True)
    state = store.get_value(STATE_KEY)
    assert report["quarantined"] == 2 and store.get_value(report["backup_key"]) is not None
    assert report["backup_key"].startswith("dst_trades_state_backup_")
    assert store.get_value(report["backup_key"]) == original
    quarantined = [t for t in state["trades"] if t["id"].startswith("dst-orphan")]
    assert all(t.get("excluded") for t in quarantined)
    assert all(t["exit_reason"] == "unknown_restart" for t in quarantined)
    assert all(t["exit_time"] == t["entry_time"] and t["exit_price"] == t["entry_price"] for t in quarantined)
    assert all(t["profit_r"] == 0.0 for t in quarantined)
    real_open = next(t for t in state["trades"] if t["id"] == "dst-open-0")
    assert real_open == original["trades"][2]
    assert state["open"] == original["open"] and len(state["open"]) == 1
    assert next(t for t in state["trades"] if t["id"] == "dst-closed-0") == original["trades"][3]


def test_excluded_trades_do_not_count_in_stats():
    trades = [
        _closed(profit_r=2.0),
        {**_closed(trade_id="dst-excluded-closed", profit_r=0.0), "excluded": True},
        {**_open("dst-excluded-open"), "excluded": True},
    ]
    stats = overall_stats(trades)
    assert stats["closed_trades"] == 1 and stats["total_r"] == 2.0 and stats["open_trades"] == 0


@pytest.mark.parametrize("ranking_function", [compute_ranking, compute_ranking_full])
def test_excluded_trades_do_not_count_in_rankings(ranking_function):
    trades = [
        _closed(profit_r=2.0),
        {**_closed(trade_id="dst-excluded", profit_r=-100.0), "excluded": True},
    ]
    ranking = ranking_function(trades)
    assert len(ranking) == 1
    assert ranking[0]["trades"] == 1 and ranking[0]["total_r"] == 2.0
    assert ranking[0]["wins"] == 1 and ranking[0]["losses"] == 0


def test_replay_closes_an_orphan_at_the_stop(tmp_path):
    store = _store_with_bars_hitting_stop(tmp_path)
    report = repair(store, mode="replay", apply=True)
    trade = store.get_value(STATE_KEY)["trades"][0]
    assert report["replayed"] == 1 and report["quarantined"] == 0
    assert trade["exit_reason"] == "stop_loss" and trade["exit_price"] == 98.0
    assert trade["profit_r"] == -1.0 and not trade.get("excluded")
    assert trade["exit_time"] == "t400"


def test_replay_stop_wins_over_opposite_supertrend_on_the_same_bar_for_short(tmp_path):
    store = _save_replay_store(
        tmp_path, direction="short", stop=102.0, close=110.0, low=99.5, high=102.5,
    )
    repair(store, mode="replay", apply=True)
    trade = store.get_value(STATE_KEY)["trades"][0]
    assert trade["exit_reason"] == "stop_loss" and trade["exit_price"] == 102.0
    assert trade["profit_r"] == -1.0


def test_replay_closes_at_close_on_opposite_supertrend(tmp_path):
    store = _save_replay_store(tmp_path, stop=80.0, close=90.0, low=89.0, high=100.5)
    repair(store, mode="replay", apply=True)
    trade = store.get_value(STATE_KEY)["trades"][0]
    assert trade["exit_reason"] == "supertrend_exit" and trade["exit_price"] == 90.0
    assert trade["profit_r"] == -0.5 and not trade.get("excluded")


def test_replay_quarantines_when_cached_bars_cannot_decide(tmp_path):
    store = _store_with(tmp_path, orphans=1, open_trades=1, closed=0)
    store.upsert_bars("XAUUSD", "M15", [
        {"time": "t001", "open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0},
    ], keep=0)
    report = repair(store, mode="replay", apply=True)
    orphan = store.get_value(STATE_KEY)["trades"][0]
    real_open = store.get_value(STATE_KEY)["trades"][1]
    assert report["replayed"] == 0 and report["quarantined"] == 1
    assert orphan["exit_reason"] == "unknown_restart" and orphan["excluded"] is True
    assert real_open["exit_price"] is None and not real_open.get("excluded")


def test_replay_dry_run_counts_result_without_writing_state_or_backup(tmp_path):
    store = _store_with_bars_hitting_stop(tmp_path)
    original = store.get_value(STATE_KEY)
    report = repair(store, mode="replay")
    assert report == {"orphans": 1, "replayed": 1, "quarantined": 0, "backup_key": None}
    assert store.get_value(STATE_KEY) == original


def test_repair_rejects_an_unknown_mode_without_writing(tmp_path):
    store = _store_with(tmp_path, orphans=1, open_trades=0, closed=0)
    original = store.get_value(STATE_KEY)
    with pytest.raises(ValueError, match="unknown repair mode"):
        repair(store, mode="invalid", apply=True)
    assert store.get_value(STATE_KEY) == original
