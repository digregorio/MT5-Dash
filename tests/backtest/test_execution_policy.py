"""Declared OHLC policy: stop first and adverse stop gaps at the open."""
from types import SimpleNamespace

import pytest

from test_engine_safety import _mtf_config, _signal, _smc_strategy, _stateful_analysis
from services.backtest.engine import BacktestEngine


def _trade(action="BUY", stop=98.0, target=105.0):
    return SimpleNamespace(action=action, stop_loss=stop, take_profit=target)


def _exit(trade, high, low, close=100.0, open_price=None):
    return object.__new__(BacktestEngine)._check_exit_conditions(
        trade, high, low, close, open_price=open_price
    )


def test_ambiguous_buy_bar_is_stop_first():
    assert _exit(_trade(), 106.0, 97.0, open_price=100.0) == ("SL", 98.0)


def test_ambiguous_sell_bar_is_stop_first():
    trade = _trade("SELL", stop=102.0, target=95.0)
    assert _exit(trade, 103.0, 94.0, open_price=100.0) == ("SL", 102.0)


@pytest.mark.parametrize(
    ("action", "stop", "target", "open_price"),
    [("BUY", 98.0, 105.0, 95.0), ("SELL", 102.0, 95.0, 105.0)],
)
def test_stop_gap_fills_at_open(action, stop, target, open_price):
    trade = _trade(action, stop=stop, target=target)
    assert _exit(trade, 106.0, 94.0, open_price=open_price) == ("SL", open_price)


def test_open_omitted_still_uses_stop_first():
    assert _exit(_trade(), 106.0, 97.0) == ("SL", 98.0)


@pytest.mark.parametrize(
    ("action", "stop", "target", "open_price", "high", "low", "expected"),
    [
        ("BUY", 98.0, 105.0, 100.0, 105.0, 99.0, ("TP", 105.0)),
        ("SELL", 102.0, 95.0, 100.0, 101.0, 95.0, ("TP", 95.0)),
        ("BUY", 98.0, 105.0, 110.0, 111.0, 109.0, ("TP", 105.0)),
        ("SELL", 102.0, 95.0, 90.0, 91.0, 89.0, ("TP", 95.0)),
    ],
)
def test_take_profit_stays_at_level(action, stop, target, open_price, high, low, expected):
    trade = _trade(action, stop=stop, target=target)
    assert _exit(trade, high, low, open_price=open_price) == expected


def test_no_touch_returns_no_exit():
    assert _exit(_trade(), 104.0, 99.0, open_price=100.0) == (None, None)


def _run_mtf(env, monkeypatch, strategy):
    monkeypatch.setattr(env.module, "get_strategy_config", _mtf_config)
    return env.engine.run(
        "FAKE_DATA_EXECUTION", 15, env.start, env.start.replace(day=2), strategy=strategy
    )


class MtfEntry:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_entry(self, df_entry, df_context, symbol, idx):
        return _signal() if idx == 50 else None


def test_run_passes_open_to_fallback_exit(engine_env, monkeypatch):
    engine_env.df.loc[51, ["open", "high", "low", "close"]] = [94.0, 101.0, 94.0, 99.0]

    result = _run_mtf(engine_env, monkeypatch, MtfEntry())

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 94.0)]


def test_custom_stop_uses_gap_open(engine_env):
    _stateful_analysis(engine_env)
    engine_env.df.loc[51, ["open", "high", "low", "close"]] = [94.0, 101.0, 94.0, 99.0]
    entries = []

    def enter(**kwargs):
        entries.append(kwargs)
        return _signal() if len(entries) == 1 else None

    result = engine_env.engine.run(
        "FAKE_DATA_EXECUTION", 15, engine_env.start, engine_env.start.replace(day=2),
        strategy=_smc_strategy(enter, lambda **kwargs: "SL"),
    )

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("SL", 94.0)]


class MtfReentry:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_entry(self, df_entry, df_context, symbol, idx):
        if idx == 50:
            return _signal()
        if idx == 51:
            return SimpleNamespace(
                action="SELL", entry_price=100.0, stop_loss=105.0,
                take_profit=90.0, volume=0.1,
            )
        return None


def test_same_bar_reentry_is_not_stopped_retroactively(engine_env, monkeypatch):
    engine_env.df.loc[51, ["open", "high", "low", "close"]] = [100.0, 101.0, 94.0, 100.0]

    result = _run_mtf(engine_env, monkeypatch, MtfReentry())

    assert [(trade.action, trade.exit_reason, trade.exit_price) for trade in result.trades] == [
        ("BUY", "SL", 95.0),
        ("SELL", "END", 100.0),
    ]


class ProtocolCustomExit:
    warmup_bars = 50

    def reset(self):
        pass

    def check_entry(self, df_entry, idx, symbol):
        return _signal() if idx == 50 else None

    def check_exit(self, **kwargs):
        return "CUSTOM" if kwargs["idx"] == 51 else None


def test_custom_discretionary_exit_remains_at_close(engine_env):
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: {"ready": True}
    result = engine_env.engine.run(
        "FAKE_DATA_EXECUTION", 15, engine_env.start, engine_env.start.replace(day=2),
        strategy=ProtocolCustomExit(),
    )

    assert [(trade.exit_reason, trade.exit_price) for trade in result.trades] == [("CUSTOM", 99.0)]
