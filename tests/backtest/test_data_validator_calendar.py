"""N8: validation calendars selected by asset class (forex 5/7, crypto 24/7)."""
from __future__ import annotations

from datetime import datetime

import MetaTrader5 as mt5
import pandas as pd
import pytest

from services.backtest.data_validator import (
    _detect_gaps,
    _estimate_expected_bars,
    validate_backtest_data,
)


def test_crypto_expects_bars_on_all_seven_days_while_forex_uses_five():
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 7)
    assert _estimate_expected_bars(start, end, mt5.TIMEFRAME_H1, asset_class="forex") == 120
    assert _estimate_expected_bars(start, end, mt5.TIMEFRAME_H1, asset_class="crypto") == 168


def test_asset_class_is_inferred_from_symbol():
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 7)
    bars = pd.DataFrame({"time": pd.date_range(start, periods=120, freq="h")})
    report = validate_backtest_data("BTCUSD", mt5.TIMEFRAME_H1, start, end, df=bars)
    assert report.asset_class == "crypto"
    assert report.calendar == "24/7"
    assert report.expected_bars == 168


def test_explicit_asset_class_overrides_symbol_inference():
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 7)
    bars = pd.DataFrame({"time": pd.date_range(start, periods=120, freq="h")})
    report = validate_backtest_data("EURUSD", mt5.TIMEFRAME_H1, start, end, df=bars,
                                    asset_class="crypto")
    assert report.asset_class == "crypto"
    assert report.expected_bars == 168


def test_weekend_gap_is_expected_for_forex_but_anomalous_for_crypto():
    df = pd.DataFrame({"time": [datetime(2026, 1, 2, 22), datetime(2026, 1, 4, 22)]})
    _, forex_weekend, forex_unexpected = _detect_gaps(df, mt5.TIMEFRAME_H1, asset_class="forex")
    _, crypto_weekend, crypto_unexpected = _detect_gaps(df, mt5.TIMEFRAME_H1, asset_class="crypto")
    assert (forex_weekend, forex_unexpected) == (1, 0)
    assert (crypto_weekend, crypto_unexpected) == (0, 1)


def test_unknown_asset_class_is_rejected_instead_of_using_wrong_calendar():
    start = datetime(2026, 1, 1)
    with pytest.raises(ValueError, match="asset_class"):
        _estimate_expected_bars(start, start, mt5.TIMEFRAME_H1, asset_class="unknown-market")
