"""B4a: normal and END closes share equity/DD updates and timestamp upsert."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from services.backtest import engine as engine_mod
from services.backtest.engine import BacktestEngine
from services.economics_policy import EconomicsPolicy


class _Info:
    trade_tick_value = 1.0
    trade_tick_value_profit = 1.0
    trade_tick_value_loss = 1.0
    point = 0.00001
    trade_contract_size = 100000
    trade_tick_size = 0.00001
    volume_min = 0.01
    volume_step = 0.01
    currency_profit = "USD"


def _engine():
    policy = EconomicsPolicy({
        "schema_version": "mt5-economics-policy/1",
        "economics_version": "1",
        "server": "SRV",
        "account_currency": "USD",
        "symbols": {"EURUSD": {
            "economics_version": "1",
            "economics_basis": "verified_metadata",
            "directional": True,
            "evidence": "two-stable-runs",
            "evidence_scope": "test-scope",
        }},
    })
    return BacktestEngine(None, None, economics_policy=policy)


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


class _Automation:
    def __init__(self, *args, **kwargs):
        self.min_confluence_score = 60
        self.default_volume = 0.1

    def generate_signal(self, symbol, timeframe, smart_money_data):
        return SimpleNamespace(
            confluence_score=100, action="BUY", entry_price_smart=None,
            stop_loss=0.5, stop_loss_advanced=None,
            take_profit=1000.0, take_profit_advanced=None, volume=0.1,
        )


def test_end_close_has_one_final_point_and_updates_balance(monkeypatch):
    monkeypatch.setattr(
        engine_mod.mt5, "account_info",
        lambda: SimpleNamespace(server="SRV", currency="USD"),
    )
    monkeypatch.setattr(engine_mod.mt5, "symbol_select", lambda *a, **k: True)
    monkeypatch.setattr(engine_mod.mt5, "symbol_info", lambda *a, **k: _Info())
    monkeypatch.setattr(engine_mod, "SmartMoneyAutomation", _Automation)
    eng = _engine()
    monkeypatch.setattr(eng, "_get_smart_money_data_for_backtest", lambda *a: {"ok": True})

    result = eng.run("EURUSD", 15, datetime(2026, 1, 1), datetime(2026, 1, 2),
                     bars=_bars())

    assert result.total_trades == 1
    trade = result.trades[0]
    assert trade.exit_reason == "END"
    assert trade.forced_end is True
    assert result.equity_curve[-1][1] == 10000.0 + trade.profit
    timestamps = [point[0] for point in result.equity_curve]
    assert len(timestamps) == len(set(timestamps)), "final timestamp must be upserted, not duplicated"
