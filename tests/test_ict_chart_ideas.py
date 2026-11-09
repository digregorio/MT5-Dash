"""Phase 6: /api/ict/chart carries the idea markers payload."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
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


def _bars(store, symbol="GOLD", timeframe="M15", n=60):
    t0 = datetime(2026, 11, 1, 10, 0)
    rows = [{"time": (t0 + timedelta(minutes=15 * i)).isoformat(timespec="seconds"),
             "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 100} for i in range(n)]
    store.upsert_bars(symbol, timeframe, rows, keep=0)
    return rows


def _idea(idea_id, *, symbol="GOLD", timeframe="M15"):
    return {"idea_id": idea_id, "source": "live", "symbol": symbol, "canonical_symbol": "XAUUSD",
            "timeframe": timeframe, "direction": "long", "state": "armada", "tracking": True,
            "score": 82, "tier": "A+", "detected_at": "2026-11-01T12:00:00",
            "setup_id": idea_id, "features": {"rr": 3.0}}


def test_chart_includes_idea_markers_payload(client):
    api, store = client
    _bars(store)
    store.upsert_ideas([_idea("i1"), _idea("i2", timeframe="H1")])   # i2: other timeframe, excluded
    body = api.get("/api/ict/chart?symbol=GOLD&timeframe=M15").json()
    assert "ideas" in body
    ids = [i["idea_id"] for i in body["ideas"]]
    assert ids == ["i1"]
    entry = body["ideas"][0]
    assert set(entry) >= {"idea_id", "direction", "state", "tier", "score", "detected_at", "outcome"}


def test_chart_carries_per_asset_digits(client):
    """Personalization: the payload must carry the instrument's real precision —
    from the focused idea, else from any recent idea of the symbol (review B)."""
    api, store = client
    _bars(store)
    idea = _idea("i1")
    idea["digits"] = 2        # XAUUSD-like instrument
    store.upsert_ideas([idea])
    body = api.get("/api/ict/chart?symbol=GOLD&timeframe=M15&idea_id=i1").json()
    assert body["digits"] == 2
    # Without the focused idea, digits still come from the symbol's recent idea
    body2 = api.get("/api/ict/chart?symbol=GOLD&timeframe=M15").json()
    assert body2["digits"] == 2


def test_chart_ideas_newest_first_capped(client):
    api, store = client
    _bars(store)
    ideas = []
    for i in range(25):
        idea = _idea(f"i{i}")
        idea["detected_at"] = (datetime(2026, 11, 1, 10, 0, tzinfo=UTC) + timedelta(hours=i)).isoformat(timespec="seconds")
        ideas.append(idea)
    store.upsert_ideas(ideas)
    body = api.get("/api/ict/chart?symbol=GOLD&timeframe=M15").json()
    assert len(body["ideas"]) == 20
    detected = [i["detected_at"] for i in body["ideas"]]
    assert detected == sorted(detected, reverse=True)   # newest first
