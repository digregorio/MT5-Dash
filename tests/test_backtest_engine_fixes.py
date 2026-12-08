"""F2 engine fixes: SL-first, gap fill, warmup separation, END equity."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from services.backtest.engine import BacktestEngine


def _trade(action="BUY", entry=100.0, sl=95.0, tp=110.0):
    from services.backtest.models import Trade
    return Trade(symbol="EURUSD", action=action, entry_time=datetime(2026, 1, 1),
                 entry_price=entry, exit_time=None, exit_price=None,
                 stop_loss=sl, take_profit=tp, volume=0.1)


def test_sl_wins_when_bar_touches_both_tp_and_sl():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade()
    reason, price = eng._check_exit_conditions(trade, high=115.0, low=90.0, close=105.0)
    assert reason == "SL"
    assert price == trade.stop_loss


def test_short_sl_wins_on_tie():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade(action="SELL", entry=100.0, sl=105.0, tp=90.0)
    reason, price = eng._check_exit_conditions(trade, high=110.0, low=85.0, close=100.0)
    assert reason == "SL"
    assert price == trade.stop_loss


def test_gap_long_fills_at_open_not_sl():
    """Long: gap open below stop -> fill at open (min(open, SL)), gap flag set."""
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade(action="BUY", entry=100.0, sl=100.0, tp=120.0)
    reason, price = eng._check_exit_conditions(trade, high=95.0, low=85.0, close=90.0, open=90.0)
    assert reason == "SL"
    assert price == 90.0


def test_gap_short_fills_at_open():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade(action="SELL", entry=100.0, sl=100.0, tp=80.0)
    reason, price = eng._check_exit_conditions(trade, high=115.0, low=100.0, close=110.0, open=110.0)
    assert reason == "SL"
    assert price == 110.0


def test_tp_first_policy_is_configurable():
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade()
    reason, price = eng._check_exit_conditions(trade, high=115.0, low=90.0, close=105.0,
                                               policy="tp_first")
    assert reason == "TP"


def test_no_open_trade_after_loop_is_reported_open():
    """N4/§5.6: an open trade at the end stays open with mark-to-market PnL."""
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    trade = _trade()
    trade.entry_time = datetime(2026, 1, 1)
    # The engine should provide a helper for mark-to-market.
    marked = eng._mark_to_market(trade, close=107.0, tick_size=1.0, tick_value=10.0,
                                 contract_size=1.0, point=1.0)
    assert marked["status"] == "open"
    assert marked["exit_price"] is None
    assert marked["unrealized_profit"] is not None