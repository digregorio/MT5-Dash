"""Bounded independent lanes, using events instead of timing assumptions."""
import threading
from collections import Counter

import pytest

import config
from services.ai import drex_adapter, settings
from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import get_store
from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea

LLM_FIXTURE = "fixture-llm"
DREX = "drex-max-finance"


@pytest.fixture
def scheduled(monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_ENABLED", True)
    monkeypatch.setattr(config, "ICT_AI_MODELS", [LLM_FIXTURE, DREX])
    monkeypatch.setattr(settings, "provider_for", lambda arm: ("offline", "https://offline.invalid"))
    store = get_store()
    store.list_ideas = lambda **kw: [make_idea(idea_id=f"idea-{i}", score=70 + i) for i in (1, 2)]
    reviewer = AiReviewer(store, client=FakeClient([VALID_REPLY] * 10))
    yield reviewer
    reviewer.shutdown()


def test_drex_progresses_while_llm_arm_is_blocked(scheduled, monkeypatch):
    started, release, done = threading.Event(), threading.Event(), threading.Event()
    completed = []
    client = scheduled.client
    chat = client.chat

    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(4)
        return chat(*args, **kwargs)

    def drex(idea, **kwargs):
        completed.append(idea["idea_id"])
        if len(completed) == 2:
            done.set()
        return {"status": "valid", "verdict": "aguardar"}

    monkeypatch.setattr(client, "chat", blocked)
    monkeypatch.setattr(drex_adapter, "review_idea", drex)
    try:
        scheduled.run_cycle(limit=2, wait=False)
        assert started.wait(2) and done.wait(2)
        assert completed == ["idea-1", "idea-2"] and not release.is_set()
        assert scheduled.status()["in_flight"][LLM_FIXTURE] == 1
        assert scheduled.status()["last_completed_at"][DREX]
    finally:
        release.set()


def test_no_duplicate_inflight_identity(scheduled, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    sent = Counter()

    def blocked(idea, *, model, **kwargs):
        sent[idea["idea_id"], model] += 1
        entered.set()
        assert release.wait(4)
        return {"status": "valid"}

    monkeypatch.setattr(scheduled, "review_idea", blocked)
    try:
        scheduled.run_cycle(limit=1, wait=False)
        assert entered.wait(2)
        for _ in range(5):
            scheduled.run_cycle(limit=1, wait=False)
        assert sum(sent.values()) == 2 and max(sent.values()) == 1
    finally:
        release.set()


def test_queue_and_workers_are_bounded(scheduled, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    active, peak = Counter(), Counter()
    lock = threading.Lock()

    def blocked(idea, *, model, **kwargs):
        with lock:
            active[model] += 1
            active["total"] += 1
            for key, value in active.items():
                peak[key] = max(peak[key], value)
            if active["total"] == 2:
                entered.set()
        assert release.wait(4)
        with lock:
            active[model] -= 1
            active["total"] -= 1
        return {"status": "valid"}

    monkeypatch.setattr(scheduled, "review_idea", blocked)
    try:
        scheduled.run_cycle(limit=2, wait=False)
        assert entered.wait(2)
        for _ in range(10):
            scheduled.run_cycle(limit=2, wait=False)
        status = scheduled.status()
        assert sum(status["queued"].values()) <= 2
        assert peak["total"] == 2 and peak[LLM_FIXTURE] == peak[DREX] == 1
    finally:
        release.set()


def test_one_arm_exception_does_not_stop_peer(scheduled, monkeypatch):
    done = []

    def review(idea, *, model, **kwargs):
        if model == LLM_FIXTURE:
            raise RuntimeError("offline failure")
        done.append(idea["idea_id"])
        return {"status": "valid"}

    monkeypatch.setattr(scheduled, "review_idea", review)
    assert scheduled.run_cycle(limit=2) == 2
    assert done == ["idea-1", "idea-2"]
    assert not any(scheduled.status()["in_flight"].values())


def test_once_waits_and_shutdown_drains(scheduled, monkeypatch):
    entered, release, returned = threading.Event(), threading.Event(), threading.Event()
    completed = []

    def review(idea, *, model, **kwargs):
        entered.set()
        assert release.wait(4)
        completed.append((idea["idea_id"], model))
        return {"status": "valid"}

    monkeypatch.setattr(scheduled, "review_idea", review)
    runner = threading.Thread(target=lambda: (scheduled.run(once=True), returned.set()))
    runner.start()
    try:
        assert entered.wait(2) and not returned.is_set()
    finally:
        release.set()
        runner.join(5)
    assert returned.is_set() and len(completed) == 4
    assert scheduled.status()["state"] == "idle"
    assert not any(scheduled.status()["in_flight"].values())
