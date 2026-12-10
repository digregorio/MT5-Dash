"""F0' DST timeframe in the result key (N10/B5)."""
from __future__ import annotations

from services.dema_supertrend_indicators import run_backtest


def _bars(n=600):
    import random
    rng = random.Random(7)
    bars = []
    price = 100.0
    for i in range(n):
        price += rng.uniform(-2, 2)
        bars.append({"time": f"t{i}", "open": price - 0.5,
                     "high": price + 2, "low": price - 2, "close": price})
    return bars


def test_run_backtest_accepts_timeframe_and_keeps_legacy_key_when_empty():
    bars = _bars()
    base = run_backtest(bars, symbol="EURUSD")
    assert base["timeframe"] == ""
    assert all("M15" not in row.get("key", "") for row in base["stats"]["ranking"])

    keyed = run_backtest(bars, symbol="EURUSD", timeframe="m15")
    assert keyed["timeframe"] == "M15"
    assert keyed["stats"]["ranking"]
    for row in keyed["stats"]["ranking"]:
        assert row["key"].split("|")[1] == "M15"


def test_existing_dst_stats_contract_unchanged():
    result = run_backtest(_bars(), symbol="EURUSD", timeframe="M15")
    assert "stats" in result and "trades" in result
    assert "total_r" in result["stats"] and "ranking" in result["stats"]