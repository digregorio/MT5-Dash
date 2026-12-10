"""F2 B7/B2/N3/B11: cache per run, warmup, SMC-continue, dropna."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from services.backtest.engine import BacktestEngine


def test_context_cache_is_per_instance():
    a = BacktestEngine(smart_money_service=None, asset_service=None)
    b = BacktestEngine(smart_money_service=None, asset_service=None)
    a._context_cache["k"] = "a"
    assert "k" not in b._context_cache


def test_backtest_states_reset_per_run():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    eng._backtest_states = {"EURUSD_15": object()}
    eng._reset_run_state()
    assert eng._backtest_states == {}


def test_loop_starts_at_analysis_start_idx():
    """B2/§5.6: warmup bars must not produce counted trades."""
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    df = pd.DataFrame({"time": pd.date_range("2026-01-01", periods=200, freq="15min")})
    idx = eng._analysis_start_index(df, datetime(2026, 1, 3))
    # First bar on/after Jan 3 -> index 192
    assert idx == 192


def test_empty_dropna_raises_structured_error():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    with pytest.raises(ValueError, match="dropna|empty"):
        eng._ensure_non_empty_after_resample(pd.DataFrame(columns=["open", "close"]))