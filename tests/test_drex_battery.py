"""Drex battery (Phase D): config knobs, atomic question set, policy factors, unlimited budget."""
from __future__ import annotations

import config


def test_drex_battery_config_defaults():
    assert config.DREX_BATTERY_ENABLED is True
    assert config.DREX_BUDGET_UNLIMITED is True
    assert config.DREX_POLICY_NEWS_RISK_MAX == 0.7
    assert config.DREX_POLICY_MIN_SWEEP_QUALITY == 2
    assert config.DREX_POLICY_MIN_DISPLACEMENT == 0.4
    assert config.DREX_POLICY_MIN_ZONE_QUALITY == 1
    assert config.DREX_POLICY_MIN_SESSION_QUALITY == 1


# ---------------------------------------------------------- battery questions
def test_battery_questions_shape():
    from services.ai.drex_adapter import battery_questions
    qs = battery_questions()
    assert qs["regime"]["type"] == "choice"
    assert set(qs["regime"]["criteria"]) == {"tendencia", "reversao", "caotico"}
    assert qs["sweep_quality"]["type"] == "score"
    assert qs["news_risk"]["type"] == "score"
    assert qs["session_quality"]["type"] == "score"
    assert qs["zone_quality"]["type"] == "score"
    assert qs["displacement_strength"]["type"] == "score"
