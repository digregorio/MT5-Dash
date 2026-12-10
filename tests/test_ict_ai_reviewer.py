"""Offline tests for the Phase 3 AI reviewer (transport, payload, validation, budget, breaker).

The suite never reaches the network: the client's ``_post`` seam is replaced and
the key is blanked so ``not_configured`` paths are covered. The real-provider
smoke test lives separately in ``test_ict_ai_smoke.py``.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

import pytest

import config
from services.ai import settings, vyce_client
from services.ict import review_payload
from services.ict.ai_reviewer import AiReviewer, _json_block, _repair_glm_json
from services.ict.prompts import review_v2


# --------------------------------------------------------------- helpers
class FakeClient:
    """Records calls and replies from a script."""

    def __init__(self, replies: list[Any]):
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            return {"content": item, "usage": {"total_tokens": 42}, "latency_ms": 11}
        return item

    def breaker_state(self, base_url=None, *, model=None, store=None):
        return {"failures": 0, "open_until": None, "open": False}


def make_idea(**overrides: Any) -> dict[str, Any]:
    idea = {
        "idea_id": "id-1", "source": "live", "symbol": "EURUSD.r", "canonical_symbol": "EURUSD",
        "timeframe": "M15", "direction": "long", "state": "armada", "score": 78, "tier": "A",
        "detected_at": "2026-10-23 15:45:00", "digits": 5, "suppressed": False,
        "zone": {"zone_id": "z1", "kind": "OB", "top": 1.08560, "bottom": 1.08480, "ce": 1.08520, "time": "2026-10-23 15:00:00"},
        "levels": {"entry_ref": 1.08560, "stop": 1.08440, "atr": 0.0012, "risk": 0.0012,
                   "target": 1.08790, "target_name": "PDH", "target_class": "htf",
                   "targets": [{"name": "PDH", "price": 1.08790, "r": 1.92}, {"name": "PWH", "price": 1.09010, "r": 3.75}]},
        "sweep": {"pool": "PDL", "price": 1.08310, "pool_class": "htf", "major": True, "raid_bars": 1},
        "mss": {"type": "CHOCH", "price": 1.08600, "time": "2026-10-23 15:30:00"},
        "displacement": {"atr_multiple": 2.1},
        "leg": {"high": 1.08800, "low": 1.08300, "zone_retracement": 0.68},
        "dealing_range": {"high": 1.08800, "low": 1.08300, "position": "discount"},
        "features": {"timeframe": "M15", "direction": "long", "zone_kind": "OB", "pool": "PDL", "pool_class": "htf",
                     "mss_type": "CHOCH", "bars_sweep_to_mss": 5, "sweep_wick_atr": 0.4, "raid_bars": 1,
                     "disp": True, "disp_fvg": True, "disp_atr": 2.1, "disp_close_frac": 0.8, "volume_ratio": 1.4,
                     "zone_height_atr": 0.67, "fvg_size_atr": 0.3, "zone_retracement": 0.68, "in_ote": True,
                     "rr": 1.92, "nearest_liquidity_r": 1.92, "targets_before": 0, "target_progress": 0.1,
                     "distance_atr": 0.5, "target_class": "htf", "htf_bias_source": "htf", "edgefinder": "aligned",
                     "news_minutes": None, "killzone_at_mss": "london_kz", "atr_ratio": 1.1, "hour_ny": 10, "weekday": 3},
        "confluent": [{"setup_id": "s2", "timeframe": "H1", "zone_kind": "FVG", "score": 72, "tier": "A"}],
        "probability": {"p": 0.34, "group_n": 184, "group_ci95": [0.27, 0.41], "exp_r": 0.05},
    }
    idea.update(overrides)
    return idea


REAL_IDEA: dict[str, Any] = {
    "idea_id": "id-real", "source": "live", "symbol": "EURUSD.r", "canonical_symbol": "EURUSD",
    "timeframe": "M15", "direction": "long", "state": "armada", "score": 78, "tier": "A",
    "detected_at": "2026-10-23 15:45:00", "digits": 5, "suppressed": False,
    "killzone": "asia_kz", "killzone_active": True, "zone_entry": None,
    "gates": {"killzone_active": True},
    "zone": {"zone_id": "z1", "kind": "OB", "top": 1.08560, "bottom": 1.08480, "ce": 1.08520, "time": "2026-10-23 15:00:00"},
    "levels": {"entry_ref": 1.08560, "stop": 1.08440, "atr": 0.0012, "risk": 0.0012,
               "targets": [{"name": "PDH", "price": 1.08790, "r": 1.92}]},
    "sweep": {"pool": "PDL", "pool_class": "htf"},
    "mss": {"type": "CHOCH", "price": 1.08600},
    "leg": {"zone_retracement": 0.68},
    "features": {"mss_type": "CHOCH", "bars_sweep_to_mss": 5, "sweep_wick_atr": 0.4,
                 "disp_fvg": True, "disp_atr": 2.1, "volume_ratio": 1.4,
                 "zone_height_atr": 0.67, "zone_retracement": 0.68, "in_ote": True,
                 "rr": 1.92, "htf_bias_source": "htf", "edgefinder": "aligned",
                 "news_minutes": None, "killzone_at_mss": "asia_kz", "atr_ratio": 1.1},
    "confluent": [],
    "probability": {"p": 0.34, "group_n": 42, "group_ci95": [0.27, 0.41], "exp_r": 0.05},
}


VALID_REPLY = json.dumps({
    "verdict": "aguardar", "conviction": "media",
    "reasons": [{"text": "Sweep da PDL com displacement de 2.1 ATR e FVG", "fields": ["sweep.pool", "structure.displacement_atr", "structure.displacement_fvg"]}],
    "risks": [{"text": "PDH 1.08790 é a liquidez oposta mais próxima", "fields": ["liquidity.opposing"]}],
    "wait_for": "fechamento M15 acima de 1.08560 (levels.entry)",
    "invalidation": "fechamento abaixo de 1.08440 (levels.stop)",
    "target": "PDH 1.08790 (levels.targets[0])",
    "missing": [], "summary": "Compra no OTE após sweep da PDL. Esperar confirmação antes de operar.",
})


class FakeStore:
    """SQLite-free store double recording what the reviewer writes."""

    def __init__(self):
        self.reviews: list[dict[str, Any]] = []
        self.values: dict[str, Any] = {}

    def list_ideas(self, **kwargs):
        return []

    def get_idea(self, idea_id):
        return None

    def ai_review_by_input_hash(self, digest, model=None):
        # Same contract as the real store: prefer a valid review, else the
        # latest attempt of any status (deterministic failures are cached).
        rows = [r for r in self.reviews if r["input_hash"] == digest
                and (model is None or r.get("model") == model)]
        pool = [r for r in rows if r["status"] == "valid"] or rows
        return pool[-1] if pool else None

    def insert_ai_review(self, review):
        review = {**review, "review_id": f"{review['idea_id']}:{review['input_hash'][:12]}", "created_at": "2026-10-24 10:00:00"}
        self.reviews.append(review)
        return review["review_id"]

    def ai_review_counts(self, day_prefix=None):
        counts: dict[str, int] = {}
        for r in self.reviews:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        counts["total"] = len(self.reviews)
        return counts

    def ai_budget_snapshot(self, *, now_epoch):
        from services.storage.sqlite_store import get_store
        return get_store().ai_budget_snapshot(now_epoch=now_epoch)

    def ai_circuit_state(self, base_url, model, *, now_epoch):
        from services.storage.sqlite_store import get_store
        return get_store().ai_circuit_state(base_url, model, now_epoch=now_epoch)

    def ai_reviews_for_training(self, limit=2000):
        return []

    def latest_ai_reviews(self, limit=500, since=None):
        return list(reversed(self.reviews))[:limit]

    def latest_ai_review_for_idea(self, idea_id):
        return next((r for r in reversed(self.reviews) if r["idea_id"] == idea_id), None)

    def set_value(self, key, value):
        self.values[key] = value

    def get_value(self, key, default=None):
        return self.values.get(key, default)


@pytest.fixture()
def no_key(monkeypatch):
    # No provider credential at all: generic/NVIDIA (chat) and Nace/Drex
    # (the only ICT central arm) must all be absent for not-configured.
    monkeypatch.setattr(settings, "api_key", lambda: "")
    monkeypatch.setattr(settings, "api_key_3", lambda: "")
    monkeypatch.setattr(settings, "api_key_4", lambda: "")


@pytest.fixture()
def with_key(monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])
    monkeypatch.setattr(settings, "api_key", lambda: "sk-test")
    monkeypatch.setattr(settings, "model", lambda: "deepseek-v4.1")
    monkeypatch.setattr(settings, "base_url", lambda: "https://vyceai.test/v1")
    # Race-specific tests override this explicitly; other tests must not
    # inherit production arms with different provider credentials.
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])
    vyce_client.reset_state()
    yield
    vyce_client.reset_state()


# --------------------------------------------------------------- settings
def test_settings_read_from_env_file(monkeypatch, tmp_path):
    env = tmp_path / ".env.ai"
    env.write_text('METATRADER_DASH_AI_API_KEY = "sk-abc"  # comment\nMETATRADER_DASH_AI_MODEL=deepseek-v4.1\n', encoding="utf-8")
    monkeypatch.setattr(settings, "ENV_FILE", env)
    monkeypatch.delenv("METATRADER_DASH_AI_API_KEY", raising=False)
    monkeypatch.delenv("METATRADER_DASH_AI_MODEL", raising=False)
    settings._cache.clear()
    assert settings.api_key() == "sk-abc"
    assert settings.model() == "deepseek-v4.1"
    info = settings.provider_info()
    assert info["enabled"] is True and "sk-abc" not in json.dumps(info)
    settings._cache.clear()


def test_os_env_wins_over_env_file(monkeypatch, tmp_path):
    env = tmp_path / ".env.ai"
    env.write_text("METATRADER_DASH_AI_API_KEY=sk-from-file\n", encoding="utf-8")
    monkeypatch.setattr(settings, "ENV_FILE", env)
    monkeypatch.setenv("METATRADER_DASH_AI_API_KEY", "sk-from-os")
    settings._cache.clear()
    assert settings.api_key() == "sk-from-os"
    settings._cache.clear()


# --------------------------------------------------------------- transport
def test_chat_requires_key(no_key):
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client.chat([{"role": "user", "content": "hi"}])
    assert exc.value.code == "not_configured"


def test_chat_retries_on_503_then_succeeds(monkeypatch, with_key):
    calls = []

    def fake_post(path, payload, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise vyce_client.AiError("http_503", "edge busy")
        return {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"total_tokens": 7}}

    monkeypatch.setattr(vyce_client, "_post", fake_post)
    monkeypatch.setattr(vyce_client.time, "sleep", lambda _s: None)
    out = vyce_client.chat([{"role": "user", "content": "hi"}])
    assert out["content"] == '{"ok": true}'
    assert len(calls) == 2 and vyce_client.calls_today() == 2


def test_chat_does_not_retry_on_401_and_opens_breaker(monkeypatch, with_key):
    calls = []

    def fake_post(path, payload, **kwargs):
        calls.append(1)
        raise vyce_client.AiError("http_401", "bad key")

    monkeypatch.setattr(vyce_client, "_post", fake_post)
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client.chat([{"role": "user", "content": "hi"}], breaker_threshold=3)
    assert exc.value.code == "http_401" and len(calls) == 1
    for _ in range(vyce_client.MAX_RETRIES + 1):
        try:
            vyce_client.chat([{"role": "user", "content": "hi"}], breaker_threshold=3)
        except vyce_client.AiError:
            pass
    assert vyce_client.breaker_state()["open"] is True
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client.chat([{"role": "user", "content": "hi"}])
    assert exc.value.code == "circuit_open"


def test_chat_daily_limit(with_key, monkeypatch):
    monkeypatch.setattr(vyce_client, "_post", lambda *a, **k: {"choices": [{"message": {"content": "x"}}], "usage": {}})
    # First call succeeds (calls_today goes 0->1), second hits the limit (>=1).
    out = vyce_client.chat([{"role": "user", "content": "hi"}], daily_limit=1)
    assert out["content"] == "x"
    assert vyce_client.calls_today() == 1
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client.chat([{"role": "user", "content": "hi"}], daily_limit=1)
    assert exc.value.code == "daily_limit"


def test_extract_content_reasoning_fallback():
    """Reasoning models on NVIDIA NIM deliver the constrained JSON in
    ``reasoning_content`` with ``content`` empty — the client must use it."""
    data = {"choices": [{"message": {
        "content": None,
        "reasoning_content": '{"verdict":"aguardar","conviction":"media"}',
    }}]}
    assert vyce_client._extract_content(data) == '{"verdict":"aguardar","conviction":"media"}'


def test_extract_content_reasoning_thinking_is_not_the_answer():
    """Plain thinking text (not a JSON object) must not be mistaken for the
    answer: the call fails with empty_content instead of returning prose."""
    data = {"choices": [{"message": {
        "content": "",
        "reasoning_content": "Let me analyze this trade idea step by step...",
    }}]}
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client._extract_content(data)
    assert exc.value.code == "empty_content"


def test_extract_content_prefers_content():
    """When both exist, ``content`` wins — reasoning stays internal."""
    data = {"choices": [{"message": {
        "content": '{"verdict":"operar"}',
        "reasoning_content": '{"verdict":"aguardar"}',
    }}]}
    assert vyce_client._extract_content(data) == '{"verdict":"operar"}'


def test_chat_403_1010_hint(monkeypatch, with_key):
    import urllib.error

    def fake_post(path, payload, **kwargs):
        raise vyce_client.AiError("http_403", "the provider edge rejected the request (Cloudflare 1010): explicit User-Agent required")

    monkeypatch.setattr(vyce_client, "_post", fake_post)
    with pytest.raises(vyce_client.AiError) as exc:
        vyce_client.chat([{"role": "user", "content": "hi"}])
    assert "1010" in exc.value.detail and "User-Agent" in exc.value.detail


# --------------------------------------------------------------- payload
def test_build_payload_contract():
    idea = make_idea()
    payload = review_payload.build_payload(idea, probability=idea["probability"])
    assert payload["idea_id"] == "id-1" and payload["symbol"] == "EURUSD" and payload["asset_class"] == "fx"
    assert payload["levels"]["entry"] == 1.08560 and payload["levels"]["stop"] == 1.08440
    assert payload["levels"]["targets"][0] == {"name": "PDH", "price": 1.08790, "r": 1.92}
    assert payload["structure"]["displacement_atr"] == 2.1
    assert payload["location"]["in_ote"] is True
    assert payload["stats"]["similar"]["n"] == 184
    text = json.dumps(payload)
    assert "sk-" not in text and "password" not in text and "login" not in text


def test_input_hash_is_stable_and_changes_with_input():
    idea = make_idea()
    a = review_payload.input_hash(review_payload.build_payload(idea))
    b = review_payload.input_hash(review_payload.build_payload(idea))
    c = review_payload.input_hash(review_payload.build_payload(make_idea(score=61)))
    assert a == b and a != c


# --------------------------------------------------------------- validation
def test_validate_review_accepts_valid_reply():
    payload = review_payload.build_payload(make_idea())
    out = review_payload.validate_review(json.loads(VALID_REPLY), payload, digits=5)
    assert out["verdict"] == "aguardar" and len(out["reasons"]) == 1 and out["summary"]


def test_validate_review_rejects_unknown_field_and_invented_price():
    payload = review_payload.build_payload(make_idea())
    reply = json.loads(VALID_REPLY)
    reply["reasons"][0]["fields"] = ["nao.existe"]
    with pytest.raises(review_payload.InvalidReview) as exc:
        review_payload.validate_review(reply, payload, digits=5)
    assert any("nao.existe" in e for e in exc.value.errors)

    reply = json.loads(VALID_REPLY)
    reply["wait_for"] = "fechamento acima de 9.99999 (levels.confirmation)"
    with pytest.raises(review_payload.InvalidReview) as exc:
        review_payload.validate_review(reply, payload, digits=5)
    assert any("9.99999" in e for e in exc.value.errors)


def test_validate_review_rejects_bad_enum_and_long_summary():
    payload = review_payload.build_payload(make_idea())
    reply = json.loads(VALID_REPLY)
    reply["verdict"] = "comprar"
    with pytest.raises(review_payload.InvalidReview):
        review_payload.validate_review(reply, payload, digits=5)
    reply = json.loads(VALID_REPLY)
    reply["summary"] = " ".join(["palavra"] * 61)
    with pytest.raises(review_payload.InvalidReview) as exc:
        review_payload.validate_review(reply, payload, digits=5)
    assert any("60" in e for e in exc.value.errors)


def test_validate_review_accepts_checklist_id_paths():
    """R-1: checklist items should be citable as checklist.<id> (e.g. checklist.htf_aligned)."""
    payload = review_payload.build_payload(make_idea())
    # Verify the checklist items are in the payload
    assert any(item["id"] == "htf_aligned" for item in payload["checklist"])
    assert any(item["id"] == "htf_liquidity_swept" for item in payload["checklist"])

    reply = json.loads(VALID_REPLY)
    reply["reasons"][0]["fields"] = ["checklist.htf_aligned", "checklist.htf_liquidity_swept", "checklist.displacement_fvg"]
    out = review_payload.validate_review(reply, payload, digits=5)
    assert out["verdict"] == "aguardar"
    assert "checklist.htf_aligned" in out["reasons"][0]["fields"]
    assert "checklist.htf_liquidity_swept" in out["reasons"][0]["fields"]

    # Also test risk fields with checklist paths
    reply = json.loads(VALID_REPLY)
    reply["risks"][0]["fields"] = ["checklist.in_ote", "checklist.rr_to_liquidity_ge_1_5"]
    out = review_payload.validate_review(reply, payload, digits=5)
    assert "checklist.in_ote" in out["risks"][0]["fields"]


def test_build_payload_h4_bias_is_direction_not_source():
    """R-2: h4_bias must be the bias direction (bullish/bearish), not the source label (htf/session)."""
    idea = make_idea()
    # The make_idea has htf_bias_source="htf" and no bias set - bias defaults to direction
    # But we can test with explicit bias
    idea["bias"] = "bullish"
    idea["features"]["htf_bias_source"] = "htf"
    payload = review_payload.build_payload(idea)
    assert payload["htf"]["h4_bias"] == "bullish"
    assert payload["htf"]["h4_bias"] != "htf"

    # If bias is not bullish/bearish, it should be None
    idea["bias"] = "htf"  # This is the old wrong value
    payload = review_payload.build_payload(idea)
    assert payload["htf"]["h4_bias"] is None


def test_build_payload_h4_trend_from_features():
    """P2: h4_trend carries the HTF structure trend when the engine provides it."""
    idea = make_idea()
    idea["features"]["htf_trend"] = "bullish"
    payload = review_payload.build_payload(idea)
    assert payload["htf"]["h4_trend"] == "bullish"
    # Missing trend stays None (the model must not invent it).
    idea2 = make_idea()
    payload2 = review_payload.build_payload(idea2)
    assert payload2["htf"]["h4_trend"] is None


def test_prompt_cited_paths_exist_in_payload():
    """P1/R-1 lock (v2): every field path cited in the v2 prompt must exist in a
    real payload — the removed phantom fields no longer survive validation."""
    payload = review_payload.build_payload(make_idea(), probability=make_idea()["probability"])
    paths = review_payload._paths(payload)
    cited = ["htf.h4_bias", "htf.h4_trend", "liquidity.opposing",
             "liquidity.beyond_stop", "structure.displacement_atr", "structure.displacement_fvg",
             "structure.bars_sweep_to_mss", "sweep.pool", "location.in_ote",
             "zone.height_atr", "zone.entered", "levels.targets", "news.minutes_to_event",
             "volatility.atr_ratio", "stats.similar", "edgefinder.direction",
             "session.killzone", "session.killzone_now"]
    missing = [p for p in cited if p not in paths]
    assert not missing, f"prompt cites paths the payload does not have: {missing}"


def test_payload_reads_the_real_idea_fields():
    p = review_payload.build_payload(REAL_IDEA, probability=REAL_IDEA["probability"])
    assert p["session"]["killzone_now"] is True and p["session"]["killzone"] == "asia_kz"
    assert p["zone"]["entered"] is False and p["stats"]["similar"]["n"] == 42 and p["setup_score"] == REAL_IDEA["score"]
    assert "h4_leg_side" not in p["htf"] and "side" not in p["location"] and "spread_atr" not in p["volatility"]


def test_every_field_the_v2_prompt_cites_exists_in_the_payload():
    cited = set(re.findall(r"\b[a-z_0-9]+(?:\.[a-z_0-9]+)+\b", review_v2.SYSTEM_PROMPT))
    assert cited and cited <= review_payload._paths(review_payload.build_payload(REAL_IDEA, probability=REAL_IDEA["probability"]))


def test_json_block_tolerates_fences():
    fenced = "```json\n" + VALID_REPLY + "\n```"
    assert _json_block(fenced)["verdict"] == "aguardar"
    assert _json_block("Aqui está: " + VALID_REPLY)["verdict"] == "aguardar"
    with pytest.raises(vyce_client.AiError):
        _json_block("sem json aqui")


def test_glm_json_repair_only_fixes_serializer_artifacts():
    """GLM's occasional curly quotes/trailing comma are mechanical, not a
    relaxation of the strict semantic review contract."""
    text = VALID_REPLY.replace('"aguardar"', '“aguardar”').replace('\n}', ',\n}')
    assert _repair_glm_json(text)["verdict"] == "aguardar"
    with pytest.raises(vyce_client.AiError):
        _repair_glm_json("not a json reply")


# --------------------------------------------------------------- reviewer
def test_reviewer_not_configured(no_key):
    reviewer = AiReviewer(store=FakeStore())
    result = reviewer.review_idea(make_idea())
    assert result["status"] == "not_configured"
    assert reviewer.status()["configured"] is False


def test_reviewer_full_flow_validates_and_caches(with_key):
    store = FakeStore()
    client = FakeClient([VALID_REPLY])
    reviewer = AiReviewer(store=store, client=client)
    idea = make_idea()
    first = reviewer.review_idea(idea)
    assert first["status"] == "valid" and first["verdict"] == "aguardar"
    assert client.calls and "idea_id" in client.calls[0]["messages"][1]["content"]
    # Same input again: cache, no second call.
    second = reviewer.review_idea(idea)
    assert second["status"] == "valid" and second.get("cached") is True and len(client.calls) == 1
    # A/B: the stored prompt_version is the deterministic arm of this idea.
    assert store.reviews and store.reviews[0]["prompt_version"] == reviewer.prompt_for(idea).VERSION


def test_reviewer_retries_invalid_reply_then_records_invalid(with_key):
    store = FakeStore()
    bad = json.loads(VALID_REPLY)
    bad["verdict"] = "talvez"
    client = FakeClient([json.dumps(bad), VALID_REPLY])
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea())
    assert result["status"] == "valid" and len(client.calls) == 2
    assert "verdict" in client.calls[1]["messages"][2]["content"]

    # Second idea, invalid twice -> status=invalid, never shown as valid.
    client2 = FakeClient([json.dumps(bad), json.dumps(bad)])
    reviewer2 = AiReviewer(store=FakeStore(), client=client2)
    result2 = reviewer2.review_idea(make_idea(idea_id="id-2"))
    assert result2["status"] == "invalid" and result2["error"]


def test_reviewer_provider_error_is_recorded(with_key):
    store = FakeStore()
    client = FakeClient([vyce_client.AiError("http_429", "slow down")])
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea())
    assert result["status"] == "error:http_429"
    assert store.reviews and store.reviews[0]["status"] == "error:http_429"


def test_reviewer_hourly_cap(with_key, monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    store = FakeStore()
    client = FakeClient([VALID_REPLY])
    reviewer = AiReviewer(store=store, client=client)
    first = reviewer.review_idea(make_idea())
    assert first["status"] == "valid"
    # The fake transport sends nothing; reserve a real durable slot explicitly.
    from services.storage.sqlite_store import get_store
    import time
    get_store().reserve_ai_attempt(arm="deepseek-v4.1", model="deepseek-v4.1", base_url="offline", source="test",
                                   daily_limit=100, hourly_limit=1, per_arm_limit=100, now_epoch=time.time())
    second = reviewer.review_idea(make_idea(idea_id="id-2", score=61))
    assert second["status"] == "rate_limited"


def test_minimax_policy_is_bounded(with_key):
    reviewer = AiReviewer(store=FakeStore(), client=FakeClient([]))
    timeout, retries = reviewer._call_policy("glm-5.3-flash")
    assert timeout == config.ICT_AI_MEDIUM_TIMEOUT and retries == 1
    assert reviewer._call_policy("fixture-llm")[0] == config.ICT_AI_TIMEOUT


def test_reviewer_cycle_respects_budget_and_publishes_status(with_key, monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 10)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])
    store = FakeStore()
    store.list_ideas = lambda **kwargs: [make_idea(idea_id=f"id-{i}") for i in range(3)]
    client = FakeClient([VALID_REPLY] * 3)
    reviewer = AiReviewer(store=store, client=client)
    written = reviewer.run_cycle(limit=3)
    assert written == 3 and reviewer.status()["state"] == "running"


def test_model_race_reviews_every_arm_of_each_candidate(with_key, monkeypatch):
    models = ["deepseek-v4.1", "claude-sonnet-4-6", "gpt-5.6-terra"]
    monkeypatch.setattr(config, "ICT_AI_MODELS", models)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 45)
    store = FakeStore()
    store.list_ideas = lambda **kwargs: [make_idea(idea_id="id-1")]
    client = FakeClient([VALID_REPLY] * 3)
    reviewer = AiReviewer(store=store, client=client)
    assert reviewer.research is True
    assert reviewer.prompt_for({"idea_id": "id-1"}) is review_v2   # prompt A/B retired; v2 for all arms
    written = reviewer.run_cycle(limit=1)
    assert written == 3
    used_models = [call["model"] for call in client.calls]
    # Rotation: the starting arm advances each cycle, but every arm of the race
    # still reviews the candidate — order may differ, the set may not.
    assert sorted(used_models) == sorted(models)
    assert {r["model"] for r in store.reviews} == set(models)
    # Cache is per arm: a repeated cycle pays nothing (each arm hits its own review).
    written2 = reviewer.run_cycle(limit=1)
    assert written2 == 0 and len(client.calls) == 3


def test_reviewer_cycle_disabled_or_not_configured(monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_ENABLED", False)
    reviewer = AiReviewer(store=FakeStore())
    assert reviewer.run_cycle() == 0 and reviewer.status()["state"] == "disabled"
    monkeypatch.setattr(config, "ICT_AI_ENABLED", True)
    monkeypatch.setattr(settings, "api_key", lambda: "")
    # The race may use non-default providers: isolate ALL arms, not just
    # api_key(), so local provider credentials cannot change this offline test.
    monkeypatch.setattr(settings, "provider_for", lambda arm: ("", "https://offline.test/v1"))
    monkeypatch.setattr(settings, "fallback_model_for", lambda arm: "")
    reviewer2 = AiReviewer(store=FakeStore())
    assert reviewer2.run_cycle() == 0 and reviewer2.status()["state"] == "not_configured"


def test_reviewer_skips_suppressed_and_low_tier(with_key):
    store = FakeStore()
    reviewer = AiReviewer(store=store, client=FakeClient([]))
    assert reviewer.candidates.__doc__
    ideas = [make_idea(suppressed=True), make_idea(score=40, tier="filtered")]
    store.list_ideas = lambda **kwargs: ideas
    assert reviewer.candidates() == []


# ------------------------------------------------- NVIDIA fallback (Fase 5)
class FakeRaceClient:
    """Client double with per-provider breakers and model-dispatched replies."""

    def __init__(self, replies_by_model, open_bases=()):
        self.replies_by_model = {k: list(v) for k, v in replies_by_model.items()}
        self.calls: list[dict[str, Any]] = []
        self._open = set(open_bases)

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        item = self.replies_by_model[kwargs["model"]].pop(0)
        if isinstance(item, Exception):
            raise item
        return {"content": item, "usage": {"total_tokens": 42}, "latency_ms": 11}

    def breaker_state(self, base_url=None, *, model=None, store=None):
        return {"failures": 1 if base_url in self._open else 0,
                "open_until": None, "open": base_url in self._open}


P2_BASE = "https://p2.test/v1"
WUS_BASE = "https://wusrouter.test/v1"


@pytest.fixture()
def with_wusrouter(monkeypatch):
    """Provider 1 + 2 + WusRouter fallback configured with test doubles."""
    monkeypatch.setattr(settings, "api_key", lambda: "sk-test")
    monkeypatch.setattr(settings, "model", lambda: "deepseek-v4.1")
    monkeypatch.setattr(settings, "base_url", lambda: "https://vyceai.test/v1")
    monkeypatch.setattr(settings, "api_key_2", lambda: "sk-p2-test")
    monkeypatch.setattr(settings, "base_url_2", lambda: P2_BASE)
    monkeypatch.setattr(settings, "api_key_5", lambda: "wus-test")
    monkeypatch.setattr(settings, "base_url_5", lambda: WUS_BASE)
    # The concrete minimax→wusrouter fallback was removed (dead :free tier; +
    # NVIDIA is principal now). These tests exercise the generic fallback
    # mechanism, so they inject their own mapping.
    monkeypatch.setattr(settings, "FALLBACKS", {"minimax/minimax-m3.1-flash": "wusrouter/minimax-m3.1-flash:free"})
    vyce_client.reset_state()
    yield
    vyce_client.reset_state()


def test_fallback_model_for_mapping(monkeypatch):
    # No fallback configured in production: MiniMax is principal on NVIDIA.
    assert settings.fallback_model_for("minimaxai/minimax-m3.1-flash") == ""
    assert settings.fallback_model_for("minimax/minimax-m3.1-flash") == ""
    assert settings.fallback_model_for("deepseek-v4.1") == ""
    assert settings.fallback_model_for("") == ""
    # The generic mechanism maps any explicitly configured equivalent model.
    monkeypatch.setattr(settings, "FALLBACKS", {"minimaxai/minimax-m3.1-flash": "wusrouter/minimax-m3.1-flash:free"})
    assert settings.fallback_model_for("minimaxai/minimax-m3.1-flash") == "wusrouter/minimax-m3.1-flash:free"


def test_experientiallabs_hy4_uses_dedicated_provider(monkeypatch):
    monkeypatch.setattr(settings, "api_key_6", lambda: "experiential-test")
    monkeypatch.setattr(settings, "base_url_6", lambda: "https://experiential.test/v1")
    assert settings.provider_for("experientiallabs/hy4") == ("experiential-test", "https://experiential.test/v1")


def test_fallback_engages_after_primary_failure(with_wusrouter):
    """Provider 2 fails at transport level → WusRouter serves the same model and
    the review is recorded under the original arm name."""
    store = FakeStore()
    client = FakeRaceClient({
        "minimax/minimax-m3.1-flash": [vyce_client.AiError("http_503", "provider 2 down")],
        "wusrouter/minimax-m3.1-flash:free": [VALID_REPLY],
    })
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea(), model="minimax/minimax-m3.1-flash")
    assert result["status"] == "valid"
    assert result["model"] == "minimax/minimax-m3.1-flash"  # arm identity preserved
    assert reviewer.stats["fallback"] == 1
    assert [c["model"] for c in client.calls] == ["minimax/minimax-m3.1-flash", "wusrouter/minimax-m3.1-flash:free"]
    fb = client.calls[1]
    assert fb["base_url"] == WUS_BASE and fb["api_key"] == "wus-test"


def test_fallback_daily_limit_does_not_engage(with_wusrouter):
    """The daily budget is client-side and shared by every provider — a second
    call would hit the same wall, so the error is recorded as-is."""
    client = FakeRaceClient({
        "minimax/minimax-m3.1-flash": [vyce_client.AiError("daily_limit", "budget spent")],
    })
    reviewer = AiReviewer(store=FakeStore(), client=client)
    result = reviewer.review_idea(make_idea(), model="minimax/minimax-m3.1-flash")
    assert result["status"] == "error:daily_limit"
    assert reviewer.stats["fallback"] == 0 and len(client.calls) == 1


def test_fallback_arm_without_mapping_raises(with_wusrouter):
    client = FakeRaceClient({
        "deepseek-v4.1": [vyce_client.AiError("timeout", "slow")],
    })
    reviewer = AiReviewer(store=FakeStore(), client=client)
    result = reviewer.review_idea(make_idea(), model="deepseek-v4.1")
    assert result["status"] == "error:timeout" and len(client.calls) == 1


def test_fallback_schema_retry_keeps_wusrouter_transport(with_wusrouter):
    """An invalid reply served by the fallback retries on the WusRouter — the
    just-failed primary is not hammered again."""
    invalid = json.dumps({"verdict": "aguardar", "conviction": "media", "reasons": [],
                         "risks": [], "wait_for": "", "invalidation": "", "target": "",
                         "missing": [], "summary": "incompleto"})
    client = FakeRaceClient({
        "minimax/minimax-m3.1-flash": [vyce_client.AiError("http_502", "down")],
        "wusrouter/minimax-m3.1-flash:free": [invalid, VALID_REPLY],
    })
    reviewer = AiReviewer(store=FakeStore(), client=client)
    result = reviewer.review_idea(make_idea(), model="minimax/minimax-m3.1-flash")
    assert result["status"] == "valid"
    assert [c["model"] for c in client.calls] == [
        "minimax/minimax-m3.1-flash", "wusrouter/minimax-m3.1-flash:free", "wusrouter/minimax-m3.1-flash:free"]
    assert reviewer.stats["fallback"] == 2


def test_arm_unavailable_only_when_both_providers_down(with_wusrouter):
    # Provider 2 breaker open, WusRouter ready → the arm is still available.
    reviewer = AiReviewer(store=FakeStore(), client=FakeRaceClient({}, open_bases=[P2_BASE]))
    assert reviewer._arm_unavailable("minimax/minimax-m3.1-flash") is False
    # Both down → unavailable.
    reviewer2 = AiReviewer(store=FakeStore(), client=FakeRaceClient(
        {}, open_bases=[P2_BASE, WUS_BASE]))
    assert reviewer2._arm_unavailable("minimax/minimax-m3.1-flash") is True
    # Arm without a fallback: the primary breaker alone makes it unavailable.
    reviewer3 = AiReviewer(store=FakeStore(), client=FakeRaceClient({}, open_bases=["https://vyceai.test/v1"]))
    assert reviewer3._arm_unavailable("deepseek-v4.1") is True


def test_cycle_continues_when_primary_down_but_fallback_ready(with_wusrouter, monkeypatch):
    """An open provider-2 breaker no longer pauses the race when WusRouter can
    serve the arm — paired samples keep flowing."""
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["minimax/minimax-m3.1-flash"])
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 45)
    store = FakeStore()
    store.list_ideas = lambda **kwargs: [make_idea(idea_id="id-1")]
    client = FakeRaceClient(
        {"minimax/minimax-m3.1-flash": [vyce_client.AiError("circuit_open", "breaker open")],
         "wusrouter/minimax-m3.1-flash:free": [VALID_REPLY]},
        open_bases=[P2_BASE])
    reviewer = AiReviewer(store=store, client=client)
    written = reviewer.run_cycle(limit=1)
    assert written == 1 and reviewer.stats["fallback"] == 1 and reviewer.stats["skipped"] == 0


def test_cycle_pauses_when_primary_and_fallback_both_down(with_wusrouter, monkeypatch):
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["minimax/minimax-m3.1-flash"])
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 45)
    store = FakeStore()
    store.list_ideas = lambda **kwargs: [make_idea(idea_id="id-1")]
    client = FakeRaceClient({}, open_bases=[P2_BASE, WUS_BASE])
    reviewer = AiReviewer(store=store, client=client)
    written = reviewer.run_cycle(limit=1)
    assert written == 0 and reviewer.stats["skipped"] == 1 and client.calls == []


# ------------------------------------------------- one arm down never stops the race (C1)
def test_unavailable_arm_does_not_block_the_others(with_key, monkeypatch):
    """C1: breaker open on the FIRST arm in the rotation — the surviving arm
    must still review. A regression back to ``break`` (instead of
    ``continue``) would skip every later arm and write nothing."""
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1", "minimax/minimax-m3.1-flash"])
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 45)
    monkeypatch.setattr(settings, "api_key_2", lambda: "sk-p2-test")
    monkeypatch.setattr(settings, "base_url_2", lambda: P2_BASE)
    store = FakeStore()
    store.list_ideas = lambda **kwargs: [make_idea(idea_id="id-1")]
    # deepseek is served by provider 1 (no fallback mapping): its open breaker
    # alone makes the arm unavailable. minimax (provider 2) stays healthy.
    client = FakeRaceClient({"minimax/minimax-m3.1-flash": [VALID_REPLY]},
                            open_bases=["https://vyceai.test/v1"])
    reviewer = AiReviewer(store=store, client=client)
    reviewer.cycles = 1  # run_cycle increments to 2 → rotation offset 0 → deepseek first
    written = reviewer.run_cycle(limit=1)
    assert written == 1
    # The review came from the SURVIVING arm, not the unavailable one.
    assert store.reviews[0]["model"] == "minimax/minimax-m3.1-flash"
    assert [c["model"] for c in client.calls] == ["minimax/minimax-m3.1-flash"]


# ------------------------------------------------- TTL per error class (C2)
def _seed_cached_error(store: FakeStore, status: str, hours_ago: float) -> None:
    """A cached non-valid attempt for idea id-1 / arm deepseek-4.1-flash-1017."""
    idea = make_idea()
    digest = review_payload.input_hash(review_payload.build_payload(idea, probability=idea["probability"]))
    store.reviews.append({
        "idea_id": "id-1", "input_hash": digest, "status": status, "error": "falhou",
        "prompt_version": review_v2.VERSION, "model": "deepseek-4.1-flash-1017",
        "created_at": (datetime.now() - timedelta(hours=hours_ago)).isoformat(timespec="seconds"),
    })


def test_transient_error_is_retried_after_one_hour(with_key, monkeypatch):
    """C2: an error:timeout cached 2 h ago is past the 1 h transient TTL —
    the arm reviews the input again instead of replaying the failure."""
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    monkeypatch.setattr(config, "ICT_AI_PROMPT_AB", False)
    store = FakeStore()
    _seed_cached_error(store, "error:timeout", hours_ago=2)
    client = FakeClient([VALID_REPLY])
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea())
    assert result.get("cached") is not True
    assert result["status"] == "valid" and len(client.calls) == 1


def test_deterministic_error_stays_cached(with_key, monkeypatch):
    """C2: a deterministic error (http_422) keeps the long invalid TTL — 2 h
    later it is still cached and no provider call is paid."""
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    monkeypatch.setattr(config, "ICT_AI_PROMPT_AB", False)
    store = FakeStore()
    _seed_cached_error(store, "error:http_422", hours_ago=2)
    client = FakeClient([])
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea())
    assert result["cached"] is True and client.calls == []


def test_http_5xx_is_treated_as_transient(with_key, monkeypatch):
    """C2: the client emits concrete 5xx codes (http_503, http_502, ...) — the
    whole class must get the short transient TTL via prefix match, not only
    the literal 'error:http_5xx'."""
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    monkeypatch.setattr(config, "ICT_AI_PROMPT_AB", False)
    store = FakeStore()
    _seed_cached_error(store, "error:http_503", hours_ago=2)
    client = FakeClient([VALID_REPLY])
    reviewer = AiReviewer(store=store, client=client)
    result = reviewer.review_idea(make_idea())
    assert result.get("cached") is not True
    assert result["status"] == "valid" and len(client.calls) == 1


# ------------------------------------------------- Drex arm: real data, persisted failures
def test_drex_failure_row_has_error_filled(monkeypatch, with_key):
    """A Drex timeout must reach ict_ai_reviews with status and error filled in."""
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    row = AiReviewer(store=FakeStore(), client=FakeClient([])).review_idea(make_idea(), model="drex-max-finance")
    assert row["status"] == "error:timeout" and row["error"]


def test_drex_valid_row_carries_policy_summary(monkeypatch, with_key):
    """A valid Drex review carries the policy action as machine summary plus the
    policy reasons — the factors stay derivable from drex_decisions.answers."""
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    from tests.test_drex_battery import _battery_answers
    monkeypatch.setattr(adapter, "_systemone", lambda *a, **k: {"answers": _battery_answers()})
    row = AiReviewer(store=FakeStore(), client=FakeClient([])).review_idea(make_idea(), model="drex-max-finance")
    assert row["status"] == "valid"
    assert row["summary"].startswith("policy ") and any(
        "SETUP" in r or "STAND_DOWN" in r for r in row["reasons"])


def test_drex_insert_failure_logs_warning_not_silent(monkeypatch, with_key, caplog):
    """A failed insert_ai_review must never pass silently: it becomes a warning."""
    import logging
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone", lambda *a, **k: {"answers": {
        "verdict": {"type": "choice", "choice": "operar",
                    "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
        "conviction": {"type": "score", "score": 2.0}}})
    store = FakeStore()
    def broken_insert(review):
        raise RuntimeError("db down")
    store.insert_ai_review = broken_insert
    with caplog.at_level(logging.WARNING, logger="ict_ai_reviewer"):
        row = AiReviewer(store=store, client=FakeClient([])).review_idea(make_idea(), model="drex-max-finance")
    assert row["status"] == "valid"  # the review itself is unaffected
    assert any("insert" in r.message.lower() or "db down" in r.message for r in caplog.records)
