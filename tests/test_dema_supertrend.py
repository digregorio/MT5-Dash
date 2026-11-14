"""DEMA Supertrend: indicator math, strategy rules and backtest."""
from __future__ import annotations

import math

from services.dema_supertrend_indicators import (
    dema,
    ema,
    latest_signal,
    run_backtest,
    supertrend,
    wilder_atr,
)


def _bar(time: str, close: float, high: float = None, low: float = None) -> dict:  # noqa: ANN001
    return {"time": time, "open": close, "high": high if high is not None else close,
            "low": low if low is not None else close, "close": close}


def test_dema_200_needs_a_long_window_to_converge():
    import random
    rng = random.Random(7)
    closes, price = [], 1000.0
    for _ in range(3000):
        price += rng.gauss(0.0, 1.0)
        closes.append(price)
    full = dema(closes, 200)[-1]
    assert abs(dema(closes[-400:], 200)[-1] - full) > 0.1     # medido: 0.2161
    assert abs(dema(closes[-1000:], 200)[-1] - full) < 0.01   # medido: 0.0054


def test_dst_window_config_defaults():
    import config
    assert config.DST_BARS == 1000 and config.DST_MIN_BARS == 700


# ------------------------------------------------------------------- math
def test_ema_seeds_after_length():
    out = ema([1.0] * 5, 3)
    assert out[1] is None and out[2] == 1.0 and out[4] == 1.0


def test_dema_matches_formula():
    closes = [float(i % 7) + 1.0 for i in range(60)]
    e1 = ema(closes, 9)
    e1_vals = [v for v in e1 if v is not None]
    e2 = ema(e1_vals, 9)
    series = dema(closes, 9)
    idx = 40
    # locate the same point in the trimmed series
    offset = next(i for i, v in enumerate(e1) if v is not None)
    assert series[idx] == 2 * e1[idx] - e2[idx - offset]


def test_wilder_atr_constant_range():
    bars = [_bar(f"t{i}", close=100.0, high=101.0, low=99.0) for i in range(30)]
    atr = wilder_atr(bars, 12)
    assert atr[11] == 2.0 and atr[-1] == 2.0


# -------------------------------------------------------------- supertrend
def test_supertrend_flips_on_break_and_never_loosens():
    # 40 flat bars then a waterfall down: trend must flip bearish.
    bars = [_bar(f"t{i}", 100.0, 100.5, 99.5) for i in range(40)]
    bars += [_bar(f"d{i}", 100.0 - 2.0 * i, 100.5 - 2.0 * i, 98.0 - 2.0 * i) for i in range(1, 12)]
    points = supertrend(bars, 12, 3.0)
    trends = [p.trend for p in points]
    assert trends[:40] == [1] * 40
    assert -1 in trends
    # Once bearish, the active line is the dn band and it only tightens (falls).
    bear = [p for p in points if p.trend == -1]
    assert bear[0].line == bear[0].dn
    dns = [p.dn for p in bear if p.dn is not None]
    assert all(dns[i] >= dns[i + 1] - 1e-9 for i in range(len(dns) - 1))


def test_flipped_flag_marks_signal_bars():
    bars = [_bar(f"t{i}", 100.0, 100.5, 99.5) for i in range(40)]
    bars += [_bar(f"d{i}", 100.0 - 2.0 * i, 100.5 - 2.0 * i, 98.0 - 2.0 * i) for i in range(1, 12)]
    points = supertrend(bars, 12, 3.0)
    flips = [i for i, p in enumerate(points) if p.flipped]
    assert len(flips) == 1 and points[flips[0]].trend == -1


# --------------------------------------------------------------- strategy
def test_backtest_enters_on_signals_with_dema_filter():
    # Flat range (bullish drift) -> waterfall (sell flip below DEMA -> short)
    # -> strong rally -> shallow dip (sell flip ABOVE DEMA -> blocked)
    # -> final rally (buy flip above DEMA -> long).
    bars = [_bar(f"t{i}", 100.0, 100.4, 99.6) for i in range(60)]
    for i in range(1, 9):
        price = 100.0 - 3.0 * i
        bars.append(_bar(f"d{i}", price, price + 0.4, price - 0.4))
    base = 100.0 - 3.0 * 8
    for i in range(1, 13):
        price = base + 5.0 * i
        bars.append(_bar(f"u{i}", price, price + 0.4, price - 0.4))
    top = base + 5.0 * 12
    for i in range(1, 3):
        price = top - 8.0 * i
        bars.append(_bar(f"p{i}", price, price + 0.4, price - 0.4))
    bottom = top - 8.0 * 2
    for i in range(1, 5):
        price = bottom + 4.0 * i
        bars.append(_bar(f"r{i}", price, price + 0.4, price - 0.4))
    result = run_backtest(bars, symbol="EURUSD", dema_length=30, atr_period=10, atr_multiplier=2.0)
    dirs = [t["direction"] for t in result["trades"]]
    assert "short" in dirs, "waterfall flip below DEMA must open a short"
    assert "long" in dirs, "buy flip above DEMA after the dip must open a long"
    # the dip flip happens above DEMA: no short may come from it
    dip_shorts = [t for t in result["trades"]
                  if t["direction"] == "short" and t["entry_time"].startswith("p")]
    assert not dip_shorts


def test_backtest_blocks_short_entry_above_dema():
    # Strong uptrend: sell flips happen but price stays above DEMA -> no shorts.
    bars = [_bar(f"t{i}", 100.0 + 0.4 * i, 100.9 + 0.4 * i, 99.5 + 0.4 * i) for i in range(80)]
    result = run_backtest(bars, symbol="EURUSD", dema_length=30, atr_period=10, atr_multiplier=6.0)
    assert not [t for t in result["trades"] if t["direction"] == "short"]


def test_backtest_stats_are_consistent():
    bars = [_bar(f"t{i}", 100.0 + (i % 10) * 0.3, 101.0 + (i % 10) * 0.3, 99.0 + (i % 10) * 0.3)
            for i in range(120)]
    result = run_backtest(bars, symbol="EURUSD", dema_length=20, atr_period=8, atr_multiplier=1.5)
    s = result["stats"]
    assert s["trades"] == s["wins"] + s["losses"] + s["open_trades"]
    for r in s["ranking"]:
        assert r["trades"] >= 1 and math.isfinite(r["total_r"])


def test_latest_signal_returns_plan():
    bars = [_bar(f"t{i}", 100.0, 100.5, 99.5) for i in range(60)]
    sig = latest_signal(bars, dema_length=30, atr_period=10, atr_multiplier=2.0)
    assert sig["ready"] is True and sig["trend"] in (1, -1)
    assert sig["plan"]["side"] == "long" if sig["trend"] == 1 else sig["plan"]["side"] == "short"
