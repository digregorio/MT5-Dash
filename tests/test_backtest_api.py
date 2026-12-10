"""F1 API: generic backtest routes + DST alias compatibility."""
from __future__ import annotations

import random
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


def _bars(n=600, seed=7):
    rng = random.Random(seed)
    bars = []
    price = 100.0
    for i in range(n):
        price += rng.uniform(-2, 2)
        bars.append({"time": f"2026-01-01T{i:04d}", "open": price - 0.5,
                     "high": price + 2, "low": price - 2, "close": price})
    return bars


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    monkeypatch.setattr(main, "_dst_bars", lambda symbol, timeframe, limit: _bars())
    return TestClient(main.app), store


def test_post_run_dst_persists_and_get_returns_it(client):
    api, store = client
    resp = api.post("/api/backtest/run", json={
        "strategy": "dst", "symbol": "EURUSD", "timeframe": "M15", "bars": 300,
        "params": {}, "costs": {"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "succeeded"
    assert body["run_id"]
    assert body["native_stats"] and body["canonical_stats"]
    got = api.get(f"/api/backtest/{body['run_id']}")
    assert got.status_code == 200
    assert got.json()["run_id"] == body["run_id"]
    assert got.json()["bars"]


def test_post_run_kst_and_list_filters_and_pagination(client):
    api, store = client
    for i in range(3):
        r = api.post("/api/backtest/run", json={
            "strategy": "kst", "symbol": "EURUSD", "timeframe": "M15", "bars": 300,
            "costs": {"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
        })
        assert r.status_code == 200, r.text
    listed = api.get("/api/backtest/runs", params={"strategy": "KST", "symbol": "EURUSD",
                                                   "timeframe": "M15", "limit": 2, "offset": 0})
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 3
    assert len(data["items"]) == 2
    page2 = api.get("/api/backtest/runs", params={"strategy": "KST", "limit": 2, "offset": 2})
    assert len(page2.json()["items"]) == 1
    assert api.get("/api/backtest/runs", params={"symbol": "XAUUSD"}).json()["items"] == []


def test_bars_limit_5000_is_enforced(client):
    api, _ = client
    resp = api.post("/api/backtest/run", json={
        "strategy": "dst", "symbol": "EURUSD", "timeframe": "M15", "bars": 5001,
        "costs": {"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    })
    assert resp.status_code == 422


def test_error_becomes_persisted_failed_run_not_500(client, monkeypatch):
    api, store = client
    def boom(*a, **k):
        raise RuntimeError("engine exploded")
    monkeypatch.setattr(main.backtest_adapters, "run_dst_backtest", boom)
    resp = api.post("/api/backtest/run", json={
        "strategy": "dst", "symbol": "EURUSD", "timeframe": "M15", "bars": 100,
        "costs": {"spread": 0, "commission": 0, "swap": 0, "slippage": 0},
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error"]["code"] == "BACKTEST_ERROR"
    persisted = store.get_backtest_run(body["run_id"])
    assert persisted["status"] == "failed"


def test_dst_alias_keeps_stats_trades_and_run_id(client):
    api, store = client
    resp = api.get("/api/dema-supertrend/backtest", params={"symbol": "EURUSD", "timeframe": "M15", "bars": 300})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["run_id"] and body["stats"] and "trades" in body
    assert store.get_backtest_run(body["run_id"])
    assert body["stats"]["total_r"] == store.get_backtest_run(body["run_id"])["native_stats"]["total_r"]


def test_api_import_does_not_load_mt5():
    import subprocess
    import sys
    code = ("import sys; import api.main; "
            "assert 'MetaTrader5' not in sys.modules, 'API imported MT5'; print('ok')")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"