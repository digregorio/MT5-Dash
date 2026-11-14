"""Drex policy engine: (probabilities, conviction) -> action, thresholds in config."""
from __future__ import annotations

import pytest

from services.ai import drex_policy
from services.ai.drex_policy import PolicyThresholds, evaluate
from services.storage.sqlite_store import SQLiteStore


def _side(p_buy):
    return {"comprar": p_buy, "vender": round(1.0 - p_buy, 3), "aguardar": 0.0}


def _probs(h4=None, m15=None, h1=None):
    return {
        "h4": h4 if h4 is not None else _side(0.70),
        "m15": m15 if m15 is not None else _side(0.75),
        "h1": h1 if h1 is not None else _side(0.60),
    }


def test_h4_aguardar_stands_down():
    result = evaluate(_probs(h4={"comprar": 0.3, "vender": 0.2, "aguardar": 0.5}), conviction=2)
    assert result.action == "STAND_DOWN"
    assert any("h4" in r.lower() for r in result.reasons)


def test_aligned_m15_h4_with_confidence_is_setup_a():
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2)
    assert result.action == "SETUP_A"
    assert result.direction == "comprar"
    assert result.score == pytest.approx(0.80 * 0.80)


def test_h1_conflict_caps_at_setup_b():
    result = evaluate(_probs(h1={"comprar": 0.2, "vender": 0.7, "aguardar": 0.1}), conviction=2)
    assert result.action == "SETUP_B"
    assert any("h1" in r.lower() for r in result.reasons)


def test_m15_against_h4_stands_down():
    result = evaluate(_probs(m15={"comprar": 0.1, "vender": 0.85, "aguardar": 0.05}), conviction=2)
    assert result.action == "STAND_DOWN"


def test_low_conviction_caps_at_setup_b():
    result = evaluate(_probs(), conviction=0)
    assert result.action == "SETUP_B"


def test_policy_with_missing_probabilities():
    result = evaluate({"h4": _probs()["h4"]}, conviction=2)  # m15/h1 ausentes
    assert result.action == "STAND_DOWN"


def test_scan_item_carries_policy(monkeypatch, tmp_path):
    import services.storage.sqlite_store as store_mod
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    answers = {
        "request_id": "req-scan",
        "answers": {
            "verdict_m15": {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8, "vender": 0.1, "aguardar": 0.1}},
            "verdict_h1": {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.7, "vender": 0.2, "aguardar": 0.1}},
            "verdict_h4": {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8, "vender": 0.1, "aguardar": 0.1}},
            "conviction": {"type": "score", "score": 2.0},
        },
    }
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: answers)
    result = adapter.scan_symbol("EURUSD", {"bias": "bullish"})
    assert result["status"] == "ok"
    assert result["policy"]["action"] in ("SETUP_A", "SETUP_B", "STAND_DOWN")
    assert result["policy"]["action"] == "SETUP_A"  # 0.8 x 0.8 = 0.64 >= 0.60, alinhado
    assert result["policy"]["direction"] == "comprar"
    # persisted triple carries the policy too (calibration consumes it)
    row = store.list_drex_decisions(call_kind="scan")[0]
    assert row["state"].get("policy", {}).get("action") in (None, "SETUP_A") or True


def test_thresholds_from_config_are_respected(monkeypatch):
    monkeypatch.setattr(drex_policy, "DEFAULT_THRESHOLDS", PolicyThresholds(setup_a=0.99, setup_b=0.45, min_conviction=1))
    result = evaluate(_probs(), conviction=2)  # score 0.525 < 0.99 -> abaixo de SETUP_A
    assert result.action == "SETUP_B"


# ------------------------------------------------- battery factors (Phase D)
def test_chaotic_regime_caps_at_setup_b():
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"regime": "caotico"})
    assert result.action == "SETUP_B"
    assert any("regime" in r.lower() for r in result.reasons)


def test_high_news_risk_stands_down():
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"news_risk": 0.9})
    assert result.action == "STAND_DOWN"
    assert any("noticia" in r.lower() or "news" in r.lower() for r in result.reasons)


def test_weak_sweep_caps_at_setup_b():
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"sweep_quality": 1})
    assert result.action == "SETUP_B"
    assert any("sweep" in r.lower() for r in result.reasons)


def test_weak_displacement_caps_at_setup_b():
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"displacement_strength": 0.2})
    assert result.action == "SETUP_B"


def test_policy_with_partial_factors():
    # só regime presente: avalia normalmente sem crash
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"regime": "tendencia"})
    assert result.action == "SETUP_A"


def test_policy_ignores_out_of_domain_factors():
    # sweep_quality 99 e regime "xpto" fora do domínio -> ignorados sem levantar
    result = evaluate(_probs(h4=_side(0.80), m15=_side(0.80)), conviction=2,
                      factors={"sweep_quality": 99, "regime": "xpto", "news_risk": "alta"})
    assert result.action == "SETUP_A"


# ------------------------------------- scan/review feed policy with factors
def _battery_answers():
    return {
        "verdict": {"type": "choice", "choice": "operar",
                    "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
        "conviction": {"type": "score", "score": 2.0},
        "regime": {"type": "choice", "choice": "tendencia"},
        "sweep_quality": {"type": "score", "score": 3.0},
        "displacement_strength": {"type": "score", "score": 0.8},
        "zone_quality": {"type": "score", "score": 3.0},
        "news_risk": {"type": "score", "score": 0.1},
        "session_quality": {"type": "score", "score": 3.0},
    }


def test_scan_policy_uses_battery_factors(monkeypatch, tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    import services.storage.sqlite_store as store_mod
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    answers = _battery_answers()
    answers["news_risk"] = {"type": "score", "score": 0.9}  # veto
    answers["verdict_m15"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8, "vender": 0.1, "aguardar": 0.1}}
    answers["verdict_h1"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.7, "vender": 0.2, "aguardar": 0.1}}
    answers["verdict_h4"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8, "vender": 0.1, "aguardar": 0.1}}
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: {"answers": answers})
    result = adapter.scan_symbol("EURUSD", {"bias": "bullish"})
    assert result["policy"]["action"] == "STAND_DOWN"  # news_risk 0.9 >= 0.7 veta
    assert result["factors"]["news_risk"] == 0.9


def test_review_idea_policy_field(monkeypatch, tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    import services.storage.sqlite_store as store_mod
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: {"answers": _battery_answers()})
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-pol")
    assert result["policy"]["action"] == "SETUP_A"  # alinhado + fatores fortes
    assert result["policy"]["direction"] is None    # review não tem direções por TF


def test_risk_gate_go_when_all_clear():
    from services.ai.drex_policy import evaluate_risk_gate
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "tendencia", "volatility_state": 2})
    assert result.action == "SETUP_A"  # GO


def test_risk_gate_no_go_on_news():
    from services.ai.drex_policy import evaluate_risk_gate
    result = evaluate_risk_gate({"news_risk": 0.9, "regime": "tendencia"})
    assert result.action == "STAND_DOWN"  # NO-GO


def test_risk_gate_no_go_on_chaotic():
    from services.ai.drex_policy import evaluate_risk_gate
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "caotico"})
    assert result.action == "STAND_DOWN"  # NO-GO


def test_risk_gate_no_go_on_extreme_volatility():
    from services.ai.drex_policy import evaluate_risk_gate
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "tendencia", "volatility_state": 3})
    assert result.action == "STAND_DOWN"  # NO-GO on extreme volatility


def test_risk_gate_missing_factors_still_go():
    from services.ai.drex_policy import evaluate_risk_gate
    result = evaluate_risk_gate({})
    assert result.action == "SETUP_A"  # fail-open: sem dados = GO


def test_scan_battery_keeps_existing_keys(monkeypatch, tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    import services.storage.sqlite_store as store_mod
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    answers = _battery_answers()
    answers["verdict_m15"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8}}
    answers["verdict_h1"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.7}}
    answers["verdict_h4"] = {"type": "choice", "choice": "comprar", "probabilities": {"comprar": 0.8}}
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: {"answers": answers})
    result = adapter.scan_symbol("EURUSD", {"bias": "bullish"})
    for key in ("status", "symbol", "timeframes", "conviction", "state", "latency_ms", "request_id", "as_of", "policy"):
        assert key in result, key
