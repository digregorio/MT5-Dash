"""F2 B3 legacy: no artificial gross_loss=1; no-loss PF is inf, not 30."""
from __future__ import annotations

from datetime import datetime

from services.backtest.metrics import calculate_metrics
from services.backtest.models import Trade


def _trade(profit):
    return Trade(symbol="EURUSD", action="BUY", entry_time=datetime(2026, 1, 1),
                 entry_price=100, exit_time=datetime(2026, 1, 2), exit_price=110,
                 stop_loss=95, take_profit=110, volume=0.1, profit=profit)


def test_no_losses_does_not_use_gross_loss_one():
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3),
                               10000.0, 10030.0, [_trade(30.0)], [], 0.0, 0.0)
    assert result.profit_factor == float("inf")


def test_breakeven_not_counted_as_loss():
    result = calculate_metrics("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 3),
                               10000.0, 10000.0, [_trade(0.0), _trade(10.0)], [], 0.0, 0.0)
    # 0.0 profit is not a win nor a loss; total_trades still counts it.
    assert result.total_trades == 2
    assert result.winning_trades == 1
    assert result.losing_trades == 0