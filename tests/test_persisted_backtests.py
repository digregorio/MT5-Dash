from api import main
from services.storage.sqlite_store import SQLiteStore


def test_backtest_is_persisted_with_input_identity(monkeypatch, tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", type("Storage", (), {"sql": store})())
    bars = [{"time": f"2026-11-{i // 24 + 1:02}T{i % 24:02}:00:00", "open": 100 + i % 5,
             "high": 104 + i % 5, "low": 98 + i % 5, "close": 102 + i % 5} for i in range(220)]
    monkeypatch.setattr(main, "_dst_bars", lambda *args: bars)
    result = main.dst_backtest("X", "H1")
    run = store.get_value(f"backtest_run:{result['run_id']}")
    assert run["input_hash"]
    assert run["timeframe"] == "H1"
    assert run["result"]["bars"] == 220
    assert run["result"]["config"]["dema_length"] == 200


def test_backtest_preserves_all_trades_and_excludes_open_from_expectancy():
    from services.dema_supertrend_indicators import run_backtest
    bars = [{"time": str(i), "open": 100, "high": 111 if i % 2 else 91,
             "low": 109 if i % 2 else 89, "close": 110 if i % 2 else 90} for i in range(600)]
    result = run_backtest(bars, symbol="X", dema_length=2, atr_period=1, atr_multiplier=0.1)
    assert result["stats"]["trades"] > 200
    assert len(result["trades"]) == result["stats"]["trades"]
    closed = [t for t in result["trades"] if t["exit_price"] is not None]
    assert result["stats"]["expectancy_r"] == round(sum(t["profit_r"] for t in closed) / len(closed), 3)
