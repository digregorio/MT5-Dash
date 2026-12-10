"""Command centre uses complete UTC windows and prospective financial samples."""
from datetime import datetime, timezone
from types import SimpleNamespace
import time

import pytest
from fastapi.testclient import TestClient

import api.main as main
import config
from services.storage.sqlite_store import SQLiteStore

LLM_FIXTURE = "fixture-llm"
DREX = "drex-max-finance"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "command.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    monkeypatch.setattr(config, "ICT_AI_MODELS", [LLM_FIXTURE, DREX])
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path)
    store.set_value("ict_ai_reviewer_status", {"state": "running", "budget": {"client_calls_today": 999},
                                               "breaker": {LLM_FIXTURE: {"open": True}, DREX: {"open": False}}})
    return TestClient(main.app), store


def review(store, *, model=LLM_FIXTURE, idea_id="i", age=0, **extra):
    epoch = time.time() - age
    return store.insert_ai_review({"idea_id": idea_id, "model": model, "input_hash": f"h-{age}-{model}",
        "status": "valid", "verdict": "operar", "prompt_version": "ict-review-v2",
        "cohort_id": config.ICT_AI_COHORT_ID, "review_stage": "armada", "snapshot_hash": "s",
        "created_at": datetime.fromtimestamp(epoch, timezone.utc).isoformat(), **extra})


def test_newest_review_hash_error_and_agreement_are_not_overwritten(setup):
    client, store = setup
    for model in (LLM_FIXTURE, DREX):
        review(store, model=model, age=100, verdict="descartar", error="old", status="error:timeout")
        review(store, model=model, age=50, verdict="descartar", snapshot_hash="old")
    review(store, age=1, verdict="operar", input_hash="newest-hash", snapshot_hash="new")
    review(store, model=DREX, age=2, verdict="aguardar", snapshot_hash="new")
    body = client.get("/api/ict/ai/command").json()
    arm = body["models"][0]
    assert arm["last_payload_hash"] == "newest-hash"
    assert arm["last_review_at"] == store.latest_ai_reviews(limit=1)[0]["created_at"]
    assert arm["last_error"] is None and arm["last_historical_error"] == "old"
    assert body["agreement"]["|".join(sorted((LLM_FIXTURE, DREX)))]["rate"] == 0


def test_command_and_status_share_persistent_utc_budget(setup):
    client, store = setup
    store.reserve_ai_attempt(arm=LLM_FIXTURE, model=LLM_FIXTURE, base_url="offline", source="test", now_epoch=time.time(),
                             daily_limit=15000, hourly_limit=1000, per_arm_limit=2500)
    command = client.get("/api/ict/ai/command").json()
    status = client.get("/api/ict/ai/status").json()
    assert command["budget"]["client_calls_today"] == status["reviewer"]["budget"]["client_calls_today"] == 1
    assert command["budget"]["timezone"] == "UTC"
    assert command["budget"]["coverage_started_at"] is not None
    assert command["execution"]["operational_allow_commands"] == config.OPERATIONAL_ALLOW_COMMANDS
    assert command["context"]["reason"] == "missing" and command["context"]["usable"] is False


def test_gate_progress_matches_unique_shadow_sample(setup):
    client, store = setup
    idea = {"idea_id": "i", "source": "live", "symbol": "EURUSD", "timeframe": "M15", "direction": "long", "state": "armada"}
    store.upsert_ideas([idea])
    dispatch = time.time() - 11
    review(store, age=10, dispatch_started_at_epoch=dispatch)
    review(store, age=5, input_hash="duplicate", dispatch_started_at_epoch=dispatch)
    store.upsert_ideas([dict(idea, state="na_zona")])
    review(store, age=3, review_stage="na_zona", dispatch_started_at_epoch=dispatch)
    store.upsert_ideas([idea])
    review(store, model=DREX, prompt_version="drex-ict-battery-v1", dispatch_started_at_epoch=dispatch)
    store.upsert_ideas([dict(idea, state="alvo", outcome="alvo", result_r=2)])
    body = client.get("/api/ict/ai/command").json()
    assert body["gate"]["labelled_total"] == body["shadow"]["labelled"] == 1
    assert body["gate"]["sample_unit"] == "idea_id"
    assert body["gate"]["groups"] and body["promotion"]["auto_gate"] is False


def test_one_open_circuit_does_not_pause_peer(setup):
    client, store = setup
    from services.ai import settings, runtime
    attempt = runtime.reserve_attempt(arm=LLM_FIXTURE, model=LLM_FIXTURE, base_url=settings.provider_for(LLM_FIXTURE)[1],
        source="test", daily_limit=15000, hourly_limit=1000, per_arm_limit=2500, store=store)
    store.finish_ai_attempt(attempt, status="error:timeout", latency_ms=1, breaker_threshold=1)
    review(store, model=DREX)
    body = client.get("/api/ict/ai/command").json()
    peer = next(r for r in body["models"] if r["model"] == DREX)
    assert peer["health"] == "ok"
    empty = next(r for r in body["tech_ranking"] if r["model"] == LLM_FIXTURE)
    assert empty["tech_status"] == "pausado"


def test_sql_window_totals_survive_more_than_4000_reviews(setup):
    client, store = setup
    now = time.time()
    # One transaction avoids measuring 4,105 connection/fsync operations.
    with store._connect() as conn:
        conn.executemany("INSERT INTO ict_ai_reviews(review_id,idea_id,model,status,input_hash,created_at,created_at_epoch,latency_ms,tokens,prompt_version) VALUES(?,?,?,?,?,?,?,?,?,?)",
            [(str(i), str(i), LLM_FIXTURE, "valid", str(i), datetime.fromtimestamp(now-i, timezone.utc).isoformat(), now-i, 100, 2, "ict-review-v2")
             for i in range(4105)])
    body = client.get("/api/ict/ai/command").json()
    assert body["models"][0]["valid"] == 4105
    assert body["tech_ranking"][0]["attempts"] in (0, 4105)
    assert next(r for r in body["tech_ranking"] if r["model"] == LLM_FIXTURE)["valid"] == 4105
    assert body["models"][0]["tokens"] == 8210
    assert body["windows"]["technical"]["complete"] is True
    assert body["windows"]["technical"]["latency_population"] == "valid_reviews_with_latency"


def test_agreement_does_not_join_uncomparable_snapshots(setup):
    client, store = setup
    review(store, snapshot_hash="a")
    review(store, model=DREX, snapshot_hash="b")
    body = client.get("/api/ict/ai/command").json()
    assert body["agreement"]["|".join(sorted((LLM_FIXTURE, DREX)))]["shared"] == 0


def test_api_uses_current_persistent_circuit_not_stale_worker_snapshot(setup):
    client, store = setup
    from services.ai import settings, runtime
    now = time.time()
    attempt = runtime.reserve_attempt(arm=LLM_FIXTURE, model=LLM_FIXTURE, base_url=settings.provider_for(LLM_FIXTURE)[1],
        source="test", daily_limit=15000, hourly_limit=1000, per_arm_limit=2500, store=store, now_epoch=now-100)
    store.finish_ai_attempt(attempt, status="error:timeout", latency_ms=1, breaker_threshold=1,
                            breaker_cooldown=10, now_epoch=now-99)
    review(store)
    status = client.get('/api/ict/ai/status').json()
    command = client.get('/api/ict/ai/command').json()
    assert status['reviewer']['breaker'][LLM_FIXTURE]['open'] is False
    assert command['reviewer']['breaker'][LLM_FIXTURE]['open'] is False
    assert command['models'][0]['health'] == 'ok'


def test_latency_population_and_deterministic_latest_tie(setup):
    client, store = setup
    at = datetime.fromtimestamp(time.time()-10, timezone.utc).isoformat()
    review(store, review_id='a', created_at=at, input_hash='a', latency_ms=100)
    review(store, review_id='z', created_at=at, input_hash='z', latency_ms=300)
    review(store, age=20, status='error:timeout', latency_ms=100000)
    arm = client.get('/api/ict/ai/command').json()['models'][0]
    assert arm['last_payload_hash'] == 'z'
    assert arm['latency_n'] == 2 and arm['latency_ms_avg'] == 200
