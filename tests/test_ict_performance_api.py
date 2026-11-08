"""API endpoint for the per-symbol / per-setup performance report.

Tests that /api/ict/performance reconciles with /api/ict/track-record,
shows the mute state inline, and respects the 'days' filter.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore

UTC = timezone.utc


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    return TestClient(main.app), store


def _seeded_store_with_loss(tmp_path):
    """Seed a store with one recent XAUUSD|M15 loss for common testing."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([
        {"idea_id": "seed", "source": "live", "canonical_symbol": "XAUUSD", "symbol": "XAUUSD",
         "timeframe": "M15", "state": "stop", "outcome": "stop", "result_r": -1.0,
         "detected_at": "2026-11-01T10:00:00", "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")}
    ])
    return store


def test_performance_endpoint_returns_empty_on_fresh_store(client):
    api, _ = client
    resp = api.get("/api/ict/performance")
    assert resp.status_code == 200
    body = resp.json()
    assert body["by_symbol"] == []
    assert body["global_mute"] is False


def test_performance_endpoint_shows_mute_state(client):
    api, store = client
    store.upsert_ideas([
        {"idea_id": "seed", "source": "live", "canonical_symbol": "XAUUSD", "symbol": "XAUUSD",
         "timeframe": "M15", "state": "stop", "outcome": "stop", "result_r": -1.0,
         "detected_at": "2026-11-01T10:00:00", "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")}
    ])
    resp = api.get("/api/ict/performance")
    assert resp.status_code == 200
    body = resp.json()
    assert body["global_mute"] is False
    assert len(body["by_symbol"]) == 1
    sym = body["by_symbol"][0]
    assert sym["label"] == "XAUUSD"
    assert sym["muted"] is True
    assert "cooldown" in sym["protection_rules"]
    assert sym["n"] == 1 and sym["win_rate"] == 0.0 and sym["win_streak"] == 0
    assert sym["last_outcome"] == "stop"


def test_performance_endpoint_respects_days_filter(client):
    api, store = client
    store.upsert_ideas([
        {"idea_id": "old", "source": "live", "canonical_symbol": "OLD", "symbol": "OLD",
         "timeframe": "M15", "state": "stop", "outcome": "stop", "result_r": -1.0,
         "detected_at": (datetime.now(tz=UTC) - timedelta(days=31)).isoformat(timespec="seconds"),
         "resolved_at": (datetime.now(tz=UTC) - timedelta(days=31)).isoformat(timespec="seconds")},
        {"idea_id": "new", "source": "live", "canonical_symbol": "NEW", "symbol": "NEW",
         "timeframe": "M15", "state": "alvo", "outcome": "alvo", "result_r": 2.0,
         "detected_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
         "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")},
    ])
    resp = api.get("/api/ict/performance?days=30")
    body = resp.json()
    labels = [e["label"] for e in body["by_symbol"]]
    assert "NEW" in labels
    assert "OLD" not in labels


def test_performance_endpoint_reconciles_with_track_record(client):
    api, store = client
    store.upsert_ideas([
        {"idea_id": "seed", "source": "live", "canonical_symbol": "XAUUSD", "symbol": "XAUUSD",
         "timeframe": "M15", "state": "stop", "outcome": "stop", "result_r": -1.0,
         "detected_at": "2026-11-01T10:00:00", "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")},
        {"idea_id": "win", "source": "live", "canonical_symbol": "XAUUSD", "symbol": "XAUUSD",
         "timeframe": "M15", "state": "alvo", "outcome": "alvo", "result_r": 3.0,
         "detected_at": "2026-11-02T10:00:00", "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")},
    ])
    # track-record: live.m5.by_timeframe is a list of {"group": ..., **outcome_stats}
    track_body = api.get("/api/ict/track-record").json()
    m15 = next(g for g in track_body["live"]["m5"]["by_timeframe"] if g["group"] == "M15")
    assert m15["n"] == 2
    assert m15["wins"] == 1
    assert m15["exp_r"] == round((3.0 - 1.0) / 2, 3)
    # performance report must carry the same numbers
    perf_body = api.get("/api/ict/performance?days=90").json()
    perf = perf_body["by_symbol"][0]
    assert perf["label"] == "XAUUSD"
    assert perf["n"] == 2
    assert perf["wins"] == m15["wins"]
    assert perf["exp_r"] == m15["exp_r"]


def test_performance_endpoint_kind_param(client):
    api, store = client
    store.upsert_ideas([
        {"idea_id": "seed", "source": "live", "canonical_symbol": "XAUUSD", "symbol": "XAUUSD",
         "timeframe": "M15", "state": "alvo", "outcome": "alvo", "result_r": 2.0,
         "detected_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
         "resolved_at": datetime.now(tz=UTC).isoformat(timespec="seconds")}
    ])
    resp = api.get("/api/ict/performance?kind=m5")
    assert resp.status_code == 200
    assert resp.json()["by_symbol"][0]["label"] == "XAUUSD"
