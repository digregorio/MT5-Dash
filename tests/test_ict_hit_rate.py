"""Hit-rate contract: amostra mínima n=20."""
from __future__ import annotations

from pathlib import Path

from services.storage.sqlite_store import SQLiteStore


def _fake_zone(canonical: str, bottom: float, top: float, bias: str = "bullish", time: str = "2026-01-01T00:00:00") -> dict:
    from services.ict.engine import zone_id

    zid = zone_id("X", "M15", "OB", time, top, bottom)
    return {
        "zone_id": zid, "symbol": canonical, "canonical_symbol": canonical, "timeframe": "M15",
        "kind": "OB", "bias": bias, "top": top, "bottom": bottom, "ce": (top + bottom) / 2,
        "status": "active", "score": 70, "time": time, "created_bar_time": time,
    }


def test_hit_rate_sample_warning(tmp_path, monkeypatch):
    # Patch storage used by api.main.ict_hit_rate via services.data_storage.DataStorage
    store = SQLiteStore(tmp_path / "ops.sqlite")
    # Seed zones: one zone at 100-101
    store.upsert_zones([_fake_zone("EURUSD", 100.0, 101.0, "bullish")])

    # Import api after store setup; monkeypatch its storage.sql and load_historical_trades
    import api.main as api_main

    monkeypatch.setattr(api_main.storage, "_sql", store, raising=False)
    # Trades: 5 inside zone, 2 outside, n < 20 -> sample_warning True
    trades = [
        {"canonical_symbol": "EURUSD", "entry_price": 100.5, "entry_time": "2026-01-02T00:00:00", "direction": "buy", "outcome": "WIN"},
        {"canonical_symbol": "EURUSD", "entry_price": 100.6, "entry_time": "2026-01-02T01:00:00", "direction": "buy", "outcome": "LOSS"},
        {"canonical_symbol": "EURUSD", "entry_price": 100.5, "entry_time": "2026-01-03T00:00:00", "direction": "sell", "outcome": "WIN"},
        {"canonical_symbol": "EURUSD", "entry_price": 102.0, "entry_time": "2026-01-02T00:00:00", "direction": "buy", "outcome": "WIN"},
        {"canonical_symbol": "EURUSD", "entry_price": 99.0, "entry_time": "2026-01-02T00:00:00", "direction": "buy", "outcome": "LOSS"},
    ]
    monkeypatch.setattr(api_main.storage, "load_historical_trades", lambda: trades)

    result = api_main.ict_hit_rate()
    assert result["trades_considered"] == 5
    assert result["entries_in_zone"] == 3
    assert result["sample_warning"] is True
    assert result["min_n"] == 20

    # Now with n>=20 in both buckets, warning clears — need >=20 inside AND outside
    many = (
        [{"canonical_symbol": "EURUSD", "entry_price": 100.5, "entry_time": "2026-01-02T00:00:00", "direction": "buy", "outcome": "WIN"}] * 20
        + [{"canonical_symbol": "EURUSD", "entry_price": 102.0, "entry_time": "2026-01-02T00:00:00", "direction": "buy", "outcome": "WIN"}] * 20
    )
    monkeypatch.setattr(api_main.storage, "load_historical_trades", lambda: many)
    result2 = api_main.ict_hit_rate()
    assert result2["sample_warning"] is False
