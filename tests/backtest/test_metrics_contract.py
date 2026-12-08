"""Versioned PF, breakeven, daily Sharpe and strict JSON contracts."""
import json
import math
import statistics
from dataclasses import asdict
from datetime import datetime

import pytest

from services.backtest.facade import BacktestService
from services.backtest.metrics import calculate_metrics
from services.backtest.models import Trade


def _trade(profit):
    now = datetime(2026, 1, 4)
    return Trade(
        symbol="X", action="BUY", entry_time=now, entry_price=100.0,
        exit_time=now, exit_price=100.0 + profit, stop_loss=95.0,
        take_profit=110.0, volume=1.0, profit=float(profit),
    )


def _metrics(profits, equity_curve=None):
    start = datetime(2026, 1, 1)
    return calculate_metrics(
        "X", 15, start, datetime(2026, 1, 4),
        1000.0, 1000.0 + sum(profits), [_trade(value) for value in profits],
        equity_curve or [], 0.0, 0.0,
    )


def test_profit_factor_and_breakeven_contract():
    all_wins = _metrics([10.0, 0.0])
    mixed = _metrics([10.0, -5.0, 0.0])
    zeros = _metrics([0.0, 0.0])

    assert all_wins.total_trades == 2 and all_wins.winning_trades == 1
    assert all_wins.losing_trades == 0 and all_wins.breakeven_trades == 1
    assert all_wins.win_rate == 50 and all_wins.profit_factor is None
    assert all_wins.metrics_version == "2"
    assert all_wins.sharpe_basis == "observed_daily_close_252"

    assert mixed.win_rate == pytest.approx(100.0 / 3.0)
    assert mixed.profit_factor == pytest.approx(2.0)
    assert mixed.avg_loss == -5 and mixed.breakeven_trades == 1

    assert zeros.profit_factor == 0 and zeros.win_rate == 0
    assert zeros.breakeven_trades == 2


def test_daily_sharpe_ignores_intraday_sample_density():
    from services.backtest.metrics import daily_sharpe

    daily = [
        (datetime(2026, 1, 1, 16), 100.0),
        (datetime(2026, 1, 2, 16), 110.0),
        (datetime(2026, 1, 3, 16), 99.0),
        (datetime(2026, 1, 4, 16), 108.9),
    ]
    with_intraday = [
        daily[0],
        (datetime(2026, 1, 2, 9), 105.0),
        daily[1],
        (datetime(2026, 1, 3, 9), 100.0),
        daily[2],
        daily[3],
    ]
    expected = statistics.mean([0.1, -0.1, 0.1]) / statistics.stdev([0.1, -0.1, 0.1]) * math.sqrt(252)

    assert daily_sharpe(daily) == pytest.approx(expected)
    assert daily_sharpe(with_intraday) == pytest.approx(expected)


@pytest.mark.parametrize(
    "curve",
    [
        [],
        [(datetime(2026, 1, 1), 100.0)],
        [(datetime(2026, 1, 1), 100.0), (datetime(2026, 1, 2), 101.0)],
        [(datetime(2026, 1, 1), 100.0), (datetime(2026, 1, 2), 100.0), (datetime(2026, 1, 3), 100.0)],
        [(datetime(2026, 1, 1), 0.0), (datetime(2026, 1, 2), 100.0), (datetime(2026, 1, 3), 101.0)],
    ],
)
def test_daily_sharpe_is_none_without_a_valid_sample(curve):
    from services.backtest.metrics import daily_sharpe

    assert daily_sharpe(curve) is None


def test_result_and_report_use_strict_json():
    curve = [
        (datetime(2026, 1, 1), 1000.0),
        (datetime(2026, 1, 2), 1010.0),
        (datetime(2026, 1, 3), 1000.0),
        (datetime(2026, 1, 4), 1010.0),
    ]
    result = _metrics([10.0, 0.0], curve)
    service = BacktestService(object(), object())

    json.dumps(asdict(result), allow_nan=False, default=str)
    json.dumps(service.generate_report(result), allow_nan=False, default=str)


def test_all_wins_report_does_not_raise():
    curve = [
        (datetime(2026, 1, 1), 1000.0),
        (datetime(2026, 1, 2), 1010.0),
        (datetime(2026, 1, 3), 1000.0),
        (datetime(2026, 1, 4), 1010.0),
    ]
    result = _metrics([10.0, 0.0], curve)
    report = BacktestService(object(), object()).generate_report(result)

    assert report["profit_factor"] == "N/D (sem perdas)"
    assert report["sharpe_ratio"] != "N/D"


def test_unavailable_sharpe_is_reported_as_not_available():
    result = _metrics([0.0, 0.0])
    report = BacktestService(object(), object()).generate_report(result)

    assert report["sharpe_ratio"] == "N/D"
