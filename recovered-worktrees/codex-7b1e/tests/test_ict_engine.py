"""Golden tests for the ICT/SMC engine with synthetic series."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ict import engine


def _bar(t: datetime, o: float, h: float, l: float, c: float) -> dict:
    return {"time": t.isoformat(timespec="seconds"), "open": o, "high": h, "low": l, "close": c, "volume": 100}


def _range_bars(start: datetime, count: int, base: float = 100.0, amp: float = 1.0, step_minutes: int = 15) -> list[dict]:
    """Choppy range around ``base`` with clear swing highs/lows and equal lows."""
    bars = []
    pattern = [0.0, 0.6, 1.0, 0.6, 0.0, -0.6, -1.0, -0.6]
    for i in range(count):
        level = base + amp * pattern[i % len(pattern)]
        nxt = base + amp * pattern[(i + 1) % len(pattern)]
        o, c = level, nxt
        h, l = max(o, c) + amp * 0.15, min(o, c) - amp * 0.15
        bars.append(_bar(start + timedelta(minutes=step_minutes * i), o, h, l, c))
    return bars


def _bullish_setup_series(with_displacement: bool = True) -> list[dict]:
    start = datetime(2026, 3, 2, 1, 0)  # Monday, server time
    bars = _range_bars(start, 64, base=100.0, amp=1.0)
    t = start + timedelta(minutes=15 * len(bars))
    # Sweep of the equal lows (~98.85): wick below, close back inside.
    bars.append(_bar(t, 99.4, 99.5, 98.2, 99.3)); t += timedelta(minutes=15)
    if with_displacement:
        # Displacement candles leaving an FVG and breaking the last swing high (~101.15).
        bars.append(_bar(t, 99.3, 99.9, 99.2, 99.8)); t += timedelta(minutes=15)      # last bearish-ish? no: bullish small
        bars.append(_bar(t, 99.8, 99.85, 99.5, 99.55)); t += timedelta(minutes=15)    # bearish candle -> order block
        bars.append(_bar(t, 99.55, 102.4, 99.5, 102.3)); t += timedelta(minutes=15)   # displacement (body ~2.75 >> 1.5 ATR)
        bars.append(_bar(t, 102.3, 103.0, 101.2, 102.8)); t += timedelta(minutes=15)  # gap vs bar[-3].high (99.85) < low 101.2 -> FVG
        for k in range(6):                                                              # drift up, zone untouched
            bars.append(_bar(t, 102.8 + k * 0.1, 103.1 + k * 0.1, 102.6 + k * 0.1, 102.9 + k * 0.1)); t += timedelta(minutes=15)
    else:
        for k in range(10):                                                             # slow grind, no displacement, no MSS
            bars.append(_bar(t, 99.3 + k * 0.05, 99.45 + k * 0.05, 99.2 + k * 0.05, 99.35 + k * 0.05)); t += timedelta(minutes=15)
    return bars


def test_swings_are_confirmed_pivots_only():
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 40)
    swings = engine.find_swings(bars, 3, 3)
    assert swings
    assert all(s["confirmed_index"] == s["index"] + 3 for s in swings)
    assert all(s["confirmed_index"] < len(bars) for s in swings)
    assert {s["kind"] for s in swings} == {"high", "low"}


def test_structure_detects_bullish_choch_and_order_block_with_fvg():
    bars = _bullish_setup_series()
    result = engine.analyze_timeframe("TEST", "M15", bars)
    assert result["status"] == "ok"
    events = result["structure"]["events"]
    assert any(e["direction"] == "bullish" for e in events)
    assert result["structure"]["trend"] == "bullish"
    kinds = {z["kind"] for z in result["zones"]}
    assert "OB" in kinds and "FVG" in kinds
    ob = next(z for z in result["zones"] if z["kind"] == "OB" and z["bias"] == "bullish")
    assert ob["status"] == "active"
    assert ob["time"] == bars[-9]["time"]  # the bearish candle before displacement, timestamp from the bar
    fvg = next(z for z in result["zones"] if z["kind"] == "FVG" and z["bias"] == "bullish")
    assert fvg["ce"] == (fvg["top"] + fvg["bottom"]) / 2
    assert any(d["with_fvg"] for d in result["displacements"])


def test_liquidity_pools_and_sweep_of_equal_lows():
    bars = _bullish_setup_series()
    result = engine.analyze_timeframe("TEST", "M15", bars)
    pool_kinds = {p["kind"] for p in result["liquidity"]}
    assert "EQL" in pool_kinds and "EQH" in pool_kinds
    assert "ASIA_L" in pool_kinds  # session extremes of the current day
    sweeps = result["sweeps"]
    assert any(s["side"] == "sell_side" and s["direction"] == "bullish" for s in sweeps)


def test_dealing_range_equilibrium_and_ote():
    bars = _bullish_setup_series()
    rng = engine.analyze_timeframe("TEST", "M15", bars)["dealing_range"]
    assert rng is not None
    assert rng["equilibrium"] == rng["low"] + rng["size"] / 2
    assert rng["low"] <= rng["ote_bottom"] < rng["ote_top"] <= rng["high"]
    assert rng["position"] == "premium"  # price extended above EQ after the rally


def test_setup_requires_sweep_displacement_and_zone_in_discount():
    good = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series(True), bias="bullish", now=datetime(2026, 3, 2, 10, 0))
    assert good["setups"], "sweep -> displacement/MSS -> zone in discount must produce a setup"
    best = good["setups"][0]
    assert best["direction"] == "long"
    assert best["score"] >= 60
    assert any("Sweep" in c for c in best["confluences"])
    assert any("Displacement" in c for c in best["confluences"])
    assert any("Killzone" in c for c in best["confluences"])  # 10:00 London killzone
    assert best["invalidation"] == best["zone_bottom"]

    bad = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series(False), bias="bullish")
    assert bad["setups"] == []


def test_context_penalises_news_and_rewards_alignment():
    bars = _bullish_setup_series(True)
    calm = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"minutes_to_high_impact_event": None})["setups"][0]
    news = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"minutes_to_high_impact_event": 10})["setups"][0]
    aligned = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"edgefinder_direction": "bullish"})["setups"][0]
    assert news["score"] < calm["score"]
    assert aligned["score"] >= calm["score"]


def test_analyze_symbol_uses_htf_bias_and_ranks_setups():
    bars = _bullish_setup_series(True)
    out = engine.analyze_symbol("TEST", {"H4": bars, "M15": bars}, htf="H4")
    assert out["bias"] == "bullish"
    assert out["timeframes"]["M15"]["bias"] == "bullish"
    assert out["setups"] == sorted(out["setups"], key=lambda s: s["score"], reverse=True)
    assert out["best_score"] >= 60


def test_proximity_events_classify_distance():
    zones = [{"zone_id": "z1", "kind": "OB", "bias": "bullish", "status": "active", "top": 100.0, "bottom": 99.0, "ce": 99.5, "score": 70}]
    assert engine.proximity_events(zones, 100.4, atr_value=1.0)[0]["type"] == "PRICE_APPROACHING"
    assert engine.proximity_events(zones, 99.8, atr_value=1.0)[0]["type"] == "PRICE_IN_ZONE"
    assert engine.proximity_events(zones, 99.51, atr_value=1.0)[0]["type"] == "PRICE_AT_CE"
    assert engine.proximity_events(zones, 103.0, atr_value=1.0) == []


def test_insufficient_bars_is_explicit():
    result = engine.analyze_timeframe("TEST", "M15", _range_bars(datetime(2026, 3, 2), 5))
    assert result["status"] == "insufficient_bars"
    assert result["zones"] == [] and result["setups"] == []
