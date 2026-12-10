"""External contract failures stay explicit and agree across consumers."""
import json
from datetime import datetime, timedelta, timezone

import pytest

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def _write(directory, **changes):
    payload = {"schema_version": 1, "contract": "context", "status": "live",
               "generated_at": NOW.isoformat(), "scores": [
                   {"symbol": "XAUUSD", "quality": "live", "score": 4}],
               "high_impact_events": [], "quality_summary": {"live": 1, "fixture": 0, "total": 1},
               "warnings": []}
    payload.update(changes)
    (directory / "context.v1.json").write_text(json.dumps(payload), encoding="utf-8")
    return payload


def test_missing_invalid_schema_bad_timestamp_and_stale_have_distinct_reasons(tmp_path):
    from services.context.shared_contract import context_status
    assert context_status(tmp_path, 60, now=NOW)["reason"] == "missing"
    (tmp_path / "context.v1.json").write_text("{", encoding="utf-8")
    assert context_status(tmp_path, 60, now=NOW)["reason"] == "invalid_json"
    cases = [({"schema_version": 2}, "invalid_schema"),
             ({"contract": "market-context/v1"}, "invalid_schema"),
             ({"generated_at": "bad"}, "invalid_timestamp"),
             ({"generated_at": (NOW - timedelta(seconds=61)).isoformat()}, "stale"),
             ({"generated_at": (NOW + timedelta(seconds=1)).isoformat()}, "future_timestamp"),
             ({"scores": [None]}, "invalid_schema")]
    for changes, reason in cases:
        _write(tmp_path, **changes)
        state = context_status(tmp_path, 60, now=NOW)
        assert state["reason"] == reason and state["usable"] is False
    _write(tmp_path, generated_at="2026-12-01T11:59:00")
    state = context_status(tmp_path, 60, now=NOW)
    assert state["usable"] is True and state["age_seconds"] == 60


def test_market_context_fixture_is_never_runtime_fallback(tmp_path):
    from services.context.shared_contract import context_status
    (tmp_path / "market_context.v1.json").write_text('{"status":"live"}', encoding="utf-8")
    result = context_status(tmp_path, 60, now=NOW)
    assert result["reason"] == "missing" and result["payload"] is None


@pytest.mark.parametrize("status,quality,age,want,usable", [
    ("live", "live", 0, "live", True), ("live", "fixture", 0, "fixture", False),
    ("degraded", "live", 0, "degraded", False), ("live", "live", 100, "stale", False),
    ("live", "live", -100, "unavailable", False), ("mixed", "live", 0, "mixed", True),
])
def test_api_and_worker_agree_on_context_state(tmp_path, monkeypatch, status, quality, age, want, usable):
    import api.main as main
    from services.ict.alert_worker import ContractReader
    _write(tmp_path, status=status, generated_at=(datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat(),
           scores=[{"symbol": "XAUUSD", "quality": quality, "score": 4}])
    monkeypatch.setattr(main, "SHARED_CONTRACTS_DIR", tmp_path)
    monkeypatch.setattr(main, "SHARED_CONTEXT_MAX_AGE_SECONDS", 60)
    api = main._context_payload()
    worker = ContractReader(tmp_path, 60).context()
    assert api["status"] == worker["status"] == want
    assert api["usable"] is worker["usable"] is usable
    assert api["reason"] == worker["reason"]
    if not usable:
        assert api["items"] == [] and worker["scores"] == {} and worker["events"] == []


def test_degraded_producer_is_not_reported_live(tmp_path):
    from services.context.shared_contract import context_status
    _write(tmp_path, status="degraded")
    result = context_status(tmp_path, 60, now=NOW)
    assert result["status"] == "degraded" and result["usable"] is False
    assert result["reason"] == "producer_degraded"


def test_unavailable_context_does_not_block_v2_or_drex(tmp_path, monkeypatch):
    from services.context.shared_contract import context_status
    from services.ict import review_payload
    from services.ict.ai_reviewer import AiReviewer
    from services.ai import drex_adapter
    from tests.test_review_payload_v3 import _idea
    state = context_status(tmp_path, 60, now=NOW)
    idea = _idea()
    v2 = review_payload.build_payload(idea, shared_context=state)
    assert "input_contract" not in v2 and "external_context" not in v2
    v3 = review_payload.build_payload(idea, include_context=True, shared_context=state)
    assert v3["context"]["schema"] == "market-context/v1"  # measured data is independent
    assert "external_context" not in v3
    _write(tmp_path)
    fresh = context_status(tmp_path, 60, now=NOW)
    assert review_payload.build_payload(idea, include_context=True, shared_context=fresh)["external_context"]["contract"] == "context"
    from services.storage.sqlite_store import get_store
    from services.ai import settings
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    monkeypatch.setattr(drex_adapter, "review_idea", lambda *args, **kwargs: {"status": "valid", "verdict": "aguardar"})
    reviewer = AiReviewer(store=get_store())
    try:
        assert reviewer.review_idea(idea, model="drex-max-finance")["status"] == "valid"
    finally:
        reviewer.shutdown()
