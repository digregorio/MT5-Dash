"""Synthetic regressions for availability, raid history and irreversible consumption."""
from datetime import datetime, timedelta

import pytest

from services.ict import engine


def bars_at(start, rows):
    return [{"time": (start + timedelta(minutes=15 * i)).isoformat(),
             "open": c, "high": h, "low": l, "close": c}
            for i, (h, l, c) in enumerate(rows)]


def pdh(bars, valid_index):
    return {"PDH": {"price": 100.0, "side": "buy_side", "time": "2026-01-14T12:00:00",
                    "valid_from": bars[valid_index]["time"]}}


def test_reference_pool_cannot_sweep_before_valid_from_on_second_bar():
    bars = bars_at(datetime(2026, 1, 15, 10), [(101, 98, 99)] + [(99, 97, 98)] * 23)
    result = engine.analyze_timeframe("TEST", "M15", bars, ref_levels=pdh(bars, 1))
    assert not [s for s in result["sweeps"] if s["pool"] == "PDH"]


def test_reference_pool_consumed_on_bar_zero_is_not_a_resting_target():
    bars = bars_at(datetime(2026, 1, 15, 10), [(101, 98, 99)] + [(99, 97, 98)] * 3)
    pools = engine.liquidity_pools(bars, [], 1, ref_levels=pdh(bars, 0))
    assert [s["index"] for s in engine.liquidity_sweeps(bars, pools)] == [0]
    assert "PDH" not in [p["name"] for p in engine.intact_levels(bars, pools, "buy_side", 98, 2)]


def test_pool_not_yet_available_is_not_a_target():
    bars = bars_at(datetime(2026, 1, 15, 10), [(99, 97, 98)] * 4)
    pools = engine.liquidity_pools(bars, [], 1, ref_levels=pdh(bars, 2))
    assert "PDH" not in [p["name"] for p in engine.intact_levels(bars, pools, "buy_side", 98, 0)]


@pytest.mark.parametrize("offset,start,kind", [
    (0.0, datetime(2026, 1, 15, 9, 30), "LONDON_H"),
    (None, datetime(2026, 1, 15, 7, 30), "ASIA_H"),
])
def test_session_pool_reclaim_respects_configured_five_bar_raid(offset, start, kind):
    bars = bars_at(start, [(100, 98, 99)] * 2 + [(102, 99, 101)] * 4 + [(101, 98, 99.5)])
    pools = engine.liquidity_pools(bars, [], 1, offset_hours=offset, ref_levels={})
    sweeps = engine.liquidity_sweeps(bars, pools, raid_max_bars=5)
    assert [(s["index"], s["raid_bars"]) for s in sweeps if s["pool"] == kind] == [(6, 5)]
    assert not [s for s in engine.liquidity_sweeps(bars, pools, raid_max_bars=3) if s["pool"] == kind]


@pytest.mark.parametrize("offset,start,kind", [
    (0.0, datetime(2026, 1, 15, 9, 30), "LONDON_H"),
    (None, datetime(2026, 1, 15, 7, 30), "ASIA_H"),
])
def test_later_breakout_does_not_erase_a_valid_historical_reclaim(offset, start, kind):
    rows = [(100, 98, 99)] * 2 + [(102, 99, 101), (101, 98, 99.5)]
    bars = bars_at(start, rows + [(102, 99, 101)] * 5)
    pools = engine.liquidity_pools(bars, [], 1, offset_hours=offset, ref_levels={})
    assert [(s["index"], s["raid_bars"]) for s in engine.liquidity_sweeps(bars, pools)
            if s["pool"] == kind] == [(3, 2)]


@pytest.mark.parametrize("sell", [False, True])
@pytest.mark.parametrize("first_raid", ["sweep", "break"])
def test_lookback_filters_events_not_the_consumption_history(first_raid, sell):
    rows = [(100, 98, 99)] * 2 + [(99, 98, 98.5)] * 98
    rows[2] = (101, 98, 99) if first_raid == "sweep" else (102, 99, 101)
    if first_raid == "break":
        rows[3:7] = [(102, 99, 101)] * 4
    rows[95] = (101, 98, 99)
    bars = bars_at(datetime(2026, 1, 15, 9, 30),
                   [(200 - l, 200 - h, 200 - c) for h, l, c in rows] if sell else rows)
    pools = [p for p in engine.liquidity_pools(bars, [], 1, offset_hours=0, ref_levels={})
             if p["kind"] == ("LONDON_L" if sell else "LONDON_H") and p["index"] == 1]
    assert len(pools) == 1
    assert [s["index"] for s in engine.liquidity_sweeps(bars, pools, lookback=100)] == ([2] if first_raid == "sweep" else [])
    assert engine.liquidity_sweeps(bars, pools, lookback=80) == []


def test_raid_started_before_lookback_can_reclaim_inside_it():
    bars = bars_at(datetime(2026, 1, 15, 10), [(99, 98, 98.5)] * 7 + [(102, 99, 101), (101, 98, 99)])
    pool = {"kind": "PDH", "side": "buy_side", "price": 100, "index": -1, "available_index": 0}
    assert [(s["index"], s["raid_bars"]) for s in engine.liquidity_sweeps(bars, [pool], lookback=1)] == [(8, 2)]


def test_pool_formed_on_bar_zero_cannot_sweep_its_own_formation_bar():
    bars = bars_at(datetime(2026, 1, 15, 10), [(101, 98, 99), (99, 98, 98.5)])
    pool = {"kind": "EQH", "side": "buy_side", "price": 100, "index": 0}
    assert engine.liquidity_sweeps(bars, [pool]) == []


def test_pending_raid_and_breakout_are_not_intact_targets():
    bars = bars_at(datetime(2026, 1, 15, 10), [(99, 98, 98.5)] + [(102, 99, 101)] * 4)
    pools = engine.liquidity_pools(bars, [], 1, ref_levels=pdh(bars, 0))
    for upto in (1, 4):
        assert "PDH" not in [p["name"] for p in engine.intact_levels(bars, pools, "buy_side", 98, upto)]


def test_analyze_uses_five_bar_configuration_without_erasing_past_sweep():
    rows = [(100, 98, 99)] * 2 + [(102, 99, 101)] * 4 + [(101, 98, 99.5)]
    bars = bars_at(datetime(2026, 1, 15, 9, 30), rows + [(102, 99, 101)] * 17)
    result = engine.analyze_timeframe("TEST", "M15", bars, config={"sweep_max_bars": 5},
                                      context={"server_utc_offset_hours": 0}, ref_levels={})
    assert [(s["index"], s["raid_bars"]) for s in result["sweeps"] if s["pool"] == "LONDON_H"] == [(6, 5)]
