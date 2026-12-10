"""DEMA Supertrend: indicator math, strategy rules and backtest."""
from __future__ import annotations

import math
import random

import pytest

from services.dema_supertrend_indicators import (
    BtStats,
    dema,
    dst_risk_context,
    ema,
    exit_for,
    latest_signal,
    run_backtest,
    signal_series,
    supertrend,
    wilder_atr,
)


def _bar(time: str, close: float, high: float = None, low: float = None) -> dict:  # noqa: ANN001
    return {"time": time, "open": close, "high": high if high is not None else close,
            "low": low if low is not None else close, "close": close}


def _forensic_bars(seed: int) -> list[dict]:
    """The complete R2/R3 generator, with an isolated random stream."""
    rng = random.Random(seed)
    price = 100.0
    bars = []
    for i in range(400):
        open_ = price
        range_ = rng.choice([0.15, 0.25, 0.35, 0.5, 3.0, 6.0])
        close = open_ + rng.uniform(-range_, range_)
        high = max(open_, close) + rng.uniform(0, range_ * 0.5)
        low = min(open_, close) - rng.uniform(0, range_ * 0.5)
        bars.append({"time": str(i), "open": open_, "high": high,
                     "low": low, "close": close})
        price = close
    return bars


@pytest.mark.parametrize(
    ("direction", "entry", "stop", "expected"),
    [
        ("long", 100.0, 99.0, True),
        ("long", 100.0, 101.0, False),
        ("short", 100.0, 101.0, True),
        ("short", 100.0, 99.0, False),
        ("long", 100.0, 100.0, False),
        ("short", 100.0, 100.0, False),
        ("long", 100.0, None, False),
        ("long", 100.0, float("nan"), False),
        ("short", 100.0, float("inf"), False),
        ("long", 0.0, -1.0, False),
        ("unknown", 100.0, 99.0, False),
    ],
)
def test_initial_stop_must_be_on_risk_side(direction, entry, stop, expected):
    from services.dema_supertrend_indicators import valid_initial_stop

    assert valid_initial_stop(direction, entry, stop) is expected


@pytest.mark.parametrize("seed", [25, 29])
def test_forensic_wrong_side_stop_seeds_are_rejected(seed):
    result = run_backtest(
        _forensic_bars(seed), symbol="X", dema_length=20,
        atr_period=12, atr_multiplier=0.5,
    )

    assert result["trades"]
    for trade in result["trades"]:
        risk_side = (
            trade["stop_loss"] < trade["entry_price"]
            if trade["direction"] == "long"
            else trade["stop_loss"] > trade["entry_price"]
        )
        assert risk_side, trade
        assert not (trade["exit_reason"] == "stop_loss" and trade["profit_r"] > 0), trade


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
    assert s["trades"] == s["closed_trades"] + s["open_trades"]
    assert s["closed_trades"] == s["wins"] + s["losses"] + s["breakevens"]
    for r in s["ranking"]:
        assert r["trades"] >= 1 and math.isfinite(r["total_r"])
        assert r["closed_trades"] == r["wins"] + r["losses"] + r["breakevens"]
        closed = [
            trade for trade in result["trades"]
            if f"{trade['symbol']}|{trade['direction']}" == r["key"]
            and trade["exit_price"] is not None
        ]
        expected_total = round(sum(trade["profit_r"] for trade in closed), 2)
        assert r["closed_trades"] == len(closed)
        assert r["total_r"] == pytest.approx(expected_total)
        assert r["expectancy_r"] == pytest.approx(
            round(expected_total / len(closed), 3) if closed else 0.0
        )


def test_breakeven_is_separate_from_losses():
    import json
    from services.dema_supertrend_indicators import BtTrade, _summarize_trades

    def trade(profit_r, exit_price, reason):
        return BtTrade(
            symbol="X", direction="long", entry_time="t0", entry_price=100.0,
            stop_loss=95.0, exit_time="t1" if exit_price is not None else None,
            exit_price=exit_price, exit_reason=reason, profit_r=profit_r,
        )

    stats = _summarize_trades([
        trade(1.0, 110.0, "supertrend_exit"),
        trade(-1.0, 95.0, "stop_loss"),
        trade(0.0, 100.0, "supertrend_exit"),
        trade(0.0, None, "end_of_data"),
    ])
    payload = stats.as_dict()

    assert payload["trades"] == 4
    assert payload["closed_trades"] == 3 and payload["open_trades"] == 1
    assert payload["wins"] == 1 and payload["losses"] == 1
    assert payload["breakevens"] == 1
    assert payload["win_rate"] == pytest.approx(0.333)
    assert payload["expectancy_r"] == 0
    bucket = payload["ranking"][0]
    assert bucket["closed_trades"] == 3 and bucket["open_trades"] == 1
    assert bucket["wins"] == 1 and bucket["losses"] == 1 and bucket["breakevens"] == 1
    json.dumps(payload, allow_nan=False)


def test_bucket_expectancy_drives_ranking():
    stats = BtStats()
    stats.by_key = {
        "X|long": {"trades": 1, "wins": 0, "total_r": -0.16},
        "X|short": {"trades": 1, "wins": 1, "total_r": 0.13},
    }

    ranking = stats.as_dict()["ranking"]

    assert [row["key"] for row in ranking] == ["X|short", "X|long"]
    assert ranking[0]["expectancy_r"] == pytest.approx(0.13)
    assert ranking[0]["closed_trades"] == 1
    assert ranking[0]["open_trades"] == 0
    assert ranking[0]["breakevens"] == 0


def test_open_trade_is_not_a_closed_bucket_sample():
    stats = BtStats()
    stats.by_key = {
        "X|long": {"trades": 2, "wins": 1, "total_r": 0.13, "open_trades": 1},
    }

    row = stats.as_dict()["ranking"][0]

    assert row["trades"] == 2 and row["open_trades"] == 1
    assert row["closed_trades"] == 1
    assert row["expectancy_r"] == pytest.approx(0.13)


def test_ranking_ties_are_deterministic():
    first = BtStats()
    second = BtStats()
    first.by_key = {
        "X|short": {"trades": 1, "wins": 1, "total_r": 0.1},
        "X|long": {"trades": 1, "wins": 1, "total_r": 0.1},
    }
    second.by_key = {
        "X|long": {"trades": 1, "wins": 1, "total_r": 0.1},
        "X|short": {"trades": 1, "wins": 1, "total_r": 0.1},
    }

    assert first.as_dict()["ranking"] == second.as_dict()["ranking"]
    assert [row["key"] for row in first.as_dict()["ranking"]] == ["X|long", "X|short"]


def test_latest_signal_returns_plan():
    bars = [_bar(f"t{i}", 100.0, 100.5, 99.5) for i in range(60)]
    sig = latest_signal(bars, dema_length=30, atr_period=10, atr_multiplier=2.0)
    assert sig["ready"] is True and sig["trend"] in (1, -1)
    assert sig["plan"]["side"] == "long" if sig["trend"] == 1 else sig["plan"]["side"] == "short"


# ------------------------------------------------- single exit rule (Task 7)
def _trend_bars(n: int) -> list:
    """Steady upward trend with small wicks: DEMA(30) converges and the
    Supertrend is defined on the last bar."""
    return [_bar(f"t{i}", 100.0 + 0.2 * i, 100.5 + 0.2 * i, 99.5 + 0.2 * i) for i in range(n)]


def _whipsaw_bars(n: int) -> list:
    """Sawtooth with sharp reversals: several Supertrend flips, plus a deep
    wick every other leg (5 bars in) that pierces the entry stop intrabar —
    so trades close by both stop_loss and supertrend_exit."""
    bars = []
    price = 100.0
    for i in range(n):
        leg = i // 14
        pos = i % 14
        if leg % 2 == 0:
            price += 1.0
            wick = price - 8.0 if (pos == 5 and leg % 4 == 0) else price - 0.4
            bars.append(_bar(f"b{i}", price, price + 0.4, wick))
        else:
            price -= 1.0
            wick = price + 8.0 if (pos == 5 and leg % 4 == 3) else price + 0.4
            bars.append(_bar(f"b{i}", price, wick, price - 0.4))
    return bars


def test_exit_rule_stop_uses_the_wick_not_the_close():
    assert exit_for("long", 98.0, low=97.9, high=100.5, close=100.0, trend=1) == ("stop_loss", 98.0)
    assert exit_for("short", 102.0, low=99.0, high=102.1, close=100.0, trend=-1) == ("stop_loss", 102.0)


def test_exit_rule_stop_wins_over_flip_and_flip_exits_at_close():
    assert exit_for("long", 98.0, low=97.0, high=100.0, close=97.5, trend=-1) == ("stop_loss", 98.0)
    assert exit_for("long", 98.0, low=99.0, high=104.5, close=104.0, trend=-1) == ("supertrend_exit", 104.0)
    assert exit_for("long", 98.0, low=99.0, high=101.0, close=100.5, trend=1) is None


def test_signal_series_last_item_equals_latest_signal():
    bars = _trend_bars(400)
    sig = latest_signal(bars, dema_length=30)
    assert sig["ready"] is True
    assert signal_series(bars, dema_length=30)[-1] == sig


def test_backtest_and_tracker_agree_on_the_same_bars():
    from services.dema_supertrend_tracker import DemaSupertrendTracker
    from test_dema_supertrend_tracker import JsonStore
    bars = _whipsaw_bars(600)
    bt = run_backtest(bars, symbol="X", dema_length=30, atr_period=10, atr_multiplier=2.0)
    tracker = DemaSupertrendTracker(JsonStore())
    for sig in signal_series(bars, dema_length=30, atr_period=10, atr_multiplier=2.0):
        tracker.process_signal("X", "M15", sig)
    live = [(t["entry_time"], t["exit_reason"], t["profit_r"]) for t in tracker.trades if t["exit_price"] is not None]
    back = [(t["entry_time"], t["exit_reason"], round(t["profit_r"], 3)) for t in bt["trades"] if t["exit_price"] is not None]
    assert live == back and len(live) >= 3


# ------------------------------------------------- risk context (Task 10)
def _ctx_bars(n: int = 400) -> list:
    return [_bar(f"t{i}", 100.0 + 0.1 * i, 100.6 + 0.1 * i, 99.6 + 0.1 * i) for i in range(n)]


def test_risk_context_has_the_three_measures():
    bars = _ctx_bars()
    ctx = dst_risk_context(bars, signal_series(bars, dema_length=30))
    assert set(ctx) == {"atr_ratio", "dema_distance_atr", "flips_last_50"} and ctx["atr_ratio"] > 0
    assert ctx["dema_distance_atr"] >= 0
    assert isinstance(ctx["flips_last_50"], int)


def test_risk_context_constant_range_atr_ratio_is_one():
    bars = [_bar(f"t{i}", 100.0, 101.0, 99.0) for i in range(200)]
    ctx = dst_risk_context(bars, signal_series(bars, dema_length=30))
    assert abs(ctx["atr_ratio"] - 1.0) < 1e-9


def test_risk_context_insufficient_history_is_none():
    bars = [_bar(f"t{i}", 100.0 + 0.1 * i, 100.6 + 0.1 * i, 99.6 + 0.1 * i) for i in range(10)]
    ctx = dst_risk_context(bars, signal_series(bars, dema_length=30))
    assert ctx["atr_ratio"] is None and ctx["dema_distance_atr"] is None
    assert isinstance(ctx["flips_last_50"], int)  # count still defined (0)


def test_risk_context_counts_flips_in_the_last_50_bars():
    bars = _trend_bars(120)
    sigs = signal_series(bars, dema_length=30, atr_period=10, atr_multiplier=2.0)
    ctx = dst_risk_context(bars, sigs)
    assert ctx["flips_last_50"] == sum(1 for s in sigs[-50:] if s.get("flipped_on_last_bar"))


def test_risk_context_uses_the_same_dema_as_the_signal():
    """Critical #1 (final review): dema_distance_atr must measure the distance to
    the SAME DEMA the signal is built on (Task 5 standard is DEMA 200), never a
    hardcoded shorter one. Passing the signal's dema_length must make the risk
    context's distance match |close - dema(signal)| / ATR exactly."""
    bars = _ctx_bars(400)
    length = 30
    closes = [float(b.get("close") or 0.0) for b in bars]
    sigs = signal_series(bars, dema_length=length)
    ctx = dst_risk_context(bars, sigs, dema_length=length)
    dema_series = dema(closes, length)
    atr_series = wilder_atr(bars, 12)
    sig = sigs[-1]
    expected = abs(sig["close"] - dema_series[-1]) / atr_series[-1]
    assert ctx["dema_distance_atr"] is not None
    assert abs(ctx["dema_distance_atr"] - expected) < 1e-9
