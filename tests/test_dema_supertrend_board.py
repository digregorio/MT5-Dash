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


def test_board_shows_open_trades_missing_from_snapshot(client):
    api, store = client
    # Snapshot has EURUSD, but an open BTCUSD trade exists with no snapshot record
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"EURUSD": _sig(True)}})
    trade = {"id": 1, "symbol": "BTCUSD", "timeframe": "M15", "direction": "long",
             "entry_time": "2026-11-07T12:00:00", "entry_price": 100.0, "stop": 95.0,
             "exit_time": None, "exit_price": None, "exit_reason": None, "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [trade], "open": {"BTCUSD|M15": trade},
                                         "last_bar": {}, "seq": 1})
    body = api.get("/api/dema-supertrend/board").json()
    syms = {s["symbol"]: s for s in body["symbols"]}
    assert "BTCUSD" in syms, "open-trade symbol must appear even without a snapshot record"
    assert syms["BTCUSD"]["open_trade"]["direction"] == "long"


# ------------------------------------------------- profit_factor=inf (500 fix)
def test_bt_stats_as_dict_is_json_safe_on_infinite_profit_factor():
    """All-wins backtests produce profit_factor=inf; FastAPI cannot JSON-encode
    infinity (USDJPY 500 'Falha na API'). as_dict must hand back None instead."""
    import json
    from services.dema_supertrend_indicators import BtStats
    out = BtStats(trades=2, wins=2, profit_factor=float("inf")).as_dict()
    assert out["profit_factor"] is None
    json.dumps(out)  # must not raise


def test_backtest_route_survives_infinite_profit_factor(client, monkeypatch):
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(260), keep=0)

    def all_wins(rows, **kw):
        return {"symbol": kw.get("symbol", "XAUUSD"), "bars": len(rows),
                "config": {}, "stats": {"trades": 2, "wins": 2, "losses": 0,
                                        "profit_factor": float("inf"), "total_r": 3.0},
                "trades": []}

    monkeypatch.setattr(main.dst_ind, "run_backtest", all_wins)
    body = api.get("/api/dema-supertrend/backtest?symbol=XAUUSD&timeframe=M15&bars=1500").json()
    assert body["stats"]["profit_factor"] is None


def test_board_tolerates_corrupt_snapshot_record(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"GOOD": _sig(True), "BAD": "oops"}})
    body = api.get("/api/dema-supertrend/board").json()
    syms = {s["symbol"] for s in body["symbols"]}
    assert "GOOD" in syms and "BAD" not in syms


# ------------------------------------------------- risk gate integration (review fixes)
class KvStore:
    """Minimal kv + bars store for worker-level tests."""

    def __init__(self):
        self.data = {}
        self.limits = []

    def get_value(self, key, default=None):
        return self.data.get(key, default)

    def set_value(self, key, value):
        self.data[key] = value

    def list_bars(self, symbol, tf, limit=400):
        self.limits.append(limit)
        return [{"time": "2026-11-06T10:00:00", "close": 1.0}] * limit


def _gate_worker(store, notified, alerted):
    from services.ict.alert_worker import IctAlertWorker
    w = object.__new__(IctAlertWorker)
    w.store = store
    w._last_dst_check = 0.0
    w.notifier = SimpleNamespace(notify=lambda *a, **k: notified.append(a))
    w._alert = lambda *a, **k: alerted.append(a)
    return w


def _armed_sig():
    return {"ready": True, "time": "2026-11-06T10:00:00", "close": 1.25, "trend": 1,
            "above_dema": True, "dema": 1.24, "supertrend_line": 1.23, "entry_armed": True,
            "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


def _run_gate(monkeypatch, answers=None, gate_enabled=True, raiser=None, api_key="sk-test"):
    """Run one _dema_supertrend_alerts cycle with the gate; return (notified, gate_calls)."""
    import services.ict.alert_worker as aw
    import services.dema_supertrend_indicators as dst_ind
    import services.ai.drex_adapter as drex_adapter

    monkeypatch.setattr(drex_adapter.settings, "api_key_4", lambda: api_key)

    monkeypatch.setattr(aw.config, "DST_ALERT_SYMBOLS", ["XAUUSD"])
    monkeypatch.setattr(aw.config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE", gate_enabled)
    monkeypatch.setattr(dst_ind, "latest_signal", lambda bars: _armed_sig())
    gate_calls = []

    def fake_systemone(state, questions, api_key, timeout=None):
        gate_calls.append({"state": state, "api_key": api_key, "timeout": timeout})
        if raiser:
            raise raiser
        return {"answers": answers or {}}

    monkeypatch.setattr(drex_adapter, "_systemone", fake_systemone)
    store = KvStore()
    notified, alerted = [], []
    w = _gate_worker(store, notified, alerted)
    w._dema_supertrend_alerts()
    return notified, gate_calls, store


def test_worker_reads_the_configured_window(monkeypatch):
    _, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert store.limits == [1000]


def test_symbol_below_min_bars_is_skipped_without_alert_or_trade(monkeypatch):
    import config
    monkeypatch.setattr(config, "DST_BARS", 699)          # KvStore devolve `limit` barras
    notified, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert notified == []
    assert (store.get_value("dst_trades_state") or {}).get("trades", []) == []


def test_risk_gate_blocks_dst_alert(monkeypatch):
    answers = {"news_risk": {"type": "score", "score": 0.9}}
    notified, gate_calls, _ = _run_gate(monkeypatch, answers=answers)
    assert gate_calls, "gate must be consulted"
    assert notified == [], "NO-GO must suppress the toast"


def test_risk_gate_allows_dst_alert(monkeypatch):
    answers = {"news_risk": {"type": "score", "score": 0.1},
               "regime": {"type": "choice", "choice": "tendencia"}}
    notified, gate_calls, _ = _run_gate(monkeypatch, answers=answers)
    assert len(notified) == 1


def test_drex_failure_fails_open(monkeypatch):
    notified, gate_calls, _ = _run_gate(monkeypatch, raiser=RuntimeError("boom"))
    assert len(gate_calls) == 1
    assert len(notified) == 1, "Drex failure must not lose the signal"


def test_drex_risk_gate_disabled_bypasses(monkeypatch):
    notified, gate_calls, _ = _run_gate(monkeypatch, gate_enabled=False)
    assert gate_calls == []
    assert len(notified) == 1


def test_risk_gate_skips_call_without_key(monkeypatch):
    """No provider key configured: gate must not call Drex at all (fail-open)."""
    notified, gate_calls, _ = _run_gate(monkeypatch, api_key="")
    assert gate_calls == []
    assert len(notified) == 1


def test_risk_gate_uses_provider4_key(monkeypatch):
    _, gate_calls, _ = _run_gate(monkeypatch, api_key="sk-provider4")
    assert gate_calls and gate_calls[0]["api_key"] == "sk-provider4"


def test_risk_gate_uses_short_timeout(monkeypatch):
    """The gate runs inside the worker's hot loop: it must not wait 60s."""
    _, gate_calls, _ = _run_gate(monkeypatch)
    assert gate_calls and gate_calls[0]["timeout"] == 15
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
