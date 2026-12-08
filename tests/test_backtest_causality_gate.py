"""F2 gate: signal at i must be identical with truncated vs full history.

The gate runs out of process of the API (uses MT5-bound strategies). A strategy
whose signal at bar i changes when future bars are appended is non-causal and
must not be certified for backtest use.
"""
from __future__ import annotations

import pytest

from services.backtest.causality import check_causality


class _ToyStrategy:
    """Toy causal strategy: signal = close > SMA(3) of previous closes."""

    def prepare_data(self, df):
        import pandas as pd
        closes = [float(c) for c in df["close"]]
        self._sma = [sum(closes[max(0, i - 3):i]) / max(1, len(closes[max(0, i - 3):i]))
                     for i in range(len(closes))]

    def check_entry(self, df, i, **kwargs):
        if i == 0:
            return None
        return {"action": "BUY"} if df.iloc[i]["close"] > self._sma[i] else None


class _LookaheadStrategy:
    """Non-causal: signal depends on the max of the whole series (future)."""

    def prepare_data(self, df):
        # Stores the future max of the whole series passed in.
        self._future_max = float(df["high"].max())

    def check_entry(self, df, i, **kwargs):
        # Fires only when the bar is near the future max of the whole series.
        # With truncated history, _future_max is smaller -> signal differs.
        return {"action": "BUY"} if float(df.iloc[i]["high"]) >= self._future_max else None


def test_causal_toy_strategy_passes():
    import pandas as pd
    df = pd.DataFrame([{"high": i + 1, "close": i, "low": i - 1} for i in range(30)])
    result = check_causality(_ToyStrategy(), df, indices=[10, 15, 20, 25])
    assert result["causal"] is True
    assert result["checked"] == 4
    assert result["mismatches"] == []


def test_lookahead_strategy_fails():
    import pandas as pd
    df = pd.DataFrame([{"high": i + 1, "close": i, "low": i - 1} for i in range(30)])
    result = check_causality(_LookaheadStrategy(), df, indices=[5, 10, 20])
    assert result["causal"] is False
    assert result["mismatches"], "lookahead must be detected"


def test_gate_accepts_new_instance_each_call():
    import pandas as pd
    df = pd.DataFrame([{"high": i + 1, "close": i, "low": i - 1} for i in range(12)])
    calls = []

    class Stateful(_ToyStrategy):
        def prepare_data(self, d):
            calls.append(len(d))
            super().prepare_data(d)

    result = check_causality(Stateful(), df, indices=[5, 8])
    assert len(calls) == 2 * len([5, 8])
    assert all(n <= len(df) for n in calls)


def test_empty_or_tiny_df_is_untestable_not_causal():
    import pandas as pd
    df = pd.DataFrame([{"high": 1, "close": 1, "low": 1}])
    result = check_causality(_ToyStrategy(), df, indices=[])
    assert result["causal"] is False
    assert result["reason"] == "not_testable"


def test_gate_on_real_strategies_reports_per_class():
    """Smoke: gate runs on the registered classes (no MT5 session needed)."""
    import pandas as pd
    from services.strategy_factory import StrategyFactory
    df = pd.DataFrame([
        {"time": pd.Timestamp("2026-01-01") + pd.Timedelta(minutes=15 * i),
         "open": 1.1 + i * 0.0001, "high": 1.11 + i * 0.0001,
         "low": 1.09 + i * 0.0001, "close": 1.1 + i * 0.0001,
         "tick_volume": 10, "spread": 1, "real_volume": 10}
        for i in range(80)
    ])
    results = {}
    for meta in StrategyFactory.get_registry():
        strategy = StrategyFactory.create_strategy(meta.class_name)
        if strategy is None:
            results[meta.class_name] = "not_instantiable"
            continue
        try:
            results[meta.class_name] = check_causality(strategy, df, indices=[40, 60])["causal"]
        except Exception as exc:  # noqa: BLE001
            results[meta.class_name] = f"error:{type(exc).__name__}"
    # Gate must return a per-class verdict, never silently certify.
    assert len(results) == len(StrategyFactory.get_registry())
    assert all(isinstance(v, (bool, str)) for v in results.values())