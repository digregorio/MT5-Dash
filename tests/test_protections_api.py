"""API endpoint for the alert-feed protections (read-only status)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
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


def _idea(idea_id: str, *, canonical_symbol="XAUUSD", timeframe="M15",
          outcome="stop", result_r=-1.0, resolved_ago_seconds=-300):
    resolved = (datetime.now(tz=UTC) + timedelta(seconds=resolved_ago_seconds)).isoformat(timespec="seconds")
    detected = (datetime.now(tz=UTC) + timedelta(seconds=resolved_ago_seconds - 3600)).isoformat(timespec="seconds")
    return {"idea_id": idea_id, "source": "live", "symbol": canonical_symbol, "canonical_symbol": canonical_symbol,
            "timeframe": timeframe, "direction": "long", "state": outcome, "tracking": False, "score": 70,
            "detected_at": detected, "resolved_at": resolved, "outcome": outcome, "result_r": result_r}


def test_protections_endpoint_empty_store(client):
    api, store = client
    resp = api.get("/api/ict/protections")
    assert resp.status_code == 200
    body = resp.json()
    assert body["global_mute"] is False
    assert body["global_reason"] is None
    assert body["muted"] == []
    assert body["source"] == "recomputed"      # no worker kv -> derived from the DB


def test_protections_endpoint_prefers_fresh_published_state(client):
    """Fresh worker kv wins over a recompute (review #10) — a state that disagrees
    with the DB proves the source."""
    api, store = client
    store.set_value("ict_worker_status", {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "protections": {"global_mute": True, "global_reason": "worker said so",
                        "muted": [{"symbol": "PUB", "timeframe": "H1", "rules": ["cooldown"], "until": None}]},
    })
    body = api.get("/api/ict/protections").json()
    assert body["source"] == "published"
    assert body["global_mute"] is True and body["global_reason"] == "worker said so"
    assert [m["symbol"] for m in body["muted"]] == ["PUB"]


def test_protections_endpoint_shows_muted_symbol(client):
    api, store = client
    store.upsert_ideas([_idea("p1", resolved_ago_seconds=-300)])   # recent loss -> cooldown mute
    body = api.get("/api/ict/protections").json()
    assert body["global_mute"] is False
    assert len(body["muted"]) == 1
    entry = body["muted"][0]
    assert entry["symbol"] == "XAUUSD" and entry["timeframe"] == "M15"
    assert "cooldown" in entry["rules"]
    assert entry["until"] is not None


def test_protections_endpoint_global_mute(client):
    api, store = client
    # 5 consecutive losses (default ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES)
    store.upsert_ideas([_idea(f"p{i}", resolved_ago_seconds=-(600 + 60 * i)) for i in range(5)])
    body = api.get("/api/ict/protections").json()
    assert body["global_mute"] is True
    assert "consecutive losses" in body["global_reason"]
