"""API tests for the clear P&L periods strip and the AI insights endpoint."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


def _trade(exit_dt: datetime, net: float, outcome: str, position_id: str) -> dict:
    return {
        "trade_id": f"acc:position:{position_id}", "position_id": position_id,
        "account": {"account_key": "demo:1:server", "broker": "demo", "login": 1, "currency": "USD"},
        "broker_symbol": "EURUSD.r", "canonical_symbol": "EURUSD", "direction": "buy",
        "entry_time": (exit_dt - timedelta(hours=2)).isoformat(timespec="seconds"),
        "exit_time": exit_dt.isoformat(timespec="seconds"),
        "net_profit": net, "outcome": outcome, "volume": 1.0,
        "entry_session": "new_york", "entry_price": 1.1, "exit_price": 1.1,
    }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    kv: dict = {}

    def make_storage():
        return SimpleNamespace(
            sql=store,
            load_historical_trades=lambda: [],
            load_trade_journal=lambda: {},
            load_history_sync_metadata=lambda: {},
            get_value=lambda key, default=None: kv.get(key, default),
            set_value=lambda key, value: kv.update({key: value}),
        )

    monkeypatch.setattr(main, "storage", make_storage())
    yield TestClient(main.app), kv, make_storage


def test_periods_bucket_by_calendar_boundaries(client):
    api_client, _, _ = client
    # Noon anchor: "today - 1h" must stay inside today even when the suite runs
    # within the first hour after local midnight (00:00-01:00).
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    rows = [
        _trade(today - timedelta(hours=1), 50.0, "WIN", "p1"),                     # today
        _trade(today - timedelta(days=1), -30.0, "LOSS", "p2"),                    # yesterday
        _trade(today - timedelta(days=today.weekday() + 1), 20.0, "WIN", "p3"),    # before this week
    ]
    monkeypatch_rows(rows, api_client)
    body = api_client.get("/api/trade-analytics/periods").json()
    assert body["today"]["net_profit"] == 50.0 and body["today"]["trades"] == 1
    # win_rate contract matches the analytics service: percent units (x100)
    assert body["today"]["win_rate"] == 100.0
    # Week contains today's trade only (yesterday is before Monday's start when today is Monday;
    # otherwise yesterday belongs to the same week) — both cases must be internally consistent.
    assert body["week"]["trades"] >= 1
    # A calendar week can cross the month or year boundary (e.g. Dec 1).
    fixture_dates = [today, today - timedelta(days=1), today - timedelta(days=today.weekday() + 1)]
    assert body["week"]["trades"] == (2 if today.weekday() else 1)
    assert body["month"]["trades"] == sum(d.year == today.year and d.month == today.month for d in fixture_dates)
    assert body["year"]["trades"] == sum(d.year == today.year for d in fixture_dates)


def monkeypatch_rows(rows, api_client):
    # main.storage was replaced by the fixture: patch load_historical_trades in place.
    import api.main as m
    m.storage.load_historical_trades = lambda: list(rows)


def test_periods_empty_history(client):
    api_client, _, _ = client
    body = api_client.get("/api/trade-analytics/periods").json()
    assert body["today"] == {"net_profit": 0, "trades": 0, "win_rate": None}


def test_ai_insights_requires_trades(client):
    api_client, _, _ = client
    resp = api_client.post("/api/trade-analytics/ai-insights?days=30")
    assert resp.status_code == 404


def test_ai_insights_returns_structured_analysis(client, monkeypatch):
    api_client, kv, _ = client
    today = datetime.now()
    monkeypatch_rows([
        _trade(today - timedelta(hours=2), 120.0, "WIN", "p1"),
        _trade(today - timedelta(days=3), -40.0, "LOSS", "p2"),
    ], api_client)

    import services.ai.vyce_client as vyce
    reply = json.dumps({
        "overview": "Período positivo com 2 trades.",
        "highlights": [{"title": "Payoff", "detail": "Ganho médio 3x a perda."}],
        "patterns_win": ["Nova York com win rate alto."],
        "patterns_loss": ["Perdas concentradas em sexta."],
        "risks": ["Amostra pequena (n=2): não é evidência estatística."],
        "actions": ["Reduzir risco nas sextas."],
    })
    monkeypatch.setattr(vyce, "chat", lambda messages, **kwargs: {
        "content": reply, "usage": {"total_tokens": 10}, "latency_ms": 5})

    body = api_client.post("/api/trade-analytics/ai-insights?days=30").json()
    assert body["insights"]["overview"].startswith("Período")
    assert body["period"]["trades"] == 2
    assert body["days"] == 30

    # Cached second call does not hit the model again (kv state survives in the fixture).
    calls = {"n": 0}

    def counting(*a, **k):
        calls["n"] += 1
        return {"content": reply, "usage": {}, "latency_ms": 1}

    monkeypatch.setattr(vyce, "chat", counting)
    body2 = api_client.post("/api/trade-analytics/ai-insights?days=30").json()
    assert body2.get("cached") is True and calls["n"] == 0
