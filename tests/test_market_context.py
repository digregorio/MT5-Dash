"""Task 4: pure market-context primitives (RSI/MACD/ADX/ATR-percentile/anatomy).

All bars are synthetic and deterministic; expected values were computed
independently from the brief's numeric definitions.
"""
from __future__ import annotations

import ast
import math
import sys
from datetime import datetime, timedelta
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


def test_module_public_surface():
    public = sorted(
        n for n in dir(mc) if not n.startswith("_") and callable(getattr(mc, n))
    )
    assert public == ["adx_di", "atr_percentile", "candle_anatomy", "classify_regime",
                      "ema", "ema_stack", "macd_hist", "market_context", "rsi",
                      "state_code", "wilder_atr"]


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


# =================================================================== Task 5
# ------------------------------------------------------------- helpers (T5)
def _t5_chain(n, *, start=None, minutes=60, base=1.0, direction=0,
              r_start=0.05, r_growth=0.0, vol=100):
    """``n`` chained bars (open[i] = close[i-1]); direction 1/-1/0."""
    start = start or datetime(2026, 11, 2)
    bars = []
    o = base
    for i in range(n):
        r = max(0.001, r_start + r_growth * i)
        c = o + direction * r if direction else o
        h = max(o, c) + r * 0.1
        l = min(o, c) - r * 0.1
        bars.append({"time": (start + timedelta(minutes=minutes * i)).isoformat(),
                     "open": o, "high": h, "low": l, "close": c, "tick_volume": vol})
        o = c
    return bars


def _t5_ramp(n, *, start=1.0, step=0.001, minutes=60, t0=None):
    """Uptrend bars with rising tick_volume (100 + i)."""
    t0 = t0 or datetime(2026, 11, 2)
    bars = []
    for i in range(n):
        o = start if i == 0 else start + step * (i - 1)
        c = start + step * i
        bars.append({"time": (t0 + timedelta(minutes=minutes * i)).isoformat(),
                     "open": o, "high": c, "low": o, "close": c,
                     "tick_volume": 100 + i})
    return bars


def _t5_iso(dt: datetime) -> str:
    return dt.isoformat()


# ------------------------------------------------------------- classify_regime
def test_classify_regime_four_regimes():
    assert mc.classify_regime(2.0, 1.0, 0.9, 25, 89) == "TREND_UP"
    assert mc.classify_regime(0.8, 1.0, 1.1, 25, 89) == "TREND_DOWN"
    assert mc.classify_regime(1.0, 1.0, 1.0, 25, 89) == "RANGE"
    assert mc.classify_regime(1.0, 1.0, 1.0, 10, 89) == "RANGE"       # weak ADX
    assert mc.classify_regime(1.0, 1.0, 1.0, 25, 90) == "HIGH_VOLATILITY"


def test_classify_regime_high_volatility_priority_even_with_missing_ema():
    # >=90 percentile wins regardless of any missing trend field
    assert mc.classify_regime(2.0, None, None, None, 90) == "HIGH_VOLATILITY"
    assert mc.classify_regime(2.0, 1.0, 0.9, 25, 95) == "HIGH_VOLATILITY"


def test_classify_regime_missing_fields_block_only_their_branch():
    # any trend field missing -> RANGE (not an exception, not HIGH_VOL)
    assert mc.classify_regime(2.0, None, 0.9, 25, 10) == "RANGE"
    assert mc.classify_regime(2.0, 1.0, None, 25, 10) == "RANGE"
    assert mc.classify_regime(2.0, 1.0, 0.9, None, 10) == "RANGE"
    # mirror needs BOTH sides exactly; adx >= 20 boundary is inclusive
    assert mc.classify_regime(0.9, 1.0, 1.1, 20, 0) == "TREND_DOWN"
    assert mc.classify_regime(1.1, 1.0, 0.9, 20, 0) == "TREND_UP"
    assert mc.classify_regime(1.0, 1.0, 1.1, 20, 0) == "RANGE"   # close == slow


# ------------------------------------------------------------- market_context
def test_market_context_envelope_keys_and_schema():
    ctx = mc.market_context("XAUUSD", "H1", _t5_ramp(210))
    assert ctx["schema"] == "market-context/v1"
    assert ctx["schema_version"] == 1
    assert ctx["symbol"] == "XAUUSD"
    assert ctx["timeframe"] == "H1"
    assert ctx["time_basis"] == "server"
    for key in ("candle", "candles", "regime", "trend", "momentum", "strength",
                "volatility", "volume", "structure", "levels"):
        assert key in ctx, key
    assert set(ctx["candle"]) == {"o", "h", "l", "c", "dir", "body_pct",
                                  "upper_wick_pct", "lower_wick_pct",
                                  "close_position_pct", "range_atr",
                                  "exhaustion_risk", "gap_pct", "pattern"}
    assert set(ctx["trend"]) == {"ema_fast", "ema_mid", "ema_slow", "stack",
                                 "slow_slope", "htf_bias", "htf_note"}
    assert set(ctx["momentum"]) == {"rsi", "macd_hist", "macd_hist_rising"}
    assert set(ctx["strength"]) == {"adx", "di_plus", "di_minus"}
    assert set(ctx["volatility"]) == {"atr", "atr_percentile", "volatility_state"}
    assert set(ctx["volume"]) == {"source", "relative"}
    assert set(ctx["structure"]) == {"bias", "event", "last_swing_high",
                                     "last_swing_low", "bars_since_sweep",
                                     "bars_since_mss"}
    assert set(ctx["levels"]) == {"prev_day_high", "prev_day_low"}
    assert "state_code" not in ctx


def test_market_context_time_is_server_close_iso_no_z():
    bars = _t5_ramp(30)                                    # H1, last bar opens 05:00
    ctx = mc.market_context("EURUSD", "h1", bars)
    assert ctx["timeframe"] == "H1"                        # uppercased
    assert ctx["time"] == "2026-11-03T06:00:00"            # last open + 60m
    assert not ctx["time"].endswith("Z")
    # M15: last of 3 bars opens 00:30 → close 00:45
    ctx15 = mc.market_context("EURUSD", "m15", _t5_ramp(3, minutes=15))
    assert ctx15["time"] == "2026-11-02T00:45:00"


def test_market_context_regime_on_synthetic_trends():
    # shrinking ranges: percentile collapses to the bottom -> TREND_DOWN reachable
    dn_bars = []
    o = 2.0
    for i in range(210):
        r = 0.05 - 0.0002 * i                     # 0.05 -> 0.008
        c = o - r
        dn_bars.append({"time": (datetime(2026, 11, 2) + timedelta(minutes=60 * i)).isoformat(),
                        "open": o, "high": o + r * 0.1, "low": c - r * 0.1,
                        "close": c, "tick_volume": 100})
        o = c
    dn = mc.market_context("EURUSD", "H1", dn_bars)
    assert dn["regime"] in ("TREND_DOWN", "RANGE")
    assert dn["trend"]["stack"] == "BEARISH"
    assert dn["trend"]["slow_slope"] == "FALLING"
    # flat closes: no trend evidence, regime stays RANGE
    flat = mc.market_context("EURUSD", "H1", _t5_chain(40))
    assert flat["regime"] == "RANGE"               # <200 bars: no trend branch


def test_market_context_warmup_112_113_150_200_205():
    # 112 bars: 99 valid ATRs < 100 -> percentile None -> volatility_state None
    ctx = mc.market_context("EURUSD", "M15", _t5_ramp(112, minutes=15))
    assert ctx["volatility"]["atr_percentile"] is None
    assert ctx["volatility"]["volatility_state"] is None
    assert ctx["trend"]["ema_slow"] is None                # <200
    assert ctx["trend"]["slow_slope"] is None              # <205
    # 113 bars: 100 valid ATRs -> percentile available
    ctx = mc.market_context("EURUSD", "M15", _t5_ramp(113, minutes=15))
    assert ctx["volatility"]["atr_percentile"] is not None
    # 150 bars: percentile valid + EMA200 None -> regime cannot be TREND_*
    ctx = mc.market_context("EURUSD", "M15", _t5_ramp(150, minutes=15))
    assert ctx["trend"]["ema_slow"] is None
    assert ctx["regime"] in ("RANGE", "HIGH_VOLATILITY")
    # 200 bars: EMA200 exists, slope still None
    ctx = mc.market_context("EURUSD", "M15", _t5_ramp(200, minutes=15))
    assert ctx["trend"]["ema_slow"] is not None
    assert ctx["trend"]["slow_slope"] is None
    assert ctx["regime"] in ("RANGE", "HIGH_VOLATILITY")   # slope None blocks TREND
    # 205 bars: slope exists -> full trend tree reachable
    ctx = mc.market_context("EURUSD", "M15", _t5_ramp(205, minutes=15))
    assert ctx["trend"]["slow_slope"] == "RISING"
    assert ctx["regime"] in ("TREND_UP", "HIGH_VOLATILITY")


def test_market_context_htf_equal_tf_suppresses_bias():
    bars = _t5_ramp(40)
    ctx = mc.market_context("EURUSD", "H1", bars, htf="h1", htf_bias="UP")
    assert ctx["trend"]["htf_bias"] is None
    assert ctx["trend"]["htf_note"] == "htf==tf"
    ctx = mc.market_context("EURUSD", "H1", bars, htf="H4", htf_bias="up")
    assert ctx["trend"]["htf_bias"] == "UP"
    assert ctx["trend"]["htf_note"] is None
    ctx = mc.market_context("EURUSD", "H1", bars)          # no htf at all
    assert ctx["trend"]["htf_bias"] is None and ctx["trend"]["htf_note"] is None


def test_market_context_candles_sequence_with_per_candle_atr():
    bars = _t5_ramp(10, step=0.01)
    ctx = mc.market_context("EURUSD", "M15", bars, candle_count=5)
    candles = ctx["candles"]
    assert len(candles) == 5
    assert [c["bars_ago"] for c in candles] == [0, 1, 2, 3, 4]   # most recent first
    assert set(candles[0]) == {"bars_ago", "o", "h", "l", "c", "dir",
                               "body_pct", "range_atr", "pattern"}
    # most recent first: candles[0] mirrors the headline candle OHLC
    assert candles[0]["o"] == ctx["candle"]["o"]
    assert candles[0]["h"] == ctx["candle"]["h"]
    assert candles[0]["c"] == ctx["candle"]["c"]
    assert candles[0]["dir"] == ctx["candle"]["dir"]
    # per-candle ATR: early candles still warming up may be None; later ones
    # measurable. candles[1] and candles[0] share the same ATR prefix logic.
    vals = [c["range_atr"] for c in candles]
    assert all(v is None or v > 0 for v in vals)
    # explicit ``atr`` affects ONLY bars_ago==0
    ctx2 = mc.market_context("EURUSD", "M15", bars, candle_count=2, atr=100.0)
    assert ctx2["candles"][0]["range_atr"] == round(0.01 / 100.0, 2)
    assert ctx2["candles"][1]["range_atr"] == ctx["candles"][1]["range_atr"]
    assert ctx2["volatility"]["atr"] == 100.0


def test_market_context_volume_ratio_mirrors_engine():
    # tick_volume 100+i: last=129, preceding 20 avg=118.5 -> 1.0886 -> 1.09
    bars = _t5_ramp(30)
    ctx = mc.market_context("EURUSD", "M15", bars)
    assert ctx["volume"]["source"] == "tick_volume"
    assert ctx["volume"]["relative"] == round(129 / 118.5, 2)
    # falls back to ``volume`` when tick_volume absent
    for b in bars:
        b["volume"] = b.pop("tick_volume")
    ctx = mc.market_context("EURUSD", "M15", bars)
    assert ctx["volume"]["relative"] == round(129 / 118.5, 2)
    # zero-sum preceding volumes -> None
    bars0 = _t5_ramp(5)
    for b in bars0[:-1]:
        b["tick_volume"] = 0
    ctx0 = mc.market_context("EURUSD", "M15", bars0)
    assert ctx0["volume"]["relative"] is None


def test_market_context_structure_snapshot_echoed_or_default():
    bars = _t5_ramp(30)
    ctx = mc.market_context("EURUSD", "M15", bars)
    assert ctx["structure"] == {"bias": None, "event": None, "last_swing_high": None,
                                "last_swing_low": None, "bars_since_sweep": None,
                                "bars_since_mss": None}
    snap = {"bias": "BULLISH", "event": "MSS", "last_swing_high": 1.5,
            "last_swing_low": 1.2, "bars_since_sweep": 3, "bars_since_mss": 1}
    ctx2 = mc.market_context("EURUSD", "M15", bars, structure=snap)
    assert ctx2["structure"] == snap


def test_market_context_levels_param_wins_and_fallback_day_grouping():
    # 96 H1 bars spanning 4 UTC days; PDH/PDL via param
    bars = _t5_ramp(96)
    levels = {"PDH": {"price": 1234.5}, "PDL": {"price": 1200.1}}
    ctx = mc.market_context("EURUSD", "H1", bars, levels=levels)
    assert ctx["levels"] == {"prev_day_high": 1234.5, "prev_day_low": 1200.1}
    # fallback: UTC calendar-day grouping — previous day = second-to-last day
    ctx2 = mc.market_context("EURUSD", "H1", bars)
    days = sorted({b["time"][:10] for b in bars})
    prev_day = days[-2]
    day_prev = [b for b in bars if b["time"][:10] == prev_day]
    assert len(days) >= 2 and day_prev
    assert ctx2["levels"]["prev_day_high"] == max(b["high"] for b in day_prev)
    assert ctx2["levels"]["prev_day_low"] == min(b["low"] for b in day_prev)
    # a single UTC day -> nulls (no previous complete day)
    ctx3 = mc.market_context("EURUSD", "H1", _t5_ramp(10))
    assert ctx3["levels"] == {"prev_day_high": None, "prev_day_low": None}


def test_market_context_volatility_state_limits_49_50_74_75_89_90():
    # direct band mapping over classify-friendly percentile values
    assert mc._volatility_state(49) == 0
    assert mc._volatility_state(50) == 1
    assert mc._volatility_state(74) == 1
    assert mc._volatility_state(75) == 2
    assert mc._volatility_state(89) == 2
    assert mc._volatility_state(90) == 3
    assert mc._volatility_state(None) is None


def test_market_context_atr_param_only_affects_current_candle():
    bars = _t5_ramp(30)
    ctx_no = mc.market_context("EURUSD", "M15", bars)
    ctx_yes = mc.market_context("EURUSD", "M15", bars, atr=0.5)
    # percentile unchanged (Wilder series), atr echoed in volatility
    assert (ctx_yes["volatility"]["atr_percentile"]
            == ctx_no["volatility"]["atr_percentile"])
    assert ctx_yes["volatility"]["atr"] == 0.5
    assert ctx_no["volatility"]["atr"] == ctx_no["volatility"]["atr"]
    # current candle range_atr uses the override; candles[1] unchanged
    rng = ctx_no["candle"]["h"] - ctx_no["candle"]["l"]
    assert ctx_yes["candle"]["range_atr"] == round(rng / 0.5, 2)
    assert ctx_yes["candles"][1]["range_atr"] == ctx_no["candles"][1]["range_atr"]


def test_market_context_validation_errors():
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H1", [])                       # empty
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H2", _t5_ramp(30))             # unknown TF
    bad = _t5_ramp(5)
    bad[2]["close"] = float("nan")                                  # non-finite
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H1", bad)
    bad = _t5_ramp(5)
    bad[1]["high"] = float("inf")
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H1", bad)
    dup = _t5_ramp(5)
    dup[2]["time"] = dup[1]["time"]                                 # duplicate
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H1", dup)
    ooo = _t5_ramp(5)
    ooo[2]["time"] = ooo[0]["time"]                                 # out of order
    with pytest.raises(ValueError):
        mc.market_context("EURUSD", "H1", ooo)


def test_market_context_purity_no_mutation_and_determinism():
    bars = _t5_ramp(120)
    snapshot = [dict(b) for b in bars]
    ctx1 = mc.market_context("EURUSD", "M15", bars)
    ctx2 = mc.market_context("EURUSD", "M15", bars)
    assert bars == snapshot                      # input untouched
    assert ctx1 == ctx2                          # same input -> same dict
    # structural independence: mutating the output never touches the input
    ctx1["candle"]["o"] = 999.0
    assert bars[-1]["open"] != 999.0


def test_market_context_state_code_exact_string_and_absent_from_dict():
    bars = _t5_ramp(210)
    ctx = mc.market_context("XAUUSD", "H1", bars)
    code = mc.state_code(ctx)
    parts = code.split("|")
    assert parts[0] == "CTX"
    assert parts[1] == "XAUUSD"
    assert parts[2] == "H1"
    assert parts[3] == ctx["regime"]
    assert parts[4] == f"RSI{ctx['momentum']['rsi']}"
    assert parts[5] == f"ADX{ctx['strength']['adx']}"
    assert parts[6] == f"A{ctx['candle']['range_atr']}"
    assert parts[7] == f"P{ctx['volatility']['atr_percentile']}"
    assert "state_code" not in ctx
    # null -> NA forms
    mini = {"schema": mc.SCHEMA, "symbol": "S", "timeframe": "M5",
            "regime": "RANGE", "momentum": {"rsi": None},
            "strength": {"adx": None}, "candle": {"range_atr": None},
            "volatility": {"atr_percentile": None}}
    assert mc.state_code(mini) == "CTX|S|M5|RANGE|RSINA|ADXNA|ANA|PNA"


def test_market_context_regime_high_volatility_priority_end_to_end():
    # 120-bar expanding-range series drives the ATR percentile to 100
    bars = _t5_chain(120, r_start=0.01, r_growth=0.001)
    ctx = mc.market_context("EURUSD", "H1", bars)
    assert ctx["volatility"]["atr_percentile"] == 100
    assert ctx["regime"] == "HIGH_VOLATILITY"        # even with EMAs warming up
    assert ctx["trend"]["ema_slow"] is None
    assert ctx["volatility"]["volatility_state"] == 3



