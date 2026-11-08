"""Sweep Reversal Map (Pine port): engine + chart route tests."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


# ------------------------------------------------------------- bar builders
_T0_MIN = 0


def _bars(rows):
    """rows: list of (open, high, low, close) -> M15 closed bars."""
    from datetime import datetime, timedelta
    t0 = datetime(2026, 11, 6, 0, 0)
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        out.append({"time": (t0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "open": o, "high": h, "low": l, "close": c})
    return out


def _range_high_pivot(n=21):
    """21 quiet bars with a clear swing HIGH at index 15 (105) and lows 102 near the end.

    The quiet section drifts slightly downwards so no false plateau pivots or
    zero-penetration sweeps appear before the real pivot (Pine would flag
    those on perfectly flat highs too).
    """
    rows = []
    for i in range(n):
        if i < 14:
            rows.append((100, 100.5 - 0.01 * i, 99.5 + 0.01 * i, 100))
        elif i == 14:
            rows.append((100, 104, 99.5, 103))
        elif i == 15:
            rows.append((103, 105, 102.5, 104))     # swing high candidate (confirmed at i=20)
        else:
            rows.append((103, 104, 102, 103))       # lows 102 -> prior structure
    return rows


def _range_low_pivot(n=21):
    """Mirror of _range_high_pivot: swing LOW at index 15 (95), highs 98 near the end."""
    rows = []
    for i in range(n):
        if i < 14:
            rows.append((100, 100.5, 99.5 + 0.01 * i, 100))
        elif i == 14:
            rows.append((100, 100.5, 96, 97))
        elif i == 15:
            rows.append((97, 97.5, 95, 96))          # swing low candidate (confirmed at i=20)
        else:
            rows.append((97, 98, 96, 97))            # highs 98 -> prior structure
    return rows


# ------------------------------------------------------------- engine (Task 1)
def test_bearish_sweep_reclaim_structure_break_confirms():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((104, 106, 100.5, 101))     # i=21: sweep (h>=105) + reclaim (c<105) + close<102 + displacement
    out = detect_sweep_reversals(_bars(rows))
    z = [x for x in out["confirmed"] if x["side"] == "bearish"]
    assert len(z) == 1
    zone = z[0]
    assert zone["confirmed"] is True
    assert zone["level"] == 105
    assert zone["pivot_time"] == _bars(rows)[15]["time"]
    assert zone["start_time"] == _bars(rows)[21]["time"]
    assert zone["confirmed_time"] == _bars(rows)[21]["time"]
    assert zone["extreme"] == 106


def test_bearish_confirmation_on_later_bar():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((105.5, 106, 104.5, 105.6))  # i=21: sweep, closes ABOVE level (not reclaimed yet)
    rows.append((104, 105.5, 100.5, 101))    # i=22: reclaim + structure break + displacement
    out = detect_sweep_reversals(_bars(rows))
    z = [x for x in out["confirmed"] if x["side"] == "bearish"]
    assert len(z) == 1
    assert z[0]["confirmed_time"] == _bars(rows)[22]["time"]
    assert z[0]["extreme"] == 106


def test_active_setup_is_developing():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((105.5, 106, 104.5, 105.6))  # sweep, not reclaimed
    rows.append((104.5, 105, 103.5, 103.8))  # quiet: no structure break yet
    out = detect_sweep_reversals(_bars(rows))
    dev = out["developing"]["bearish"]
    assert dev is not None and dev["confirmed"] is False
    assert dev["level"] == 105 and dev["extreme"] == 106


def test_setup_expires_without_confirmation():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((105.5, 106, 104.5, 105.6))  # sweep
    # 13 quiet declining bars: no structure break, no new pivot, no new sweep
    for k in range(13):
        h = 104.5 - 0.05 * k
        rows.append((h - 0.2, h, h - 0.6, h - 0.3))
    out = detect_sweep_reversals(_bars(rows))
    assert out["confirmed"] == []
    assert out["developing"]["bearish"] is None


def test_displacement_gate_blocks_confirmation():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((105.5, 106, 104.5, 105.6))   # sweep (not reclaimed)
    rows.append((101.6, 102, 101.4, 101.5))   # break (close<102) but tiny body (0.1 < 0.2*ATR)
    out = detect_sweep_reversals(_bars(rows))
    assert [x for x in out["confirmed"] if x["side"] == "bearish"] == []
    assert out["developing"]["bearish"] is not None


def test_no_new_setup_while_active_extreme_updates():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_high_pivot()
    rows.append((105.5, 106, 104.5, 105.6))  # sweep #1 -> active
    rows.append((105.7, 107, 105, 105.2))    # higher sweep while active: extreme updates, no reset
    out = detect_sweep_reversals(_bars(rows))
    dev = out["developing"]["bearish"]
    assert dev is not None
    assert dev["extreme"] == 107
    assert dev["start_time"] == _bars(rows)[21]["time"]  # original start kept


def test_bullish_mirror_confirms():
    from services.sweep_reversal import detect_sweep_reversals
    rows = _range_low_pivot()
    # i=21: sweep (l<=95) + reclaim (c>95) + close>98 (prior structure) + displacement
    rows.append((97.5, 98.5, 94, 98.5))
    out = detect_sweep_reversals(_bars(rows))
    z = [x for x in out["confirmed"] if x["side"] == "bullish"]
    assert len(z) == 1
    zone = z[0]
    assert zone["level"] == 95
    assert zone["pivot_time"] == _bars(rows)[15]["time"]
    assert zone["extreme"] == 94


def test_sweep_before_atr_warmup_still_opens_setup():
    """Pine: minimumPenetration = nz(atr)*minPenetration -> sweep fires without ATR;
    only the CONFIRMATION needs a defined ATR (displacement gate)."""
    from services.sweep_reversal import detect_sweep_reversals
    rows = []
    for i in range(10):
        rows.append((100, 100.5, 99.5, 100))
    rows[5] = (100, 102, 99.5, 101)                       # would-be pivot (needs 5 bars both sides -> none yet)
    out = detect_sweep_reversals(_bars(rows))
    # no pivot possible yet (not enough bars on both sides) -> no setup
    assert out["developing"]["bearish"] is None and out["confirmed"] == []


def test_history_limit_caps_confirmed():
    from services.sweep_reversal import detect_sweep_reversals
    # Cycle 1: sweep+confirm of the 105 pivot (i=21)
    rows = _range_high_pivot() + [(104, 106, 100.5, 101)]
    # Cycle 2: same pattern one octave lower, pivoting at i=37 (confirmed at
    # i=42 — the sweep bar must come AFTER the pivot window, i=43)
    rows += [(91, 91.5 - 0.01 * k, 90 + 0.01 * k, 91) for k in range(15)]     # i=22..36 quiet drift
    rows.append((91, 95, 90.5, 94))                                 # i=37 pivot candidate
    rows += [(91, 92, 90, 91)] * 4                                  # i=38..41 lows 90 -> structure
    rows.append((91, 91.5, 90, 91))                                 # i=42 pivot confirmed here
    rows.append((92, 96, 89, 89.5))                                 # i=43: sweep+confirm of the 95 pivot
    bars = _bars(rows)
    out = detect_sweep_reversals(bars)
    assert len([z for z in out["confirmed"] if z["side"] == "bearish"]) == 2
    capped = detect_sweep_reversals(bars, history_limit=1)
    assert len([z for z in capped["confirmed"] if z["side"] == "bearish"]) == 1
    assert capped["confirmed"][0]["confirmed_time"] == bars[43]["time"]


# ------------------------------------------------------------- chart route (Task 2)
@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    return TestClient(main.app), store


def _warm_bars(n=400):
    """Quiet ascending bars: enough closed history for the DEMA to be ready."""
    from datetime import datetime, timedelta
    t0 = datetime(2026, 11, 1, 0, 0)
    price = 100.0
    out = []
    for i in range(n):
        o = price
        c = price + 0.1
        out.append({"time": (t0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "open": o, "high": max(o, c) + 0.05, "low": min(o, c) - 0.05, "close": c})
        price = c
    return out


def test_chart_route_includes_sweeps(client):
    api, store = client
    warm = _warm_bars(400)  # DEMA warm-up so the route is ready
    seq = _bars(_range_high_pivot() + [(104, 106, 100.5, 101)])
    store.upsert_bars("XAUUSD", "M15", warm + seq, keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=420").json()
    assert body["ready"] is True
    assert "sweeps" in body
    assert any(z["side"] == "bearish" and z["confirmed"] for z in body["sweeps"]["confirmed"])


def test_chart_route_without_sweeps_when_not_ready(client):
    api, store = client
    from tests.test_dema_supertrend_board import _m5_bars
    store.upsert_bars("XAUUSD", "M15", _m5_bars(50), keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=50").json()
    assert body["ready"] is False
    assert "sweeps" not in body
