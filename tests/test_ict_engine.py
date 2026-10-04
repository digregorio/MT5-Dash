"""Golden tests for the ICT/SMC engine with synthetic series."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ict import engine


def _bar(t: datetime, o: float, h: float, l: float, c: float) -> dict:
    return {"time": t.isoformat(timespec="seconds"), "open": o, "high": h, "low": l, "close": c, "volume": 100}


def _range_bars(start: datetime, count: int, base: float = 100.0, amp: float = 1.0, step_minutes: int = 15) -> list[dict]:
    bars = []
    pattern = [0.0, 0.6, 1.0, 0.6, 0.0, -0.6, -1.0, -0.6]
    for i in range(count):
        level = base + amp * pattern[i % len(pattern)]
        nxt = base + amp * pattern[(i + 1) % len(pattern)]
        o, c = level, nxt
        bars.append(_bar(start + timedelta(minutes=step_minutes * i), o, max(o, c) + amp * 0.15, min(o, c) - amp * 0.15, c))
    return bars


def _bullish_setup_series(with_displacement: bool = True) -> list[dict]:
    start = datetime(2026, 3, 2, 1, 0)
    bars = _range_bars(start, 64, base=100.0, amp=1.0)
    t = start + timedelta(minutes=15 * len(bars))
    bars.append(_bar(t, 99.4, 99.5, 98.2, 99.3)); t += timedelta(minutes=15)
    if with_displacement:
        bars.append(_bar(t, 99.3, 99.9, 99.2, 99.8)); t += timedelta(minutes=15)
        bars.append(_bar(t, 99.8, 99.85, 99.5, 99.55)); t += timedelta(minutes=15)
        bars.append(_bar(t, 99.55, 102.4, 99.5, 102.3)); t += timedelta(minutes=15)
        bars.append(_bar(t, 102.3, 103.0, 101.2, 102.8)); t += timedelta(minutes=15)
        for k in range(6):
            bars.append(_bar(t, 102.8 + k * 0.1, 103.1 + k * 0.1, 102.6 + k * 0.1, 102.9 + k * 0.1)); t += timedelta(minutes=15)
    else:
        for k in range(10):
            bars.append(_bar(t, 99.3 + k * 0.05, 99.45 + k * 0.05, 99.2 + k * 0.05, 99.35 + k * 0.05)); t += timedelta(minutes=15)
    return bars


def test_swings_are_confirmed_pivots_only():
    swings = engine.find_swings(_range_bars(datetime(2026, 3, 2, 1, 0), 40), 3, 3)
    assert swings and all(s["confirmed_index"] == s["index"] + 3 for s in swings)
    assert all(s["confirmed_index"] < 40 for s in swings)
    assert {s["kind"] for s in swings} == {"high", "low"}


def test_structure_detects_bullish_choch_and_order_block_with_fvg():
    bars = _bullish_setup_series()
    result = engine.analyze_timeframe("TEST", "M15", bars)
    assert result["status"] == "ok"
    assert any(e["direction"] == "bullish" for e in result["structure"]["events"])
    assert result["structure"]["trend"] == "bullish"
    assert {z["kind"] for z in result["zones"]} >= {"OB", "FVG"}
    ob = next(z for z in result["zones"] if z["kind"] == "OB" and z["bias"] == "bullish")
    assert ob["status"] == "active" and ob["time"] == bars[-9]["time"]
    fvg = next(z for z in result["zones"] if z["kind"] == "FVG" and z["bias"] == "bullish")
    assert fvg["ce"] == (fvg["top"] + fvg["bottom"]) / 2
    assert any(d["with_fvg"] for d in result["displacements"])


def test_liquidity_pools_and_sweep_of_equal_lows():
    result = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series())
    assert {"EQL", "EQH", "ASIA_L"} <= {p["kind"] for p in result["liquidity"]}
    assert any(s["side"] == "sell_side" and s["direction"] == "bullish" for s in result["sweeps"])


def test_dealing_range_equilibrium_and_ote():
    rng = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series())["dealing_range"]
    assert rng and rng["equilibrium"] == rng["low"] + rng["size"] / 2
    assert rng["low"] <= rng["ote_bottom"] < rng["ote_top"] <= rng["high"]
    assert rng["position"] == "premium"


def test_setup_requires_sweep_displacement_and_zone_in_discount():
    result = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series(True), bias="bullish", now=datetime(2026, 3, 2, 10, 0))
    assert result["setups"]
    best = result["setups"][0]
    assert best["direction"] == "long" and best["score"] >= 60
    assert any("Sweep" in c for c in best["confluences"])
    assert any("Displacement" in c for c in best["confluences"])
    assert any("Killzone" in c for c in best["confluences"])
    assert best["invalidation"] == best["zone_bottom"]
    assert best["entry"] > best["sl"] and best["tp1"] > best["entry"]
    assert best["r_multiple"] > 0
    assert best["score"] == min(100, int(round(sum(item["points"] for item in best["score_breakdown"]) * best["multiplier"])))
    assert best["gates"]["sweep"] and best["gates"]["mss"] and best["gates"]["htf_aligned"]


def test_setup_does_not_use_zone_created_after_mss():
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 40)
    zone = {"zone_id": "future", "kind": "OB", "bias": "bullish", "status": "active", "created_index": 25,
            "time": bars[25]["time"], "top": 100.2, "bottom": 99.9, "ce": 100.05}
    sweep = {"index": 15, "side": "sell_side", "direction": "bullish", "pool": "EQL", "pool_price": 99,
             "major": True, "time": bars[15]["time"]}
    structure = {"events": [{"index": 21, "direction": "bullish", "type": "CHOCH", "price": 101, "time": bars[21]["time"]}]}
    rng = {"high": 103, "low": 98, "equilibrium": 100.5, "ote_bottom": 99.5, "ote_top": 100.2, "position": "discount"}
    assert engine.build_setups("TEST", "M15", bars, "bullish", structure, [zone], [sweep], [], rng, engine._cfg(None)) == []


def test_setup_does_not_use_displacement_after_mss():
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 40)
    zone = {"zone_id": "zone", "kind": "OB", "bias": "bullish", "status": "active", "created_index": 20,
            "time": bars[20]["time"], "top": 100.2, "bottom": 99.9, "ce": 100.05}
    sweep = {"index": 15, "side": "sell_side", "direction": "bullish", "pool": "EQL", "pool_price": 99,
             "major": True, "time": bars[15]["time"]}
    structure = {"events": [{"index": 21, "direction": "bullish", "type": "CHOCH", "price": 101, "time": bars[21]["time"]}]}
    later_displacement = [{"index": 24, "time": bars[24]["time"], "direction": "bullish", "atr_multiple": 2, "with_fvg": True}]
    rng = {"high": 103, "low": 98, "equilibrium": 100.5, "ote_bottom": 99.5, "ote_top": 100.2, "position": "discount"}
    setups = engine.build_setups("TEST", "M15", bars, "bullish", structure, [zone], [sweep], later_displacement, rng, engine._cfg(None))
    assert setups and setups[0]["gates"]["displacement_fvg"] is False


def test_setup_without_displacement_never_reaches_tier_a():
    result = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series(False), bias="bullish")
    assert result["setups"] == []
    # Exercise the hard cap independently of the detector by constructing the
    # smallest valid setup input with a sweep/MSS/zone but no displacement.
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 40)
    zone = {"zone_id": "z", "kind": "OB", "bias": "bullish", "status": "active", "created_index": 20, "time": bars[20]["time"], "top": 100.2, "bottom": 99.9, "ce": 100.05}
    sweep = {"index": 15, "side": "sell_side", "direction": "bullish", "pool": "EQL", "pool_price": 99, "major": True, "time": bars[15]["time"]}
    structure = {"events": [{"index": 21, "direction": "bullish", "type": "CHOCH", "price": 101, "time": bars[21]["time"]}]}
    rng = {"high": 103, "low": 98, "equilibrium": 100.5, "ote_bottom": 99.5, "ote_top": 100.2, "position": "discount"}
    setups = engine.build_setups("TEST", "M15", bars, "bullish", structure, [zone], [sweep], [], rng, engine._cfg(None), now=datetime(2026, 3, 2, 10, 0))
    assert setups and setups[0]["score"] <= 59
    assert setups[0]["gates"]["displacement_fvg"] is False
    assert setups[0]["tier"] not in {"A", "A+"}


def test_context_penalises_news_and_rewards_alignment():
    bars = _bullish_setup_series(True)
    calm = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"minutes_to_high_impact_event": None})["setups"][0]
    news = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"minutes_to_high_impact_event": 10})["setups"][0]
    aligned = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"edgefinder_direction": "bullish"})["setups"][0]
    assert news["score"] < calm["score"] and news["suppressed"]
    assert aligned["score"] >= calm["score"]


def test_analyze_symbol_uses_htf_bias_and_ranks_setups():
    bars = _bullish_setup_series(True)
    out = engine.analyze_symbol("TEST", {"H4": bars, "M15": bars}, htf="H4")
    assert out["bias"] == out["timeframes"]["M15"]["bias"] == "bullish"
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
    assert result["status"] == "insufficient_bars" and result["zones"] == [] and result["setups"] == []
