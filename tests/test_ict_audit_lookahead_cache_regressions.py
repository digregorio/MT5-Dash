"""Non-vacuous lookahead and reviewer cache regressions, offline with real SQLite."""
from datetime import datetime, timedelta, timezone

import pytest

import config
from services.ai import settings
from services.ict import analysis
from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import SQLiteStore
from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea


@pytest.mark.parametrize("mode", ["future_only", "disjoint", "no_id"])
def test_lookahead_requires_identifiable_common_setups(mode):
    bars = [{"time": i} for i in range(5)]

    def extract(window, as_of):
        future = len(window) > as_of + 1
        if mode == "future_only":
            return [{"setup_id": "future", "features": {"x": 1}}] if future else []
        if mode == "disjoint":
            return [{"setup_id": "future" if future else "past", "features": {"x": 1}}]
        return [{"features": {"x": 1}}]

    report = analysis.lookahead_report(bars, extract, min_bars=2)
    assert report["compared"] == 0
    assert report["ok"] is False and report["reason"] == "insufficient_data"


def test_lookahead_counts_real_comparisons_and_keeps_cap_drops_separate():
    def extract(window, as_of):
        rows = [{"setup_id": "common", "features": {"x": 1}}]
        if len(window) > as_of + 1:
            rows.append({"setup_id": "cap", "features": {"x": 1}})
        return rows

    def uncapped(window, as_of):
        return [{"setup_id": sid, "features": {"x": 1}} for sid in ("common", "cap")]

    report = analysis.lookahead_report([{"time": i} for i in range(5)], extract,
                                       min_bars=2, uncapped_extract=uncapped)
    assert report["ok"] is True
    assert report["compared"] == 3 and report["dropped_by_cap"] == 3


@pytest.fixture()
def offline_reviewer(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_ENABLED", True)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 50)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["audit-a", "audit-b"])
    monkeypatch.setattr(settings, "api_key", lambda: "offline-test")
    monkeypatch.setattr(settings, "provider_for", lambda arm: ("offline-test", "https://offline.invalid"))
    monkeypatch.setattr(settings, "fallback_model_for", lambda arm: "")
    store = SQLiteStore(tmp_path / "review.sqlite")
    return AiReviewer(store=store, client=FakeClient([VALID_REPLY] * 20)), store


def test_v3_cached_front_page_does_not_starve_sixth_idea(offline_reviewer, monkeypatch):
    monkeypatch.setattr(config, "ICT_REVIEW_PROMPT_VERSION", "v3")
    reviewer, store = offline_reviewer
    ideas = [make_idea(idea_id=f"id-{i}") for i in range(6)]
    store.upsert_ideas(ideas)
    # Seed reviews through the real prompt/payload/validation/storage path.
    for idea in ideas[:5]:
        for arm in reviewer.models():
            assert reviewer.review_idea(idea, model=arm)["status"] == "valid"
    before = store.ai_review_counts()["total"]
    assert [i["idea_id"] for i in reviewer.candidates(limit=5)] == ["id-5"]
    assert reviewer.run_cycle(limit=5) == 2
    assert store.ai_review_counts()["total"] == before + 2
    assert reviewer.run_cycle(limit=5) == 0
    assert len(reviewer.client.calls) == 12


def test_cycle_counts_only_new_valid_reviews_when_other_arm_hits_cache(offline_reviewer, monkeypatch):
    monkeypatch.setattr(config, "ICT_REVIEW_PROMPT_VERSION", "v2")
    reviewer, store = offline_reviewer
    idea = make_idea()
    store.upsert_ideas([idea])
    assert reviewer.review_idea(idea, model="audit-a")["status"] == "valid"
    before = store.ai_review_counts()["total"]
    assert reviewer.run_cycle(limit=1) == 1
    assert store.ai_review_counts()["total"] == before + 1
    assert len(reviewer.client.calls) == 2


@pytest.mark.parametrize("status", ["invalid", "error:timeout", "error:http_503"])
@pytest.mark.parametrize("offset", ["+00:00", "+02:00", "-03:00"])
def test_old_aware_cache_errors_expire(status, offset):
    cached = {"status": status, "prompt_version": "ict-review-v3",
              "created_at": f"2020-01-01T00:00:00{offset}"}
    assert AiReviewer.cache_decision(cached, "ict-review-v3") is None


def test_recent_aware_error_and_valid_history_remain_cached():
    cached = {"status": "error:timeout", "prompt_version": "ict-review-v3",
              "created_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}
    assert AiReviewer.cache_decision(cached, "ict-review-v3") == cached
    cached.update(status="valid", created_at="2020-01-01T00:00:00+00:00")
    assert AiReviewer.cache_decision(cached, "ict-review-v3") == cached
