"""Pairlist integration in the alert worker (universe filtering + fallback)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import config
from services.ict import pairlist

_spec = importlib.util.spec_from_file_location("_ict_worker_tests", Path(__file__).with_name("test_ict_alert_worker.py"))
_w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_w)


def _flat_bars(n=40, volume=1000.0, price=100.0):
    return [{"time": f"2026-03-02T10:{i // 4:02d}:{(i % 4) * 15:02d}:00", "open": price, "high": price + 0.5,
             "low": price - 0.5, "close": price, "volume": volume} for i in range(n)]


def _worker_pairlist(tmp_path, monkeypatch, *, enabled=True, min_volume=100.0):
    monkeypatch.setattr(config, "ICT_PAIRLIST_ENABLED", enabled)
    monkeypatch.setattr(config, "ICT_PAIRLIST_MAX_SYMBOLS", 80)
    monkeypatch.setattr(config, "ICT_PAIRLIST_MIN_AVG_VOLUME", min_volume)
    monkeypatch.setattr(config, "ICT_PAIRLIST_ATR_PCT_MIN", 0.0)
    monkeypatch.setattr(config, "ICT_PAIRLIST_ATR_PCT_MAX", 50.0)
    monkeypatch.setattr(config, "ICT_PAIRLIST_MAX_SPREAD_PCT", 50.0)
    monkeypatch.setattr(config, "ICT_PAIRLIST_MIN_RANGE_STABILITY", 0.0)
    bars = _w._bullish_setup_series(True)
    bridge = _w.FakeBridge(bars, tick_time=_w._server_now_iso())
    worker, store, _ = _w._worker(tmp_path, bridge, _w._contracts(tmp_path), monkeypatch)
    # Cached bars drive the metrics: GOLD is illiquid, US30 is liquid.
    store.upsert_bars("GOLD", "M15", _flat_bars(volume=1.0), keep=0)
    store.upsert_bars("US30.cash", "M15", _flat_bars(volume=5000.0), keep=0)
    # Last ticks (what poll_prices writes in production) give the spread metric.
    store.set_value("ict_last_prices", {"updated_at": "t", "prices": {
        "GOLD": {"bid": 99.9, "ask": 100.1, "price": 100.0},
        "US30.cash": {"bid": 99.99, "ask": 100.0, "price": 100.0}}})
    return worker, store


def test_refresh_universe_applies_pairlist(tmp_path, monkeypatch):
    worker, _ = _worker_pairlist(tmp_path, monkeypatch, enabled=True, min_volume=100.0)
    worker.refresh_universe(force=True)
    assert "US30.cash" in worker.symbols and worker.symbols["US30.cash"] == "US30"
    assert "GOLD" not in worker.symbols               # illiquid: dropped by the filter
    assert "XAUUSD" not in worker.mapping             # mapping follows the selection
    # watchlist symbols are always kept (EURUSD has no cached bars → fail-open too)
    assert "EURUSD" in worker.symbols


def test_refresh_universe_pairlist_failure_keeps_previous_universe(tmp_path, monkeypatch):
    worker, _ = _worker_pairlist(tmp_path, monkeypatch, enabled=True, min_volume=100.0)

    def boom(*_a, **_k):
        raise RuntimeError("metric explosion")

    monkeypatch.setattr(pairlist, "select", boom)
    worker.refresh_universe(force=True)
    assert "GOLD" in worker.symbols and "US30.cash" in worker.symbols   # untouched
    assert worker.symbols["GOLD"] == "XAUUSD"


def test_refresh_universe_pairlist_disabled_is_the_old_slice(tmp_path, monkeypatch):
    worker, _ = _worker_pairlist(tmp_path, monkeypatch, enabled=False, min_volume=100.0)
    worker.refresh_universe(force=True)
    assert set(worker.symbols) == {"GOLD", "US30.cash", "EURUSD"}
