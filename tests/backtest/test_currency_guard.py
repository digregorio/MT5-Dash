"""No invented FX or plausible P&L when account currency is unverified."""
from types import SimpleNamespace as NS

import pytest

from test_execution_policy import MtfEntry, _mtf_config


class _BlockedPolicy:
    def resolve(self, symbol, server, account_currency):
        return {
            "economics_version": "1",
            "economics_basis": "blocked",
            "directional": False,
            "evidence": None,
            "evidence_scope": None,
            "economics_reason": "symbol_not_verified",
        }


def _info(currency, *, tick_size=1.0, tick_value=10.0):
    return NS(
        trade_tick_value=tick_value,
        point=1.0,
        trade_contract_size=1.0,
        trade_tick_size=tick_size,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        currency_profit=currency,
    )


def _run(env, monkeypatch, info, account):
    calls = []
    monkeypatch.setattr(env.module, "get_strategy_config", _mtf_config)

    def symbol_info(symbol):
        calls.append(symbol)
        return info if symbol == "FAKE_DATA_FX" else None

    monkeypatch.setattr(env.module.mt5, "symbol_info", symbol_info)
    monkeypatch.setattr(env.module.mt5, "account_info", lambda: account)
    result = env.engine.run(
        "FAKE_DATA_FX", 15, env.start, env.start.replace(day=2),
        initial_balance=1000.0, strategy=MtfEntry(),
    )
    return result, calls


def test_foreign_profit_currency_is_rejected_without_fx_lookup(engine_env, monkeypatch):
    engine_env.engine.economics_policy = _BlockedPolicy()
    result, calls = _run(engine_env, monkeypatch, _info("JPY"), NS(currency="USD"))

    assert result.error and "currency" in result.error.lower()
    assert result.trades == [] and result.total_profit == 0
    assert calls == ["FAKE_DATA_FX"]


def test_missing_account_currency_is_rejected(engine_env, monkeypatch):
    result, _ = _run(engine_env, monkeypatch, _info("USD"), None)

    assert result.error and "currency" in result.error.lower()
    assert result.trades == []


def test_zero_tick_size_is_rejected(engine_env, monkeypatch):
    result, _ = _run(engine_env, monkeypatch, _info("USD", tick_size=0.0), NS(currency="USD"))

    assert result.error and "tick_size" in result.error
    assert result.trades == []


def test_same_usd_currency_does_not_convert(engine_env, monkeypatch):
    result, calls = _run(engine_env, monkeypatch, _info("USD"), NS(currency="USD"))

    assert result.error is None
    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 95.0)]
    assert result.total_profit == pytest.approx(-5.0)
    assert calls == ["FAKE_DATA_FX"]


def test_same_jpy_currency_does_not_convert(engine_env, monkeypatch):
    result, calls = _run(engine_env, monkeypatch, _info("JPY"), NS(currency="JPY"))

    assert result.error is None
    assert result.total_profit == pytest.approx(-5.0)
    assert calls == ["FAKE_DATA_FX"]
