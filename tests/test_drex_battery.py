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
