"""F2 N1/N2: SMT swing detection must be causal and swing_low must use min."""
from __future__ import annotations

import pandas as pd

from services.smart_money_automation.strategy_smt_divergence import CorrelationEngine


def test_swing_low_detects_valley_with_min():
    engine = CorrelationEngine()
    df = pd.DataFrame({
        "high": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        "low":  [9, 8, 7, 6, 5, 4, 5, 6, 7, 8, 9],  # valley at index 5
    })
    engine.swing_lookback = 2
    out = engine.detect_swings(df, "high", "low")
    assert out["swing_low"].iloc[5] is True or bool(out["swing_low"].iloc[5]) is True, "valley must be a swing low"


def test_swing_low_is_not_confused_with_high():
    engine = CorrelationEngine()
    engine.swing_lookback = 2
    df = pd.DataFrame({
        "high": [5, 5, 9, 5, 5, 1, 1, 1, 1, 1, 1],
        "low":  [5, 5, 9, 5, 5, 1, 1, 1, 1, 1, 1],
    })
    out = engine.detect_swings(df, "high", "low")
    # Index 2 is a swing high, not a swing low.
    assert bool(out["swing_low"].iloc[2]) is False


def test_swings_do_not_use_future_bars():
    """N1: rolling(center=True) must not leak future data into swing flags."""
    engine = CorrelationEngine()
    engine.swing_lookback = 2
    df = pd.DataFrame({
        "high": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        "low":  [9, 8, 7, 6, 5, 4, 5, 6, 7, 8, 9],
    })
    full = engine.detect_swings(df, "high", "low")
    truncated = engine.detect_swings(df.iloc[:6].copy(), "high", "low")
    # Flags at indices 0..5 must match between truncated and full history.
    for i in range(6):
        assert bool(full["swing_high"].iloc[i]) == bool(truncated["swing_high"].iloc[i]), f"swing_high leak at {i}"
        assert bool(full["swing_low"].iloc[i]) == bool(truncated["swing_low"].iloc[i]), f"swing_low leak at {i}"