"""F0' N10: tracker normalizes absent/blank timeframe instead of empty key field."""
from __future__ import annotations

from services.dema_supertrend_tracker import compute_ranking, compute_ranking_full


def _trade(**over):
    t = {"symbol": "EURUSD", "timeframe": "M15", "direction": "long",
         "entry_time": "a", "exit_time": "b", "exit_price": 1.1, "profit_r": 1.0}
    t.update(over)
    return t


def test_missing_timeframe_does_not_create_empty_key_field():
    trade = _trade()
    del trade["timeframe"]
    rows = compute_ranking([trade])
    assert rows[0]["key"] == "EURUSD|long"
    full = compute_ranking_full([trade])
    assert full[0]["key"] == "EURUSD|long"


def test_blank_lowercase_timeframe_is_normalized():
    rows = compute_ranking([_trade(timeframe=" m15 ")])
    assert rows[0]["key"] == "EURUSD|M15|long"
    rows = compute_ranking([_trade(timeframe="")])
    assert rows[0]["key"] == "EURUSD|long"