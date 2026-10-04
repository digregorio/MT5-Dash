"""Phase 6: cross-asset correlations endpoint (API_SPEC §4, previously unserved).

No network access happens in tests: samples are injected fakes or the
deterministic fixture chart; the API is validated in labeled-fixture mode
(conftest clears every provider key before config is imported).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import api.enrichment_service as enrichment_service
from api.main import app

client = TestClient(app)
UTC = timezone.utc


def _return_series(days: int, pattern: list[float], start: float = 100.0) -> list[dict]:
    """Synthetic closes whose daily returns repeat ``pattern`` (in percent)."""
    closes = [start]
    for index in range(days - 1):
        closes.append(closes[-1] * (1 + pattern[index % len(pattern)] / 100))
    base_day = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        {"date": (base_day + timedelta(days=offset)).date().isoformat(), "close": round(close, 6)}
        for offset, close in enumerate(closes)
    ]


def _fake_daily_sample(samples: dict[str, list[dict]]):
    """daily_sample double: serves seeded rows when present, else None (fixture)."""

    def fake(symbol: str, min_rows: int = 30):
        rows = samples.get(symbol.upper())
        if rows is None or len(rows) < min_rows:
            return None
        return {
            "rows": [
                (datetime.fromisoformat(f"{bar['date']}T00:00:00+00:00"), float(bar["close"]))
                for bar in rows
            ],
            "source": "provider",
        }

    return fake


def test_correlations_fixture_mode_serves_same_class_peers(monkeypatch):
    monkeypatch.setattr(enrichment_service.history_store, "daily_sample", lambda *a, **k: None)
    payload = enrichment_service.get_correlations("XAUUSD", window=60)
    assert payload["symbol"] == "XAUUSD"
    assert payload["status"] == "fixture"
    peer_symbols = {pair["related_symbol"] for pair in payload["pairs"]}
    assert peer_symbols, "commodity class must yield same-class peers"
    assert "XAUUSD" not in peer_symbols
    for pair in payload["pairs"]:
        assert pair["correlation"] is not None
        assert -1.0 <= pair["correlation"] <= 1.0
        assert pair["missing_reason"] is None
    assert "never interpolated" in payload["method_note"]


def test_correlations_perfect_positive_and_negative(monkeypatch):
    pattern = [1.0, -0.5, 2.0, -1.5, 0.75]
    samples = {
        "XAUUSD": _return_series(60, pattern),
        "XAGUSD": _return_series(60, pattern, start=30.0),        # same returns -> +1
        "USOIL": _return_series(60, [-value for value in pattern], start=70.0),  # mirrored -> -1
    }
    monkeypatch.setattr(enrichment_service.history_store, "daily_sample", _fake_daily_sample(samples))
    payload = enrichment_service.get_correlations("XAUUSD", window=40, related_symbols="XAGUSD,USOIL")
    by_symbol = {pair["related_symbol"]: pair for pair in payload["pairs"]}
    assert by_symbol["XAGUSD"]["correlation"] == pytest.approx(1.0, abs=1e-6)
    assert by_symbol["USOIL"]["correlation"] == pytest.approx(-1.0, abs=1e-6)
    # Provider-sourced legs on every pair with every correlation computed -> live.
    assert payload["status"] == "live"
    assert by_symbol["XAGUSD"]["sample_size"] == 40


def test_correlations_missing_overlap_stays_honest(monkeypatch):
    # Base leg falls back to the fixture chart (2026-06..09 window); the peer is a
    # short provider sample from January with zero calendar overlap.
    samples = {"XAGUSD": _return_series(40, [0.5], start=30.0)}
    monkeypatch.setattr(enrichment_service.history_store, "daily_sample", _fake_daily_sample(samples))
    payload = enrichment_service.get_correlations("XAUUSD", window=30, related_symbols="XAGUSD")
    pair = payload["pairs"][0]
    assert pair["correlation"] is None
    assert pair["sample_size"] == 0
    assert "insufficient overlapping dates" in pair["missing_reason"]
    assert payload["status"] == "missing"


def test_correlations_endpoint_contract(monkeypatch):
    monkeypatch.setattr(enrichment_service.history_store, "daily_sample", lambda *a, **k: None)
    response = client.get("/api/assets/XAUUSD/correlations?window=45")
    assert response.status_code == 200
    payload = response.json()
    assert payload["request_id"]
    assert payload["generated_at"]
    assert payload["window"] == "last_45_daily_returns"
    assert payload["sample_start"] <= payload["sample_end"]


def test_correlations_endpoint_rejects_unknown_related_symbol(monkeypatch):
    response = client.get("/api/assets/XAUUSD/correlations?related_symbols=NOPE")
    assert response.status_code == 404
    assert "NOPE" in response.json()["detail"]


def test_correlations_endpoint_rejects_self_reference():
    response = client.get("/api/assets/XAUUSD/correlations?related_symbols=XAUUSD")
    assert response.status_code == 422


def test_correlations_endpoint_unknown_base_symbol_404():
    response = client.get("/api/assets/NOPE/correlations")
    assert response.status_code == 404
