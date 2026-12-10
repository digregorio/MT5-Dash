"""API tests for the Phase 3 AI endpoints (status, reviews feed, on-demand review)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
import config
from services.ai import settings
from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import SQLiteStore


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    import services.storage.sqlite_store as sqlite_store_mod
    monkeypatch.setattr(sqlite_store_mod, "get_store", lambda path=None: store)
    monkeypatch.setattr(settings, "api_key", lambda: "sk-test")
    monkeypatch.setattr(settings, "model", lambda: "deepseek-v4.1")
    # The reviewer selects its arm from config before settings.model(); keep
    # this offline fixture on the same provider as its synthetic credential.
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])
    vyce = pytest.importorskip("services.ai.vyce_client")
    vyce.reset_state()
    yield TestClient(main.app), store
    vyce.reset_state()


def test_ai_status_reports_provider(monkeypatch, client):
    api_client, _ = client
    monkeypatch.setattr(settings, "api_key", lambda: "")
    body = api_client.get("/api/ict/ai/status").json()
    assert body["provider"]["enabled"] is False
    assert body["provider"]["key_env"] == "METATRADER_DASH_AI3_API_KEY"
    assert "sk-" not in json.dumps(body)
    assert body["shadow"]["gate_ready"] is False and body["shadow"]["labelled"] == 0


def test_ai_reviews_feed(client):
    api_client, store = client
    store.insert_ai_review({"idea_id": "id-1", "input_hash": "h", "status": "valid", "verdict": "aguardar",
                            "conviction": "media", "reasons": [], "risks": [], "missing": [],
                            "prompt_version": "ict-review-v1", "model": "deepseek-v4.1", "source": "worker",
                            "tokens": 10, "latency_ms": 100})
    body = api_client.get("/api/ict/ai/reviews").json()
    assert body["counts"]["valid"] == 1
    assert body["items"][0]["verdict"] == "aguardar"
    assert "input_hash" not in body["items"][0]  # internal cache key stays internal


def test_on_demand_review_not_found(client):
    api_client, _ = client
    assert api_client.post("/api/ict/ai/review/missing").status_code == 404


def test_on_demand_review_not_configured(monkeypatch, client):
    api_client, store = client
    monkeypatch.setattr(settings, "api_key", lambda: "")
    monkeypatch.setattr(settings, "api_key_3", lambda: "")  # NVIDIA is now the default provider
    store.upsert_ideas([{"idea_id": "id-1", "source": "live", "symbol": "EURUSD", "timeframe": "M15",
                         "direction": "long", "state": "armada", "tracking": True, "score": 70}])
    body = api_client.post("/api/ict/ai/review/id-1").json()
    assert body["status"] == "not_configured"
    assert body["review"] is None


def test_on_demand_review_valid(monkeypatch, client):
    import sys
    api_client, store = client
    sys.modules["services.ict.ai_reviewer"].AiReviewer  # imported for side effect of the route module
    from services.ict import review_payload
    idea = {"idea_id": "id-1", "source": "live", "symbol": "EURUSD", "canonical_symbol": "EURUSD",
            "timeframe": "M15", "direction": "long", "state": "armada", "score": 78, "tier": "A",
            "detected_at": "2026-10-23 15:45:00", "digits": 5, "suppressed": False,
            "zone": {"kind": "OB", "top": 1.08560, "bottom": 1.08480},
            "levels": {"entry_ref": 1.08560, "stop": 1.08440, "atr": 0.0012,
                       "targets": [{"name": "PDH", "price": 1.08790, "r": 1.92}]},
            "sweep": {"pool": "PDL", "pool_class": "htf"}, "mss": {"type": "CHOCH"},
            "leg": {"zone_retracement": 0.68}, "dealing_range": {"position": "discount"},
            "features": {"rr": 1.92, "disp_fvg": True, "in_ote": True, "zone_retracement": 0.68,
                         "htf_bias_source": "htf", "edgefinder": "aligned", "mss_type": "CHOCH",
                         "bars_sweep_to_mss": 5, "sweep_wick_atr": 0.4, "raid_bars": 1, "disp_atr": 2.1,
                         "zone_height_atr": 0.67, "killzone_at_mss": "london_kz"},
            "confluent": [], "probability": {"p": 0.34, "group_n": 184, "group_ci95": [0.27, 0.41], "exp_r": 0.05}}
    store.upsert_ideas([idea])
    payload = review_payload.build_payload(idea)
    reply = json.dumps({"verdict": "aguardar", "conviction": "media",
                        "reasons": [{"text": "Sweep da PDL com displacement de 2.1 ATR", "fields": ["sweep.pool"]}],
                        "risks": [], "missing": [],
                        "summary": "Compra no OTE após sweep da PDL. Esperar confirmação antes de operar."})
    import services.ai.vyce_client as vyce
    monkeypatch.setattr(vyce, "_post", lambda *a, **k: {"choices": [{"message": {"content": reply}}],
                                                        "usage": {"total_tokens": 42}})
    body = api_client.post("/api/ict/ai/review/id-1").json()
    assert body["status"] == "valid" and body["review"]["verdict"] == "aguardar"
    # The board view now carries the review.
    detail = api_client.get("/api/ict/ideas/id-1").json()
    assert detail["ai_review"]["verdict"] == "aguardar"


def test_idea_view_carries_ai_review(client):
    api_client, store = client
    store.insert_ai_review({"idea_id": "id-1", "input_hash": "h", "status": "valid", "verdict": "operar",
                            "conviction": "alta", "reasons": [], "risks": [], "missing": [],
                            "prompt_version": "ict-review-v1", "model": "deepseek-v4.1", "summary": "ok",
                            "source": "worker", "tokens": 10, "latency_ms": 100})
    idea = {"idea_id": "id-1", "source": "live", "state": "armada", "tracking": True, "levels": {}, "confluent": [], "state_label": "Armada"}
    view = main._idea_view(idea, 0.0, {})
    assert view["ai_review"]["verdict"] == "operar"
    resolved = main._idea_view({**idea, "state": "alvo"}, 0.0, {})
    assert resolved["ai_review"] is None


def test_shadow_comparison_gate_needs_100_labelled(client):
    import time
    api_client, store = client
    idea = {"idea_id": "i1", "source": "live", "symbol": "EURUSD", "timeframe": "M15",
            "state": "alvo", "outcome": "alvo", "result_r": 1.9, "limit_r": 1.9}
    store.upsert_ideas([{**idea, "state": "armada", "outcome": None, "result_r": None}])
    store.insert_ai_review({"idea_id": "i1", "input_hash": "h1", "status": "valid", "verdict": "operar",
                            "conviction": "alta", "reasons": [], "risks": [], "missing": [],
                            "prompt_version": "ict-review-v2", "model": "deepseek-v4.1",
                             "cohort_id": main.config.ICT_AI_COHORT_ID, "review_stage": "armada",
                             "dispatch_started_at_epoch": time.time(),
                             "source": "worker", "tokens": 1, "latency_ms": 1})
    store.upsert_ideas([idea])
    body = api_client.get("/api/ict/ai/status").json()
    assert body["shadow"]["labelled"] == 1 and body["shadow"]["gate_ready"] is False


def test_command_hides_retired_rows_from_active_health(monkeypatch, client):
    api_client, store = client
    import config
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    for model in ("deepseek-4.1-flash-1017", "gpt-5.6-sol"):
        store.insert_ai_review({"idea_id": f"i-{model}", "input_hash": model, "status": "valid", "verdict": "aguardar",
                                "conviction": "media", "reasons": [], "risks": [], "missing": [],
                                "prompt_version": "v1", "model": model, "source": "worker", "tokens": 1, "latency_ms": 1})
    body = api_client.get("/api/ict/ai/command").json()
    assert [entry["model"] for entry in body["models"]] == ["deepseek-4.1-flash-1017"]
    assert [entry["model"] for entry in body["current_tech"]] == ["deepseek-4.1-flash-1017"]
