"""Regression guards for the reported 'SL re-enables after disable' bug.

Root causes covered here (all reproduced before the fix):
- deactivate sent only ``enabled=false`` while rule flags stayed true, and the
  backend derives ``enabled`` from the flags, so the plan was re-armed;
- the plan revision included volatile arm markers, so the watch's auto-arm
  changed the revision under an in-flight save (spurious plan_revision_changed
  -> revert_to_disabled wiping the freshly saved plan);
- SL/TP accepted the wrong sign (a positive SL fires while still in profit);
- replacing an armed TP plan with a plan that has no TP rule left the
  broker-side TP installed.
"""
import time
from dataclasses import asdict

import pytest

from services.automation_control import AutomationControl
from services.automation_domain import AutomationPlan
from services.automation_repository import AutomationRepository


def sample(profit=0, equity=1000, tickets=None, **extra):
    tickets = [10, 11] if tickets is None else tickets
    return {'profit': profit, 'equity': equity, 'tickets': tickets,
            'positions_count': len(tickets), 'login': 123, 'server': 'test-demo',
            'observed_at': time.time(), **extra}


@pytest.fixture
def control(tmp_path):
    return AutomationControl(AutomationRepository(tmp_path / 'automation.json'))


def test_only_enabled_false_never_disables_rules():
    """Documents why deactivate must clear the flags: parse derives enabled."""
    plan = AutomationPlan.parse({'enabled': False, 'stop_loss_enabled': True,
                                 'stop_loss_value': -50, 'equity_seeker_enabled': True,
                                 'equity_seeker_target': 125})
    assert plan.enabled is True
    assert plan.rules() == ['stop_loss', 'equity_seeker']


def test_disabling_every_rule_stays_disabled_after_reload(control):
    """The toggle-off + save flow (SL off, equity kept) must persist."""
    control.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': -50,
                          'equity_seeker_enabled': True, 'equity_seeker_target': 125})
    control.arm(True, sample())
    control.replace_plan({'stop_loss_enabled': False, 'stop_loss_value': None,
                          'equity_seeker_enabled': True, 'equity_seeker_target': 125})
    reloaded = AutomationControl(control.repository)
    assert reloaded.plan.stop_loss_enabled is False
    assert reloaded.plan.take_profit_enabled is False
    assert reloaded.plan.equity_seeker_enabled is True
    assert reloaded.plan.rules() == ['equity_seeker']
    assert reloaded.plan.enabled is True  # derived from the remaining rule only


def test_all_rules_off_disables_plan(control):
    control.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': -50})
    control.arm(True, sample())
    control.replace_plan({'stop_loss_enabled': False, 'stop_loss_value': None,
                          'take_profit_enabled': False, 'take_profit_value': None,
                          'seek_zero_enabled': False,
                          'equity_seeker_enabled': False, 'equity_seeker_target': None})
    assert control.plan.enabled is False
    assert control.plan.rules() == []
    assert control.runtime.armed is False


def test_positive_stop_loss_and_negative_take_profit_are_rejected(control):
    assert control.validate({'stop_loss_enabled': True, 'stop_loss_value': 50})['valid'] is False
    assert control.validate({'stop_loss_enabled': True, 'stop_loss_value': 0})['valid'] is False
    assert control.validate({'take_profit_enabled': True, 'take_profit_value': -50})['valid'] is False
    assert control.validate({'take_profit_enabled': True, 'take_profit_value': 0})['valid'] is False
    assert control.validate({'stop_loss_enabled': True, 'stop_loss_value': -50})['valid'] is True
    assert control.validate({'take_profit_enabled': True, 'take_profit_value': 50})['valid'] is True
    with pytest.raises(ValueError):
        control.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': 50})


def test_revision_is_stable_across_arm_markers(control):
    control.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': -50})
    before = control.revision
    control.arm(True, sample())
    assert control.runtime.armed is True
    assert control.revision == before  # markers must not move the revision
    # A concurrent auto-arm therefore cannot turn this save into a failure.
    control.arm(True, sample(), revision=before)
    assert control.runtime.armed is True


def test_replacing_armed_tp_plan_without_tp_rule_removes_broker_tp(tmp_path):
    calls = []
    ctl = AutomationControl(AutomationRepository(tmp_path / 'a.json'),
                            on_disarm=lambda: calls.append(1))
    ctl.replace_plan({'take_profit_enabled': True, 'take_profit_value': 100})
    ctl.arm(True, sample())
    ctl.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': -50})
    assert len(calls) == 1


def test_replacing_with_new_tp_rule_does_not_remove_before_install(tmp_path):
    calls = []
    ctl = AutomationControl(AutomationRepository(tmp_path / 'a.json'),
                            on_disarm=lambda: calls.append(1))
    ctl.replace_plan({'take_profit_enabled': True, 'take_profit_value': 100})
    ctl.arm(True, sample())
    ctl.replace_plan({'take_profit_enabled': True, 'take_profit_value': 200})
    assert calls == []  # the new target reinstalls over the old one


def test_failed_arm_revert_also_removes_broker_tp(tmp_path):
    calls = []
    ctl = AutomationControl(AutomationRepository(tmp_path / 'a.json'),
                            on_disarm=lambda: calls.append(1))
    ctl.replace_plan({'take_profit_enabled': True, 'take_profit_value': 100})
    ctl.revert_to_disabled()
    assert ctl.plan.rules() == []
    assert len(calls) == 1


def test_deactivate_payload_shape_round_trips_through_backend(control):
    """The fixed deactivate body (all flags false) parses to a disabled plan."""
    control.replace_plan({'stop_loss_enabled': True, 'stop_loss_value': -50,
                          'equity_seeker_enabled': True, 'equity_seeker_target': 125})
    persisted = asdict(control.plan)
    payload = {**persisted, 'enabled': False}
    for key in payload:
        if key.endswith('_enabled'):
            payload[key] = False
    parsed = AutomationPlan.parse(payload)
    assert parsed.enabled is False
    assert parsed.rules() == []
