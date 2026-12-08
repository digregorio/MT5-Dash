"""Backtest runs must not reuse context or state from another execution."""
from types import SimpleNamespace

import pytest

from services.backtest.engine import BacktestEngine
from services.smart_money_automation.strategy import StandardSMCStrategy


def _config(strategy):
    return SimpleNamespace(
        strategy_type="mtf", context_timeframe=60,
        entry_indicator_method="entry_indicator",
        context_indicator_method="context_indicator",
        entry_df_name="df_entry", context_df_name="df_context",
    )


class MtfProbe:
    warmup_bars = 50

    def __init__(self, parameter="old"):
        self.parameter = parameter
        self.context_inputs = []
        self.entry_inputs = []

    def reset(self):
        pass

    def entry_indicator(self, df):
        self.entry_inputs.append((self.parameter, float(df["close"].iloc[-1])))
        return df

    def context_indicator(self, df):
        self.context_inputs.append(
            (self.parameter, len(df), float(df["close"].iloc[-1]), df["time"].iloc[-1])
        )
        return df

    def check_entry(self, **kwargs):
        return None


def _run_probe(env, engine, strategy, end):
    return engine.run("FAKE_DATA_MTF", 15, env.start, end, strategy=strategy)


@pytest.mark.parametrize("changed", ["end_date", "parameter", "ohlc"])
def test_changed_period_params_and_same_range_data_are_recomputed(engine_env, monkeypatch, changed):
    monkeypatch.setattr(engine_env.module, "get_strategy_config", _config)
    strategy = MtfProbe()
    _run_probe(engine_env, engine_env.engine, strategy, engine_env.start.replace(day=2))

    second_end = engine_env.start.replace(day=3 if changed == "end_date" else 2)
    if changed == "parameter":
        strategy.parameter = "new"
    if changed == "ohlc":
        engine_env.df.loc[51, "close"] = 123.0
    _run_probe(engine_env, engine_env.engine, strategy, second_end)

    fresh = BacktestEngine(SimpleNamespace(), SimpleNamespace())
    fresh._get_historical_data = lambda *args, **kwargs: engine_env.df.copy()
    fresh_probe = MtfProbe(strategy.parameter)
    _run_probe(engine_env, fresh, fresh_probe, second_end)

    assert len(strategy.context_inputs) == 2
    assert strategy.context_inputs[-1] == fresh_probe.context_inputs[-1]


class PersistentCache:
    def __init__(self, sentinel):
        self.sentinel = sentinel
        self.get_calls = []
        self.save_calls = []

    def get_cached_indicators(self, key):
        self.get_calls.append(key)
        return self.sentinel.copy()

    def save_indicators(self, *args):
        self.save_calls.append(args)


@pytest.mark.parametrize("seed_class_cache", [False, True])
def test_preseeded_disk_and_class_caches_are_not_trusted(engine_env, monkeypatch, seed_class_cache):
    monkeypatch.setattr(engine_env.module, "get_strategy_config", _config)
    sentinel = engine_env.df.copy()
    sentinel["close"] = -999.0
    if seed_class_cache:
        BacktestEngine._context_cache["FAKE_DATA_MTF_60"] = sentinel
    persistent = PersistentCache(sentinel)
    monkeypatch.setattr(engine_env.module, "HAS_INDICATOR_CACHE", True)
    monkeypatch.setattr(engine_env.module, "get_indicator_cache", lambda: persistent)
    strategy = MtfProbe()

    _run_probe(engine_env, engine_env.engine, strategy, engine_env.start.replace(day=2))

    assert len(strategy.context_inputs) == 1
    assert strategy.context_inputs[0][2] == 99.0
    assert persistent.get_calls == [] and persistent.save_calls == []


def test_smc_state_is_fresh_after_failed_run(engine_env):
    strategy = object.__new__(StandardSMCStrategy)
    strategy.warmup_bars = 50
    strategy.reset = lambda: None
    strategy.check_exit = lambda **kwargs: None

    def explode(**kwargs):
        raise RuntimeError("injected failure")

    strategy.check_entry = explode

    def seed_state(symbol, timeframe, df):
        engine_env.engine._backtest_states = {f"{symbol}_{timeframe}": "stale"}
        return {"ready": True}

    engine_env.engine._get_smart_money_data_for_backtest = seed_state
    with pytest.raises(RuntimeError, match="injected failure"):
        engine_env.engine.run(
            "FAKE_DATA_SMC", 15, engine_env.start, engine_env.start.replace(day=2),
            strategy=strategy,
        )

    seen = []

    def inspect_state(*args):
        seen.append(list(engine_env.engine._backtest_states))
        return None

    engine_env.engine._get_smart_money_data_for_backtest = inspect_state
    engine_env.engine.run(
        "FAKE_DATA_SMC", 15, engine_env.start, engine_env.start.replace(day=2),
    )

    assert len(seen) == 52
    assert all(states == [] for states in seen)


def test_prepare_data_mutation_does_not_escape_run(engine_env):
    class Protocol:
        warmup_bars = 50

        def reset(self):
            pass

        def prepare_data(self, df):
            df["enriched"] = True

        def check_entry(self, **kwargs):
            return None

    engine_env.engine._get_historical_data = lambda *args, **kwargs: engine_env.df
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: {"ready": True}

    engine_env.engine.run(
        "FAKE_DATA_PROTOCOL", 15, engine_env.start, engine_env.start.replace(day=2),
        strategy=Protocol(),
    )

    assert "enriched" not in engine_env.df.columns
