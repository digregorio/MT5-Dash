"""Hermetic fixtures for the classic backtest engine."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

import services.backtest.engine as engine_module
from services.backtest.engine import BacktestEngine


class _VerifiedEconomicsPolicy:
    def resolve(self, symbol, server, account_currency):
        return {
            "economics_version": "1",
            "economics_basis": "verified_metadata",
            "directional": False,
            "evidence": "fixture",
            "evidence_scope": "fixture",
            "economics_reason": "verified",
        }


@pytest.fixture
def engine_env(monkeypatch):
    start = datetime(2026, 1, 1)
    df = pd.DataFrame([
        {
            "time": start + timedelta(minutes=15 * i),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "tick_volume": 1,
            "spread": 0,
            "real_volume": 1,
        }
        for i in range(52)
    ])
    df.loc[51, ["high", "low", "close"]] = [101.0, 94.0, 99.0]

    monkeypatch.setattr("utils.symbol_validator.normalize_symbol", lambda symbol: symbol)
    monkeypatch.setattr(engine_module.mt5, "symbol_select", lambda *args: True)
    monkeypatch.setattr(
        engine_module.mt5,
        "symbol_info",
        lambda *args: SimpleNamespace(
            trade_tick_value=1.0,
            point=0.01,
            trade_contract_size=1.0,
            trade_tick_size=0.01,
            volume_min=0.01,
            volume_max=100.0,
            volume_step=0.01,
            currency_profit="USD",
        ),
    )
    monkeypatch.setattr(engine_module.mt5, "account_info", lambda: SimpleNamespace(currency="USD"))
    monkeypatch.setattr(engine_module, "HAS_DATA_VALIDATOR", False)
    monkeypatch.setattr(engine_module, "HAS_INDICATOR_CACHE", False)
    monkeypatch.setattr(engine_module, "alert_zero_trades", lambda *args: None)
    monkeypatch.setattr(BacktestEngine, "_context_cache", {})
    monkeypatch.setattr(BacktestEngine, "_cache_strategy_name", None)

    original_service = SimpleNamespace(name="original")
    engine = BacktestEngine(
        original_service, SimpleNamespace(), economics_policy=_VerifiedEconomicsPolicy()
    )
    engine._get_historical_data = lambda *args, **kwargs: df.copy()
    return SimpleNamespace(
        engine=engine,
        df=df,
        start=start,
        original_service=original_service,
        module=engine_module,
    )
