"""Drex decision triples: SQLite table (migration v6), insert/list contract."""
from __future__ import annotations

from services.storage.sqlite_store import SQLiteStore


def _decision(**overrides):
    payload = {
        "symbol": "XAUUSD", "timeframe": "M15", "call_kind": "scan",
        "state": {"symbol": "XAUUSD", "h4_bias": "bullish"},
        "questions": {"verdict": {"type": "choice"}},
        "answers": {"verdict": {"choice": "comprar"}},
        "probabilities": {"verdict": {"comprar": 0.7, "vender": 0.2, "aguardar": 0.1}},
        "error": None, "latency_ms": 120, "request_id": "req-1",
        "as_of": "2026-11-07T12:00:00+00:00", "state_schema_version": 1,
        "model": "drex-max-finance", "idea_id": None,
        "verdict": "comprar", "conviction": "alta",
    }
    payload.update(overrides)
    return payload


def test_insert_and_list_drex_decision(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    rid = store.insert_drex_decision(_decision())
    assert rid
    rows = store.list_drex_decisions(call_kind="scan", limit=10)
    assert len(rows) == 1 and rows[0]["symbol"] == "XAUUSD" and rows[0]["id"] == rid
    assert rows[0]["probabilities"]["verdict"]["comprar"] == 0.7  # JSON round-trip
    assert rows[0]["state"]["h4_bias"] == "bullish"
    assert rows[0]["as_of"] == "2026-11-07T12:00:00+00:00"


def test_list_filters_by_call_kind_and_orders_recent_first(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(call_kind="review", request_id="r-review"))
    store.insert_drex_decision(_decision(call_kind="scan", request_id="r-scan"))
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1 and rows[0]["request_id"] == "r-review"
    # newest first without filter
    store.insert_drex_decision(_decision(request_id="r-latest"))
    all_rows = store.list_drex_decisions()
    assert len(all_rows) == 3 and all_rows[0]["request_id"] == "r-latest"


def test_failure_row_persists_without_answers(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(answers=None, probabilities=None, error="drex HTTP 503: busy"))
    rows = store.list_drex_decisions()
    assert rows[0]["error"] and rows[0]["answers"] is None and rows[0]["probabilities"] is None


def test_idea_id_round_trip(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(call_kind="review", idea_id="idea-42"))
    rows = store.list_drex_decisions(call_kind="review")
    assert rows[0]["idea_id"] == "idea-42"
