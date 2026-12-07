"""END closes must reconcile realized profit, equity and drawdown."""
from types import SimpleNamespace

import pytest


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
