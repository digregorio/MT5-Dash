"""Close-marked equity, realized END accounting and drawdown."""
from types import SimpleNamespace

import pandas as pd
import pytest

from test_engine_safety import _smc_strategy, _stateful_analysis


class EndStrategy:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_entry(self, df_entry, df_context, symbol, idx):
        if idx != 50:
            return None
        return SimpleNamespace(
            action="BUY", entry_price=100.0, stop_loss=95.0,
            take_profit=110.0, volume=1.0,
        )


def _run_end(env, monkeypatch, close):
    env.df.loc[51, ["high", "low", "close"]] = [101.0, 99.0, close]
    monkeypatch.setattr(
        env.module.mt5,
        "symbol_info",
        lambda *args: SimpleNamespace(
            trade_tick_value=1.0, point=1.0, trade_contract_size=1.0,
            trade_tick_size=1.0, volume_min=0.01, volume_max=100.0,
            volume_step=0.01, currency_profit="USD",
        ),
    )
    monkeypatch.setattr(
        env.module,
        "get_strategy_config",
        lambda strategy: SimpleNamespace(
            strategy_type="mtf", context_timeframe=60,
            entry_indicator_method="identity", context_indicator_method="identity",
            entry_df_name="df_entry", context_df_name="df_context",
        ),
    )
    return env.engine.run(
        "FAKE_DATA_END", 15, env.start, env.start.replace(day=2),
        initial_balance=1000.0, strategy=EndStrategy(),
    )


def test_end_loss_updates_curve_and_drawdown(engine_env, monkeypatch):
    result = _run_end(engine_env, monkeypatch, 90.0)

    assert result.total_profit == pytest.approx(-10.0)
    assert result.equity_curve[-1][1] == pytest.approx(990.0)
    assert result.max_drawdown == pytest.approx(10.0)
    assert result.max_drawdown_pct == pytest.approx(1.0)


def test_end_profit_updates_curve_without_drawdown(engine_env, monkeypatch):
    result = _run_end(engine_env, monkeypatch, 110.0)

    assert result.total_profit == pytest.approx(10.0)
    assert result.equity_curve[-1][1] == pytest.approx(1010.0)
    assert result.max_drawdown == 0 and result.max_drawdown_pct == 0


def test_end_final_point_replaces_pre_end_sample(engine_env, monkeypatch):
    result = _run_end(engine_env, monkeypatch, 90.0)
    timestamps = [timestamp for timestamp, _ in result.equity_curve]

    assert len(timestamps) == len(set(timestamps))
    assert result.equity_curve[-1][0] == engine_env.df.iloc[-1]["time"]
    assert result.equity_curve[-1][1] == pytest.approx(990.0)


def _run_marked(env, monkeypatch, closes, *, strategy=None, spread=0.0, registered_mtf=True):
    strategy = strategy or EndStrategy()
    while len(env.df) < 51 + len(closes):
        i = len(env.df)
        env.df.loc[i] = {
            "time": env.start + pd.Timedelta(minutes=15 * i),
            "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
            "tick_volume": 1, "spread": 0, "real_volume": 1,
        }
    for offset, close in enumerate(closes, start=51):
        env.df.loc[offset, ["open", "high", "low", "close"]] = [100.0, 101.0, 99.0, close]
    monkeypatch.setattr(
        env.module.mt5,
        "symbol_info",
        lambda *args: SimpleNamespace(
            trade_tick_value=1.0, point=1.0, trade_contract_size=1.0,
            trade_tick_size=1.0, volume_min=0.01, volume_max=100.0,
            volume_step=0.01, currency_profit="USD",
        ),
    )
    if registered_mtf:
        monkeypatch.setattr(
            env.module,
            "get_strategy_config",
            lambda strategy: SimpleNamespace(
                strategy_type="mtf", context_timeframe=60,
                entry_indicator_method="identity", context_indicator_method="identity",
                entry_df_name="df_entry", context_df_name="df_context",
            ),
        )
    else:
        monkeypatch.setattr(env.module, "get_strategy_config", lambda strategy: None)
    return env.engine.run(
        "FAKE_DATA_MARKED", 15, env.start, env.start.replace(day=2),
        initial_balance=1000.0, spread_points=spread, strategy=strategy,
    )


def test_open_trade_close_marks_show_unrealized_drawdown(engine_env, monkeypatch):
    result = _run_marked(engine_env, monkeypatch, [90.0, 100.0])

    assert [value for _, value in result.equity_curve] == [1000.0, 1000.0, 990.0, 1000.0]
    assert result.total_profit == 0
    assert result.max_drawdown == pytest.approx(10.0)
    assert result.max_ohlc_adverse_drawdown is None
    assert result.drawdown_basis == "observed_close"


def test_no_intrabar_exposure_before_entry(engine_env, monkeypatch):
    engine_env.df.loc[50, ["high", "low", "close"]] = [101.0, 80.0, 100.0]

    result = _run_marked(engine_env, monkeypatch, [100.0])

    assert result.max_drawdown == 0
    assert result.max_ohlc_adverse_drawdown is None


def test_failed_analysis_still_marks_open_trade_close(engine_env, monkeypatch):
    entries = []

    def enter(**kwargs):
        entries.append(kwargs)
        from test_engine_safety import _signal
        if len(entries) == 1:
            signal = _signal()
            signal.volume = 1.0
            return signal
        return None

    _stateful_analysis(engine_env, fail_after_entry=True)
    result = _run_marked(
        engine_env, monkeypatch, [90.0, 100.0],
        strategy=_smc_strategy(enter), registered_mtf=False,
    )

    assert [value for _, value in result.equity_curve] == [1000.0, 1000.0, 990.0, 1000.0]
    assert result.max_drawdown == pytest.approx(10.0)


class MtfEntryError:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_exit(self, **kwargs):
        return None

    def check_entry(self, df_entry, df_context, symbol, idx):
        if idx == 50:
            raise ValueError("injected entry failure")
        return None


def test_entry_error_still_marks_bar(engine_env, monkeypatch):
    result = _run_marked(engine_env, monkeypatch, [100.0], strategy=MtfEntryError())
    timestamps = [timestamp for timestamp, _ in result.equity_curve]

    assert engine_env.df.iloc[50]["time"] in timestamps
    assert engine_env.df.iloc[51]["time"] in timestamps
    assert all(value == 1000.0 for _, value in result.equity_curve)


def test_spread_is_not_double_charged_for_open_marks(engine_env, monkeypatch):
    result = _run_marked(engine_env, monkeypatch, [90.0, 100.0], spread=2.0)

    assert [value for _, value in result.equity_curve] == [1000.0, 998.0, 988.0, 998.0]
    assert result.total_profit == pytest.approx(-2.0)
    assert result.max_drawdown == pytest.approx(12.0)
