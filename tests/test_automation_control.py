import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from services.automation_control import AutomationControl
from services.automation_repository import AutomationPlan, AutomationRepository


def sample(profit=0, equity=1000, tickets=None, **extra):
    tickets = [10, 11] if tickets is None else tickets
    return {'profit': profit, 'equity': equity, 'tickets': tickets, 'positions_count': len(tickets),
            'login': 123, 'server': 'test-demo', 'observed_at': time.time(), **extra}


@pytest.fixture
def control(tmp_path):
    result = AutomationControl(AutomationRepository(tmp_path / 'automation.json'))
    result.replace_plan({'enabled': True, 'stop_loss': -50, 'take_profit': 100})
    return result


def confirmed(intent):
    return {'success': True, 'confirmed': True, 'remaining_tickets': []}


def test_persist_disabled_rules_without_reactivation(control):
    control.replace_plan({'enabled': True, 'take_profit_enabled': True, 'take_profit_value': 100,
                          'stop_loss_enabled': False, 'stop_loss_value': -50,
                          'seek_zero_trigger_positive_enabled': False, 'seek_zero_trigger_positive_value': 20})
    reloaded = AutomationControl(control.repository)
    assert reloaded.plan == control.plan
    assert not reloaded.plan.stop_loss_enabled
    assert not reloaded.plan.seek_zero_trigger_positive_enabled
    assert not reloaded.runtime.armed


@pytest.mark.parametrize('value', [True, float('nan'), float('inf'), 'invalid'])
def test_nonfinite_and_bool_rejected(control, value):
    assert not control.validate({'enabled': True, 'take_profit': value})['valid']


@pytest.mark.parametrize('account', [sample(profit=100), sample(profit=-50), sample(observed_at=1),
                                    sample(login=None), sample(equity=0)])
def test_invalid_or_already_reached_arm_blocked(control, account):
    with pytest.raises(ValueError): control.arm(True, account)
    assert not control.runtime.armed


def test_plan_revision_blocks_other_browser_edits(control):
    revision = control.revision
    control.replace_plan({'enabled': True, 'take_profit': 200})
    with pytest.raises(ValueError, match='revision'): control.arm(True, sample(), revision)


def test_confirmed_close_latches_and_reset_disarms(control):
    control.arm(True, sample())
    intents = []
    result = control.evaluate(sample(110), lambda intent: intents.append(intent) or confirmed(intent))
    assert result['rule'] == 'take_profit'
    assert intents[0]['tickets'] == [10, 11]
    assert control.snapshot()['state'] == 'cooldown'
    assert not control.runtime.armed
    control.evaluate(sample(120), lambda intent: pytest.fail('duplicate dispatch'))
    with pytest.raises(RuntimeError): control.arm(True, sample())
    control.reset()
    assert not control.runtime.armed and control.runtime.fired_rule is None


@pytest.mark.parametrize('result', [None, {'success': True}, {'success': True, 'confirmed': True, 'remaining_tickets': [10]},
                                   {'success': False, 'confirmed': False, 'remaining_tickets': None}])
def test_unknown_or_partial_outcome_never_retries(control, result):
    control.arm(True, sample())
    control.evaluate(sample(-60), lambda intent: result)
    assert control.runtime.last_error
    control.evaluate(sample(-70), lambda intent: pytest.fail('retry'))
    with pytest.raises(RuntimeError): control.replace_plan({'enabled': True, 'take_profit': 200})


def test_concurrent_evaluations_and_plan_changes_cannot_duplicate(control):
    entered, release = threading.Event(), threading.Event()
    calls = []
    def close(intent):
        calls.append(intent)
        entered.set()
        assert release.wait(2)
        return confirmed(intent)
    control.arm(True, sample())
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(control.evaluate, sample(110), close)
        assert entered.wait(2)
        assert not control.evaluate(sample(110), close)['triggered']
        with pytest.raises(RuntimeError): control.reset()
        with pytest.raises(RuntimeError): control.replace_plan({'enabled': False})
        control.arm(False)
        release.set()
        first.result()
    assert len(calls) == 1


def test_missing_position_telemetry_never_closes(control):
    control.arm(True, sample())
    bad = sample(150)
    del bad['tickets']
    assert not control.evaluate(bad, lambda intent: pytest.fail('invalid telemetry'))['triggered']


def test_account_switch_revokes_arm(control):
    control.arm(True, sample())
    result = control.evaluate(sample(150, login=124), lambda intent: pytest.fail('wrong account'))
    assert result['reason'] == 'account_changed_rearm_required'
    assert not control.runtime.armed


def test_flat_clears_old_seek_direction(control):
    control.replace_plan({'enabled': True, 'zero_recovery': -20, 'zero_protection': 20})
    control.arm(True, sample())
    control.evaluate(sample(-25), confirmed)
    assert control.runtime.seek_zero_side == 'negative'
    control.evaluate(sample(0, tickets=[]), confirmed)
    assert control.runtime.seek_zero_side is None


def test_flat_auto_disarms_and_new_trade_never_uses_stale_threshold(control):
    """Regression: an armed plan from a closed operation must not fire on the
    next trade. The sample is authoritative (validate_sample already ran), so
    a confirmed-flat read disarms and requires explicit re-arming."""
    assert control.auto_disarm_when_flat is True  # default from config
    control.arm(True, sample())  # previous trade: TP=100, SL=-50
    result = control.evaluate(sample(0, tickets=[]), confirmed)  # trade closed naturally
    assert result['reason'] == 'waiting_position'
    assert control.runtime.armed is False
    events = control.repository.list_events()
    assert any(e['event'] == 'auto_disarmed_flat' for e in events)
    # New trade opens with profit already beyond the old TP: must NOT close.
    result = control.evaluate(sample(150), lambda intent: pytest.fail('stale threshold closed the new trade'))
    assert result['triggered'] is False
    assert result['reason'] == 'not_authorized'


def test_flat_disarm_can_be_opted_out(control):
    control.auto_disarm_when_flat = False
    control.arm(True, sample())
    control.evaluate(sample(0, tickets=[]), confirmed)
    assert control.runtime.armed is True


def test_seek_zero_gap_closes_before_opposite_trigger_can_reassign(control):
    control.replace_plan({'enabled': True, 'zero_recovery': -20, 'zero_protection': 20})
    control.arm(True, sample())
    assert not control.evaluate(sample(-25), confirmed)['triggered']
    assert not control.evaluate(sample(-0.5), confirmed)['triggered']
    result = control.evaluate(sample(30), confirmed)
    assert result['rule'] == 'seek_zero'


def test_audit_failure_blocks_dispatch(control, monkeypatch):
    control.arm(True, sample())
    def fail(*args, **kwargs): raise OSError('disk full')
    monkeypatch.setattr(control.repository, 'append_event', fail)
    control.evaluate(sample(110), lambda intent: pytest.fail('unaudited dispatch'))
    assert not control.runtime.armed and 'audit_failed' in control.runtime.last_error


def test_corruption_never_falls_back_to_legacy(tmp_path):
    path = tmp_path / 'automation.json'
    path.write_text('{bad')
    (tmp_path / 'alerts_config.json').write_text(json.dumps({'automation': {'enabled': True, 'take_profit': 100}}))
    control = AutomationControl(AutomationRepository(path))
    assert not control.validate()['valid']
    assert not control.plan.enabled


def test_atomic_save_failure_preserves_file_and_disarms(control, monkeypatch):
    control.arm(True, sample())
    previous = control.repository.path.read_bytes()
    def fail(*args): raise OSError('replace failed')
    monkeypatch.setattr('services.automation_repository.os.replace', fail)
    with pytest.raises(OSError): control.replace_plan({'enabled': True, 'take_profit': 200})
    assert control.repository.path.read_bytes() == previous
    assert not control.runtime.armed


def test_thresholds_and_direction(control):
    control.replace_plan({'enabled': True, 'stop_loss_enabled': True, 'stop_loss_percentage': 5})
    assert control.snapshot(sample())['protections']['stop_loss']['threshold'] == -50
    control.arm(True, sample())
    assert control.evaluate(sample(-50), confirmed)['rule'] == 'stop_loss'
    control.reset()
    control.replace_plan({'enabled': True, 'equity_target': 1100})
    control.arm(True, sample())
    assert control.runtime.equity_side == 'up'
    assert control.evaluate(sample(100, equity=1100), confirmed)['rule'] == 'equity_seeker'
