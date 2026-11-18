from datetime import datetime, timedelta

from services.ict.ideas import _run_trade
from services.dema_supertrend_indicators import run_backtest


def test_breakeven_arms_after_bar_and_stop_wins_same_bar_ambiguity():
    start = datetime(2026, 11, 1)
    bars = [(start, 111, 95, 108, 5), (start + timedelta(minutes=5), 109, 99, 101, 5)]
    result = _run_trade(bars, 0, 100, 90, 130, 60, True, True, breakeven_r=1)
    assert result["r"] == 0
    assert result["status"] == "breakeven"
    assert _run_trade([(start, 111, 89, 100, 5)], 0, 100, 90, 130, 60, True, True, breakeven_r=1)["r"] == -1
    assert _run_trade(bars[:1], 0, 100, 90, 130, 60, True, True, breakeven_r=1)["status"] == "open"


def test_dst_stop_only_and_min_hold_ignore_early_flips_but_never_stops(monkeypatch):
    from services import dema_supertrend_indicators as ind
    bars = [{"time": str(i), "open": 100, "high": 111 if i % 2 else 91,
             "low": 109 if i % 2 else 89, "close": 110 if i % 2 else 90} for i in range(60)]
    # Pin indicator output so the execution policy sees flips before a distant stop.
    monkeypatch.setattr(ind, "supertrend", lambda rows, *args: [ind.SupertrendPoint(1 if i % 2 else -1, 50, 50, 150, True) for i in range(len(rows))])
    baseline = run_backtest(bars, symbol="X", dema_length=2, atr_period=1, atr_multiplier=10)
    stop_only = run_backtest(bars, symbol="X", dema_length=2, atr_period=1, atr_multiplier=10, exit_mode="stop_only")
    held = run_backtest(bars, symbol="X", dema_length=2, atr_period=1, atr_multiplier=10, min_hold_bars=5)
    assert baseline["stats"]["trades"] > held["stats"]["trades"] > stop_only["stats"]["trades"]
    assert stop_only["stats"]["open_trades"] == 1
    stopped = run_backtest(bars + [{"time": "60", "open": 100, "high": 160, "low": 40, "close": 100}],
                           symbol="X", dema_length=2, atr_period=1, exit_mode="stop_only")
    assert stopped["trades"][0]["exit_reason"] == "stop_loss"


def test_experiment_persists_inputs_results_and_calibration_without_live_mutation(tmp_path):
    from services.exit_experiments import run_experiments
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.set_value("ict_calibration", {"sentinel": True})
    report = run_experiments(store)
    saved = store.get_value(f"exit_experiment:{report['run_id']}")
    assert saved["method"]["breakeven_activation"] == "next_bar"
    assert saved["calibration"]["limit"]["ship"] is False
    assert saved["input_hash"]
    assert store.get_value("ict_calibration") == {"sentinel": True}


def test_experiment_excludes_entries_before_cached_path(tmp_path):
    from services.exit_experiments import run_experiments
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([{"idea_id": "old", "source": "replay", "symbol": "X", "timeframe": "M15", "direction": "long", "state": "stop",
                         "zone_entry": {"at": "2026-10-01T00:00:00", "price": 100},
                         "levels": {"entry_ref": 100, "stop": 90, "target": 130}}])
    store.upsert_bars("X", "M15", [{"time": "2026-11-16T00:00:00", "open": 100, "high": 140, "low": 95, "close": 135}])
    report = run_experiments(store)
    assert report["ict"]["limit"]["paired_n"] == 0
    assert report["excluded"][0]["reason"] == "entry_path_not_covered"


def test_experiment_excludes_unobserved_interval_before_exit(tmp_path):
    from services.exit_experiments import run_experiments
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([{"idea_id": "gap", "source": "replay", "symbol": "X", "timeframe": "M15", "direction": "long", "state": "stop",
                         "zone_entry": {"at": "2026-11-16T00:00:00", "price": 100},
                         "levels": {"entry_ref": 100, "stop": 90, "target": 130}}])
    store.upsert_bars("X", "M15", [
        {"time": "2026-11-16T00:00:00", "open": 100, "high": 105, "low": 95, "close": 100},
        {"time": "2026-11-16T01:00:00", "open": 100, "high": 140, "low": 95, "close": 135}])
    report = run_experiments(store)
    assert report["ict"]["limit"]["paired_n"] == 0
    assert report["excluded"][0]["reason"] == "intermediate_path_not_covered"
