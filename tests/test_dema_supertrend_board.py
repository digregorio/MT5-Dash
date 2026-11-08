"""DST board: worker snapshot helper + /board and /chart routes (isolated store)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    return TestClient(main.app), store


def _sig(symbol_ready: bool = True) -> dict:
    if not symbol_ready:
        return {"ready": False}
    return {"ready": True, "time": "2026-11-08T10:00:00", "close": 1.25, "trend": 1,
            "above_dema": True, "dema": 1.24, "supertrend_line": 1.23, "entry_armed": True,
            "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


# ------------------------------------------------- worker snapshot helper (Task 1)
def test_build_dst_board_snapshot_drops_not_ready():
    from services.ict.alert_worker import build_dst_board_snapshot
    out = build_dst_board_snapshot("M15", {
        "A": _sig(True),
        "B": _sig(False),
    })
    assert "A" in out["symbols"] and "B" not in out["symbols"]
    assert out["timeframe"] == "M15" and out["updated_at"]
    rec = out["symbols"]["A"]
    for key in ("time", "close", "trend", "above_dema", "dema", "supertrend_line",
                "entry_armed", "flipped_on_last_bar", "plan"):
        assert key in rec, key
    assert rec["entry_armed"] is True and rec["plan"]["side"] == "long"


# ------------------------------------------------- board route (Task 2)
def test_board_merges_snapshot_with_ledger(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"XAUUSD": _sig(True)}})
    body = api.get("/api/dema-supertrend/board").json()
    assert body["timeframe"] == "M15"
    assert body["updated_at"] == "u1"
    assert body["symbols"][0]["symbol"] == "XAUUSD"
    assert body["symbols"][0]["entry_armed"] is True
    assert body["symbols"][0]["open_trade"] is None
    assert "stats" in body and "recent" in body


def test_board_merges_open_trade_into_symbol(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"XAUUSD": _sig(True)}})
    trade = {"id": 1, "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
             "entry_time": "2026-11-08T10:00:00", "entry_price": 1.25, "stop": 1.23,
             "exit_time": None, "exit_price": None, "exit_reason": None, "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [trade], "open": {"XAUUSD|M15": trade},
                                         "last_bar": {}, "seq": 1})
    body = api.get("/api/dema-supertrend/board").json()
    xau = next(s for s in body["symbols"] if s["symbol"] == "XAUUSD")
    assert xau["open_trade"]["direction"] == "long"


def test_board_empty_store_is_ok(client):
    api, store = client
    body = api.get("/api/dema-supertrend/board").json()
    assert body["symbols"] == [] and body["updated_at"] is None
    assert body["stats"]["closed_trades"] == 0


# ------------------------------------------------- chart route (Task 3)
def _m5_bars(n=260, start=100.0):
    from datetime import datetime, timedelta
    rows = []
    price = start
    t0 = datetime(2026, 11, 1, 0, 0)
    for i in range(n):
        o = price
        c = price + 0.1
        rows.append({"time": (t0 + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                     "open": o, "high": max(o, c) + 0.05, "low": min(o, c) - 0.05, "close": c})
        price = c
    return rows


def test_chart_returns_bars_and_indicator_series(client):
    """DEMA(200) has a 2x warm-up: only ~400 bars make the tail value defined."""
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(420), keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=420").json()
    assert body["ready"] is True
    assert len(body["bars"]) == 420
    assert len(body["dema"]) == 420
    assert len(body["supertrend"]) == 420
    assert body["dema"][0]["value"] is None        # warm-up
    assert body["dema"][-1]["value"] is not None   # defined at the tail
    assert body["supertrend"][-1]["value"] is not None
    assert body["supertrend"][-1]["trend"] in (1, -1)


def test_chart_insufficient_bars_returns_not_ready(client):
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(50), keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=50").json()
    assert body["ready"] is False and "reason" in body
