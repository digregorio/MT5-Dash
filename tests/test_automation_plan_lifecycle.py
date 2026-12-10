"""Stale-rule lifecycle: flat must end the operation's scope, failed arms must
not persist enabled rules, and Take Profit / Equity Seeker must never share
a plan (single server-side TP installer)."""
from dataclasses import replace
import time

import pytest

from services.automation_control import AutomationControl
from services.automation_domain import AutomationPlan
from services.automation_repository import AutomationRepository


def sample(profit=0, equity=1000, tickets=None, **extra):
    tickets = [10, 11] if tickets is None else tickets
    return {'profit': profit, 'equity': equity, 'tickets': tickets, 'positions_count': len(tickets),
            'login': 123, 'server': 'test-demo', 'observed_at': time.time(), **extra}


@pytest.fixture
def control(tmp_path):
    return AutomationControl(AutomationRepository(tmp_path / 'automation.json'))


def test_take_profit_and_equity_seeker_cannot_coexist(control):
    result = control.validate({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100,
                               'equity_seeker_enabled': True, 'equity_seeker_target': 160})
    assert result['valid'] is False
    assert any('apenas um' in e for e in result['errors'])
    with pytest.raises(ValueError):
        control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100,
                              'equity_seeker_enabled': True, 'equity_seeker_target': 160})


def test_failed_arm_reverts_to_disabled_but_keeps_values(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.revert_to_disabled()
    assert control.plan.enabled is False
    assert control.plan.take_profit_enabled is False
    assert control.plan.take_profit_value == 100  # retry from draft, nothing operational
    assert control.plan.rules() == []
    assert control.runtime.armed is False


def test_manually_disarmed_plan_is_cleared_on_flat(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, sample())
    assert control.runtime.saw_position is True
    control.arm(False)  # operator pauses with positions open
    assert control.runtime.armed is False
    result = control.evaluate(sample(0, tickets=[]), lambda intent: pytest.fail('stale plan fired'))
    assert result['reason'] == 'waiting_position'
    assert control.plan.rules() == []  # consumed scope ended: no stale TP for the next trade
    assert control.plan.take_profit_enabled is False


def test_preconfigured_plan_survives_flat_until_first_arm(control):
    control.replace_plan({'enabled': True, 'equity_seeker_enabled': True, 'equity_seeker_target': 160})
    result = control.evaluate(sample(0, tickets=[]), lambda intent: pytest.fail('must not fire while flat'))
    assert result['reason'] == 'not_authorized'
    assert control.plan.equity_seeker_enabled is True  # never consumed: pre-configuration kept


def test_second_flat_after_clear_is_quiet(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, sample())
    control.evaluate(sample(0, tickets=[]), lambda intent: None)
    assert control.plan.rules() == []
    result = control.evaluate(sample(0, tickets=[]), lambda intent: pytest.fail('must not fire'))
    assert result['reason'] == 'not_authorized'


def test_plan_round_trip_keeps_lifecycle_booleans_typed():
    plan = AutomationPlan.parse({
        'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100,
        'has_been_armed': True, 'armed_at': 1234.5, 'operation_started': True,
    })
    restored = AutomationPlan.parse({**plan.__dict__})
    assert restored.has_been_armed is True
    assert restored.operation_started is True
    assert restored.armed_at == 1234.5
    assert restored.take_profit_value == 100


def test_recalculate_on_new_operation_defaults_on_and_round_trips():
    # Planos antigos (sem o campo) nascem com o recálculo ativado.
    assert AutomationPlan.parse({'take_profit_enabled': True, 'take_profit_value': 100}).recalculate_on_new_operation is True
    assert AutomationPlan().recalculate_on_new_operation is True
    off = AutomationPlan.parse({'take_profit_enabled': True, 'take_profit_value': 100,
                                'recalculate_on_new_operation': False})
    assert off.recalculate_on_new_operation is False
    assert AutomationPlan.parse({**off.__dict__}).recalculate_on_new_operation is False
    with pytest.raises(ValueError):
        AutomationPlan.parse({'take_profit_enabled': True, 'take_profit_value': 100,
                             'recalculate_on_new_operation': 'yes'})


def test_risk_block_keeps_plan_values_but_latches_auto_arm(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def get_automation_sample(self):
            return sample(0)

        def execute_automation_close(self, intent):
            pytest.fail('risk-blocked plan must never fire')

    control.replace_plan({'enabled': True, 'equity_seeker_enabled': True, 'equity_seeker_target': 160})
    snap = control.block_auto_arm('PRE_TRADE_RISK: drawdown 82.06% > limit 50.00% (base 224.07)')
    # O rascunho do operador fica intacto, mas nada fica operacional.
    assert control.plan.equity_seeker_enabled is True
    assert control.plan.equity_seeker_target == 160
    assert control.plan.risk_blocked is True
    assert snap['armed'] is False
    AutomationWatch(MT5(), control).cycle()
    assert control.runtime.armed is False  # o watch não re-arma por fora do gate
    # Um save explícito novo é o gesto que destrava (e refaz o gate no runtime).
    control.replace_plan({'enabled': True, 'equity_seeker_enabled': True, 'equity_seeker_target': 160})
    assert control.plan.risk_blocked is False


def test_risk_block_does_not_disarm_live_protection(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, sample())
    snap = control.block_auto_arm('PRE_TRADE_RISK: drawdown 82.06% > limit 50.00% (base 224.07)')
    assert control.runtime.armed is True  # proteção viva não é desligada pela recusa
    assert control.plan.risk_blocked is False
    assert snap['armed'] is True


def test_saved_plan_is_armed_by_the_watch_without_a_second_operator_step(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def get_automation_sample(self):
            return sample(0, tickets=[])

        def execute_automation_close(self, intent):
            pytest.fail('flat account must never close')

    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    watch = AutomationWatch(MT5(), control)
    watch.cycle()

    assert control.runtime.armed is True
    assert control.plan.has_been_armed is True
    assert control.plan.operation_started is False  # pre-configuration: no position seen yet


def test_preconfigured_saved_plan_survives_repeated_flat_reads(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def get_automation_sample(self):
            return sample(0, tickets=[])

        def execute_automation_close(self, intent):
            pytest.fail('flat account must never close')

    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    watch = AutomationWatch(MT5(), control)
    watch.cycle()
    watch.cycle()
    watch.cycle()

    assert control.plan.enabled is True
    assert control.plan.take_profit_enabled is True
    assert control.plan.take_profit_value == 100
    assert control.runtime.armed is True


def test_open_then_flat_zeroes_the_whole_plan(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def __init__(self):
            self.tickets = []

        def get_automation_sample(self):
            return sample(0, tickets=self.tickets)

        def execute_automation_close(self, intent):
            pytest.fail('below threshold must not close')

    mt5 = MT5()
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100,
                          'stop_loss_enabled': True, 'stop_loss_value': -50})
    watch = AutomationWatch(mt5, control)
    watch.cycle()  # saved while flat: armed, not started
    mt5.tickets = [10, 11]
    watch.cycle()  # first position seen: operation_started persisted
    assert control.plan.operation_started is True
    mt5.tickets = []
    watch.cycle()  # open -> flat ends the operation

    assert control.plan.enabled is False
    assert control.plan.rules() == []
    assert control.plan.has_been_armed is False
    assert control.plan.operation_started is False
    assert control.runtime.armed is False


def test_restart_while_flat_clears_a_finished_operation(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, sample())
    assert control.plan.operation_started is True
    # Simulate a worker restart long enough after the arm for cleanup to run.
    control.plan = control.repository.save(replace(control.plan, armed_at=time.time() - 30))
    restarted = AutomationControl(control.repository)
    restarted.evaluate(sample(0, tickets=[]), lambda intent: pytest.fail('must not fire'))
    assert restarted.plan.rules() == []
    assert restarted.plan.enabled is False


def test_watch_does_not_rearm_a_finished_plan_while_flat(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def get_automation_sample(self):
            return sample(0, tickets=[])

        def execute_automation_close(self, intent):
            pytest.fail('flat account must never close')

    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, sample())
    assert control.plan.operation_started is True
    control.plan = control.repository.save(replace(control.plan, armed_at=time.time() - 30))
    restarted = AutomationControl(control.repository)
    AutomationWatch(MT5(), restarted).cycle()

    assert restarted.runtime.armed is False
    assert restarted.plan.enabled is False
    assert restarted.plan.rules() == []


def test_reached_target_still_closes_when_the_broker_tp_cannot_be_installed(control):
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = True

        def __init__(self):
            self.sample = sample(0, tickets=[10, 11])
            self.closed = []

        def get_automation_sample(self):
            return self.sample

        def install_aggregate_take_profit(self, target, tickets=None):
            return {'success': False, 'installed': 0,
                    'errors': ['target_already_reached_before_tp_installation']}

        def execute_automation_close(self, intent):
            self.closed.append(intent)
            return {'success': True, 'confirmed': True, 'remaining_tickets': []}

    mt5 = MT5()
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100})
    control.arm(True, mt5.sample)
    mt5.sample = sample(100, tickets=[10, 11])
    AutomationWatch(mt5, control).cycle()

    assert len(mt5.closed) == 1
    assert control.runtime.fired_rule == 'take_profit'
    assert control.runtime.last_error is None


def test_restart_while_flat_preserves_a_preconfiguration(control):
    control.replace_plan({'enabled': True, 'equity_seeker_enabled': True, 'equity_seeker_target': 160})
    restarted = AutomationControl(control.repository)
    result = restarted.evaluate(sample(0, tickets=[]), lambda intent: pytest.fail('must not fire'))
    assert result['reason'] == 'not_authorized'
    assert restarted.plan.enabled is True
    assert restarted.plan.equity_seeker_enabled is True
    assert restarted.plan.operation_started is False
