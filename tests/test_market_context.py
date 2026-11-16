"""Task 4: pure market-context primitives (RSI/MACD/ADX/ATR-percentile/anatomy).

All bars are synthetic and deterministic; expected values were computed
independently from the brief's numeric definitions.
"""
from __future__ import annotations

import ast
import math
import sys
from pathlib import Path

import pytest

from services.context import market_context as mc


# ----------------------------------------------------------------- helpers
def _bar(open_: float, high: float, low: float, close: float, **extra) -> dict:
    return {"open": open_, "high": high, "low": low, "close": close, **extra}


def _uptrend(n: int, step: float = 0.01, base: float = 1.0) -> list[dict]:
    """Clean uptrend: open=low, close=high, each bar above the previous."""
    return [_bar(base + step * (i - 1), base + step * i, base + step * (i - 1),
                 base + step * i) for i in range(1, n + 1)]


def _downtrend(n: int, step: float = 0.01, base: float = 1.0) -> list[dict]:
    return [_bar(base - step * (i - 1), base - step * (i - 1), base - step * i,
                 base - step * i) for i in range(1, n + 1)]


def _ramped(n: int, start: float = 1.0, step: float = 0.001) -> list[float]:
    return [start + step * i for i in range(n)]


# ----------------------------------------------------------------- RSI (Wilder)
def test_rsi_pure_rise_is_100():
    assert mc.rsi([float(i) for i in range(30)], 14) == 100


def test_rsi_flat_series_is_50():
    assert mc.rsi([1.2345] * 30, 14) == 50


def test_rsi_all_losses_is_0():
    assert mc.rsi([30.0 - i for i in range(30)], 14) == 0


def test_rsi_wilder_smoothing_matches_hand_computation():
    # avg_gain=(1+2)/3... Wilder seed over period=3 then smoothing; hand: 88
    assert mc.rsi([1.0, 2.0, 3.0, 2.0, 4.0, 5.0], 3) == 88
    # period=2 seed {+2, -1}: AG=1.0, AL=0.5 -> RS=2 -> 100-100/3 = 66.67 -> 67
    assert mc.rsi([1.0, 3.0, 2.0], 2) == 67


def test_rsi_warmup_returns_none():
    assert mc.rsi([1.0] * 14, 14) is None          # needs period+1 closes
    assert mc.rsi([], 14) is None
    assert mc.rsi([2.0 - 0.1 * i for i in range(10)], 14) is None


# ----------------------------------------------------------------- ema_stack
def test_ema_stack_bullish_bearish_and_warmups():
    up = mc.ema_stack(_ramped(205))
    assert up["stack"] == "BULLISH" and up["slow_slope"] == "RISING"
    assert up["ema_slow"] == pytest.approx(1.1045, abs=1e-9)
    assert up["ema_fast"] > up["ema_slow"]            # bullish order

    dn = mc.ema_stack([2.0 - 0.001 * i for i in range(205)])
    assert dn["stack"] == "BEARISH" and dn["slow_slope"] == "FALLING"
    assert dn["ema_fast"] < dn["ema_slow"]            # bearish order


def test_ema_stack_mixed_when_not_ordered():
    # last closes spike then crash back: fast below mid, slow mid-range
    closes = [1.0] * 270 + [3.0] + [1.0] * 29
    out = mc.ema_stack(closes)
    assert out["stack"] == "MIXED"


def test_ema_stack_warmup_fields_are_none():
    out = mc.ema_stack(_ramped(199))
    assert out["ema_slow"] is None and out["stack"] is None
    assert out["ema_fast"] is not None and out["ema_mid"] is not None
    assert out["slow_slope"] is None
    # 200 closes: slow exists, slope needs 205
    out = mc.ema_stack(_ramped(200))
    assert out["ema_slow"] is not None and out["slow_slope"] is None
    out = mc.ema_stack(_ramped(205))
    assert out["slow_slope"] == "RISING"


def test_ema_stack_flat_slow_slope_is_flat():
    out = mc.ema_stack([1.0] * 260)
    # exactly constant closes -> EMAs collapse (up to float epsilon); never a
    # clean bullish/bearish stack, slow slope is flat.
    assert out["stack"] not in ("BULLISH", "BEARISH")
    assert out["slow_slope"] == "FLAT"


# ----------------------------------------------------------------- macd_hist
def test_macd_hist_warmup_34_and_35_closes():
    closes = [1.0] * 30 + _ramped(5, start=1.031, step=0.001)[:4]   # 34 closes
    hist, rising = mc.macd_hist(closes)
    assert hist is not None and rising is None     # first hist, no comparison
    hist2, rising2 = mc.macd_hist(closes + [1.036])  # 35 closes
    assert rising2 is not None


def test_macd_hist_rising_flag_and_price_precision():
    closes = [1.0] * 30 + [1.0 + 0.0001 * (i - 30) ** 2 for i in range(31, 65)]
    hist, rising = mc.macd_hist(closes)
    assert rising is True
    assert 0.0 < hist < 0.01                       # FX-scale, unrounded


def test_macd_hist_falling_flag():
    closes = _ramped(40) + [1.04 - 0.002 * i for i in range(5)]
    hist, rising = mc.macd_hist(closes)
    assert hist == pytest.approx(-0.0012099070441918963, rel=1e-9)
    assert rising is False


def test_macd_hist_zero_is_valid():
    # constant series -> MACD == signal == 0 exactly, rising False (not >)
    hist, rising = mc.macd_hist([1.25] * 40)
    assert hist == 0.0 and rising is False


def test_macd_hist_insufficient_data():
    assert mc.macd_hist([]) == (None, None)
    assert mc.macd_hist([1.0] * 33) == (None, None)


# ----------------------------------------------------------------- candle_anatomy
def test_candle_anatomy_bull_engulfing_bar():
    prev = _bar(1.1050, 1.1060, 1.1030, 1.1040)      # bear: body 1.1050-1.1040
    bar = _bar(1.0990, 1.1070, 1.0980, 1.1060)       # bull engulf
    a = mc.candle_anatomy(bar, prev, 0.004)
    assert a["dir"] == "bull"
    assert a["pattern"] == "BULL_ENGULF"
    assert a["body_pct"] == 78 and a["upper_wick_pct"] == 11
    assert a["lower_wick_pct"] == 11 and a["close_position_pct"] == 89
    assert a["range_atr"] == 2.25 and a["exhaustion_risk"] is False
    assert a["closed_above_prev_high"] is False      # 1.1060 is NOT > prev high 1.1060
    assert a["closed_below_prev_low"] is False
    assert a["gap_pct"] == pytest.approx(-0.45, abs=1e-9)   # (1.0990-1.1040)/1.1040


def test_candle_anatomy_bear_engulfing_and_gap_up():
    prev = _bar(1.0990, 1.1070, 1.0980, 1.1060)      # bull engulfing bar
    bar = _bar(1.1065, 1.1075, 1.0975, 1.0985)       # bear engulf of that body
    a = mc.candle_anatomy(bar, prev, 0.004)
    assert a["dir"] == "bear" and a["pattern"] == "BEAR_ENGULF"
    assert a["closed_above_prev_high"] is False
    assert a["closed_below_prev_low"] is False
    assert a["gap_pct"] == pytest.approx(0.05, abs=1e-9)


def test_candle_anatomy_exhaustion_risk_when_range_gt_2_5_atr():
    a = mc.candle_anatomy(_bar(1.0, 1.10, 0.98, 1.05), None, 0.04)
    assert a["range_atr"] == 3.0 and a["exhaustion_risk"] is True
    a = mc.candle_anatomy(_bar(1.0, 1.10, 0.98, 1.05), None, 0.05)
    assert a["range_atr"] == 2.4 and a["exhaustion_risk"] is False


def test_candle_anatomy_exhaustion_null_without_atr():
    a = mc.candle_anatomy(_bar(1.0, 1.10, 0.98, 1.05), None, None)
    assert a["range_atr"] is None and a["exhaustion_risk"] is None
    a = mc.candle_anatomy(_bar(1.0, 1.10, 0.98, 1.05), None, 0.0)
    assert a["range_atr"] is None and a["exhaustion_risk"] is None


def test_candle_anatomy_doji_zero_range_and_null_pcts():
    a = mc.candle_anatomy(_bar(1.1, 1.1, 1.1, 1.1), None, 0.004)
    assert a["dir"] == "doji" and a["pattern"] == "DOJI"
    assert a["body_pct"] is None and a["upper_wick_pct"] is None
    assert a["lower_wick_pct"] is None and a["close_position_pct"] is None
    assert a["range_atr"] == 0.0 and a["exhaustion_risk"] is False
    # zero ATR with zero range also nulls the ratio
    a = mc.candle_anatomy(_bar(1.1, 1.1, 1.1, 1.1), None, 0.0)
    assert a["range_atr"] is None and a["exhaustion_risk"] is None


def test_candle_anatomy_10_pct_body_is_doji():
    # rng 2.0 exactly, body 0.2 = exactly 10% -> DOJI (<= 10% rule)
    a = mc.candle_anatomy(_bar(1.0, 3.0, 1.0, 1.2), None, 0.004)
    assert a["pattern"] == "DOJI"
    assert a["body_pct"] == 10


def test_candle_anatomy_mid_body_is_not_doji_nor_pin():
    # body ~53% of range, wicks too small for PIN -> NONE
    a = mc.candle_anatomy(_bar(1.0, 1.32, 0.94, 1.2), None, 0.004)
    assert a["pattern"] == "NONE" and a["body_pct"] == 53


def test_candle_anatomy_doji_small_body_beats_engulf():
    # body ~9% of a huge range -> DOJI even though the body engulfs the prev one
    prev = _bar(3.2, 3.3, 2.9, 3.0)                  # bear body [3.00, 3.20]
    bar = _bar(2.99, 4.6, 2.2, 3.21)                 # bull body [2.99, 3.21]
    a = mc.candle_anatomy(bar, prev, 0.004)
    assert a["pattern"] == "DOJI" and a["body_pct"] == 9


def test_candle_anatomy_gap_pct_signed_and_closed_flags():
    a = mc.candle_anatomy(_bar(1.1030, 1.1040, 1.1025, 1.1038),
                          _bar(1.0990, 1.1000, 1.0980, 1.1000), 0.004)
    assert a["gap_pct"] == pytest.approx(0.27, abs=1e-9)      # (1.1030-1.1000)/1.1000
    assert a["closed_above_prev_high"] is True
    assert a["closed_below_prev_low"] is False
    a = mc.candle_anatomy(_bar(1.0950, 1.0960, 1.0940, 1.0945),
                          _bar(1.1000, 1.1010, 1.0990, 1.1000), 0.004)
    assert a["gap_pct"] == pytest.approx(-0.45, abs=1e-9)
    assert a["closed_above_prev_high"] is False
    assert a["closed_below_prev_low"] is True


def test_candle_anatomy_prev_none_flags_null():
    a = mc.candle_anatomy(_bar(1.0, 1.2, 0.9, 1.1), None, 0.05)
    assert a["gap_pct"] is None
    assert a["closed_above_prev_high"] is None
    assert a["closed_below_prev_low"] is None
    assert a["pattern"] == "NONE"


def test_candle_anatomy_pin_bull_and_pin_bear():
    a = mc.candle_anatomy(_bar(1.0082, 1.0100, 1.0000, 1.0097), None, 0.004)
    assert a["pattern"] == "PIN_BULL"                # long lower tail, close top third
    a = mc.candle_anatomy(_bar(1.0018, 1.0100, 1.0000, 1.0003), None, 0.004)
    assert a["pattern"] == "PIN_BEAR"                # long upper tail, close bottom third


def test_candle_anatomy_inside_bar_beats_pin():
    # inside test precedes PIN test
    prev = _bar(1.1015, 1.1024, 1.1005, 1.1022)
    bar = _bar(1.1015, 1.1020, 1.1008, 1.1018)
    a = mc.candle_anatomy(bar, prev, 0.004)
    assert a["pattern"] == "INSIDE"


def test_candle_anatomy_range_atr_uses_own_prefix():
    # range_atr divides by the ATR passed for THIS candle (own prefix ATR).
    a1 = mc.candle_anatomy(_bar(1.0, 1.02, 0.99, 1.015), None, 0.005)
    a2 = mc.candle_anatomy(_bar(1.0, 1.02, 0.99, 1.015), None, 0.004)
    assert a1["range_atr"] == 6.0 and a2["range_atr"] == 7.5
    assert a1["exhaustion_risk"] is True and a2["exhaustion_risk"] is True


def test_candle_anatomy_without_prev_pattern_needs_prev():
    a = mc.candle_anatomy(_bar(1.10, 1.13, 1.09, 1.12), None, 0.02)
    assert a["pattern"] == "NONE"


# ----------------------------------------------------------------- ADX / DI
def test_adx_di_uptrend_and_downtrend():
    up = mc.adx_di(_uptrend(30))
    assert up == (100, 98, 0), up
    dn = mc.adx_di(_downtrend(30))
    assert dn == (100, 0, 98), dn


def test_adx_di_warmup_and_flat():
    assert mc.adx_di(_uptrend(13)) == (None, None, None)      # bars < period
    assert mc.adx_di(_uptrend(26))[0] is None                 # DX valid count 13 < 14
    flat = [_bar(1.05, 1.05, 1.05, 1.05)] * 30
    assert mc.adx_di(flat) == (0, 0, 0)                       # denom zero -> zeros


# ----------------------------------------------------------------- ATR percentile
def test_atr_percentile_up_trend_is_near_top():
    bars = [_bar(1.1 - 0.02 + 0.001 * i, 1.1 + 0.0005 * i,
                 1.1 - 0.02 + 0.001 * i, 1.1 + 0.001 * i) for i in range(120)]
    assert mc.atr_percentile(bars, 14, 100) >= 90


def test_atr_percentile_down_trend_is_at_bottom():
    # decreasing range from 0.0695 to 0.01, constant close at 1.1
    r_vals = [0.0695 - 0.0005 * i for i in range(120)]
    bars = [_bar(1.1 - r/2, 1.1 + r/2, 1.1 - r/2, 1.1) for r in r_vals]
    assert mc.atr_percentile(bars, 14, 100) == 1



def test_atr_percentile_constant_is_100_ties_count():
    bars = [_bar(1.1 - 0.005, 1.1 + 0.005, 1.1 - 0.005, 1.1 + 0.005)] * 120
    assert mc.atr_percentile(bars, 14, 100) == 100


def test_atr_percentile_lookback_warmup_is_none():
    # fewer bars than lookback -> None
    assert mc.atr_percentile(_uptrend(99), 14, 100) is None
    # construct bars with decreasing ATR values so current ATR is smallest
    r_vals = [0.06 - 0.0002 * i for i in range(119)]  # decreasing to ~0.01
    bars = [_bar(1.1 - r/2, 1.1 + r/2, 1.1 - r/2, 1.1) for r in r_vals]
    # ensure that the current ATR (last) is minimum so percentile = 1
    assert mc.atr_percentile(bars, 14, 100) == 1



def test_atr_percentile_windows_own_atr_series():
    # first ATR valid at bar index 13; percentile computed only on valid values
    bars = _uptrend(30)
    assert mc.atr_percentile(bars, 14, 1) == 100


# ----------------------------------------------------------------- import guards
def test_module_source_has_no_forbidden_imports():
    src = Path(mc.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    forbidden = ("MetaTrader5", "pandas", "services.operational_runtime")
    for n in names:
        assert not n.startswith("MetaTrader5"), n
        assert not n.startswith("pandas"), n
        assert n != "services.operational_runtime", n


def test_module_exports_only_the_six_primitives():
    public = sorted(
        n for n in dir(mc) if not n.startswith("_") and callable(getattr(mc, n))
    )
    assert public == ["adx_di", "atr_percentile", "candle_anatomy", "ema", "ema_stack",
                      "macd_hist", "rsi", "wilder_atr"]
    assert not hasattr(mc, "market_context")
             # added by Task 5


def test_import_does_not_pull_mt5_or_pandas(monkeypatch):
    import importlib
    for name in list(sys.modules):
        if name in {"MetaTrader5", "pandas", "services.operational_runtime"} \
                or name.startswith(("MetaTrader5.", "pandas.")):
            monkeypatch.delitem(sys.modules, name, raising=False)
    importlib.reload(mc)
    assert "MetaTrader5" not in sys.modules
    assert "pandas" not in sys.modules
    assert "services.operational_runtime" not in sys.modules


# ----------------------------------------------------------------- purity
def test_primitives_are_pure_and_do_not_mutate_inputs():
    bars = _uptrend(30)
    snapshot = [dict(b) for b in bars]
    closes = _ramped(40)
    snaps_closes = list(closes)
    mc.adx_di(bars)
    mc.atr_percentile(bars)
    mc.rsi(closes)
    mc.ema_stack(closes)
    mc.macd_hist(closes)
    assert bars == snapshot
    assert closes == snaps_closes

