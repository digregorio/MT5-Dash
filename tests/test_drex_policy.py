"""Drex policy engine: (probabilities, conviction) -> action, thresholds in config."""
from __future__ import annotations

import pytest

from services.ai import drex_policy
from services.ai.drex_policy import PolicyThresholds, evaluate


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


def test_thresholds_from_config_are_respected(monkeypatch):
    monkeypatch.setattr(drex_policy, "DEFAULT_THRESHOLDS", PolicyThresholds(setup_a=0.99, setup_b=0.45, min_conviction=1))
    result = evaluate(_probs(), conviction=2)  # score 0.525 < 0.99 -> abaixo de SETUP_A
    assert result.action == "SETUP_B"
