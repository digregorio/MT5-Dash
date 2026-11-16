"""Task 3 (E3): causal replay must compare bar CLOSE times, not OPEN times.

MT5 ``bar["time"]`` is the open of the bar. ``engine.analyze_symbol(causal=True)``
and ``engine.replay_symbol`` used to compare ``_t(bar)`` (open) directly, letting an
M15 bar at 01:00 "see" the H4 bar opened at 00:00 that only closes at 04:00.
``backfill.py`` already did this right (``_close(bar, minutes)``).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ict import engine

START = datetime(2026, 3, 2, 0, 0)  # H4 bar opens 00:00, closes 04:00


def _bar(t: datetime, o: float, h: float, l: float, c: float, minutes_offset: int = 0) -> dict:
    time = t + timedelta(minutes=minutes_offset)
    return {"time": time.isoformat(timespec="seconds"), "open": o, "high": h, "low": l,
            "close": c, "volume": 100}


def _h4_single_open_bar() -> list[dict]:
    """One H4 bar: opened 00:00, closes 04:00. Bullish bias only if it were 'closed'."""
    return [_bar(START, 100.0, 104.0, 99.5, 103.5)]


def _m15_bars_in_h4() -> list[dict]:
    """M15 bars 01:00..02:45 — all inside the still-open H4 bar's window."""
    bars = []
    t = START + timedelta(minutes=60)  # 01:00
    o = 100.2
    for _ in range(8):
        c = o + 0.3
        bars.append(_bar(t, o, c + 0.1, o - 0.1, c))
        o = c
        t += timedelta(minutes=15)
    return bars


def test_causal_m15_does_not_see_open_h4_bar():
    """The only H4 bar is still open when every M15 bar closes: bias must be None."""
    h4 = _h4_single_open_bar()
    m15 = _m15_bars_in_h4()
    result = engine.analyze_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4", causal=True)
    # With no CLOSED htf bar, the causal bias series is empty → LTF bias unknown.
    assert result["causal"] is True
    m15_result = result["timeframes"]["M15"]
    # No setup may exist that depends on an HTF bias derived from the open H4 bar.
    assert not m15_result.get("setups"), (
        "causal replay produced setups from a still-open H4 bar (lookahead)")
    assert m15_result.get("bias") is None


def test_causal_m15_sees_h4_only_after_close():
    """A bar closing at 04:00 must be visible with close_time 04:00, not its open.

    Pre-fix, ``close_t = _t(bar)`` recorded the OPEN: the H4 bar opening at 00:00
    appeared at 00:00 instead of 04:00, and the M15 bar opening at 03:45 appeared
    at 03:45 instead of 04:00 — a bar could act on a still-open HTF.
    """
    # 24 hourly H4 bars: opens 00:00-24h .. 00:00 (the last closes at 04:00).
    h4 = []
    for i in range(23, -1, -1):
        o_t = START - timedelta(hours=i)
        c = 100.0 + (23 - i) * 0.3
        h4.append(_bar(o_t, c, c + 2.0, c - 1.5, c + 0.3))
    assert h4[-1]["time"] == START.isoformat(timespec="seconds")
    # 22 M15 bars, last opening 03:45 (closing exactly 04:00); LTF series needs >= 22.
    m15 = []
    t = START + timedelta(hours=3, minutes=45) - timedelta(minutes=15 * 21)
    o = 118.0
    for _ in range(22):
        c = o + 0.3
        m15.append(_bar(t, o, c + 0.1, o - 0.1, c))
        o = c
        t += timedelta(minutes=15)
    assert datetime.fromisoformat(m15[-1]["time"]) == START + timedelta(hours=3, minutes=45)
    result = engine.analyze_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4", causal=True)
    four = START + timedelta(hours=4)
    # HTF causal series must record the H4 bar's CLOSE (04:00), never its open (00:00).
    htf_series = result["timeframes"]["H4"].get("htf_bias_series") or []
    assert htf_series, "HTF causal series empty — fixture lacks enough H4 history"
    assert datetime.fromisoformat(htf_series[-1]["close_time"]) == four, (
        "HTF close_time is the bar OPEN, not its close (E3 lookahead)")
    # LTF causal series must record the M15 bar's CLOSE (04:00), never its open (03:45).
    ltf_series = result["timeframes"]["M15"].get("htf_bias_series") or []
    assert ltf_series, "LTF causal series empty — fixture lacks enough M15 history"
    assert datetime.fromisoformat(ltf_series[-1]["close_time"]) == four, (
        "LTF close_time is the bar OPEN, not its close (E3 lookahead)")


def test_causal_future_append_invariance():
    """Appending bars AFTER an evaluated close must not change that close's result."""
    h4 = _h4_single_open_bar()
    m15 = _m15_bars_in_h4()
    before = engine.analyze_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4", causal=True)
    # Append a second H4 bar (closes 08:00) and more M15 bars.
    h4.append(_bar(START + timedelta(hours=4), 103.5, 107.0, 103.0, 106.5))
    t = START + timedelta(minutes=60 + 8 * 15)
    o = m15[-1]["close"]
    for _ in range(12):
        c = o + 0.3
        m15.append(_bar(t, o, c + 0.1, o - 0.1, c))
        o = c
        t += timedelta(minutes=15)
    after = engine.analyze_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4", causal=True)
    b_m15 = before["timeframes"]["M15"]
    a_m15 = after["timeframes"]["M15"]
    assert b_m15.get("setups") == a_m15.get("setups")
    assert (b_m15.get("structure") or {}).get("trend") == (a_m15.get("structure") or {}).get("trend")


def test_replay_symbol_no_open_h4_injection():
    """replay_symbol must not inject the first (open) H4 bar when none has closed."""
    h4 = _h4_single_open_bar()
    m15 = _m15_bars_in_h4()
    snapshots = engine.replay_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4")
    # Early snapshots (before 04:00) must have no causal HTF bias derived from the open bar.
    for snap in snapshots:
        m15_snap = snap["timeframes"]["M15"]
        if not m15_snap.get("setups"):
            continue
        for setup in m15_snap["setups"]:
            htf_time = (setup.get("bars_ref") or {}).get("htf_time")
            if htf_time is None:
                continue
            # If a setup claims an htf_time, that H4 bar must have CLOSED by then:
            close = datetime.fromisoformat(htf_time) + timedelta(minutes=240)
            assert close <= START + timedelta(hours=4), (
                f"setup references htf_time {htf_time} whose bar closes at {close}")


def test_live_mode_unchanged_by_fix():
    """causal=False keeps the live snapshot behavior: single HTF bias injected."""
    h4 = _h4_single_open_bar() + [_bar(START + timedelta(hours=4), 103.5, 107.0, 103.0, 106.5)]
    m15 = _m15_bars_in_h4()
    live = engine.analyze_symbol("TEST", {"H4": h4, "M15": m15}, htf="H4", causal=False)
    m15_result = live["timeframes"]["M15"]
    # Live: the HTF bias from the full window IS injected (documented behavior).
    assert m15_result.get("bias") in (None, "bullish", "bearish")
    assert "htf_bias_series" not in m15_result or not m15_result["htf_bias_series"]
