"""Server-derived plan enablement + the removed redundant UI toggle."""
from __future__ import annotations

from services.automation_domain import AutomationPlan


def test_plan_enabled_is_derived_from_rules():
    """Saving IS activation: any configured rule forces enabled=true (the UI
    toggle was removed — a stale enabled=false payload must not disable a
    fully configured plan)."""
    plan = AutomationPlan.parse({"enabled": False, "take_profit_enabled": True, "take_profit_value": 50.0})
    assert plan.enabled is True
    plan2 = AutomationPlan.parse({"enabled": True, "stop_loss_enabled": True, "stop_loss_value": 10.0})
    assert plan2.enabled is True


def test_empty_plan_is_disabled_even_if_enabled_sent():
    """An empty payload (all switches off) stays disabled regardless of enabled."""
    plan = AutomationPlan.parse({"enabled": True})
    assert plan.enabled is False


def test_revert_to_disabled_stays_disabled():
    """All switches off → derived enabled stays False (Desativar still works)."""
    plan = AutomationPlan.parse({"enabled": True, "take_profit_enabled": False, "take_profit_value": 50.0})
    assert plan.enabled is False
