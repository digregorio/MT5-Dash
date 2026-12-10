"""Independent-review P1 reproductions; offline, observed outcomes only."""
import json
import math
from datetime import datetime, timedelta, timezone

import pytest

import config
from services.ai import settings
from services.ict import analysis, calibration, costs, shadow
from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import SQLiteStore
from tests.test_ict_ai_reviewer import FakeClient, VALID_REPLY, make_idea


def economic_sample():
    rows = []
    for i in range(600):
        at = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
        win = i % 2 == 0
        rows.append({"idea_id": f"i{i}", "timeframe": "H1", "score": 90 if win else 55,
                     "detected_at": at.isoformat(), "resolved_at": (at + timedelta(minutes=30)).isoformat(),
                     "outcome": "alvo" if win else "stop", "result_r": 2 if win else -1,
                     "trade": {"rr": 2}, "features": {"rr": 2},
                     "limit_outcome": "alvo" if win else "stop", "limit_r": 2 if win else -1,
                     "limit_trade": {"rr": 2, "at": (at + timedelta(minutes=20)).isoformat()}})
    return rows


@pytest.mark.parametrize("kind,r_key", [("m5", "result_r"), ("limit", "limit_r")])
@pytest.mark.parametrize("missing", [None, float("nan"), float("inf"), "bad"])
def test_classification_can_ship_but_unobserved_payoffs_cannot_gate(kind, r_key, missing):
    rows = economic_sample()
    for row in rows:
        row[r_key] = missing
    model = calibration.train(rows, kind=kind, min_train=60)
    assert model["ship"] is True, model["reason"]
    assert model["gate_ready"] is False
    assert model["validation"]["observed_r_n"] == 0
    assert model["validation"]["top_fifth_r"] is None


def test_a_handful_of_observed_returns_cannot_validate_economic_gate():
    rows = economic_sample()
    for row in rows[2:]:
        row["result_r"] = None
    model = calibration.train(rows, kind="m5", min_train=60)
    assert model["ship"] is True and model["gate_ready"] is False
    assert model["validation"]["observed_r_n"] == 0  # first two are in-sample only


@pytest.mark.parametrize("kind,expected_rr", [("m5", 1.0), ("limit", 3.0)])
def test_prediction_prior_and_expectancy_use_the_selected_arm_payoff(kind, expected_rr):
    # A calibrated probability of about .476 at planned RR=2 used to publish
    # +.428R, despite the actual confirmed RR=1 producing negative expectancy.
    width = len(calibration.MODEL_FEATURES)
    model = {"kind": kind, "ship": True, "gate_ready": True, "coef": [0.0] * width,
             "mean": [0.0] * width, "std": [1.0] * width,
             "intercept": math.log(1.0 / 3.0), "groups": {}}
    idea = {"features": {"rr": 2}, "trade": {"rr": 1}, "confirmation": {"rr": 1},
            "limit_trade": {"rr": 3}, "state": "confirmada"}
    pred = calibration.predict(model, idea)
    assert pred["rr"] == expected_rr
    assert pred["prior"] == round(1 / (1 + expected_rr), 4)
    assert pred["p"] == pytest.approx(1 / (1 + 3 * expected_rr), abs=0.0001)
    assert pred["exp_r"] == round(pred["p"] * expected_rr - (1 - pred["p"]), 3)


def test_confirmation_rr_is_used_without_completed_trade_and_invalid_rr_fails_closed():
    model = {"kind": "m5", "gate_ready": True, "groups": {"*|*": {"n": 100, "rate": .45}}}
    idea = {"state": "confirmada", "features": {"rr": 2}, "confirmation": {"rr": 1}}
    assert calibration.predict(model, idea)["exp_r"] == -.1
    idea["confirmation"]["rr"] = float("nan")
    pred = calibration.predict(model, idea)
    assert pred.get("exp_r") is None and pred["gate_ready"] is False


def test_training_offsets_use_m5_rr_not_limit_or_planned_rr(monkeypatch):
    rows = economic_sample()
    for row in rows:
        row["trade"]["rr"] = 1
        row["limit_trade"]["rr"] = 3
    offsets = []
    real_fit = calibration.fit_logistic

    def record_fit(*args, **kwargs):
        offsets.extend(kwargs["offset"].tolist())
        return real_fit(*args, **kwargs)

    monkeypatch.setattr(calibration, "fit_logistic", record_fit)
    calibration.train(rows, kind="m5", min_train=60)
    assert offsets and set(offsets) == {0.0}


@pytest.mark.parametrize("unavailable", ["credentials", "breaker"])
def test_unavailable_arm_cannot_starve_sixth_healthy_review(tmp_path, monkeypatch, unavailable):
    monkeypatch.setattr(config, "ICT_AI_ENABLED", True)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["audit-a", "audit-b"])
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 100)
    monkeypatch.setattr(settings, "api_key", lambda: "offline")
    monkeypatch.setattr(settings, "provider_for", lambda arm: (
        "" if arm == "audit-b" and unavailable == "credentials" else "offline", arm))
    monkeypatch.setattr(settings, "fallback_model_for", lambda arm: "")
    client = FakeClient([VALID_REPLY] * 20)
    client.breaker_state = lambda base=None, **kw: {"open": base == "audit-b" and unavailable == "breaker"}
    store = SQLiteStore(tmp_path / "reviews.sqlite")
    reviewer = AiReviewer(store, client=client)
    store.upsert_ideas([make_idea(idea_id=f"id-{i}") for i in range(6)])
    assert [reviewer.run_cycle(limit=5) for _ in range(3)] == [5, 1, 0]
    rows = store.latest_ai_reviews(limit=30)
    assert {r["idea_id"] for r in rows if r["model"] == "audit-a"} == {f"id-{i}" for i in range(6)}
    # Once recovered, the second arm must still catch up: unavailable != cached.
    monkeypatch.setattr(settings, "provider_for", lambda arm: ("offline", arm))
    client.breaker_state = lambda base=None, **kw: {"open": False}
    assert reviewer.run_cycle(limit=5) == 5
    assert reviewer.run_cycle(limit=5) == 1


def review(i, model, prompt, verdict, r):
    return {"idea_id": str(i), "model": model, "prompt_version": prompt, "status": "valid",
            "verdict": verdict, "outcome": "alvo" if r > 0 else "stop", "result_r": r}


def test_repeated_models_and_prompts_cannot_inflate_fifteen_ideas_into_promotion(monkeypatch):
    monkeypatch.setattr(costs, "cost_r", lambda: .05)
    rows = [review(i, model, prompt, "operar" if i < 8 else "aguardar", 2 if i < 8 else -1)
            for i in range(15) for model in ("a", "b", "c", "d")
            for prompt in ("ict-review-v2", "ict-review-v3")]
    report, paired = shadow.shadow_report(rows), shadow.paired_v2v3(rows)
    assert report["labelled"] == 15
    assert paired["pairs"] == 15
    assert report["gate_ready"] is False
    assert shadow.promotion_decision(report, paired)["ready_for_human_approval"] is False


def test_paired_interval_and_effective_sample_do_not_shrink_when_models_are_cloned():
    rows = [review(i, "a", prompt, verdict, 2 if i % 2 == 0 else -1)
            for i in range(40) for prompt, verdict in (("ict-review-v2", "aguardar"), ("ict-review-v3", "operar"))]
    cloned = [dict(r, model=m) for r in rows for m in ("a", "b", "c", "d")]
    one, four = shadow.paired_v2v3(rows), shadow.paired_v2v3(cloned)
    assert four["pairs"] == one["pairs"] == 40
    assert four["diff_ci95"] == one["diff_ci95"]
    assert four["v3"]["n"] == one["v3"]["n"] == 40


def test_shadow_does_not_combine_disjoint_model_groups_to_meet_minimums():
    rows = [review(i, "a" if i < 50 else "b", "ict-review-v3", "operar" if i < 50 else "aguardar",
                   2 if i < 50 else -1) for i in range(100)]
    assert shadow.shadow_report(rows)["gate_ready"] is False


def test_lookahead_unilateral_future_setup_is_a_mismatch_even_with_common_ids():
    def extract(window, as_of):
        out = [{"setup_id": "causal", "features": {"x": 1}}]
        if len(window) > as_of + 1:
            out.append({"setup_id": "future", "features": {"x": 2}})
        return out

    report = analysis.lookahead_report([{"time": i} for i in range(5)], extract, min_bars=2)
    assert report["compared"] == 3
    assert report["ok"] is False and report["dropped_by_cap"] == 0
    assert len(report["mismatches"]) == 3


def test_cap_exemption_requires_same_missing_identity_in_both_uncapped_populations():
    def capped(window, as_of):
        return [{"setup_id": "a" if len(window) > as_of + 1 else "b", "features": {"x": 1}}]

    def uncapped(window, as_of):
        return [{"setup_id": sid, "features": {"x": 1}} for sid in ("a", "b")]

    report = analysis.lookahead_report([{"time": i} for i in range(5)], capped,
                                       min_bars=2, uncapped_extract=uncapped)
    # Proven cap drops alone still cannot satisfy the common-comparison minimum.
    assert report["ok"] is False and report["reason"] == "insufficient_data"
    assert report["dropped_by_cap"] == 6 and report["mismatches"] == []


@pytest.mark.parametrize("kind", ["m5", "limit"])
def test_resolved_arm_without_its_rr_cannot_borrow_planned_or_other_arm_rr(kind):
    idea = {"features": {"rr": 2}, "outcome": "alvo", "limit_outcome": "alvo"}
    idea["limit_trade" if kind == "m5" else "trade"] = {"rr": 5}
    model = {"kind": kind, "gate_ready": True, "groups": {"*|*": {"n": 100, "rate": .6}}}
    pred = calibration.predict(model, idea)
    assert pred.get("exp_r") is None and pred["gate_ready"] is False
    assert calibration.labelled([idea], kind) == []


@pytest.mark.parametrize("kind,r_key", [("m5", "result_r"), ("limit", "limit_r")])
def test_observed_returns_must_cover_oos_and_top_fifth_minimums(kind, r_key):
    rows = economic_sample()
    for row in rows[122:]:
        row[r_key] = None
    model = calibration.train(rows, kind=kind, min_train=60)
    assert model["ship"] is True and model["gate_ready"] is False
    assert model["validation"]["observed_r_n"] == 2
    # Honest, sufficiently observed economics still pass on BOTH arms.
    complete = calibration.train(economic_sample(), kind=kind, min_train=60)
    assert complete["gate_ready"] is True
    assert complete["validation"]["observed_r_n"] == 480


@pytest.mark.parametrize("kind", ["m5", "limit"])
@pytest.mark.parametrize("source", ["model", "group"])
def test_prediction_exposes_gross_net_and_cost_contract(kind, source, monkeypatch):
    monkeypatch.setattr(costs, "cost_r", lambda: .15)
    width = len(calibration.MODEL_FEATURES)
    model = {"kind": kind, "ship": source == "model", "gate_ready": True,
             "coef": [0.0] * width, "mean": [0.0] * width, "std": [1.0] * width,
             "intercept": 0.0, "groups": {"*|*": {"n": 100, "rate": .5}}}
    idea = {"features": {"rr": 5}, "trade": {"rr": 1}, "limit_trade": {"rr": 1}}
    pred = calibration.predict(model, idea)
    assert pred["source"] == ("model_unranked" if source == "model" else source)
    assert pred["exp_r"] == 0.0
    assert pred["cost_r"] == .15
    assert pred["exp_r_net"] == -.15


def test_shadow_interval_is_clustered_by_idea_not_review_row():
    rows = [review(i, "a", "ict-review-v3", "operar" if i < 60 else "aguardar",
                   2 if i % 2 == 0 else -1) for i in range(120)]
    clones = [dict(r, model=m) for r in rows for m in ("a", "b", "c", "d")]
    one, four = shadow.shadow_report(rows), shadow.shadow_report(clones)
    assert four["labelled"] == one["labelled"] == 120
    assert four["operate"] == one["operate"]
    assert four["skip"] == one["skip"]
    assert four["difference"] == one["difference"]


def test_paired_minimum_cannot_be_built_by_pooling_different_models():
    rows = [review(i, "a" if i < 20 else "b", prompt, "operar", 2)
            for i in range(40) for prompt in ("ict-review-v2", "ict-review-v3")]
    good = [review(i, "a", "ict-review-v3", "operar" if i < 50 else "aguardar",
                   2 if i < 50 else -1) for i in range(100)]
    paired = shadow.paired_v2v3(rows)
    assert paired["pairs"] == 40
    assert shadow.promotion_decision(shadow.shadow_report(good), paired)["ready_for_human_approval"] is False


def test_promotion_requires_paired_evidence_for_the_same_model_groups():
    good = [review(i, "a", "ict-review-v3", "operar" if i < 50 else "aguardar",
                   2 if i < 50 else -1) for i in range(100)]
    unrelated_pairs = [review(i, "b", prompt, "operar", 2)
                       for i in range(40) for prompt in ("ict-review-v2", "ict-review-v3")]
    report, paired = shadow.shadow_report(good), shadow.paired_v2v3(unrelated_pairs)
    assert report["gate_ready"] is True
    assert shadow.promotion_decision(report, paired)["ready_for_human_approval"] is False


@pytest.mark.parametrize("fallback", [False, True])
def test_executable_arm_does_not_require_unrelated_default_provider_key(tmp_path, monkeypatch, fallback):
    monkeypatch.setattr(config, "ICT_AI_ENABLED", True)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["audit-a"])
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 100)
    monkeypatch.setattr(settings, "api_key", lambda: "")
    monkeypatch.setattr(settings, "provider_for", lambda arm: (
        "offline" if not fallback or arm == "audit-fallback" else "", arm))
    monkeypatch.setattr(settings, "fallback_model_for", lambda arm: "audit-fallback" if fallback else "")
    store = SQLiteStore(tmp_path / "reviews.sqlite")
    store.upsert_ideas([make_idea(idea_id="i0")])
    client = FakeClient([VALID_REPLY])
    reviewer = AiReviewer(store, client=client)
    assert reviewer.run_cycle(limit=1) == 1
    assert client.calls[0]["model"] == ("audit-fallback" if fallback else "audit-a")
    row = store.latest_ai_reviews()[0]
    assert row["model"] == "audit-a" and row["via_fallback"] is fallback


@pytest.mark.parametrize("proof", ["unilateral", "changed"])
def test_uncapped_presence_or_feature_leak_is_not_a_cap_exemption(proof):
    def capped(window, as_of):
        rows = [{"setup_id": "common", "features": {"x": 1}}]
        if len(window) > as_of + 1:
            rows.append({"setup_id": "leak", "features": {"x": 1}})
        return rows

    def uncapped(window, as_of):
        if proof == "unilateral":
            return capped(window, as_of)
        return [{"setup_id": "common", "features": {"x": 1}},
                {"setup_id": "leak", "features": {"x": len(window)}}]

    report = analysis.lookahead_report([{"time": i} for i in range(5)], capped,
                                       min_bars=2, uncapped_extract=uncapped)
    assert report["compared"] == 3 and report["ok"] is False
    assert report["dropped_by_cap"] == 0 and len(report["mismatches"]) == 3


@pytest.mark.parametrize("kind", ["m5", "limit"])
@pytest.mark.parametrize("source", ["model", "group"])
def test_legacy_checkpoint_gate_flag_cannot_replace_observed_economic_evidence(kind, source):
    width = len(calibration.MODEL_FEATURES)
    model = {"model_version": 2, "kind": kind, "ship": source == "model", "gate_ready": True,
             "coef": [0.0] * width, "mean": [0.0] * width, "std": [1.0] * width,
             "intercept": 0.0, "groups": {"*|*": {"n": 100, "rate": .5}},
             "validation": {"oos_n": 480, "mean_r": .5, "top_fifth_r": 2}}
    pred = calibration.predict(json.loads(json.dumps(model)), {"features": {"rr": 2}})
    assert pred["p"] == pytest.approx(1 / 3 if source == "model" else .5, abs=.0001)
    assert "exp_r_net" in pred and pred["gate_ready"] is False
    assert pred["source"] == ("model_unranked" if source == "model" else "group")


@pytest.mark.parametrize("kind", ["m5", "limit"])
@pytest.mark.parametrize("damage", [None, "version", "missing_counts", "missing_minimums", "few_oos",
                                     "few_top", "zero_minimum", "nan_payoff"])
def test_persisted_gate_requires_versioned_complete_observed_evidence(kind, damage):
    model = calibration.train(economic_sample(), kind=kind, min_train=60)
    assert model["gate_ready"] is True
    validation = model["validation"]
    if damage == "version":
        validation.pop("economic_evidence_version", None)
    elif damage == "missing_counts":
        validation.pop("observed_r_n")
    elif damage == "missing_minimums":
        validation.pop("min_observed_r")
    elif damage == "few_oos":
        validation["observed_r_n"] = 2
    elif damage == "few_top":
        validation["top_fifth_observed_r_n"] = 2
    elif damage == "zero_minimum":
        validation["min_observed_r"] = validation["min_top_fifth_observed_r"] = 0
    elif damage == "nan_payoff":
        validation["top_fifth_net_r"] = float("nan")
    checkpoint = json.loads(json.dumps(model))
    pred = calibration.predict(checkpoint, {"features": {"rr": 2}, "score": 90})
    assert pred["p"] > .5  # descriptive model remains available, no retrain/migration
    assert pred["gate_ready"] is (damage is None)
    assert pred["source"] == ("model" if damage is None else "model_unranked")
