"""TDD tests for Task 2A: _drex_context and _auth_gate fixes.

Follows the fake-store pattern from test_zones_export.py and test_ict_alert_worker.py.
"""
from __future__ import annotations

import importlib.util as _ilu
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import config
import services.ai.drex_adapter as drex_adapter

import api.main as main_api_module
_drex_context = main_api_module._drex_context
_auth_gate = main_api_module._auth_gate
app = main_api_module.app


class FakeSQLiteStore:
    """Tiny in-memory fake store for drex_context tests.
    Replicates the essential methods used by _drex_context.
    """
    def __init__(self):
        self.data = {}
        self.bars = {}  # key: (symbol, timeframe) -> list of bars

    def list_bars(self, symbol, timeframe, limit=None):
        key = (symbol.upper(), timeframe.upper())
        all_bars = self.bars.get(key, [])
        if limit is not None:
            all_bars = all_bars[-limit:]
        return all_bars

    def get_value(self, key, default=None):
        return self.data.get(key, default)

    def set_value(self, key, value):
        self.data[key] = value
        return value

    def list_zones(self, symbol, limit=500, status="active", min_score=0):
        # Return a few dummy zones with price edges so that nearest_zone_pct can be computed
        sym = symbol.upper()
        zones = []
        for i in range(1):
            # Provide a bottom edge close to the close price to simulate being in a zone
            zones.append({"top": None, "bottom": 1.0, "score": 80})
        return zones

    def list_alerts(self, since, symbol, limit):
        return []

    def list_ict_health(self):
        # Return a minimal health entry to provide bias and setup_score
        sym = "XAUUSD".upper()
        return [{"symbol": sym, "bias": "bullish", "best_score": 75, "status": "mapped"}]


def create_fake_m15_bars(symbol, count=12):
    """Create M15 bars with sequential closes for testing change_pct_last10."""
    bars = []
    base = 1800.0
    for i in range(count):
        close = base + (i * 0.5)  # simple progression
        bars.append({"time": f"2024-01-01T{i:02d}:00", "close": close})
    return bars


def test_auth_gate_uses_constant_time_compare(monkeypatch):
    """Ensure _auth_gate uses hmac.compare_digest for constant-time token compare.

    Expects:
    - With OPERATIONAL_REQUIRE_AUTH=True and OPERATIONAL_API_TOKEN set,
      a valid token POST to /api/... passes (200/whatever endpoint returns),
      an invalid token yields 401.
    - Spy on hmac.compare_digest to confirm it's invoked.
    """
    # The middleware reads `from config import ...` at module scope, so patch
    # the names bound inside api.main (the same values config holds).
    import api.main as main
    monkeypatch.setattr(main, "OPERATIONAL_REQUIRE_AUTH", True)
    monkeypatch.setattr(main, "OPERATIONAL_API_TOKEN", "test-token-123")

    import hmac
    compare_digest_called = []
    original_compare_digest = hmac.compare_digest

    def spy_compare_digest(a, b):
        compare_digest_called.append((a, b))
        return original_compare_digest(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy_compare_digest)

    # Use the real app to avoid duplicate imports
    client = TestClient(app)

    # Pick a real POST endpoint under /api/. The Drex query endpoint returns
    # 503 when the AI provider is not configured — the gate has already passed
    # by then, which is exactly what we're asserting.
    resp_valid = client.post("/api/ict/ai/drex-query", headers={"x-api-token": "test-token-123"}, json={"symbol": "XAUUSD"})
    assert resp_valid.status_code in (200, 502, 503), f"Expected gate pass (non-401), got {resp_valid.status_code}"
    assert len(compare_digest_called) == 1, "hmac.compare_digest should have been called once"

    # Invalid token request
    compare_digest_called.clear()
    resp_invalid = client.post("/api/ict/ai/drex-query", headers={"x-api-token": "invalid-token"}, json={"symbol": "XAUUSD"})
    assert resp_invalid.status_code == 401
    assert len(compare_digest_called) == 1, "hmac.compare_digest should have been called for invalid token"


def test_drex_context_killzone_not_always_none(monkeypatch):
    """Ensure _drex_context's killzone uses real services.trade_enrichment.killzone_status.

    Monkeypatches services.trade_enrichment.killzone_status → {"current": {"name": "london"}}.
    Calls _drex_context("XAUUSD") with fake storage; assert killzone == "london".
    """
    # Fake storage setup
    store = FakeSQLiteStore()
    store.bars[("XAUUSD", "M15")] = create_fake_m15_bars("XAUUSD", count=20)

    # Monkeypatch the module-level storage used by _drex_context
    monkeypatch.setattr(main_api_module, "storage", SimpleNamespace(sql=store))

    # Monkeypatch killzone_status to return a fixed value
    monkeypatch.setattr("services.trade_enrichment.killzone_status", lambda *args, **kwargs: {"current": {"name": "london"}})

    ctx = _drex_context("XAUUSD")
    assert ctx["killzone"] == "london", f"Expected killzone 'london', got {ctx['killzone']}"


def test_drex_context_change_pct_last10_is_10_bar_window(monkeypatch):
    """Ensure change_pct_last10 reflects the last 10 bars, not the 96‑bar window.

    Fake store with 12 M15 bars; assert the root-level `change_pct_last10`
    (assembled in ict_ai_drex_query) reflects closes[-1] vs closes[-11].
    """
    # Create 12 bars: closes[i] = 1800 + i * 0.5, so closes[0] = 1800.0 and
    # closes[-11] = closes[1] = 1800.5 (11 closes back from the end).
    # change_pct_last10 = ((closes[-1] / closes[-11]) - 1) * 100
    #                   = ((1805.5 / 1800.5) - 1) * 100 ≈ 0.2777% → rounds to 0.28
    close0 = 1800.0
    close_last = 1805.5
    close_minus_11 = close0 + 1 * 0.5  # closes[-11] with 12 bars = closes[1]
    expected_pct = round((close_last / close_minus_11 - 1) * 100, 2)

    store = FakeSQLiteStore()
    bars = []
    for i in range(12):
        c = close0 + i * 0.5
        bars.append({"time": f"2024-01-01T{i:02d}:00", "close": c})
    store.bars[("XAUUSD", "M15")] = bars

    monkeypatch.setattr(main_api_module, "storage", SimpleNamespace(sql=store))

    # Call the endpoint that assembles the context
    from fastapi.testclient import TestClient
    client = TestClient(app)

    # We need to mock drex_adapter.is_configured() to return True
    monkeypatch.setattr(drex_adapter, "is_configured", lambda: True)

    # Also need to mock drex_adapter.query_asset to capture the context passed to it
    captured_context = None

    def mock_query_asset(symbol, context):
        nonlocal captured_context
        captured_context = context
        return {"status": "ok", "verdict": "aguardar"}

    monkeypatch.setattr(drex_adapter, "query_asset", mock_query_asset)

    resp = client.post("/api/ict/ai/drex-query", json={"symbol": "XAUUSD"})
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
    assert captured_context is not None, "Context should have been passed to query_asset"
    actual_pct = captured_context.get("change_pct_last10")
    # Use pytest.approx for floating point tolerance
    import math
    assert actual_pct is not None, "change_pct_last10 should be computed"
    assert math.isclose(actual_pct, expected_pct, rel_tol=1e-3), f"Expected change_pct_last10 ≈ {expected_pct}, got {actual_pct}"

    # Additionally, ensure the original 96‑bar change_pct (used by scan_symbol) is unchanged
    # scan_symbol expects ctx["timeframes"]["m15"]["change_pct"] (96‑bar window) unchanged
    m15_tf = captured_context.get("timeframes", {}).get("m15", {})
    assert m15_tf.get("change_pct") is not None, "96‑bar change_pct should still be present"
    # The internal helper key must not leak to the adapter.
    assert "_m15_closes_source" not in captured_context
    computed_pct_96 = m15_tf.get("change_pct")
    assert computed_pct_96 is not None