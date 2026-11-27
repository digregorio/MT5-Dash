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
        # Retrace toward the zone after the displacement (price still in the first half of the
        # way from the entry to the liquidity target, as a live setup must be).
        for k in range(6):
            o = 102.8 - k * 0.24
            bars.append(_bar(t, o, o + 0.1, o - 0.34, o - 0.24)); t += timedelta(minutes=15)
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
    from services.trade_enrichment import killzone_label
    from services.trade_enrichment import parse_time
    result = engine.analyze_timeframe("TEST", "M15", _bullish_setup_series(True), bias="bullish", now=datetime(2026, 3, 2, 10, 0))
    assert result["setups"]
    best = result["setups"][0]
    assert best["direction"] == "long" and best["score"] >= 60
    assert any("Sweep" in c for c in best["confluences"])
    assert any("Displacement" in c for c in best["confluences"])
    # Killzone is read at the MSS bar (causal), never from the wall clock of the analysis.
    assert best["killzone_active"] == bool(killzone_label(parse_time(best["created_bar_time"])))
    # Proximal-edge entry, structural stop beyond the zone, target on resting liquidity.
    assert best["entry"] == best["zone_top"]
    assert best["invalidation"] == best["sl"] < best["zone_bottom"]
    assert best["levels"]["target_name"] and best["tp1"] > best["entry"]
    assert best["r_multiple"] >= engine.DEFAULT_CONFIG["min_rr"]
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
    loose = engine._cfg({"min_rr": 0, "min_zone_atr": 0})   # this test is about sequencing, not levels
    setups = engine.build_setups("TEST", "M15", bars, "bullish", structure, [zone], [sweep], later_displacement, rng, loose)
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
    loose = engine._cfg({"min_rr": 0, "min_zone_atr": 0})
    setups = engine.build_setups("TEST", "M15", bars, "bullish", structure, [zone], [sweep], [], rng, loose, now=datetime(2026, 3, 2, 10, 0))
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


# ------------------------------------------- improvements ported from smc_alerts.py
def test_atr_is_wilder_rma_not_plain_average():
    flat = [_bar(datetime(2026, 3, 2, 1, 0) + timedelta(minutes=15 * i), 100, 101, 99, 100) for i in range(40)]
    assert abs(engine.atr(flat) - 2.0) < 1e-9
    bars = [dict(b) for b in flat]
    bars[15] = _bar(datetime(2026, 3, 2, 1, 0) + timedelta(minutes=15 * 15), 100, 115, 99, 100)   # one violent true range
    wilder = engine.atr(bars)
    # Wilder keeps a decaying memory of the spike; a plain last-14 average would be 2.0
    assert 2.02 < wilder < 2.5


def test_displacement_requires_close_in_extreme_third():
    """G-1: Displacement = middle candle of an FVG that also meets body/close criteria.
    Without an FVG, no displacement is detected (even with strong body/close)."""
    t = datetime(2026, 3, 2, 1, 0)
    # No FVG provided -> no displacement
    mid_close = [_bar(t, 100, 104, 100, 102)]
    assert engine.displacements(mid_close, 1.0, [], k=1.5) == []
    extreme_close = [_bar(t, 100, 104, 100, 103.6)]
    assert engine.displacements(extreme_close, 1.0, [], k=1.5) == []

    # With FVG: the middle candle (index 1) IS the displacement if it meets criteria
    # FVG at indices 0,1,2 -> middle is index 1 (created_index=2)
    # Bullish FVG: candle 2 low > candle 0 high, gap >= threshold
    # Use k=0.5 to match the actual ATR of the test bars
    bars_fvg = [
        _bar(t, 100, 101, 99, 100.5),    # index 0: left candle, high=101
        _bar(t + timedelta(minutes=15), 100.5, 105, 100, 104),  # index 1: MIDDLE = displacement, body=3.5, close=104 (top)
        _bar(t + timedelta(minutes=30), 104, 106, 103, 105),    # index 2: right candle, low=103 > 101
    ]
    gaps = engine.fair_value_gaps(bars_fvg, atr_value=1.0, min_atr=0.1)
    assert gaps, f"FVG not detected: gaps={gaps}"
    # k=0.5 because local ATR ~5, body=3.5 -> need k <= 3.5/5 = 0.7
    out = engine.displacements(bars_fvg, 1.0, gaps, k=0.5)
    assert out and out[0]["direction"] == "bullish" and out[0]["close_frac"] >= 2 / 3
    assert out[0]["with_fvg"] is True


def test_order_block_search_is_bounded_by_lookback():
    bars = []
    for i in range(10):
        o, c = 100.0 + i, 100.5 + i                        # bullish every bar
        bars.append(_bar(datetime(2026, 3, 2, 1, 0) + timedelta(minutes=15 * i), o, c + 0.2, o - 0.2, c))
    bars[3] = _bar(datetime(2026, 3, 2, 1, 0) + timedelta(minutes=15 * 3), 101.0, 101.2, 100.4, 100.6)   # unica vela de baixa
    event = {"index": 8, "direction": "bullish", "type": "CHOCH", "swing_index": 0,
             "price": 101.5, "time": bars[8]["time"]}
    assert engine.order_blocks(bars, [event], lookback=3) == []          # janela 5..7 sem vela contraria
    found = engine.order_blocks(bars, [event], lookback=6)               # alcanca a barra 3
    assert [b["index"] for b in found] == [3]


def test_multi_bar_sweep_raid_and_break():
    t0 = datetime(2026, 3, 2, 1, 0)
    pool = {"kind": "EQH", "side": "buy_side", "price": 100.0, "index": 0,
            "time": t0.isoformat(timespec="seconds"), "source": "swings"}

    def mk(i, o, h, l, c):
        return _bar(t0 + timedelta(minutes=15 * i), o, h, l, c)

    base = [mk(i, 99.5, 99.8, 99.2, 99.5) for i in range(8)]
    # raid multi-barra: barra 2 atravessa, barra 3 fecha de volta -> sweep na barra 3
    bars = [dict(b) for b in base]
    bars[2] = mk(2, 99.5, 100.3, 99.4, 100.2)
    bars[3] = mk(3, 100.2, 100.35, 99.4, 99.6)
    sweeps = engine.liquidity_sweeps(bars, [pool], lookback=80, raid_max_bars=3)
    assert sweeps and sweeps[0]["index"] == 3 and sweeps[0]["raid_bars"] == 2 and sweeps[0]["extreme"] == 100.35
    # sweep de barra unica continua igual
    bars = [dict(b) for b in base]
    bars[2] = mk(2, 99.5, 100.3, 99.4, 99.6)
    sweeps = engine.liquidity_sweeps(bars, [pool], lookback=80, raid_max_bars=3)
    assert sweeps and sweeps[0]["index"] == 2 and sweeps[0]["raid_bars"] == 1
    # rompimento (BOS): fecha acima por mais de 3 barras -> nenhum sweep
    bars = [dict(b) for b in base]
    for i in (2, 3, 4, 5):
        bars[i] = mk(i, 100.1, 100.5, 100.0, 100.3)
    bars[6] = mk(6, 100.3, 100.4, 99.4, 99.6)
    assert engine.liquidity_sweeps(bars, [pool], lookback=80, raid_max_bars=3) == []


def test_killzone_label_is_new_york_anchored_when_offset_known():
    from services.trade_enrichment import killzone_label
    # mesmo instante UTC em janeiro (servidor +2) e julho (servidor +3): mesmo rotulo NY
    assert killzone_label(datetime(2026, 1, 15, 10, 30), 2.0) == "london_kz"
    assert killzone_label(datetime(2026, 7, 15, 10, 30), 3.0) == "london_kz"
    # broker fora do padrao UTC+2/+3: ancorado em NY ainda acerta (legado erraria)
    assert killzone_label(datetime(2026, 1, 15, 14, 0), 0.0) == "ny_am_kz"
    assert killzone_label(datetime(2026, 1, 15, 14, 0)) is None


# ------------------------------------------- Fase 0 (plano de 24/10/2026)
def test_edgefinder_vocabulary_is_understood():
    assert engine.normalize_direction("constructive") == "bullish"
    assert engine.normalize_direction("strongly_unfavorable") == "bearish"
    assert engine.normalize_direction("mixed") == "neutral"
    assert engine.normalize_direction("") is None
    bars = _bullish_setup_series(True)
    calm = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish")["setups"][0]
    aligned = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"edgefinder_direction": "constructive"})["setups"][0]
    against = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", context={"edgefinder_direction": "unfavorable"})["setups"][0]
    assert aligned["score"] >= calm["score"]
    assert any(item["rule"] == "edgefinder_aligned" for item in aligned["score_breakdown"])
    assert not any(item["rule"] == "edgefinder_aligned" for item in calm["score_breakdown"])
    assert aligned["features"]["edgefinder"] == "aligned" and against["features"]["edgefinder"] == "against"
    assert against["score"] == calm["score"]


def test_ltf_trend_is_never_presented_as_htf_bias():
    bars = _bullish_setup_series(True)
    without = engine.analyze_timeframe("TEST", "M15", bars)               # no HTF bias, not the HTF itself
    assert without["setups"] == [] and without["bias_state"] == "needs_htf" and without["zones"]
    own = engine.analyze_timeframe("TEST", "H4", bars, self_bias=True)    # the HTF uses its own trend
    assert own["setups"] and own["bias_source"] == "self"
    assert own["setups"][0]["gates"]["htf_aligned"] is False


def test_fvg_close_filter_drops_wick_only_gaps():
    t = datetime(2026, 3, 2, 1, 0)
    weak = [_bar(t, 100, 101, 99.5, 100.5), _bar(t + timedelta(minutes=15), 100.5, 103, 100.4, 100.8),
            _bar(t + timedelta(minutes=30), 102, 103.5, 101.6, 103)]
    strong = [weak[0], _bar(t + timedelta(minutes=15), 100.5, 103, 100.4, 102.8), weak[2]]
    assert engine.fair_value_gaps(weak, 1.0, 0.15, close_filter=False)
    assert engine.fair_value_gaps(weak, 1.0, 0.15, close_filter=True) == []        # middle closed below 101 (gap edge)
    gap = engine.fair_value_gaps(strong, 1.0, 0.15, close_filter=True)[0]
    assert gap["bottom"] == 101 and gap["top"] == 101.6 and gap["size_atr"] > 0


def test_equal_highs_are_one_cluster_and_breaks_cancel_it():
    t0 = datetime(2026, 3, 2, 1, 0)
    def mk(i, h):
        return _bar(t0 + timedelta(minutes=15 * i), h - 0.5, h, h - 1.0, h - 0.4)
    bars = [mk(i, 100.0) for i in range(30)]
    swings = [{"index": 5, "time": bars[5]["time"], "price": 105.0, "kind": "high", "confirmed_index": 8},
              {"index": 12, "time": bars[12]["time"], "price": 105.05, "kind": "high", "confirmed_index": 15},
              {"index": 20, "time": bars[20]["time"], "price": 104.98, "kind": "high", "confirmed_index": 23}]
    eqh = [p for p in engine.liquidity_pools(bars, swings, 1.0, 0.15) if p["kind"] == "EQH"]
    assert len(eqh) == 1 and eqh[0]["touches"] == 3 and eqh[0]["price"] == 105.05
    broken = [dict(b) for b in bars]
    broken[16] = mk(16, 106.0)          # a bar traded far above the level between the pivots
    eqh = [p for p in engine.liquidity_pools(broken, swings, 1.0, 0.15) if p["kind"] == "EQH"]
    assert all(p["touches"] == 2 for p in eqh)      # only the pair formed before the break survives


def test_killzone_highs_lows_stay_until_taken_and_previous_week_needs_a_complete_week():
    start = datetime(2026, 3, 2, 0, 0)                  # Monday, server time UTC+2
    bars = []
    for i in range(4 * 24 * 4):                          # four days of M15
        price = 100 + (i % 40) * 0.01
        bars.append(_bar(start + timedelta(minutes=15 * i), price, price + 0.05, price - 0.05, price))
    pools = engine.liquidity_pools(bars, [], 0.1, 0.15, offset_hours=2.0, session_days=3)
    kinds = {p["kind"] for p in pools}
    assert {"LONDON_H", "LONDON_L", "NYAM_H", "NYPM_L"} <= kinds
    assert not ({"PWH", "PWL"} & kinds)                 # four days never hold a complete previous week
    assert {"PDH", "PDL"} <= kinds
    levels = engine.reference_levels(bars)
    assert set(levels) == {"PDH", "PDL"}


def test_mss_must_break_the_swing_before_the_sweep():
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 40)
    swings = [{"index": 10, "time": bars[10]["time"], "price": 101.2, "kind": "high", "confirmed_index": 13}]
    sweep = {"index": 15, "side": "sell_side", "direction": "bullish", "pool": "EQL", "pool_price": 98.9, "extreme": 98.7, "time": bars[15]["time"]}
    structure = {"events": []}
    cfg = engine._cfg(None)
    for i in range(16, 40):                               # nothing closes above 101.2 -> no MSS
        bars[i] = _bar(datetime.fromisoformat(bars[i]["time"]), 100.0, 100.4, 99.6, 100.0)
    assert engine._find_mss(bars, swings, structure, sweep, "bullish", cfg) is None
    bars[22] = _bar(datetime.fromisoformat(bars[22]["time"]), 100.0, 101.6, 99.9, 101.5)
    mss = engine._find_mss(bars, swings, structure, sweep, "bullish", cfg)
    assert mss and mss["index"] == 22 and mss["price"] == 101.2 and mss["swing_index"] == 10
    bars[19] = _bar(datetime.fromisoformat(bars[19]["time"]), 100.0, 100.2, 98.5, 99.5)   # new low below the sweep extreme
    assert engine._find_mss(bars, swings, structure, sweep, "bullish", cfg) is None


def test_target_is_the_first_resting_liquidity_at_min_rr():
    bars = _range_bars(datetime(2026, 3, 2, 1, 0), 30, base=100.0, amp=0.5)
    pools = [{"kind": "ASIA_H", "side": "buy_side", "price": 100.9, "index": 2},    # 0.6R: too close
             {"kind": "PDH", "side": "buy_side", "price": 101.6, "index": 2},       # 1.3R+ beyond the window high
             {"kind": "PWH", "side": "buy_side", "price": 102.5, "index": 2}]
    levels = engine.intact_levels(bars, pools, "buy_side", 100.3, len(bars) - 1)
    assert [lv["name"] for lv in levels] == ["EXT_H", "ASIA_H", "PDH", "PWH"]      # nearest first, window high included
    assert [lv["class"] for lv in levels] == ["external", "session", "htf", "htf"]
    taken = [dict(b) for b in bars]
    taken[10] = _bar(datetime.fromisoformat(taken[10]["time"]), 100.0, 101.7, 99.9, 100.1)   # PDH traded through
    assert "PDH" not in [lv["name"] for lv in engine.intact_levels(taken, pools, "buy_side", 100.3, len(bars) - 1)]


def test_zone_left_behind_is_not_a_setup():
    bars = _bullish_setup_series(True)
    t = datetime.fromisoformat(bars[-1]["time"]) + timedelta(minutes=15)
    for k in range(4):   # price runs on toward the target instead of retracing
        o = 101.4 + k * 0.5
        bars.append(_bar(t, o, o + 0.6, o - 0.1, o + 0.5)); t += timedelta(minutes=15)
    strict = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish")
    assert strict["setups"] == []
    assert strict["setup_rejections"].get("preço já percorreu demais o caminho até o alvo")
    loose = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish", config={"max_target_progress": 1.0})
    assert loose["setups"] and loose["setups"][0]["features"]["target_progress"] > 0.5


def test_swing_deduplication_flat_top_is_one_swing():
    """P3/B-1 lock: two bars sharing the exact same high yield ONE confirmed pivot (the first)."""
    start = datetime(2026, 3, 2, 1, 0)
    bars = [_bar(start + timedelta(minutes=15 * i), 100.0, 100.5, 99.5, 100.0) for i in range(4)]
    t = start + timedelta(minutes=15 * 4)
    bars.append(_bar(t, 100.2, 101.0, 100.1, 100.9)); t += timedelta(minutes=15)   # rise
    bars.append(_bar(t, 100.9, 102.0, 100.8, 101.9)); t += timedelta(minutes=15)   # flat top 1
    bars.append(_bar(t, 101.9, 102.0, 101.0, 101.5)); t += timedelta(minutes=15)   # flat top 2 (same high)
    bars.append(_bar(t, 101.5, 101.6, 100.6, 100.7)); t += timedelta(minutes=15)   # fall
    bars.append(_bar(t, 100.7, 100.9, 99.9, 100.0)); t += timedelta(minutes=15)
    bars.append(_bar(t, 100.0, 100.3, 99.4, 99.8)); t += timedelta(minutes=15)
    bars.append(_bar(t, 99.8, 100.1, 99.0, 99.5))
    highs = [s for s in engine.find_swings(bars, 3, 3) if s["kind"] == "high"]
    assert len(highs) == 1 and highs[0]["index"] == 5 and highs[0]["price"] == 102.0


def test_session_pool_retired_on_close_beyond_breakout():
    """P4/G-4 lock: a session (killzone) pool whose level price CLOSED beyond stops being liquidity."""
    # 2026-03-02: NY is EST (UTC-5). Server = UTC-3, so NY 08:30 = server 10:30.
    start = datetime(2026, 3, 2, 2, 30)
    # Flat overnight bars: 02:30..10:15 (>=20 bars so analyze_timeframe runs).
    bars = [_bar(start + timedelta(minutes=15 * i), 100.0, 100.3, 99.7, 100.0) for i in range(32)]
    t = start + timedelta(minutes=15 * 32)   # 10:30 = NY 08:30, inside NY AM killzone
    # Session high forms at 100.4; the 13:00 bar (NY 11:00) closes the window.
    bars.append(_bar(t, 100.0, 100.4, 99.6, 100.0)); t += timedelta(minutes=15)
    for _ in range(9):                       # 10:45..12:45, all inside NY AM
        bars.append(_bar(t, 100.0, 100.3, 99.7, 100.0)); t += timedelta(minutes=15)
    bars.append(_bar(t, 99.9, 100.0, 99.5, 99.8)); t += timedelta(minutes=15)   # NY 11:00: closes it
    result = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish",
                                      context={"server_utc_offset_hours": -3})
    session_pools = [p for p in result["liquidity"] if p["source"] == "killzone"]
    assert session_pools, f"no session pools: {[p['kind'] for p in result['liquidity']]}"
    level = max(float(p["price"]) for p in session_pools)
    assert level == 100.4
    # Price then CLOSES above the session high: the pool must not be listed as liquidity anymore.
    for _ in range(5):
        bars.append(_bar(t, level - 0.05, level + 0.5, level - 0.1, level + 0.4)); t += timedelta(minutes=15)
    after = engine.analyze_timeframe("TEST", "M15", bars, bias="bullish",
                                     context={"server_utc_offset_hours": -3})
    remaining = [float(p["price"]) for p in after["liquidity"] if p["source"] == "killzone"]
    assert not any(abs(p - level) < 1e-9 for p in remaining), f"pool {level} survived a close-beyond breakout: {remaining}"


def test_causal_reference_levels_with_fractional_offset():
    """P5/B-5/B-6 lock: broker offset +5.5h must group days by BROKER midnight, not UTC.

    With +5.5 the broker day spans UTC [prev 18:30, 18:30). Broker 00:30 (UTC prev
    19:00) and broker 17:00 (UTC 11:30) belong to the SAME broker day but TWO UTC
    days — only the offset grouping keeps them together.
    """
    offset = 5.5
    highs = [10.0, 11.0, 12.0]
    bars = []
    for day, hi in enumerate(highs):
        broker_day = datetime(2026, 3, 26 + day, 0, 0)
        bars.append(_bar(broker_day - timedelta(hours=offset) + timedelta(minutes=30),   # broker 00:30
                         hi - 0.5, hi, hi - 1.0, hi - 0.2))
        bars.append(_bar(broker_day + timedelta(hours=17),                               # broker 17:00
                         hi - 0.5, hi, hi - 1.0, hi - 0.2))
    levels = engine.reference_levels(bars, offset)
    assert levels["PDH"]["price"] == 11.0      # previous BROKER day (27/03)
    assert levels["PDL"]["price"] == 10.0
    # Without the offset the bars split into 4 UTC days and give the wrong PDH.
    naive_levels = engine.reference_levels(bars)
    assert naive_levels["PDH"]["price"] == 12.0
