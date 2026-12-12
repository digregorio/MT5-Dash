"""F0' B1/N9 + G4: structured engine failure and bars injection."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services.backtest import engine as engine_mod
from services.backtest.engine import BacktestEngine
from services.backtest.models import BacktestResult


class _Info:
    trade_tick_value = 1.0
    point = 0.00001
    trade_contract_size = 100000
    trade_tick_size = 0.00001
    volume_min = 0.01
    volume_step = 0.01
    currency_profit = "USD"


def _bars(n=120):
    out = []
    price = 1.1
    for i in range(n):
        price += 0.0001
        out.append({"time": datetime(2026, 1, 1) + timedelta(minutes=15 * i),
                    "open": price - 0.0001, "high": price + 0.001,
                    "low": price - 0.001, "close": price,
                    "tick_volume": 10, "spread": 1, "real_volume": 10})
    return out


def test_symbol_info_none_returns_typed_result_without_typeerror(monkeypatch):
    monkeypatch.setattr(
        engine_mod.mt5, "account_info",
        lambda: SimpleNamespace(server="SRV", currency="USD"),
    )
    monkeypatch.setattr(engine_mod.mt5, "symbol_select", lambda *a, **k: True)
    monkeypatch.setattr(engine_mod.mt5, "symbol_info", lambda *a, **k: None)
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    result = eng.run("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 2),
                     bars=_bars())
    assert isinstance(result, BacktestResult)
    assert result.status == "failed"
    assert result.error_code == "SYMBOL_INFO_UNAVAILABLE"
    assert result.error is not None
    assert "symbol info" in result.error.lower()
    assert result.economics_basis == "blocked"
    assert result.total_trades == 0


def test_injected_bars_bypass_mt5_fetch_and_tp_first_is_preserved(monkeypatch):
    calls = []
    monkeypatch.setattr(engine_mod.mt5, "copy_rates_range",
                        lambda *a, **k: calls.append(a) or None)
    monkeypatch.setattr(engine_mod.mt5, "symbol_select", lambda *a, **k: True)
    monkeypatch.setattr(engine_mod.mt5, "symbol_info", lambda *a, **k: _Info())
    eng = BacktestEngine(smart_money_service=None, asset_service=None)
    result = eng.run("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 2),
                     bars=_bars())
    assert calls == []
    assert result.symbol == "EURUSD"

    class T:
        action = "BUY"
        take_profit = 1.2
        stop_loss = 1.0
    reason, price = eng._check_exit_conditions(T(), high=1.3, low=0.9, close=1.1)
    assert (reason, price) == ("SL", 1.0)  # F2 B4: SL wins by default
    reason, price = eng._check_exit_conditions(T(), high=1.3, low=0.9, close=1.1, policy="tp_first")
    assert (reason, price) == ("TP", 1.2)  # legacy policy remains selectable