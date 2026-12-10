"""Safety regressions for the classic backtest engine."""
import json
from dataclasses import asdict
from types import SimpleNamespace

import pandas as pd
import pytest

from services.backtest.facade import BacktestService
from services.backtest.metrics import create_empty_result
from services.backtest.models import BacktestResult
from services.smart_money_automation.strategy import StandardSMCStrategy


def _signal():
    return SimpleNamespace(
        action="BUY", entry_price=100.0, stop_loss=95.0,
        take_profit=110.0, volume=0.1, confluence_score=100.0,
    )


def _smc_strategy(check_entry, check_exit=None):
    strategy = object.__new__(StandardSMCStrategy)
    strategy.warmup_bars = 50
    strategy.reset = lambda: None
    strategy.check_entry = check_entry
    strategy.check_exit = check_exit or (lambda **kwargs: None)
    return strategy


def _run_smc(env, strategy, symbol="FAKE_DATA_SMC"):
    return env.engine.run(
        symbol, 15, env.start, env.start.replace(day=2), strategy=strategy,
    )


def _stateful_analysis(env, *, fail_after_entry=False, remove_state_after_entry=False):
    def analyze(symbol, timeframe, df):
        index = len(df) - 1
        key = f"{symbol}_{timeframe}"
        if index == 50:
            env.engine._backtest_states = {key: SimpleNamespace(name="fresh")}
            return {"ready": True}
        if fail_after_entry:
            return None
        if remove_state_after_entry:
            env.engine._backtest_states = {}
        return {"ready": True}

    env.engine._get_smart_money_data_for_backtest = analyze


def _mtf_config(strategy):
    return SimpleNamespace(
        strategy_type="mtf", context_timeframe=60,
        entry_indicator_method="identity", context_indicator_method="identity",
        entry_df_name="df_entry", context_df_name="df_context",
    )


class MtfStrategy:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_entry(self, df_entry, df_context, symbol, idx):
        return _signal() if idx == 50 else None


def test_non_mtf_smc_failure_still_closes_at_stop(engine_env):
    entries = []
    _stateful_analysis(engine_env, fail_after_entry=True)

    def enter(**kwargs):
        entries.append(kwargs["current_time"])
        return _signal()

    result = _run_smc(engine_env, _smc_strategy(enter))

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 95.0)]
    assert len(entries) == 1
    assert engine_env.engine.smart_money_service is engine_env.original_service


def test_missing_smc_state_has_basic_exit_fallback(engine_env):
    _stateful_analysis(engine_env, remove_state_after_entry=True)
    result = _run_smc(engine_env, _smc_strategy(lambda **kwargs: _signal()))

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 95.0)]


def test_failed_analysis_does_not_open_new_trade(engine_env):
    entries = []
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: None

    result = _run_smc(engine_env, _smc_strategy(lambda **kwargs: entries.append(kwargs) or _signal()))

    assert result.trades == []
    assert entries == []


def test_mtf_stop_exit_remains_independent_of_smc(engine_env, monkeypatch):
    monkeypatch.setattr(engine_env.module, "get_strategy_config", _mtf_config)
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: (_ for _ in ()).throw(
        AssertionError("SMC must not run for MTF")
    )

    result = engine_env.engine.run(
        "FAKE_DATA_MTF", 15, engine_env.start, engine_env.start.replace(day=2),
        strategy=MtfStrategy(),
    )

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 95.0)]


def test_mtf_does_not_call_smc(engine_env, monkeypatch):
    monkeypatch.setattr(engine_env.module, "get_strategy_config", _mtf_config)
    calls = []
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: calls.append(args)

    engine_env.engine.run(
        "FAKE_DATA_MTF", 15, engine_env.start, engine_env.start.replace(day=2),
        strategy=MtfStrategy(),
    )

    assert calls == []


def test_original_service_restored_after_exception(engine_env):
    _stateful_analysis(engine_env)

    def explode(**kwargs):
        raise RuntimeError("injected strategy failure")

    with pytest.raises(RuntimeError, match="injected strategy failure"):
        _run_smc(engine_env, _smc_strategy(explode))

    assert engine_env.engine.smart_money_service is engine_env.original_service


@pytest.mark.parametrize("tick_value", [None, 0.0])
def test_missing_symbol_info_returns_structured_error(engine_env, monkeypatch, tick_value):
    info = None if tick_value is None else SimpleNamespace(trade_tick_value=tick_value)
    monkeypatch.setattr(engine_env.module.mt5, "symbol_info", lambda *args: info)
    end = engine_env.start.replace(day=2)

    result = engine_env.engine.run("FAKE_DATA_ERROR", 15, engine_env.start, end)

    assert isinstance(result, BacktestResult)
    assert result.symbol == "FAKE_DATA_ERROR"
    assert result.start_date == engine_env.start and result.end_date == end
    assert result.total_trades == 0 and result.total_profit == 0
    assert result.error and "FAKE_DATA_ERROR" in result.error
    assert engine_env.engine.smart_money_service is engine_env.original_service
    payload = json.dumps(asdict(result), allow_nan=False, default=str)
    assert '"error":' in payload


def test_empty_history_is_not_a_symbol_metadata_error(engine_env):
    engine_env.engine._get_historical_data = lambda *args, **kwargs: pd.DataFrame()

    result = engine_env.engine.run(
        "FAKE_DATA_EMPTY", 15, engine_env.start, engine_env.start.replace(day=2),
    )

    assert result.total_trades == 0 and result.total_profit == 0
    assert result.error is None
    assert engine_env.engine.smart_money_service is engine_env.original_service


def test_valid_smc_state_uses_custom_exit(engine_env):
    _stateful_analysis(engine_env)
    entries = []
    exits = []

    def enter(**kwargs):
        entries.append(kwargs)
        return _signal() if len(entries) == 1 else None

    def custom_exit(**kwargs):
        exits.append(kwargs)
        return "TP"

    result = _run_smc(engine_env, _smc_strategy(enter, custom_exit))

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("TP", 110.0)]
    assert len(exits) == 1


def test_structured_error_survives_facade_report(engine_env):
    result = create_empty_result(
        "X", 15, engine_env.start, engine_env.start.replace(day=2),
        error="invalid symbol metadata",
    )
    service = BacktestService(SimpleNamespace(), SimpleNamespace())

    report = service.generate_report(result)

    assert report["error"] == "invalid symbol metadata"
