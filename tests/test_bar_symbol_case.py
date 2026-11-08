"""Bars must be found regardless of broker-symbol case (SpotBrent vs SPOTBRENT)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


def _bars(n=260, start=2000.0):
    from datetime import datetime, timedelta
    t0 = datetime(2026, 11, 1, 0, 0)
    price = start
    rows = []
    for i in range(n):
        o = price
        c = price + 0.5
        rows.append({"time": (t0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                     "open": o, "high": max(o, c) + 0.2, "low": min(o, c) - 0.2, "close": c})
        price = c
    return rows


@pytest.fixture()
def store(tmp_path):
    return SQLiteStore(tmp_path / "ops.sqlite")


def test_list_bars_resolves_case_mismatch(store):
    """Cache stores the broker case ('SpotBrent'); canonical callers ('SPOTBRENT') still find it."""
    store.upsert_bars("SpotBrent", "M15", _bars(260), keep=0)
    assert len(store.list_bars("SPOTBRENT", "M15", limit=500)) == 260
    assert len(store.list_bars("SpotBrent", "M15", limit=500)) == 260
    assert store.list_bars("NOPE", "M15") == []
    # the case-insensitive fallback must be index-backed, not a table scan
    idx = [r["name"] for r in store._rows("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='ict_bars'")]
    assert "idx_ict_bars_symbol_upper" in idx


def test_dst_evaluate_finds_canonical_uppercase_symbol(store, monkeypatch):
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    client = TestClient(main.app)
    store.upsert_bars("SpotBrent", "M15", _bars(420), keep=0)
    body = client.get("/api/dema-supertrend/evaluate?symbol=SPOTBRENT&timeframe=M15").json()
    assert body.get("ready") is True
    body = client.get("/api/dema-supertrend/backtest?symbol=SPOTBRENT&timeframe=M15").json()
    assert "stats" in body
