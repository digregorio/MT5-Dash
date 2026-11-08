"""Dynamic pairlist filters over cached bars (services.ict.pairlist)."""
from __future__ import annotations

import pytest

from services.ict.pairlist import metrics, select


def _bar(i: int, *, o=100.0, h=101.0, l=99.0, c=100.5, volume=1000):
    return {"time": f"2026-11-01T{i // 4:02d}:{(i % 4) * 15:02d}:00", "open": o, "high": h, "low": l, "close": c, "volume": volume}


def test_metrics_from_bars_and_tick():
    bars = [_bar(i, volume=1000 + i) for i in range(20)]
    tick = {"bid": 100.0, "ask": 100.2, "price": 100.1}
    m = metrics("XAUUSD", bars, tick)
    assert m["symbol"] == "XAUUSD" and m["bars"] == 20
    assert m["avg_volume"] == sum(1000 + i for i in range(20)) / 20
    assert m["spread_pct"] == pytest.approx((100.2 - 100.0) / 100.1 * 100)
    assert m["atr_pct"] is not None and m["atr_pct"] > 0        # ranges are ~2 points
    assert 0.0 <= m["range_stability"] <= 1.0


def test_metrics_empty_bars_all_none():
    m = metrics("XAUUSD", [], None)
    assert m["bars"] == 0 and m["avg_volume"] is None and m["atr_pct"] is None
    assert m["spread_pct"] is None and m["range_stability"] is None
    assert metrics("XAUUSD", [], {"bid": 1, "ask": 1})["spread_pct"] is not None  # tick alone still gives spread


def test_select_disabled_returns_candidates_unchanged():
    candidates = ["B", "A", "C"]
    out = select(candidates, {}, enabled=False, max_symbols=2, watchlist=set(),
                 min_avg_volume=0, atr_pct_band=(0, 100), max_spread_pct=100, min_range_stability=0)
    assert out == candidates        # disabled = old hand-mapped slice, no cap applied


def test_select_filters_and_ranks_by_quality():
    good = metrics("GOOD", [_bar(i, volume=5000, h=101, l=99) for i in range(50)], {"bid": 100.0, "ask": 100.02, "price": 100.01})
    bad_volume = metrics("NOVOL", [_bar(i, volume=1, h=101, l=99) for i in range(50)], {"bid": 100.0, "ask": 100.02, "price": 100.01})
    bad_spread = metrics("WIDESP", [_bar(i, volume=5000, h=101, l=99) for i in range(50)], {"bid": 100.0, "ask": 100.9, "price": 100.45})
    noisy = metrics("NOISY", [_bar(i, volume=5000, h=100 + (i % 2) * 10, l=100 - (i % 2) * 10) for i in range(50)],
                    {"bid": 100.0, "ask": 100.02, "price": 100.01})   # wild ranges → low stability
    out = select(["NOVOL", "WIDESP", "NOISY", "GOOD"], {"GOOD": good, "NOVOL": bad_volume, "WIDESP": bad_spread, "NOISY": noisy},
                 enabled=True, max_symbols=10, watchlist=set(),
                 min_avg_volume=100, atr_pct_band=(0.1, 5.0), max_spread_pct=0.1, min_range_stability=0.5)
    assert out == ["GOOD"]


def test_select_keeps_watchlist_and_unscorable():
    good = metrics("GOOD", [_bar(i, volume=5000, h=101, l=99) for i in range(50)], {"bid": 100.0, "ask": 100.02, "price": 100.01})
    out = select(["GOOD", "WATCH", "NOBARS"], {"GOOD": good},      # WATCH/NOBARS have no metrics
                 enabled=True, max_symbols=10, watchlist={"WATCH"},
                 min_avg_volume=100, atr_pct_band=(0.1, 5.0), max_spread_pct=0.1, min_range_stability=0.5)
    # Unscored symbols are kept (fail-open: a cold start must never empty the
    # universe); the watchlist is the operator's explicit choice.
    assert set(out) == {"GOOD", "WATCH", "NOBARS"}


def test_select_unknown_metrics_pass_fail_open():
    """A symbol with bars but unknown metrics (no tick, no volume column) is KEPT.

    Fail-open contract: only a KNOWN bad value drops a symbol — an unknown one
    must never prune it (review finding: cleared ict_last_prices with warm bars
    silently pruned scored symbols).
    """
    bars = [{"time": f"2026-11-01T10:{i:02d}:00", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5}
            for i in range(30)]                              # no volume column
    m = metrics("XAUUSD", bars, None)                        # no tick
    assert m["spread_pct"] is None and m["avg_volume"] is None
    out = select(["XAUUSD"], {"XAUUSD": m}, enabled=True, max_symbols=10, watchlist=set(),
                 min_avg_volume=100, atr_pct_band=(0.1, 5.0), max_spread_pct=0.05, min_range_stability=0.9)
    assert out == ["XAUUSD"]


def test_select_cap_keeps_best_first():
    ms = {s: metrics(s, [_bar(i, volume=5000, h=101, l=99) for i in range(50)], {"bid": 100.0, "ask": 100.02, "price": 100.01})
          for s in ("AAA", "BBB", "CCC")}
    out = select(["CCC", "AAA", "BBB"], ms, enabled=True, max_symbols=2, watchlist=set(),
                 min_avg_volume=100, atr_pct_band=(0.1, 5.0), max_spread_pct=0.1, min_range_stability=0.5)
    assert out == ["AAA", "BBB"]    # ranked by quality (deterministic), cap 2
