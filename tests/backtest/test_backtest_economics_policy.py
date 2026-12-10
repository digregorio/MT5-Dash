from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from services.backtest.facade import BacktestService
from services.backtest.models import Trade
from services.backtest.profit import calculate_trade_profit
from test_execution_policy import MtfEntry, _mtf_config


class _Policy:
    def __init__(self, basis="verified_metadata", directional=False):
        self.basis = basis
        self.directional = directional

    def resolve(self, symbol, server, account_currency):
        verified = self.basis == "verified_metadata"
        return {
            "economics_version": "1",
            "economics_basis": self.basis,
            "directional": self.directional if verified else False,
            "evidence": "test" if verified else None,
            "evidence_scope": "test" if verified else None,
            "economics_reason": "verified" if verified else "symbol_not_verified",
        }


def _info(currency="JPY", **overrides):
    values = dict(
        trade_tick_value=10.0,
        trade_tick_value_profit=10.0,
        trade_tick_value_loss=10.0,
        point=1.0,
        trade_contract_size=1.0,
        trade_tick_size=1.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        currency_profit=currency,
    )
    values.update(overrides)
    return NS(**values)


def _run(env, monkeypatch, info, policy):
    env.engine.economics_policy = policy
    monkeypatch.setattr(env.module, "get_strategy_config", _mtf_config)
    calls = []

    def symbol_info(symbol):
        calls.append(symbol)
        return info if symbol == "FAKE_DATA_FX" else None

    monkeypatch.setattr(env.module.mt5, "symbol_info", symbol_info)
    monkeypatch.setattr(env.module.mt5, "account_info", lambda: NS(currency="USD", server="SRV"))
    return env.engine.run(
        "FAKE_DATA_FX", 15, env.start, env.start.replace(day=2),
        initial_balance=1000.0, strategy=MtfEntry(),
    ), calls


def test_verified_foreign_metadata_runs_without_fx(engine_env, monkeypatch):
    result, calls = _run(engine_env, monkeypatch, _info("JPY"), _Policy())

    assert result.error is None
    assert result.total_profit == pytest.approx(-5.0)
    assert result.economics_version == "1"
    assert result.economics_basis == "verified_metadata"
    assert result.costs == "gross"
    assert result.spread_points == 0.0
    assert calls == ["FAKE_DATA_FX"]


def test_unverified_symbol_is_blocked_even_same_currency(engine_env, monkeypatch):
    result, _ = _run(engine_env, monkeypatch, _info("USD"), _Policy("blocked"))

    assert result.error and "economics" in result.error.lower()
    assert result.trades == []
    assert result.economics_basis == "blocked"
    assert result.economics_version == "1"


def test_directional_symbol_requires_both_tick_values(engine_env, monkeypatch):
    result, _ = _run(
        engine_env, monkeypatch,
        _info("JPY", trade_tick_value_loss=None),
        _Policy(directional=True),
    )

    assert result.error and "directional" in result.error.lower()
    assert result.trades == []


def test_directional_symbol_uses_loss_value(engine_env, monkeypatch):
    result, _ = _run(
        engine_env, monkeypatch,
        _info("JPY", trade_tick_value_profit=12.0, trade_tick_value_loss=20.0),
        _Policy(directional=True),
    )

    assert result.error is None
    assert result.total_profit == pytest.approx(-10.0)


def test_result_report_declare_economics_and_gross_cost(engine_env, monkeypatch):
    result, _ = _run(engine_env, monkeypatch, _info("JPY"), _Policy())

    report = BacktestService(object(), object()).generate_report(result)

    assert report["economics_version"] == "1"
    assert report["economics_basis"] == "verified_metadata"
    assert report["costs"] == "gross"
    assert report["spread_points"] == 0.0


@pytest.mark.parametrize("action,exit_price,expected", [
    ("BUY", 110.0, 100.0),
    ("BUY", 90.0, -150.0),
    ("SELL", 90.0, 100.0),
    ("SELL", 110.0, -150.0),
])
def test_profit_selects_directional_values(action, exit_price, expected):
    trade = Trade(
        symbol="TEST", action=action, entry_time=datetime(2026, 1, 1),
        entry_price=100.0, exit_time=None, exit_price=None,
        stop_loss=0.0, take_profit=0.0, volume=0.5,
    )

    profit = calculate_trade_profit(
        trade, exit_price, tick_size=1.0, tick_value=10.0,
        contract_size=1.0, tick_value_profit=20.0, tick_value_loss=30.0,
    )

    assert profit == pytest.approx(expected)
