"""F1: pure DST/KST adapters -> canonical envelopes (ADR-5)."""
from __future__ import annotations

import random

from services import backtest_adapters as adapters
from services import backtest_contract as bc
from services import dema_supertrend_indicators as dst
from services import kalman_supertrend_indicators as kst


def _bars(n=600, seed=7):
    rng = random.Random(seed)
    bars = []
    price = 100.0
    for i in range(n):
        price += rng.uniform(-2, 2)
        bars.append({"time": f"2026-01-01T{i:04d}", "open": price - 0.5,
                     "high": price + 2, "low": price - 2, "close": price})
    return bars


def test_dst_adapter_preserves_native_and_derives_canonical():
    bars = _bars()
    native = dst.run_backtest(bars, symbol="EURUSD", timeframe="M15")
    env = adapters.run_dst_backtest(
        bars, symbol="EURUSD", timeframe="M15", params={}, execution={},
        costs={"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    )
    assert env["status"] == "succeeded"
    assert env["native_stats"] == native["stats"]
    assert env["unit"] == "R"
    assert env["ranking_key"] == "DST|EURUSD|M15|both"
    assert env["source"] == "fake"
    assert env["versions"]["adapter"]
    assert env["input_hash"]
    canonical = env["canonical_stats"]
    assert canonical["closed_trades"] <= len(native["trades"])
    assert isinstance(canonical["win_rate"], (float, type(None)))


def test_dst_adapter_native_key_has_timeframe():
    bars = _bars()
    env = adapters.run_dst_backtest(
        bars, symbol="EURUSD", timeframe="M15", params={}, execution={},
        costs={"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    )
    for row in env["native_stats"]["ranking"]:
        assert row["key"].split("|")[1] == "M15"


def test_kst_tp1_rule_preserved_native_and_classified_by_sign():
    bars = _bars()
    native = kst.run_backtest(bars, symbol="EURUSD")
    env = adapters.run_kst_backtest(
        bars, symbol="EURUSD", timeframe="M15", params={}, execution={},
        costs={"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    )
    assert env["native_stats"] == native["stats"]
    assert env["unit"] == "R"
    assert env["ranking_key"] == "KST|EURUSD|M15|both"
    # ADR-5: tp1_reached -> WIN remains native. Canonical uses result sign and
    # records the origin semantic on each trade.
    for trade in env["trades"]:
        if trade.get("tp1_reached"):
            assert trade["origin_semantics"] == "kst_tp1_win"
    if any(t.get("tp1_reached") for t in native["trades"]):
        assert any(t.get("origin_semantics") == "kst_tp1_win" for t in env["trades"])


def test_adapters_require_cost_fields():
    bars = _bars()
    try:
        adapters.run_dst_backtest(bars, symbol="EURUSD", timeframe="M15",
                                  params={}, execution={}, costs={"spread": 0})
    except ValueError as exc:
        assert "commission" in str(exc)
    else:
        raise AssertionError("missing costs must be rejected")


def test_same_input_same_envelope():
    bars = _bars()
    kwargs = dict(symbol="EURUSD", timeframe="M15", params={"dema_length": 200},
                  execution={"sl_first": True},
                  costs={"spread": 0, "commission": 0, "swap": 0, "slippage": 0})
    a = adapters.run_dst_backtest(bars, **kwargs)
    b = adapters.run_dst_backtest(bars, **kwargs)
    assert a == b


def test_r_envelope_does_not_emit_sharpe_and_rf_is_part_of_hash():
    bars = _bars()
    base = dict(symbol="EURUSD", timeframe="M15", params={},
                costs={"spread": 0, "commission": 0, "swap": 0, "slippage": 0})
    zero = adapters.run_dst_backtest(bars, execution={"rf_annual": 0.0}, **base)
    shifted = adapters.run_dst_backtest(bars, execution={"rf_annual": 0.0252}, **base)
    assert zero["risk_stats"] is None
    assert shifted["risk_stats"] is None
    assert zero["input_hash"] != shifted["input_hash"]