"""Shared synthetic replay fixture for hyperopt tests: a causal replay that resolves."""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

_spec = importlib.util.spec_from_file_location("_ict_engine_tests", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)

# The replay must be called with window=75: at end=475 the analyzed window is
# exactly the engine fixture, so its setup is detected exactly as standalone.
REPLAY_WINDOW = 75


def replay_fixture(base: float = 100.0) -> dict[str, dict[str, list]]:
    """M15+H4 bars where backfill.replay_symbol(window=75) detects and resolves a setup.

    M15 layout (15-min bars from t0):
      [0..399]   filler range bars (no HTF bias yet → no setups)
      [400..474] the engine fixture series (its setup forms at bar 474)
      [475..514] a rally that resolves the open idea at its target
    H4: same oscillating-uptrend shape at 15-min spacing (bias is time-anchored
    as bar_time + 240min, so it exists from the first analyzed H4 end).
    """
    fixture = _engine_tests._bullish_setup_series(True)
    t0 = datetime.fromisoformat(fixture[0]["time"])
    pattern = [0.0, 0.6, 1.0, 0.6, 0.0, -0.6, -1.0, -0.6]

    def bar(t: datetime, o: float, c: float, wick: float = 0.15) -> dict:
        return {"time": t.isoformat(timespec="seconds"), "open": o, "high": max(o, c) + wick,
                "low": min(o, c) - wick, "close": c, "volume": 100}

    m15: list[dict] = []
    t = t0
    level = base
    for i in range(400):                                # filler: oscillating range
        o = level
        c = base + pattern[(i + 1) % 8]
        m15.append(bar(t, o, c))
        level = c
        t = t + timedelta(minutes=15)
    for b in fixture:                                   # the real setup — verbatim (wicks matter)
        m15.append({**b, "time": t.isoformat(timespec="seconds")})
        t = t + timedelta(minutes=15)
    # The fixture's last bar is the displacement candle: its wick reaches past the
    # external H4 pool, which would resolve the idea as "alvo sem retração" on the
    # detection bar itself. Cap the wick so the rally (not the entry bar) resolves.
    m15[-1]["high"] = m15[-1]["close"] + 0.1
    price = m15[-1]["close"]
    for _ in range(4):                                  # pullback: 101.36 → 99.96, touches zone edge
        price -= 0.35
        m15.append(bar(t, price + 0.35, price, wick=0.2))
        t = t + timedelta(minutes=15)
    for _ in range(3):                                  # deep flush → confirmation level drops
        price -= 0.15                                   # (closes stay above the stop at 99.01)
        m15.append(bar(t, price + 0.15, price, wick=0.25))
        t = t + timedelta(minutes=15)
    for _ in range(45):                                 # rally → resolve at target
        price += 0.25
        m15.append(bar(t, price - 0.25, price, wick=0.2))
        t = t + timedelta(minutes=15)

    # M5 mirror: 3 bars per M15 bar sharing its envelope, so M5 confirmation works.
    m5: list[dict] = []
    for b in m15:
        o, c, h, lo = b["open"], b["close"], b["high"], b["low"]
        mid = (o + c) / 2
        t5 = datetime.fromisoformat(b["time"])
        for k, (o5, c5, h5, l5) in enumerate(((o, mid, h, lo), (mid, c, h, lo), (c, c, h, lo))):
            m5.append({"time": (t5 + timedelta(minutes=5 * k)).isoformat(timespec="seconds"),
                       "open": o5, "high": h5, "low": l5, "close": c5, "volume": 100})

    h4: list[dict] = []
    h4_base = 95.0                                      # sustained rise → every 75-bar
    for i in range(len(m15)):                           # window trends bullish (bias never None)
        o = h4_base + 0.3 * i + pattern[i % 8]
        c = h4_base + 0.3 * (i + 1) + pattern[(i + 1) % 8]
        h4.append(bar(t0 + timedelta(minutes=15 * i), o, c, wick=0.3))
    return {"TEST": {"M15": m15, "H4": h4, "M5": m5}}
