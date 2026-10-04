"""Replay & causal MTF invariants for the ICT engine."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ict import engine


def _bar(t: datetime, o: float, h: float, lo: float, c: float) -> dict:
    return {"time": t.isoformat(timespec="seconds"), "open": o, "high": h, "low": lo, "close": c, "volume": 100}


def _range_bars(start: datetime, count: int, base: float = 100.0, amp: float = 1.0, step_minutes: int = 15) -> list[dict]:
    bars: list[dict] = []
    pattern = [0.0, 0.6, 1.0, 0.6, 0.0, -0.6, -1.0, -0.6]
    for i in range(count):
        level = base + amp * pattern[i % len(pattern)]
        nxt = base + amp * pattern[(i + 1) % len(pattern)]
        o, c = level, nxt
        bars.append(_bar(start + timedelta(minutes=step_minutes * i), o, max(o, c) + amp * 0.15, min(o, c) - amp * 0.15, c))
    return bars


def test_replay_incremental_equals_batch_for_closed_bars() -> None:
    start = datetime(2026, 3, 2, 1, 0)
    h4_bars = _range_bars(start, 64, base=100.0, amp=2.0, step_minutes=240)
    m15_bars = _range_bars(start, 260, base=100.0, amp=1.0, step_minutes=15)

    batch = engine.analyze_symbol("TEST", {"H4": h4_bars, "M15": m15_bars}, htf="H4", causal=False)
    # Replay driver is M15; last snapshot should equal the incremental evaluation.
    snapshots = engine.replay_symbol("TEST", {"H4": h4_bars, "M15": m15_bars}, htf="H4")
    assert snapshots
    last = snapshots[-1]
    # Swings and zones are deterministic over closed bars: last replay must match
    # the batch when causal=False is not contaminating history with future HTF bias.
    # We compare structure event counts and FVG counts, not scores (bias may differ causally).
    assert len(last["timeframes"]["M15"]["swings"]) == len(batch["timeframes"]["M15"]["swings"])
    assert len(last["timeframes"]["M15"]["fvgs"]) == len(batch["timeframes"]["M15"]["fvgs"])


def test_causal_htf_bias_never_uses_future_h4_close() -> None:
    start = datetime(2026, 3, 2, 1, 0)
    # H4 makes a bullish trend only at the very end.
    h4_bars = _range_bars(start, 40, base=100.0, amp=1.0, step_minutes=240)
    # Force last H4 displacement to create bullish bias.
    t = start + timedelta(minutes=240 * len(h4_bars))
    h4_bars.append(_bar(t, 99.0, 99.2, 98.5, 99.0))
    t += timedelta(minutes=240)
    h4_bars.append(_bar(t, 99.0, 104.0, 99.0, 103.8))
    t += timedelta(minutes=240)
    h4_bars.append(_bar(t, 103.8, 104.2, 103.5, 104.0))

    m15_bars = _range_bars(start, 120, base=100.0, amp=0.8, step_minutes=15)

    live = engine.analyze_symbol("TEST", {"H4": h4_bars, "M15": m15_bars}, htf="H4", causal=False)
    causal = engine.analyze_symbol("TEST", {"H4": h4_bars, "M15": m15_bars}, htf="H4", causal=True)

    # Live injects final H4 bias into all M15; causal keeps early M15 without that bias.
    # At minimum, causal must expose per-bar series and not claim future htf_time.
    m15_causal = causal["timeframes"]["M15"]
    assert "htf_bias_series" in m15_causal
    # First causal bias should not equal final live bias when H4 trend forms late.
    first_bias = m15_causal["htf_bias_series"][0]["bias"]
    assert first_bias != live["bias"] or live["bias"] is None or first_bias is None


def test_bars_ref_htf_time_populated_in_both_modes() -> None:
    import importlib.util as _ilu
    from pathlib import Path as _Path

    _spec = _ilu.spec_from_file_location("_ict_engine_for_replay", _Path(__file__).with_name("test_ict_engine.py"))
    _mod = _ilu.module_from_spec(_spec)
    assert _spec.loader is not None
    _spec.loader.exec_module(_mod)
    _bullish_setup_series = _mod._bullish_setup_series

    bars = _bullish_setup_series(True)
    live = engine.analyze_symbol("TEST", {"H4": bars, "M15": bars}, htf="H4", causal=False)
    causal = engine.analyze_symbol("TEST", {"H4": bars, "M15": bars}, htf="H4", causal=True)
    for result in (live, causal):
        for setup in result["setups"]:
            assert setup["bars_ref"].get("htf_time") is not None
