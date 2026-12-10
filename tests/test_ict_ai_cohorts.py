"""Prospective financial evidence cannot borrow legacy, stages or snapshots."""
import json
import sqlite3
import time
from datetime import datetime, timezone

import pytest

import config
from services.ict import shadow
from services.storage.sqlite_store import SQLiteStore

MINIMAX = "minimaxai/minimax-m3.1-flash"
DREX = "drex-max-finance"
COHORT = "prospective-test"


def row(i, verdict="operar", r=2, **extra):
    return {"review_id": str(i), "idea_id": str(i), "model": MINIMAX,
            "prompt_version": "ict-review-v3", "review_stage": "armada", "cohort_id": COHORT,
            "status": "valid", "verdict": verdict, "outcome": "alvo" if r > 0 else "stop",
            "result_r": r, "created_at_epoch": 100, "comparison_id": f"pair-{i}",
            "snapshot_hash": f"snapshot-{i}", "comparison_eligible": True,
            "dispatch_started_at_epoch": 99, "prospective_eligible": True, **extra}


def good_rows(model=MINIMAX, prompt="ict-review-v3"):
    return [row(i, "operar" if i < 50 else "aguardar", 2 if i < 50 else -1,
                model=model, prompt_version=prompt) for i in range(100)]


def test_duplicates_do_not_inflate_sample():
    from services.ict.ai_cohorts import select_rows
    items = [row(1), row(1, review_id="retry", created_at_epoch=101)] * 4
    selected = select_rows(items, models={MINIMAX}, cohort_id=COHORT)
    report = shadow.shadow_report(selected)
    assert report["labelled"] == 1 and len(selected) == 1
    assert selected[0]["review_id"] == "retry"


def test_legacy_prompt_and_stage_cannot_qualify_active_cohort():
    from services.ict.ai_cohorts import select_rows
    items = [row(1), row(2, cohort_id="legacy"), row(3, review_stage="legacy"),
             row(4, prompt_version="ict-review-v1"), row(5, model="retired"),
             row(6, review_stage="alvo")]
    selected = select_rows(items, models={MINIMAX}, cohort_id=COHORT)
    report = shadow.shadow_report(selected)
    assert {(g["model"], g["prompt_version"], g["review_stage"], g["cohort_id"])
            for g in report["groups"]} == {(MINIMAX, "ict-review-v3", "armada", COHORT)}
    assert report["labelled"] == 1
    # Two individually insufficient stages must not combine to promote.
    split = good_rows()[:50] + [dict(r, review_stage="na_zona") for r in good_rows()[50:]]
    assert shadow.shadow_report(split)["gate_ready"] is False


@pytest.mark.parametrize("change", [
    {"comparison_id": None}, {"comparison_id": "other"}, {"snapshot_hash": "other"},
    {"comparison_eligible": False}, {"review_stage": "na_zona"}, {"cohort_id": "legacy"},
    {"review_stage": "alvo"},
])
def test_resolved_or_mismatched_snapshots_cannot_form_pair(change):
    a, b = row(1, prompt_version="ict-review-v2"), row(1, **change)
    assert shadow.paired_v2v3([a, b])["pairs"] == 0


def test_drex_pairing_is_not_applicable_but_financial_gate_still_applies():
    report = shadow.shadow_report(good_rows(DREX, "drex-ict-battery-v1"))
    decision = shadow.promotion_decision(report, shadow.paired_v2v3([]), paired_models=set())
    assert decision["ready_for_human_approval"] is True
    assert decision["pairing"] == "not_applicable"
    losing = shadow.shadow_report([dict(r, result_r=-1, outcome="stop")
                                    for r in good_rows(DREX, "drex-ict-battery-v1")])
    assert shadow.promotion_decision(losing, {}, paired_models=set())["ready_for_human_approval"] is False


def test_minimax_without_pairs_cannot_promote_v3():
    decision = shadow.promotion_decision(shadow.shadow_report(good_rows()), {}, paired_models={MINIMAX})
    assert decision["ready_for_human_approval"] is False
    assert any("paread" in reason for reason in decision["reasons"])


def test_no_auto_gate_even_with_sufficient_evidence(monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_GATE", False)
    a = good_rows()
    b = [dict(r, prompt_version="ict-review-v2") for r in a]
    decision = shadow.promotion_decision(shadow.shadow_report(a + b), shadow.paired_v2v3(a + b),
                                         paired_models={MINIMAX})
    assert decision["ready_for_human_approval"] is True
    assert decision["requires_human"] is True and decision["auto_gate"] is False
    assert config.ICT_AI_GATE is False


def test_migration_preserves_display_time_and_marks_legacy(tmp_path):
    from services.storage.sqlite_store import _MIGRATIONS
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as conn:
        for version, script in _MIGRATIONS.items():
            if version >= 14:
                continue
            conn.executescript(script)
            conn.execute("INSERT OR REPLACE INTO schema_migrations VALUES (?,?)", (version, "now"))
        conn.execute("INSERT INTO ict_ai_reviews (review_id,idea_id,input_hash,status,created_at,prompt_version,model) VALUES (?,?,?,?,?,?,?)",
                     ("old", "idea", "hash", "valid", "2026-11-30T12:34:56", "ict-review-v2", MINIMAX))
        conn.commit()
    store = SQLiteStore(path)
    legacy = store.latest_ai_reviews()[0]
    assert legacy["created_at"] == "2026-11-30T12:34:56"
    assert legacy["created_at_epoch"] == datetime(2026, 11, 30, 12, 34, 56).timestamp()
    assert (legacy["cohort_id"], legacy["review_stage"], legacy["comparison_id"]) == ("legacy", "legacy", None)


def test_training_filters_before_limit_and_cohorts_do_not_overwrite(tmp_path):
    store = SQLiteStore(tmp_path / "cohorts.sqlite")
    base = {"idea_id": "i", "input_hash": "same", "model": MINIMAX, "status": "valid",
            "prompt_version": "ict-review-v2", "review_stage": "armada",
            "created_at": "2026-11-30T12:00:00+00:00"}
    store.insert_ai_review({**base, "cohort_id": COHORT})
    store.insert_ai_review({**base, "cohort_id": "older"})
    store.insert_ai_review({**base, "idea_id": "newer-other-arm", "model": DREX, "cohort_id": COHORT,
                            "created_at": "2026-12-01T12:00:00+00:00"})
    rows = store.ai_reviews_for_training(limit=1, models={MINIMAX}, cohort_id=COHORT, since_epoch=0)
    assert len(rows) == 1 and rows[0]["idea_id"] == "i"
    assert rows[0]["created_at_epoch"] == 1796040000
    assert len(store.ai_reviews_for_training(limit=None)) == 3
    assert store.ai_reviews_for_training(models=set()) == []


def test_collector_uses_frozen_snapshot_and_actual_drex_version(tmp_path, monkeypatch):
    from services.ai import drex_adapter, settings
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea
    from tests.test_shared_context_contract import _write
    from datetime import timedelta
    store = SQLiteStore(tmp_path / "reviews.sqlite")
    idea = make_idea()
    store.upsert_ideas([idea])
    _write(tmp_path, generated_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path)
    monkeypatch.setattr(config, "ICT_AI_COHORT_ID", COHORT, raising=False)
    monkeypatch.setattr(config, "ICT_AI_PAIRED_PROMPTS", True, raising=False)
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    client = FakeClient([VALID_REPLY, VALID_REPLY])
    reviewer = AiReviewer(store, client=client)
    try:
        result = reviewer.review_pair(idea, model=MINIMAX)
        assert result["eligible"] is True
        rows = store.latest_ai_reviews()
        assert len(rows) == 2 and len({r["comparison_id"] for r in rows}) == 1
        assert all(r["comparison_eligible"] and r["review_stage"] == "armada" for r in rows)
        assert {r["prompt_version"] for r in rows} == {"ict-review-v2", "ict-review-v3"}
        assert len({r["snapshot_hash"] for r in rows}) == 1
        monkeypatch.setattr(drex_adapter, "review_idea", lambda *a, **kw: {"status": "valid", "verdict": "aguardar"})
        assert reviewer.review_idea(idea, model=DREX)["prompt_version"] == "drex-ict-battery-v1"
        # A resolved idea cannot be admitted to a prospective pair.
        store.upsert_ideas([dict(idea, state="alvo", outcome="alvo", result_r=2)])
        assert reviewer.review_pair(idea, model=MINIMAX)["eligible"] is False
    finally:
        reviewer.shutdown()


def test_pair_collector_rejects_disabled_or_unavailable_context(tmp_path, monkeypatch):
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, make_idea
    store = SQLiteStore(tmp_path / "disabled.sqlite")
    idea = make_idea()
    store.upsert_ideas([idea])
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path)
    reviewer = AiReviewer(store, client=FakeClient([]))
    try:
        monkeypatch.setattr(config, "ICT_AI_PAIRED_PROMPTS", False, raising=False)
        assert reviewer.review_pair(idea, model=MINIMAX)["eligible"] is False
        monkeypatch.setattr(config, "ICT_AI_PAIRED_PROMPTS", True)
        assert reviewer.review_pair(idea, model=MINIMAX)["eligible"] is False
        assert store.latest_ai_reviews() == []
    finally:
        reviewer.shutdown()


def test_resolution_during_transport_never_confirms_pair(tmp_path, monkeypatch):
    from services.ai import settings
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea
    from tests.test_shared_context_contract import _write
    from datetime import timedelta
    store = SQLiteStore(tmp_path / "resolution.sqlite")
    idea = make_idea()
    store.upsert_ideas([idea])
    _write(tmp_path, generated_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path)
    monkeypatch.setattr(config, "ICT_AI_PAIRED_PROMPTS", True)
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    client = FakeClient([VALID_REPLY, VALID_REPLY])
    chat = client.chat
    def resolving(*args, **kwargs):
        store.upsert_ideas([dict(idea, state="alvo", outcome="alvo", result_r=2)])
        return chat(*args, **kwargs)
    monkeypatch.setattr(client, "chat", resolving)
    reviewer = AiReviewer(store, client=client)
    try:
        assert reviewer.review_pair(idea, model=MINIMAX)["eligible"] is False
        assert all(not r["comparison_eligible"] for r in store.latest_ai_reviews())
    finally:
        reviewer.shutdown()


def test_prepared_review_preserves_snapshot_and_stage(tmp_path, monkeypatch):
    from services.ai import settings
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea
    store = SQLiteStore(tmp_path / "frozen.sqlite")
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    idea = make_idea()
    reviewer = AiReviewer(store, client=FakeClient([VALID_REPLY]))
    try:
        prepared = reviewer.prepare_review(idea, MINIMAX)
        idea["state"] = "alvo"
        idea["levels"]["stop"] = 999
        result = reviewer.review_idea(idea, model=MINIMAX, _prepared=prepared)
        assert result["status"] == "valid" and result["review_stage"] == "armada"
        assert store.latest_ai_reviews()[0]["review_stage"] == "armada"
    finally:
        reviewer.shutdown()


def test_weekly_report_exposes_same_active_financial_population(tmp_path, monkeypatch):
    from services.ict import reports
    from tests.test_ict_ai_reviewer import make_idea
    monkeypatch.setattr(config, "ICT_AI_COHORT_ID", COHORT)
    store = SQLiteStore(tmp_path / "report.sqlite")
    store.upsert_ideas([dict(make_idea(), idea_id="i")])
    base = {"idea_id": "i", "input_hash": "h", "model": MINIMAX, "status": "valid",
            "prompt_version": "ict-review-v2", "review_stage": "armada", "cohort_id": COHORT,
            "dispatch_started_at_epoch": time.time()}
    store.insert_ai_review(base)
    store.insert_ai_review({**base, "idea_id": "legacy", "cohort_id": "legacy"})
    report = reports.weekly_report(store)
    assert report["ai"]["financial"]["cohort_id"] == COHORT
    assert [r["idea_id"] for r in report["ai"]["financial"]["rows"]] == ["i"]


@pytest.mark.parametrize("arm", [MINIMAX, DREX])
def test_queued_ordinary_review_does_not_dispatch_after_persisted_resolution(tmp_path, monkeypatch, arm):
    """A frozen active stage cannot authorize a call after persisted resolution."""
    from services.ai import drex_adapter, settings
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea
    store = SQLiteStore(tmp_path / "queued.sqlite")
    idea = make_idea()
    store.upsert_ideas([idea])
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    client = FakeClient([VALID_REPLY])
    drex_calls = []
    def drex(*args, **kwargs):
        drex_calls.append(kwargs)
        return {"status": "valid", "verdict": "aguardar"}
    monkeypatch.setattr(drex_adapter, "review_idea", drex)
    reviewer = AiReviewer(store, client=client)
    try:
        prepared = reviewer.prepare_review(idea, arm)
        store.upsert_ideas([dict(idea, state="alvo", outcome="alvo", result_r=2,
                                 resolved_at="2026-12-01T10:54:08")])
        result = reviewer.review_idea(idea, model=arm, _prepared=prepared)
        assert result["status"] == "stale_idea"
        assert client.calls == drex_calls == []
        assert store.latest_ai_reviews() == []
        assert store.get_idea(idea["idea_id"])["result_r"] == 2
    finally:
        reviewer.shutdown()


@pytest.mark.parametrize("arm", [MINIMAX, DREX])
@pytest.mark.parametrize("resolve_at", ["transport", "persist", "after"])
def test_financial_admission_requires_verified_dispatch_and_unresolved_completion(tmp_path, monkeypatch, arm, resolve_at):
    """Resolution before persistence excludes the review, not after completion."""
    from services.ai import drex_adapter, settings
    from services.ict.ai_cohorts import select_rows
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea
    store = SQLiteStore(tmp_path / "during.sqlite")
    idea = make_idea()
    store.upsert_ideas([idea])
    monkeypatch.setattr(config, "ICT_AI_COHORT_ID", COHORT)
    monkeypatch.setattr(settings, "provider_for", lambda model: ("offline", "https://offline.invalid"))
    client = FakeClient([VALID_REPLY])
    def resolve():
        store.upsert_ideas([dict(idea, state="alvo", outcome="alvo", result_r=2,
                                 resolved_at="2026-12-01T10:54:08")])
    chat = client.chat
    def transport(*args, **kwargs):
        if resolve_at == "transport":
            resolve()
        return chat(*args, **kwargs)
    monkeypatch.setattr(client, "chat", transport)
    def drex(*args, **kwargs):
        if resolve_at == "transport":
            resolve()
        return {"status": "valid", "verdict": "aguardar"}
    monkeypatch.setattr(drex_adapter, "review_idea", drex)
    insert = store.insert_ai_review
    def persist(review):
        if resolve_at == "persist":
            resolve()
        return insert(review)
    monkeypatch.setattr(store, "insert_ai_review", persist)
    reviewer = AiReviewer(store, client=client)
    try:
        result = reviewer.review_idea(idea, model=arm)
        assert result["status"] == "valid"
        if resolve_at == "after":
            resolve()
        stored = store.latest_ai_reviews()[0]
        assert stored.get("dispatch_started_at_epoch", 0) > 0
        assert bool(stored.get("prospective_eligible")) is (resolve_at == "after")
        selected = select_rows(store.ai_reviews_for_training(limit=None), models={arm}, cohort_id=COHORT)
        assert shadow.shadow_report(selected)["labelled"] == (1 if resolve_at == "after" else 0)
        assert stored["review_stage"] == "armada"  # the frozen payload is never relabelled
    finally:
        reviewer.shutdown()


def test_unknown_dispatch_history_cannot_be_retroactively_prospective(tmp_path):
    """An active frozen stage alone must not qualify pre-evidence history."""
    from services.ict.ai_cohorts import select_rows
    from services.storage.sqlite_store import _MIGRATIONS
    path = tmp_path / "pre-evidence.sqlite"
    with sqlite3.connect(path) as connection:
        for version in range(1, 15):
            connection.executescript(_MIGRATIONS[version])
            connection.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00')", (version,))
        connection.execute("INSERT INTO ict_ai_reviews (review_id,idea_id,prompt_version,model,input_hash,status,created_at,cohort_id,review_stage,created_at_epoch) "
                           "VALUES ('old','i','ict-review-v2',?,'h','valid','2026-12-01T00:00:00',?,'armada',1796083200)", (MINIMAX, COHORT))
    store = SQLiteStore(path)
    stored = store.ai_reviews_for_training(limit=None)
    assert len(stored) == 1 and stored[0]["created_at"] == "2026-12-01T00:00:00"
    assert select_rows(stored, models={MINIMAX}, cohort_id=COHORT) == []
