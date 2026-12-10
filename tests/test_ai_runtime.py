"""Real SQLite reservations and transport boundaries; no paid requests."""
import io
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

import config
from services.ai import drex_adapter, settings, vyce_client
from services.storage.sqlite_store import SQLiteStore, get_store

MSG = [{"role": "user", "content": "offline"}]


def reserve(store, *, arm="a", model=None, now=1796083200, **limits):
    return store.reserve_ai_attempt(arm=arm, model=model or arm, base_url="https://test.invalid/v1",
                                    source="test", daily_limit=limits.get("daily", 100),
                                    hourly_limit=limits.get("hourly", 100),
                                    per_arm_limit=limits.get("per_arm", 100), now_epoch=now)


def test_retry_and_failed_attempts_spend_budget(monkeypatch):
    sent = []

    def post(*args, **kwargs):
        sent.append(1)
        if len(sent) == 1:
            raise vyce_client.AiError("timeout")
        return {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 9}}

    monkeypatch.setattr(vyce_client, "_post", post)
    monkeypatch.setattr(vyce_client.time, "sleep", lambda _: None)
    vyce_client.chat(MSG, api_key="fake", model="a", daily_limit=2)
    assert len(sent) == vyce_client.calls_today() == 2
    with pytest.raises(vyce_client.AiError) as error:
        vyce_client.chat(MSG, api_key="fake", model="a", daily_limit=2)
    assert error.value.code == "daily_limit"
    with sqlite3.connect(get_store().path) as conn:
        assert conn.execute("SELECT status,tokens FROM ai_call_attempts ORDER BY rowid").fetchall() == [("timeout", 0), ("success", 9)]


def test_two_connections_cannot_overspend_last_slot(tmp_path):
    stores = [SQLiteStore(tmp_path / "shared.sqlite") for _ in range(2)]
    ready = threading.Barrier(2)

    def compete(store):
        ready.wait(timeout=5)
        try:
            reserve(store, daily=1)
            return 1
        except ValueError as error:
            assert str(error) == "daily_limit"
            return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(compete, stores)) == 1


def test_restart_preserves_budget(tmp_path):
    path = tmp_path / "restart.sqlite"
    store = SQLiteStore(path)
    reserve(store)
    before = store.ai_budget_snapshot(now_epoch=1796083201)
    vyce_client.reset_state()  # cannot erase durable reservations, even started
    assert SQLiteStore(path).ai_budget_snapshot(now_epoch=1796083201) == before
    assert before["client_calls_today"] == 1
    assert before["timezone"] == "UTC" and before["coverage_started_at"]


def test_drex_and_chat_share_budget(monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_MAX_REVIEWS_PER_DAY", 2)
    monkeypatch.setattr(vyce_client, "_post", lambda *a, **kw: {"choices": [{"message": {"content": "ok"}}]})
    sent = []

    def urlopen(*args, **kwargs):
        sent.append(1)
        return io.BytesIO(b'{"answers": {}}')

    monkeypatch.setattr(drex_adapter.urllib.request, "urlopen", urlopen)
    vyce_client.chat(MSG, api_key="fake", model="a", daily_limit=2)
    drex_adapter._systemone({}, {}, "fake")
    with pytest.raises(vyce_client.AiError) as error:
        drex_adapter._systemone({}, {}, "fake")
    assert error.value.code == "daily_limit"
    assert len(sent) == 1
    assert vyce_client.calls_today() == 2
    assert vyce_client.calls_today_for("drex-max-finance") == 1


def test_breaker_isolated_by_endpoint_and_model(monkeypatch):
    def post(*args, **kwargs):
        if kwargs["base_url"] == "https://a.invalid":
            raise vyce_client.AiError("http_401")
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(vyce_client, "_post", post)
    with pytest.raises(vyce_client.AiError):
        vyce_client.chat(MSG, api_key="fake", model="a", base_url="https://a.invalid", breaker_threshold=1)
    assert vyce_client.breaker_state("https://a.invalid", model="a")["open"]
    assert not vyce_client.breaker_state("https://a.invalid", model="b")["open"]
    vyce_client.chat(MSG, api_key="fake", model="a", base_url="https://b.invalid")
    assert vyce_client.breaker_state("https://a.invalid", model="a")["open"]


def test_utc_rollover_and_rolling_hour(tmp_path):
    store = SQLiteStore(tmp_path / "utc.sqlite")
    midnight = datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()
    reserve(store, now=midnight - 3600)
    reserve(store, arm="b", now=midnight - 1)
    reserve(store, now=midnight)
    snap = store.ai_budget_snapshot(now_epoch=midnight)
    assert snap["client_calls_today"] == 1
    assert snap["calls_last_hour"] == 2  # exact lower boundary excluded
    assert snap["calls_by_arm"] == {"a": 1}


def test_storage_failure_prevents_network(monkeypatch):
    from services.ai import runtime

    def unavailable():
        raise sqlite3.OperationalError("unavailable")

    def forbidden(*args, **kwargs):
        pytest.fail("paid transport reached without durable reservation")

    monkeypatch.setattr(runtime, "get_store", unavailable)
    monkeypatch.setattr(vyce_client, "_post", forbidden)
    with pytest.raises(vyce_client.AiError) as error:
        vyce_client.chat(MSG, api_key="fake", model="a")
    assert error.value.code == "budget_unavailable"


def test_half_open_probe_is_exclusive_across_connections(tmp_path):
    store = SQLiteStore(tmp_path / "probe.sqlite")
    attempt = reserve(store, now=100)
    store.finish_ai_attempt(attempt, status="timeout", latency_ms=1,
                            breaker_threshold=1, breaker_cooldown=10, now_epoch=101)
    reserve(SQLiteStore(store.path), now=112)
    with pytest.raises(ValueError, match="circuit_open"):
        reserve(SQLiteStore(store.path), now=112)
    assert store.ai_budget_snapshot(now_epoch=112)["client_calls_today"] == 2


def test_reviewer_and_drex_ignore_legacy_unlimited_flag(monkeypatch, tmp_path):
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import make_idea
    import time
    store = SQLiteStore(tmp_path / "reviewer.sqlite")
    reserve(store, now=time.time())
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    monkeypatch.setattr(config, "DREX_BUDGET_UNLIMITED", True)
    monkeypatch.setattr(settings, "api_key_4", lambda: "fake")
    reviewer = AiReviewer(store)
    assert reviewer.review_idea(make_idea(), model="drex-max-finance")["status"] == "rate_limited"


def test_schema_retry_uses_reviewer_store_and_counts_both_attempts(monkeypatch, tmp_path):
    from services.ict.ai_reviewer import AiReviewer
    from tests.test_ict_ai_reviewer import VALID_REPLY, make_idea
    store = SQLiteStore(tmp_path / "reviewer.sqlite")
    replies = iter(['{"verdict":"operar"}', VALID_REPLY])
    monkeypatch.setattr(settings, "api_key_3", lambda: "fake")
    monkeypatch.setattr(vyce_client, "_post", lambda *a, **k: {"choices": [{"message": {"content": next(replies)}}]})
    result = AiReviewer(store).review_idea(make_idea(), model="minimaxai/minimax-m3.1-flash")
    assert result["status"] == "valid"
    import time
    assert store.ai_budget_snapshot(now_epoch=time.time())["client_calls_today"] == 2
    assert get_store().ai_budget_snapshot(now_epoch=time.time())["client_calls_today"] == 0
