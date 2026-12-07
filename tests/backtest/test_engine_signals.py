"""Signal counters and score thresholds share one contract across strategies."""
from types import SimpleNamespace

import pytest

from services.smart_money_automation.strategy import StandardSMCStrategy


FAMILIES = ("smc", "mtf", "protocol", "legacy", "automation")


def _signal(action="BUY", score=100, volume=0.1):
    return SimpleNamespace(
        action=action,
        entry_price=100.0,
        entry_price_smart=100.0,
        price=100.0,
        stop_loss=95.0,
        stop_loss_advanced=None,
        take_profit=110.0,
        take_profit_advanced=None,
        volume=volume,
        confluence_score=score,
    )


def _one_signal(action="BUY", score=100, present=True, volume=0.1):
    calls = [0]

    def provide():
        calls[0] += 1
        if calls[0] > 1 or not present:
            return None
        return _signal(action=action, score=score, volume=volume)

    return provide


def _prepare_run(engine_env, monkeypatch, family, provider):
    engine = engine_env.engine

    def analysis(symbol, timeframe, df):
        engine._backtest_states[f"{symbol}_{timeframe}"] = SimpleNamespace()
        return {
            "swing_structure": {}, "internal_structure": {},
            "swing_order_blocks": [], "internal_order_blocks": [],
            "fair_value_gaps": [], "premium_discount_zones": {},
        }

    engine._get_smart_money_data_for_backtest = analysis
    monkeypatch.setattr(engine_env.module, "get_strategy_config", lambda strategy: None)

    if family == "smc":
        strategy = object.__new__(StandardSMCStrategy)
        strategy.warmup_bars = 50
        strategy.reset = lambda: None
        strategy.check_entry = lambda **kwargs: provider()
        strategy.check_exit = lambda **kwargs: None
        return strategy

    if family == "mtf":
        class Mtf:
            warmup_bars = 50

            def reset(self):
                pass

            def identity(self, df):
                return df

            def check_entry(self, df_entry, df_context, symbol, idx):
                return provider()

        monkeypatch.setattr(
            engine_env.module,
            "get_strategy_config",
            lambda strategy: SimpleNamespace(
                strategy_type="mtf", context_timeframe=60,
                entry_indicator_method="identity", context_indicator_method="identity",
                entry_df_name="df_entry", context_df_name="df_context",
            ),
        )
        return Mtf()

    if family == "protocol":
        class Protocol:
            warmup_bars = 50

            def reset(self):
                pass

            def check_entry(self, df_entry, idx, symbol):
                return provider()

        return Protocol()

    if family == "legacy":
        class Legacy:
            warmup_bars = 50

            def reset(self):
                pass

            def on_bar(self, candle, context):
                return provider()

        return Legacy()

    class Automation:
        def __init__(self, *args):
            self.min_confluence_score = None
            self.default_volume = None

        def generate_signal(self, symbol, timeframe, data):
            return provider()

    monkeypatch.setattr(engine_env.module, "SmartMoneyAutomation", Automation)
    return None


def _run(env, strategy, *, threshold=100, progress=None):
    return env.engine.run(
        "FAKE_DATA_COUNT", 15, env.start, env.start.replace(day=2),
        strategy=strategy, min_confluence_score=threshold,
        progress_callback=progress,
    )


def test_zero_threshold_is_not_defaulted(engine_env, monkeypatch):
    strategy = _prepare_run(engine_env, monkeypatch, "smc", _one_signal(score=0))
    accepted = _run(engine_env, strategy, threshold=0)

    assert len(accepted.trades) == 1
    assert accepted.signals_generated == 1 and accepted.signals_accepted == 1

    strategy = _prepare_run(engine_env, monkeypatch, "smc", _one_signal(score=0))
    rejected = _run(engine_env, strategy, threshold=None)

    assert rejected.trades == []
    assert rejected.signals_generated == 1 and rejected.signals_accepted == 0


@pytest.mark.parametrize("family", FAMILIES)
def test_score_rejection_counts_generated_not_accepted_only_where_filtered(engine_env, monkeypatch, family):
    if family not in {"smc", "automation"}:
        pytest.skip("score filter exists only in SMC and legacy automation")
    strategy = _prepare_run(engine_env, monkeypatch, family, _one_signal(score=10))

    result = _run(engine_env, strategy, threshold=60)

    assert result.trades == []
    assert result.signals_generated == 1 and result.signals_accepted == 0


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize(
    ("action", "present", "expected"),
    [("BUY", True, (1, 1, 1)), ("HOLD", True, (0, 0, 0)), ("BUY", False, (0, 0, 0))],
)
def test_counter_contract_across_strategy_interfaces(
    engine_env, monkeypatch, family, action, present, expected
):
    strategy = _prepare_run(
        engine_env, monkeypatch, family, _one_signal(action=action, present=present)
    )
    progress = []

    def record(current, total, message):
        progress.append(message)

    result = _run(engine_env, strategy, progress=record)
    generated, accepted, trade_count = expected

    assert result.signals_generated == generated
    assert result.signals_accepted == accepted
    assert len(result.trades) == trade_count
    if accepted:
        assert any("Signals: 1 generated | 1 accepted" in message for message in progress)


@pytest.mark.parametrize("family", ["smc", "protocol", "legacy", "automation"])
def test_non_mtf_without_analysis_does_not_generate_or_accept(engine_env, monkeypatch, family):
    calls = []

    def provider():
        calls.append(1)
        return _signal()

    strategy = _prepare_run(engine_env, monkeypatch, family, provider)
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: None

    result = _run(engine_env, strategy)

    assert calls == []
    assert result.signals_generated == 0 and result.signals_accepted == 0
    assert result.trades == []
