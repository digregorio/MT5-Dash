"""Sharpe v1 S1-S9: pure risk_stats with explicit states and gates."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services.backtest_contract import sharpe_v1


def _curve(returns):
    day = datetime(2026, 1, 1, 16)
    equity = 100.0
    points = [(day, equity)]
    for index, value in enumerate(returns, 1):
        equity *= 1.0 + value
        points.append((day + timedelta(days=index), equity))
    return points


def test_flat_equity_is_zero_variance_with_flat_fraction_one():
    result = sharpe_v1(_curve([0.0] * 40), closed_trades=10)
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "zero_variance"
    assert result["flat_fraction"] == 1.0


def test_constant_positive_returns_are_not_infinite_sharpe():
    result = sharpe_v1(_curve([0.001] * 30), closed_trades=10)
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "zero_variance"


def test_real_zero_is_published_when_sample_and_deviation_are_valid():
    result = sharpe_v1(_curve([0.01, -0.01] * 20), closed_trades=10)
    assert result["sharpe"] == 0.0
    assert result["sharpe_state"] == "ok"
    assert result["n_returns"] == 40


def test_normal_case_and_rf_shift_match_s9_oracles():
    curve = _curve([0.002] * 29 + [-0.001])
    normal = sharpe_v1(curve, closed_trades=10)
    assert normal["sharpe"] == pytest.approx(55.067, abs=1e-9)
    assert normal["sharpe_state"] == "ok"
    shifted = sharpe_v1(curve, closed_trades=10, rf_annual=0.0252)
    assert shifted["sharpe"] == pytest.approx(52.169, abs=1e-9)
    assert shifted["rf_annual"] == 0.0252


def test_short_sample_is_insufficient():
    result = sharpe_v1(_curve([0.01, -0.005] * 14 + [0.01]), closed_trades=10)
    assert result["n_returns"] == 29
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "insufficient_sample"


def test_too_few_closed_trades_is_insufficient_even_with_200_returns():
    result = sharpe_v1(_curve([0.01, -0.005] * 100), closed_trades=9)
    assert result["n_returns"] == 200
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "insufficient_sample"


def test_ruin_has_explicit_non_positive_equity_state():
    points = _curve([0.01, -0.005] * 10)
    points.append((points[-1][0] + timedelta(days=1), 0.0))
    result = sharpe_v1(points, closed_trades=10)
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "non_positive_equity"


def test_no_trades_has_distinct_state():
    result = sharpe_v1([], closed_trades=0)
    assert result["sharpe"] is None
    assert result["sharpe_state"] == "no_trades"
    assert result["n_returns"] == 0


def test_degenerate_flat_is_visible_but_not_ok():
    result = sharpe_v1(_curve([0.0] * 20 + [0.01, -0.01] * 5), closed_trades=10)
    assert result["sharpe"] == 0.0
    assert result["sharpe_state"] == "degenerate_flat"
    assert result["flat_fraction"] == pytest.approx(2 / 3)


def test_initial_balance_is_preserved_as_e0_anchor_on_first_day():
    curve = _curve([0.01, -0.005] * 14 + [0.01])
    anchor = (curve[0][0].replace(hour=0, minute=0), curve[0][1])
    result = sharpe_v1([anchor] + curve, closed_trades=10)
    assert result["n_returns"] == 30
    assert result["sharpe_state"] == "ok"


def test_nonzero_low_volatility_is_not_zero_variance():
    result = sharpe_v1(_curve([1e-13, 2e-13] * 15), closed_trades=10)
    assert result["sharpe_state"] == "ok"
    assert result["sharpe"] is not None


def test_r_unit_does_not_emit_sharpe():
    assert sharpe_v1(_curve([0.01, -0.005] * 20), closed_trades=10, unit="R") is None
