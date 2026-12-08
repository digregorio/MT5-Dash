"""Requested dates delimit accounting; earlier bars only warm indicators."""
from types import SimpleNamespace

import pandas as pd
import pytest

from test_engine_safety import _mtf_config, _signal, _smc_strategy


def _period_env(env):
    frames = [env.df]
    for i in range(len(env.df), 80):
        frames.append(pd.DataFrame([{
            "time": env.start + pd.Timedelta(minutes=15 * i),
            "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
            "tick_volume": 1, "spread": 0, "real_volume": 1,
        }]))
    df = pd.concat(frames, ignore_index=True)
    df.index = range(100, 260, 2)
    env.df = df
    env.engine._get_historical_data = lambda *args, **kwargs: df.copy()
    return df.iloc[60]["time"], df.iloc[70]["time"]


class PeriodProtocol:
    warmup_bars = 50

    def __init__(self):
        self.entry_indices = []

    def reset(self):
        pass

    def check_entry(self, df_entry, idx, symbol):
        self.entry_indices.append(idx)
        return _signal() if idx in {55, 60, 71} else None


def _run_protocol(env, start, end, strategy=None):
    strategy = strategy or PeriodProtocol()
    env.engine._get_smart_money_data_for_backtest = lambda *args: {"ready": True}
    result = env.engine.run("FAKE_DATA_PERIOD", 15, start, end, strategy=strategy)
    return result, strategy


def test_warmup_only_feeds_indicators(engine_env):
    start, end = _period_env(engine_env)
    analysis_indices = []
    entry_indices = []

    def analysis(symbol, timeframe, df):
        analysis_indices.append(len(df) - 1)
        engine_env.engine._backtest_states[f"{symbol}_{timeframe}"] = SimpleNamespace()
        return {"ready": True}

    def entry(**kwargs):
        index = len(kwargs["df"]) - 1
        entry_indices.append(index)
        return _signal() if index in {55, 60, 71} else None

    engine_env.engine._get_smart_money_data_for_backtest = analysis
    result = engine_env.engine.run(
        "FAKE_DATA_PERIOD", 15, start, end, strategy=_smc_strategy(entry)
    )

    assert entry_indices == [60]
    assert analysis_indices == list(range(0, 71))
    assert [(trade.exit_reason, trade.exit_time) for trade in result.trades] == [("END", end)]
    assert all(timestamp >= start for timestamp, _ in result.equity_curve)


def test_warmup_position_is_not_carried_into_requested_period(engine_env):
    start, end = _period_env(engine_env)
    result, strategy = _run_protocol(engine_env, start, end)

    assert len(result.trades) == 1
    assert result.trades[0].entry_time == engine_env.df.iloc[60]["time"]
    assert result.trades[0].entry_time != engine_env.df.iloc[55]["time"]
    assert strategy.entry_indices == [60]


def test_end_boundary_is_inclusive(engine_env):
    start, end = _period_env(engine_env)
    result, _ = _run_protocol(engine_env, start, end)

    assert result.trades[-1].exit_reason == "END"
    assert result.trades[-1].exit_time == end


def test_mtf_context_is_cut_at_end(engine_env, monkeypatch):
    start, end = _period_env(engine_env)
    seen = {}

    class Mtf:
        warmup_bars = 50

        def reset(self):
            pass

        def identity(self, df):
            seen.setdefault("maxima", []).append(df["time"].max())
            return df

        def check_entry(self, **kwargs):
            return None

    monkeypatch.setattr(engine_env.module, "get_strategy_config", _mtf_config)
    engine_env.engine.run("FAKE_DATA_PERIOD", 15, start, end, strategy=Mtf())

    assert seen["maxima"]
    assert max(seen["maxima"]) <= end


def test_non_sequential_index_uses_position(engine_env):
    start, end = _period_env(engine_env)
    result, _ = _run_protocol(engine_env, start, end)

    assert result.trades[0].entry_time == engine_env.df.iloc[60]["time"]
    assert result.trades[0].entry_time != engine_env.df.index[60]


@pytest.mark.parametrize("outside", ["before", "after"])
def test_period_without_bars_is_empty(engine_env, outside):
    _period_env(engine_env)
    if outside == "before":
        start = engine_env.df.iloc[0]["time"] - pd.Timedelta(days=2)
        end = engine_env.df.iloc[0]["time"] - pd.Timedelta(days=1)
    else:
        start = engine_env.df.iloc[-1]["time"] + pd.Timedelta(days=1)
        end = engine_env.df.iloc[-1]["time"] + pd.Timedelta(days=2)

    result, strategy = _run_protocol(engine_env, start, end)

    assert result.trades == [] and result.total_profit == 0
    assert result.error is None
    assert strategy.entry_indices == []


def test_inverted_dates_return_error(engine_env):
    start, end = _period_env(engine_env)
    result, strategy = _run_protocol(engine_env, end, start)

    assert result.error and "start_date" in result.error
    assert result.trades == []
    assert strategy.entry_indices == []
