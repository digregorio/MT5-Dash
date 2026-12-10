"""Sharpe Passo 0: honest daily helper, metadata and no premature publication."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services.backtest_contract import daily_sharpe as contract_daily_sharpe
from services.backtest_contract import sharpe_v1
from services.backtest.metrics import calculate_metrics, create_empty_result, daily_sharpe
from services.backtest.models import Trade
from services.backtest.reporting import generate_report


def _trade(profit: float) -> Trade:
    return Trade(symbol="EURUSD", action="BUY", entry_time=datetime(2026, 1, 1),
                 entry_price=100, exit_time=datetime(2026, 1, 2), exit_price=110,
                 stop_loss=95, take_profit=110, volume=0.1, profit=profit)


def test_metrics_reexports_the_single_pure_contract_helper():
    assert daily_sharpe is contract_daily_sharpe


def test_sharpe_is_null_for_short_or_zero_variance_samples():
    day = datetime(2026, 1, 1)
    assert daily_sharpe([(day, 100.0), (day + timedelta(days=1), 101.0)]) is None
    assert daily_sharpe([
        (day, 100.0),
        (day + timedelta(days=1), 110.0),
        (day + timedelta(days=2), 121.0),
    ]) is None


def test_five_extra_intraday_samples_do_not_change_daily_sharpe():
    day = datetime(2026, 1, 1, 16)
    closes = [100.0, 110.0, 99.0, 108.9]
    baseline = [(day + timedelta(days=i), equity) for i, equity in enumerate(closes)]
    with_intraday = list(baseline)
    for i in range(5):
        with_intraday.append((day + timedelta(days=1, hours=-i - 1), 100.0 + i))
    assert daily_sharpe(with_intraday) == daily_sharpe(baseline)


def test_alternating_plus_minus_ten_percent_has_real_zero_sharpe():
    day = datetime(2026, 1, 1, 16)
    curve = [(day, 100.0), (day + timedelta(days=1), 110.0),
             (day + timedelta(days=2), 99.0)]
    assert daily_sharpe(curve) == pytest.approx(0.0, abs=1e-12)


def test_daily_collapse_uses_latest_timestamp_not_list_order():
    day = datetime(2026, 1, 1)
    curve = [
        (day, 100.0),
        (day + timedelta(days=1, hours=16), 110.0),
        (day + timedelta(days=1, hours=9), 500.0),  # older duplicate must be ignored
        (day + timedelta(days=2), 99.0),
    ]
    assert daily_sharpe(curve) == pytest.approx(0.0, abs=1e-12)


def test_normal_case_matches_independent_numeric_oracle():
    day = datetime(2026, 1, 1, 16)
    curve = [(day, 100.0), (day + timedelta(days=1), 110.0),
             (day + timedelta(days=2), 99.0), (day + timedelta(days=3), 108.9)]
    # mean=0.033333..., sample sd=0.1154700538, annualisation=sqrt(252)
    assert daily_sharpe(curve) == pytest.approx(4.582575694955848, abs=1e-12)


@pytest.mark.parametrize("bad_equity", [0.0, -5.0, float("nan"), float("inf")])
def test_non_positive_or_non_finite_equity_invalidates_whole_series(bad_equity):
    day = datetime(2026, 1, 1, 16)
    values = [100.0, 110.0, bad_equity, 115.0, 108.0, 120.0, 112.0, 125.0]
    curve = [(day + timedelta(days=i), value) for i, value in enumerate(values)]
    assert daily_sharpe(curve) is None


def test_equal_timestamp_uses_last_point():
    day = datetime(2026, 1, 1, 16)
    curve = [
        (day, 100.0),
        (day + timedelta(days=1), 120.0),
        (day + timedelta(days=1), 90.0),  # same timestamp: last input wins
        (day + timedelta(days=2), 99.0),
    ]
    assert daily_sharpe(curve) == pytest.approx(0.0, abs=1e-12)


def _equity_curve(returns):
    day = datetime(2026, 1, 1, 16)
    equity = 10000.0
    points = [(day, equity)]
    for index, value in enumerate(returns, 1):
        equity *= 1.0 + value
        points.append((day + timedelta(days=index), equity))
    return points


def test_calculate_metrics_publishes_same_sharpe_as_risk_stats_after_b4b():
    curve = _equity_curve([0.01, -0.005] * 15)
    trades = [_trade(10.0 if i % 2 == 0 else -5.0) for i in range(10)]
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 2, 1),
                               10000.0, curve[-1][1], trades, curve, 0.0, 0.0)
    assert result.risk_stats["sharpe_state"] == "ok"
    assert result.sharpe_ratio == result.risk_stats["sharpe"]
    assert result.sharpe_sample_days == 30
    assert result.sharpe_ratio == sharpe_v1(curve, closed_trades=10)["sharpe"]


def test_rf_annual_reaches_published_money_sharpe():
    curve = _equity_curve([0.002] * 29 + [-0.001])
    trades = [_trade(10.0 if i % 2 == 0 else -5.0) for i in range(10)]
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 2, 1),
                               10000.0, curve[-1][1], trades, curve, 0.0, 0.0,
                               rf_annual=0.0252)
    assert result.risk_stats["rf_annual"] == 0.0252
    assert result.sharpe_ratio == 52.169


def test_no_stop_and_end_kind_trades_do_not_pass_sharpe_gate():
    curve = _equity_curve([0.01, -0.005] * 15)
    no_stop = []
    for _ in range(10):
        trade = _trade(10.0)
        trade.stop_loss = trade.entry_price
        no_stop.append(trade)
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 2, 1),
                               10000.0, curve[-1][1], no_stop, curve, 0.0, 0.0)
    assert result.risk_stats["sharpe_state"] == "no_trades"

    ended = []
    for _ in range(10):
        trade = _trade(10.0)
        trade.exit_kind = "end"
        ended.append(trade)
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 2, 1),
                               10000.0, curve[-1][1], ended, curve, 0.0, 0.0)
    assert result.risk_stats["sharpe_state"] == "no_trades"


def test_calculate_metrics_suppresses_sharpe_until_b4b():
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3),
                               10000.0, 10030.0, [_trade(30.0)], [], 0.0, 0.0)
    assert result.sharpe_ratio is None
    assert result.sharpe_basis == "observed_daily_close_252_rf0"
    assert result.metrics_version == "2"
    assert result.sharpe_sample_days == 0
    assert result.profit_factor is None
    assert result.pf_state == "no_losses"


def test_empty_result_has_the_same_null_contract():
    result = create_empty_result("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3))
    assert result.sharpe_ratio is None
    assert result.sharpe_basis == "observed_daily_close_252_rf0"
    assert result.metrics_version == "2"
    assert result.sharpe_sample_days == 0
    assert result.profit_factor is None
    assert result.pf_state == "no_trades"


def test_report_never_formats_none_as_a_number():
    result = create_empty_result("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3))
    report = generate_report(result)
    assert report["sharpe_ratio"] == "N/D"
    assert report["profit_factor"] == "N/D (sem trades)"
    assert report["pf_state"] == "no_trades"
    assert report["sharpe_basis"] == "observed_daily_close_252_rf0"
    assert report["metrics_version"] == "2"
    assert report["sharpe_sample_days"] == 0


def test_profit_factor_label_distinguishes_all_breakeven():
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3),
                               10000.0, 10000.0, [_trade(0.0), _trade(0.0)], [], 0.0, 0.0)
    assert result.pf_state == "all_breakeven"
    assert generate_report(result)["profit_factor"] == "N/D (somente breakeven)"


def test_breakeven_is_counted_and_excluded_from_win_rate_denominator():
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3),
                               10000.0, 10010.0,
                               [_trade(10.0), _trade(0.0), _trade(0.0)], [], 0.0, 0.0)
    assert result.total_trades == 3
    assert result.breakeven_trades == 2
    assert result.winning_trades == 1
    assert result.losing_trades == 0
    assert result.win_rate == 100.0  # wins / (wins + losses), legacy percentage
