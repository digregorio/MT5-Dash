"""Task 8: O(1) market-context endpoint reading the materialized kv view.

``GET /api/ict/context/{symbol}`` serves the latest per-timeframe snapshots the
worker published in ``kv`` — one kv read per resolved symbol, zero bar/zone/alert
queries, state_code derived on the way out (never persisted).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import api.main as main
import config
from services.context.market_context import TF_MINUTES


def _ctx(tf: str, close: datetime, symbol: str = "GOLD") -> dict:
    minutes = TF_MINUTES[tf]
    return {
        "schema": "market-context/v1", "schema_version": 1,
        "symbol": symbol, "timeframe": tf,
        "time": close.isoformat(timespec="seconds"), "time_basis": "server",
        "candle": {"o": 1.0, "h": 1.1, "l": 0.9, "c": 1.05, "dir": "bull", "body_pct": 50,
                   "upper_wick_pct": 20, "lower_wick_pct": 20, "close_position_pct": 70,
                   "range_atr": 1.2, "exhaustion_risk": False, "gap_pct": None, "pattern": "NONE"},
        "candles": [], "regime": "RANGE",
        "trend": {"ema_fast": None, "ema_mid": None, "ema_slow": None, "stack": None,
                  "slow_slope": None, "htf_bias": None, "htf_note": None},
        "momentum": {"rsi": 50, "macd_hist": None, "macd_hist_rising": None},
        "strength": {"adx": 18, "di_plus": 20, "di_minus": 18},
        "volatility": {"atr": 0.1, "atr_percentile": 40, "volatility_state": 0},
        "volume": {"relative": 1.0, "source": "tick_volume"},
        "structure": {"bias": None, "event": None, "last_swing_high": None,
                      "last_swing_low": None, "bars_since_sweep": None, "bars_since_mss": None},
        "levels": {"prev_day_high": None, "prev_day_low": None},
    }


class FakeStore:
    """kv + health; bar/zone/alert reads are forbidden during endpoint calls."""

    def __init__(self):
        self.kv: dict[str, object] = {}
        self.health: list[dict] = []

    def get_value(self, key, default=None):
        return self.kv.get(key, default)

    def list_ict_health(self):
        return self.health

    def list_bars(self, *a, **k):
        raise AssertionError("context endpoint must not query bars")

    def list_zones(self, *a, **k):
        raise AssertionError("context endpoint must not query zones")

    def list_alerts(self, *a, **k):
        raise AssertionError("context endpoint must not query alerts")


@pytest.fixture()
def client(monkeypatch):
    store = FakeStore()
    monkeypatch.setattr(main.storage, "_sql", store)
    return TestClient(main.app), store


def _offset_now(offset_hours: float = 2.0) -> datetime:
    """Server-clock 'now' the way the endpoint reconstructs it from UTC now.
    P1-02: server clock = UTC + offset (broker at UTC+2)."""
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=offset_hours)


def _snapshot(store, broker: str, tfs: dict[str, dict], offset: float = 2.0):
    store.kv[f"ict_market_context_latest:{broker}"] = {
        "schema_version": 1, "symbol": broker, "canonical_symbol": "XAUUSD",
        "server_utc_offset_hours": offset, "timeframes": tfs,
    }


def test_valid_cache_returns_timeframes_with_state_code_and_fresh(client):
    api, store = client
    close = _offset_now() - timedelta(minutes=10)  # inside M15+120s
    _snapshot(store, "GOLD", {"M15": _ctx("M15", close), "H4": _ctx("H4", close - timedelta(hours=1))})
    r = api.get("/api/ict/context/GOLD")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["symbol"] == "GOLD"
    assert set(body["timeframes"]) == {"M15", "H4"}
    assert body["freshness"] == {"M15": "fresh", "H4": "fresh"}
    for tf, ctx in body["timeframes"].items():
        assert "state_code" in ctx and ctx["state_code"].startswith("CTX|GOLD|")
        assert "schema_version" in ctx


def test_missing_cache_is_unavailable(client):
    api, _ = client
    r = api.get("/api/ict/context/NOPE")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unavailable" and body["timeframes"] == {}


def test_corrupted_schema_is_unavailable(client):
    api, store = client
    store.kv["ict_market_context_latest:GOLD"] = {"schema_version": 2, "timeframes": {}}
    r = api.get("/api/ict/context/GOLD")
    assert r.status_code == 200
    assert r.json()["status"] == "unavailable"


def test_partial_cache_drops_invalid_tf_keeps_valid(client):
    api, store = client
    close = _offset_now()
    good = _ctx("H4", close - timedelta(hours=2))
    bad = _ctx("M15", close)
    bad["regime"] = "CHOP"  # enum violation
    _snapshot(store, "GOLD", {"H4": good, "M15": bad})
    body = api.get("/api/ict/context/GOLD").json()
    assert set(body["timeframes"]) == {"H4"}


def test_alias_resolves_via_health_mapping(client):
    api, store = client
    store.health = [{"symbol": "GOLD", "canonical_symbol": "XAUUSD", "status": "mapped"}]
    close = _offset_now()
    _snapshot(store, "GOLD", {"H4": _ctx("H4", close - timedelta(hours=2))})
    r = api.get("/api/ict/context/XAUUSD")  # canonical in, broker resolved
    assert r.status_code == 200
    assert r.json()["symbol"] == "GOLD" and r.json()["status"] == "ok"


def test_stale_tf_marked_but_returned(client):
    api, store = client
    old = _offset_now() - timedelta(hours=10)  # way beyond H4+120s
    _snapshot(store, "GOLD", {"H4": _ctx("H4", old)})
    body = api.get("/api/ict/context/GOLD").json()
    assert body["freshness"]["H4"] == "stale"
    assert body["timeframes"]["H4"]["regime"] == "RANGE"


def test_future_close_tf_dropped(client):
    api, store = client
    future = _offset_now() + timedelta(hours=3)
    _snapshot(store, "GOLD", {"H4": _ctx("H4", future)})
    body = api.get("/api/ict/context/GOLD").json()
    assert body["timeframes"] == {} and body["status"] == "unavailable"


def test_missing_offset_drops_tf(client):
    api, store = client
    close = _offset_now()
    snap = {"schema_version": 1, "symbol": "GOLD", "canonical_symbol": "XAUUSD",
            "server_utc_offset_hours": None, "timeframes": {"H4": _ctx("H4", close)}}
    store.kv["ict_market_context_latest:GOLD"] = snap
    body = api.get("/api/ict/context/GOLD").json()
    assert body["timeframes"] == {} and body["status"] == "unavailable"


def test_state_code_not_persisted(client):
    api, store = client
    close = _offset_now()
    _snapshot(store, "GOLD", {"H4": _ctx("H4", close - timedelta(hours=2))})
    api.get("/api/ict/context/GOLD")
    stored = store.kv["ict_market_context_latest:GOLD"]
    assert "state_code" not in (stored["timeframes"]["H4"])


# ------------------------------------------------------------ Task 12 (F2.4)


def test_state_code_derived_per_tf_and_not_persisted(client):
    """Each TF's state_code is derived in the response; kv stays clean (Task 5 contract)."""
    api, store = client
    close = _offset_now() - timedelta(minutes=10)
    _snapshot(store, "GOLD", {"M15": _ctx("M15", close)})
    body = api.get("/api/ict/context/GOLD").json()
    sc = body["timeframes"]["M15"]["state_code"]
    assert sc.startswith("CTX|GOLD|M15|")
    # Derived, never persisted: the stored snapshot has no state_code anywhere.
    stored = store.kv["ict_market_context_latest:GOLD"]
    assert "state_code" not in stored
    assert all("state_code" not in tf for tf in stored["timeframes"].values())
