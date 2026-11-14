"""Drex calibration (D4): Brier/ECE of logged verdict probabilities vs realized outcomes."""
from __future__ import annotations

from datetime import datetime

import pytest

from services.ai.drex_calibration import calibrate
from services.storage.sqlite_store import SQLiteStore


def _seed(store: SQLiteStore, idea_id: str, outcome: str | None):
    idea = {
        "idea_id": idea_id, "source": "live", "symbol": "XAUUSD", "canonical_symbol": "XAUUSD",
        "timeframe": "M15", "direction": "long", "state": "alvo" if outcome else "armada",
        "tracking": False, "score": 75,
    }
    if outcome:
        idea["outcome"] = outcome
        idea["result_r"] = 2.0 if outcome == "alvo" else -1.0
        idea["resolved_at"] = datetime.now().isoformat(timespec="seconds")
    store.upsert_ideas([idea])


def _decision(store: SQLiteStore, idea_id: str, p_operar: float | None, *, kind: str = "review",
              conviction: str = "media", error: str | None = None,
              created_at: str = "2026-11-07T12:00:00+00:00"):
    probabilities = None if p_operar is None else {"verdict": {"operar": p_operar, "aguardar": round(1 - p_operar, 3)}}
    store.insert_drex_decision({
        "symbol": "XAUUSD", "timeframe": "M15", "call_kind": kind, "idea_id": idea_id if kind == "review" else None,
        "state": {"as_of": "2026-11-07T12:00:00+00:00", "state_schema_version": 1},
        "questions": {"verdict": {}},
        "answers": None if p_operar is None else {"verdict": {"choice": "operar", "probabilities": {"operar": p_operar}}},
        "probabilities": probabilities, "error": error, "latency_ms": 100, "request_id": idea_id,
        "as_of": "2026-11-07T12:00:00+00:00", "state_schema_version": 1, "model": "drex-max-finance",
        "verdict": "operar", "conviction": conviction, "created_at": created_at,
    })


def test_calibration_uses_only_review_kind(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _decision(store, "i1", 0.9, kind="review")
    _decision(store, "i1", 0.9, kind="scan")   # scan/query have no idea outcome
    report = calibrate(store, min_sample=1)
    assert report["ready"] is True and report["sample"] == 1


def test_calibration_brier_matches_hand_computed(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _seed(store, "i2", "stop")
    _decision(store, "i1", 0.9)
    _decision(store, "i2", 0.2)
    report = calibrate(store, min_sample=1)
    assert report["brier"] == pytest.approx(((0.9 - 1) ** 2 + (0.2 - 0) ** 2) / 2)


def test_calibration_reports_not_ready_below_min_sample(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _decision(store, "i1", 0.9)
    report = calibrate(store, min_sample=20)
    assert report["ready"] is False and "amostra" in (report.get("reason") or "")
    # the partial sample is still reported so the UI can show progress
    assert report["sample"] == 1


def test_calibration_deduplicates_re_reviews_of_the_same_idea(tmp_path):
    """Multiple logged reviews of one idea count once (earliest valid decision wins)."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _decision(store, "i1", 0.4, created_at="2026-11-07T11:00:00+00:00")   # earlier review
    _decision(store, "i1", 0.9, created_at="2026-11-07T12:00:00+00:00")   # later re-review
    report = calibrate(store, min_sample=1)
    assert report["sample"] == 1
    assert report["brier"] == pytest.approx((0.4 - 1) ** 2)  # earliest (0.4) used


def test_calibration_uses_the_earliest_decision_per_idea(tmp_path):
    """Same idea with an older p=0.2 decision and a newer p=0.9 one: sample uses 0.2."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _decision(store, "i1", 0.2, created_at="2026-11-07T10:00:00+00:00")   # older
    _decision(store, "i1", 0.9, created_at="2026-11-07T11:00:00+00:00")   # newer
    report = calibrate(store, min_sample=1)
    assert report["sample"] == 1
    assert report["brier"] == pytest.approx((0.2 - 1) ** 2)  # earliest (0.2) used


def test_error_row_does_not_consume_the_idea(tmp_path):
    """An older error row must not block the newer valid row for the same idea."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i1", "alvo")
    _decision(store, "i1", None, error="boom", created_at="2026-11-07T10:00:00+00:00")
    _decision(store, "i1", 0.9, created_at="2026-11-07T11:00:00+00:00")
    report = calibrate(store, min_sample=1)
    assert report["sample"] == 1
    assert report["skipped_no_prob"] == 0


def test_calibration_ignores_unresolved_ideas(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    _seed(store, "i-open", None)          # ideia ainda em andamento
    _decision(store, "i-open", 0.9)
    report = calibrate(store, min_sample=1)
    assert report["ready"] is False and report["sample"] == 0
