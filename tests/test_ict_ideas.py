from datetime import datetime, timedelta

import pytest

from services.ict import ideas

START = datetime(2026, 10, 20, 10, 0)

# Long idea: zone 99.5-100.0 (entry at the proximal edge 100.0), stop 99.0, target 104.0.
# 10:20 prints a 2/2 M5 swing high at 100.8, 10:30 reaches the zone, 10:35 makes the low
# and the 10:50 bar closes above 100.8: the confirmation closes at 10:55.
APPROACH = [
    (101.2, 100.8, 100.9),   # 10:00
    (100.9, 100.4, 100.5),   # 10:05
    (100.6, 100.2, 100.3),   # 10:10
    (100.5, 100.1, 100.2),   # 10:15
    (100.8, 100.2, 100.7),   # 10:20 swing high
    (100.7, 100.3, 100.4),   # 10:25
    (100.5, 100.0, 100.1),   # 10:30 reaches 100.0
    (100.2, 99.6, 99.7),     # 10:35 low inside the zone
    (100.0, 99.65, 99.9),    # 10:40
    (100.5, 99.8, 100.4),    # 10:45
    (100.9, 100.3, 100.85),  # 10:50 closes above 100.8
    (101.3, 100.8, 101.2),   # 10:55
]


def drift(start_price, end_price, n, wick=0.1):
    rows = []
    for k in range(n):
        o = start_price + (end_price - start_price) * k / n
        c = start_price + (end_price - start_price) * (k + 1) / n
        rows.append((max(o, c) + wick, min(o, c) - wick, c))
    return rows


def m5_rows(rows, start=START):
    return [{"time": (start + timedelta(minutes=5 * k)).isoformat(), "open": c, "high": h, "low": l, "close": c, "volume": 1}
            for k, (h, l, c) in enumerate(rows)]


def to_h1(m5):
    out = {}
    for bar in m5:
        t = datetime.fromisoformat(bar["time"]).replace(minute=0)
        group = out.setdefault(t, {"time": t.isoformat(), "open": bar["open"], "high": bar["high"], "low": bar["low"], "close": bar["close"]})
        group["high"] = max(group["high"], bar["high"])
        group["low"] = min(group["low"], bar["low"])
        group["close"] = bar["close"]
    return list(out.values())


def h1_rows(rows, start):
    return [{"time": (start + timedelta(hours=k)).isoformat(), "open": c, "high": h, "low": l, "close": c} for k, (h, l, c) in enumerate(rows)]


def mirror(rows):
    return [(200 - l, 200 - h, 200 - c) for h, l, c in rows]


def make_idea(direction="long", target=104.0, timeframe="H1"):
    if direction == "long":
        zone, levels = (100.0, 99.5), {"entry_ref": 100.0, "stop": 99.0, "target": target}
    else:
        zone, levels = (100.5, 100.0), {"entry_ref": 100.0, "stop": 101.0, "target": target}
    setup = {"setup_id": f"S-{direction}", "symbol": "TEST", "canonical_symbol": "TEST", "timeframe": timeframe, "direction": direction,
             "bias": "bullish" if direction == "long" else "bearish", "zone_id": "Z1", "zone_kind": "OB",
             "zone_top": zone[0], "zone_bottom": zone[1], "zone_ce": sum(zone) / 2, "score": 82, "tier": "A+",
             "levels": {**levels, "target_name": "PDH", "atr": 1.0}, "features": {"rr": 4.0}}
    return ideas.idea_from_setup(setup, detected_at=START.isoformat())


def states(result):
    return [e["state"] for e in result["events"]]


def test_m5_confirmation_then_target_first_and_the_limit_shadow_trade():
    m5 = m5_rows(APPROACH + drift(101.2, 104.5, 24))
    result = ideas.evaluate(make_idea(), to_h1(m5), m5)

    assert states(result) == ["armada", "na_zona", "confirmada", "alvo"]
    assert result["zone_entry"]["at"] == "2026-10-20T10:30:00"
    assert result["confirmation"]["at"] == "2026-10-20T10:55:00"
    assert result["confirmation"]["level"] == pytest.approx(100.8)
    assert result["confirmation"]["price"] == pytest.approx(100.85)
    assert result["outcome"] == "alvo"
    assert result["result_r"] == pytest.approx((104.0 - 100.85) / (100.85 - 99.0), abs=1e-3)
    assert result["limit_outcome"] == "alvo" and result["limit_r"] == pytest.approx(4.0)
    assert result["m5_coverage"] is True
    assert result["tracking"] is False


def test_short_idea_is_the_mirror_image():
    m5 = m5_rows(mirror(APPROACH + drift(101.2, 104.5, 24)))
    result = ideas.evaluate(make_idea("short", target=96.0), to_h1(m5), m5)

    assert states(result) == ["armada", "na_zona", "confirmada", "alvo"]
    assert result["confirmation"]["level"] == pytest.approx(99.2)
    assert result["result_r"] == pytest.approx((99.15 - 96.0) / (101.0 - 99.15), abs=1e-3)
    assert result["limit_outcome"] == "alvo"


def test_a_bar_touching_stop_and_target_counts_as_stop():
    m5 = m5_rows(APPROACH[:-1] + [(104.5, 98.5, 100.0)])
    result = ideas.evaluate(make_idea(), to_h1(m5), m5)

    assert result["state"] == "stop" and result["result_r"] == -1.0
    assert result["limit_outcome"] == "stop"


def test_windows_count_trading_bars_not_the_calendar_clock():
    idea = make_idea()
    sideways = h1_rows([(101.5, 100.8, 101.2)] * 80, START)
    by_bars = ideas.evaluate(idea, sideways)
    assert by_bars["state"] == "expirada" and by_bars["resolved_at"] == "2026-10-23T10:00:00"

    # 20 H1 bars are 20 h of trading: a clock that moved 73 h over a closed market consumes nothing.
    short = sideways[:20]
    by_clock = ideas.evaluate(idea, short, now=START + timedelta(hours=73))
    assert by_clock["state"] == "armada" and by_clock["tracking"] is True
    assert by_clock["window"]["used_minutes"] == 20 * 60
    assert by_clock["window"]["remaining_minutes"] == 52 * 60
    assert "de pregão" in by_clock["window"]["remaining_label"]


def test_a_weekend_gap_is_not_trading_time():
    idea = make_idea()
    far = START + timedelta(days=4)                # 96 h later: four nights and a weekend
    bars = h1_rows([(101.5, 100.8, 101.2)] * 30, START) + h1_rows([(101.5, 100.8, 101.2)] * 30, far)
    result = ideas.evaluate(idea, bars)
    assert result["state"] == "armada"             # 125 h of calendar, 60 h of bars: still inside 72 h
    assert result["window"]["used_minutes"] == 60 * 60



def test_target_reached_before_the_retrace_expires_the_idea():
    m5 = m5_rows(drift(101.0, 104.3, 30))
    result = ideas.evaluate(make_idea(), to_h1(m5), m5)

    assert result["state"] == "expirada"
    assert "sem retração" in result["state_reason"]
    assert result["limit_trade"] is None


def test_close_beyond_the_stop_before_confirmation_invalidates():
    m5 = m5_rows(APPROACH[:8] + [(99.7, 98.8, 98.9), (99.2, 98.6, 98.7)])
    result = ideas.evaluate(make_idea(), to_h1(m5), m5)

    assert result["state"] == "invalidada"
    assert result["outcome"] is None
    assert result["limit_outcome"] == "stop"


def test_confirmation_too_close_to_target_is_discarded():
    m5 = m5_rows(APPROACH + drift(101.2, 101.4, 6))
    result = ideas.evaluate(make_idea(target=101.5), to_h1(m5), m5)

    assert result["state"] == "descartada"
    assert result["confirmation"]["rr"] < 1.0


def test_no_m5_confirmation_in_time_expires():
    m5 = m5_rows(APPROACH[:8] + [(100.3, 99.7, 100.0)] * 60)
    result = ideas.evaluate(make_idea(), to_h1(m5), m5)

    assert result["state"] == "expirada"
    assert "sem confirmação" in result["state_reason"]
    assert result["resolved_at"] == "2026-10-20T14:30:00"      # 4 h after the M5 bar that reached the zone


def test_without_m5_history_only_the_limit_trade_is_measured():
    m5 = m5_rows(APPROACH + drift(101.2, 104.5, 24))
    h1 = to_h1(m5)
    pending = ideas.evaluate(make_idea(), h1)
    assert pending["state"] == "na_zona" and pending["m5_coverage"] is False
    assert pending["limit_outcome"] == "alvo"

    final = ideas.evaluate(make_idea(), h1 + h1_rows([(100.3, 99.7, 100.0)], START + timedelta(hours=3)))
    assert final["state"] == "sem_m5"
    assert final["outcome"] is None and final["limit_outcome"] == "alvo"
    assert final["tracking"] is False


def test_time_barrier_closes_the_trade_at_the_last_close():
    m5 = m5_rows(APPROACH)
    h1 = to_h1(m5) + h1_rows([(101.3, 100.7, 101.0)] * 130, START + timedelta(hours=1))
    result = ideas.evaluate(make_idea(), h1, m5)

    assert result["state"] == "tempo"
    assert result["result_r"] == pytest.approx((101.0 - 100.85) / 1.85, abs=1e-3)
    assert result["limit_outcome"] == "tempo" and result["limit_r"] == pytest.approx(1.0)


def test_merge_uses_m5_only_where_it_reproduces_the_coarse_bar():
    m5 = m5_rows(drift(100.0, 101.0, 36))          # 10:00-12:55
    h1 = to_h1(m5)
    partial = [b for b in m5 if not ("11:25" <= b["time"][11:16] <= "11:55")]
    h1[1]["high"] += 0.5                           # the 11:00 hour traded higher than the M5 bars left
    path = ideas._merge(ideas._series(partial, "M5"), ideas._series(h1, "H1"), START)

    minutes = [b[4] for b in path]
    assert minutes == [5] * 12 + [60] + [5] * 12
    assert path[12][0] == START + timedelta(hours=1)


def test_apply_reports_new_events_and_keeps_final_states():
    idea = make_idea()
    m5 = m5_rows(APPROACH + drift(101.2, 104.5, 24))
    new = ideas.apply(idea, ideas.evaluate(idea, to_h1(m5), m5))
    assert [e["state"] for e in new] == ["na_zona", "confirmada", "alvo"]
    assert idea["state"] == "alvo" and idea["tracking"] is False

    again = ideas.apply(idea, ideas.evaluate(idea, [], []))
    assert again == []
    assert idea["state"] == "alvo" and idea["result_r"] == pytest.approx(1.703, abs=1e-3)


def test_confirmed_trade_survives_the_loss_of_its_m5_history():
    idea = make_idea()
    head = APPROACH + drift(101.2, 101.6, 3)
    m5 = m5_rows(head)
    ideas.apply(idea, ideas.evaluate(idea, to_h1(m5), m5))
    assert idea["state"] == "confirmada" and idea["tracking"] is True

    full = m5_rows(head + drift(101.6, 104.5, 21))
    later = ideas.evaluate(idea, to_h1(full), None)        # the M5 cache no longer has these bars
    ideas.apply(idea, later)
    assert idea["state"] == "alvo"
    assert idea["confirmation"]["at"] == "2026-10-20T10:55:00"
    assert idea["result_r"] == pytest.approx(1.703, abs=1e-3)


def test_idea_stops_tracking_after_its_horizon():
    idea = make_idea()
    total = sum(ideas.WINDOWS["H1"])
    assert ideas.horizon(idea) == START + timedelta(minutes=total * ideas.HORIZON_SLACK) + ideas.HORIZON_EXTRA
    m5 = m5_rows(APPROACH[:8])
    result = ideas.evaluate(idea, to_h1(m5), m5, now=START + timedelta(days=30))
    assert result["tracking"] is False


def test_overlap_and_attach_deduplicate_the_same_trade():
    idea = make_idea()
    near = {"setup_id": "S2", "canonical_symbol": "TEST", "direction": "long", "timeframe": "M15", "zone_top": 99.4, "zone_bottom": 99.0}
    far = {**near, "setup_id": "S3", "zone_top": 98.0, "zone_bottom": 97.5}
    opposite = {**near, "setup_id": "S4", "direction": "short"}
    assert ideas.overlaps(idea, near) is True
    assert ideas.overlaps(idea, far) is False
    assert ideas.overlaps(idea, opposite) is False
    assert ideas.attach(idea, near, "2026-10-20T11:00:00") is True
    assert ideas.attach(idea, near, "2026-10-20T11:15:00") is False
    assert [c["setup_id"] for c in idea["confluent"]] == ["S2"]


def test_overlap_tolerance_uses_current_atr():
    """B-7 lock: when the new setup carries its own (fresher) ATR, the tolerance
    follows the setup's volatility regime, not the old idea's frozen one."""
    idea = make_idea()
    idea["levels"]["atr"] = 1.0          # idea frozen 30 days ago: vol was 1.0
    # Zones 0.6 apart at the nearest edge: too far for tolerance 0.25*1.0=0.25,
    # but inside 0.25*4.0=1.0 when the setup carries the fresher ATR.
    setup = {"setup_id": "S9", "canonical_symbol": "TEST", "direction": "long", "timeframe": "M15",
             "zone_top": 98.9, "zone_bottom": 98.5, "levels": {"atr": 4.0}}
    assert ideas.overlaps(idea, setup) is True     # setup ATR wins
    # With the idea's frozen ATR only, the same zones do NOT overlap.
    setup_no_atr = {k: v for k, v in setup.items() if k != "levels"}
    assert ideas.overlaps(idea, setup_no_atr) is False


def test_wilson_interval_and_outcome_stats():
    assert ideas.wilson(0, 0) is None
    low, high = ideas.wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-4) and high == pytest.approx(0.7634, abs=1e-4)

    sample = [
        {"outcome": "alvo", "result_r": 2.0, "trade": {"rr": 2.0}},
        {"outcome": "stop", "result_r": -1.0, "trade": {"rr": 2.0}},
        {"outcome": "tempo", "result_r": 0.5, "trade": {"rr": 2.0}},
        {"outcome": None, "result_r": None, "trade": None},
    ]
    stats = ideas.outcome_stats(sample)
    assert (stats["n"], stats["wins"], stats["losses"], stats["timeouts"]) == (3, 1, 1, 1)
    assert stats["win_rate"] == 0.5 and stats["exp_r"] == 0.5
    assert stats["breakeven_win_rate"] == pytest.approx(1 / 3, abs=1e-4)


def test_price_format_has_no_scientific_notation():
    assert ideas.fmt_price(67210.53) == "67210.5"
    assert ideas.fmt_price(1.083451) == "1.08345"
    assert ideas.fmt_price(0.00001234) == "0.0000123400"
    assert ideas.fmt_price(2650.1, 2) == "2650.10"
    assert ideas.price_digits([1.08345, 1.083, 1.0834500000000001]) == 5
    assert ideas.price_digits([2650.1, 2648.25, None]) == 2
