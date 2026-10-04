"""Protection coordinator v3: durable intent, one dispatch, explicit recovery."""
from dataclasses import asdict, dataclass
import hashlib
import json
import threading
import time
import uuid

from services.automation_domain import AutomationPlan, decide, thresholds, validate_sample
from services.automation_repository import AutomationRepository


@dataclass
class AutomationRuntime:
    armed: bool = False
    busy: bool = False
    fired_rule: str | None = None
    last_event: str | None = None
    last_error: str | None = None
    last_checked_at: float | None = None
    last_event_at: float | None = None
    initial_equity: float | None = None
    equity_side: str | None = None
    seek_zero_side: str | None = None
    account_key: str | None = None
    attempt_id: str | None = None


class AutomationControl:
    def __init__(self, repository=None, auto_disarm_when_flat=None):
        self.repository = repository or AutomationRepository()
        self._lock = threading.RLock()
        if auto_disarm_when_flat is None:
            from config import OPERATIONAL_AUTO_DISABLE_WHEN_FLAT
            auto_disarm_when_flat = OPERATIONAL_AUTO_DISABLE_WHEN_FLAT
        self.auto_disarm_when_flat = bool(auto_disarm_when_flat)
        self.runtime = AutomationRuntime()
        self.plan = self.repository.load()
        self.runtime.last_error = self.repository.load_error

    @property
    def revision(self):
        return hashlib.sha256(json.dumps(asdict(self.plan), sort_keys=True).encode()).hexdigest()

    def validate(self, payload=None):
        try:
            plan = AutomationPlan.parse(payload if payload is not None else asdict(self.plan))
            errors = plan.errors()
            if payload is None and self.repository.load_error:
                errors.append(self.repository.load_error)
            return {'valid': not errors, 'errors': errors, 'warnings': [], 'plan': asdict(plan), 'enabled_rules': plan.rules()}
        except ValueError as exc:
            return {'valid': False, 'errors': [str(exc)], 'warnings': [], 'plan': None, 'enabled_rules': []}

    def _event(self, event, **detail):
        at = time.time()
        self.repository.append_event({'event': event, 'at': at, 'armed': self.runtime.armed,
                                      'rule': self.runtime.fired_rule, 'attempt_id': self.runtime.attempt_id,
                                      'revision': self.revision, 'account_key': self.runtime.account_key,
                                      'error': self.runtime.last_error, 'detail': detail})
        self.runtime.last_event, self.runtime.last_event_at = event, at

    def replace_plan(self, payload):
        result = self.validate(payload)
        if not result['valid']:
            raise ValueError('; '.join(result['errors']))
        with self._lock:
            if self.runtime.busy:
                raise RuntimeError('execution_in_progress')
            if self.runtime.fired_rule and self.runtime.last_error:
                raise RuntimeError('manual_reset_required')
            self.runtime.armed = False
            self.plan = self.repository.save(AutomationPlan.parse(payload))
            self.runtime = AutomationRuntime()
            self._event('plan_saved', enabled_rules=self.plan.rules())
            return self.snapshot()

    def arm(self, value, account=None, revision=None):
        if type(value) is not bool:
            raise ValueError('armed must be boolean')
        with self._lock:
            r = self.runtime
            if not value:
                r.armed = False
                self._event('disarmed')
                return self.snapshot(account)
            if r.busy or r.fired_rule:
                raise RuntimeError('manual_reset_required')
            if revision is not None and revision != self.revision:
                raise ValueError('plan_revision_changed')
            validation = self.validate()
            if not validation['valid']:
                raise ValueError('Plano inválido: ' + '; '.join(validation['errors']))
            if not self.plan.enabled or not self.plan.rules():
                raise ValueError('Habilite ao menos uma proteção')
            key = validate_sample(account)
            limits = thresholds(self.plan, account['equity'])
            if self.plan.stop_loss_enabled and account['profit'] <= limits['stop_loss']:
                raise ValueError('Stop Loss já atingido; armamento recusado')
            if self.plan.take_profit_enabled and account['profit'] >= limits['take_profit']:
                raise ValueError('Take Profit já atingido; armamento recusado')
            if r.armed:
                if key != r.account_key:
                    raise ValueError('account_changed')
                return self.snapshot(account)
            r.account_key = key
            r.initial_equity = account['equity']
            target = self.plan.equity_seeker_target
            r.equity_side = ('up' if account['equity'] < target else 'down' if account['equity'] > target else None) if target else None
            r.seek_zero_side, r.last_error = None, None
            self._event('arm_authorized')  # audit must be durable before enabling
            r.armed = True
            self._event('armed')
            return self.snapshot(account)

    def reset(self):
        with self._lock:
            if self.runtime.busy:
                raise RuntimeError('execution_in_progress')
            self.runtime = AutomationRuntime()
            self._event('reset')
            return self.snapshot()

    def unavailable(self, error):
        with self._lock:
            if not self.runtime.fired_rule:
                self.runtime.last_error = str(error)

    def evaluate(self, account, execute):
        with self._lock:
            r = self.runtime
            r.last_checked_at = time.time()
            if r.busy:
                return {'triggered': False, 'reason': 'not_authorized'}
            # A confirmed-flat sample ends the operation's scope ENTIRELY — for
            # armed plans AND for a latched fired_rule from a fired close.
            # Keeping it latched froze the state in "cooldown" forever and
            # forced manual_reset_required on the next trade (the closed
            # operation's ticket history survived into the new one). This
            # branch runs BEFORE the armed/fired guard so a latched state is
            # cleared by the first flat read, not stuck behind it.
            if (account.get('positions_count') == 0 and self.auto_disarm_when_flat
                    and (r.armed or r.fired_rule)):
                try:
                    key = validate_sample(account)
                except ValueError as exc:
                    r.last_error = str(exc)
                    return {'triggered': False, 'reason': str(exc)}
                if key == r.account_key:
                    r.armed = False
                    r.fired_rule = None
                    r.attempt_id = None
                    r.seek_zero_side = None
                    r.equity_side = None
                    # Desativa completamente o que foi definido na operação
                    # anterior: um estado flat zera os switches do plano
                    # (enabled=False e cada regra desabilitada), impedindo que
                    # valores remanescentes (como TP/SL/Equity Seeker antigos)
                    # continuem configurados para a próxima operação.
                    empty_plan = AutomationPlan()
                    self.plan = self.repository.save(empty_plan)
                    self._event('auto_disarmed_flat', positions_count=0, plan_cleared=True)
                    return {'triggered': False, 'reason': 'waiting_position'}
            if r.fired_rule or not r.armed:
                return {'triggered': False, 'reason': 'not_authorized'}
            try:
                key = validate_sample(account)
                if key != r.account_key and r.armed:
                    r.armed = False
                    raise ValueError('account_changed_rearm_required')
            except ValueError as exc:
                r.last_error = str(exc)
                return {'triggered': False, 'reason': str(exc)}
            r.last_error = None
            if account['positions_count'] == 0:
                r.seek_zero_side = None
                r.equity_side = None
                if r.armed and self.auto_disarm_when_flat:
                    r.armed = False
                    self._event('auto_disarmed_flat', positions_count=0)
                return {'triggered': False, 'reason': 'waiting_position'}
            rule, r.equity_side, r.seek_zero_side = decide(self.plan, account, r.equity_side, r.seek_zero_side)
            if rule is None:
                return {'triggered': False}
            r.fired_rule, r.busy, r.armed = rule, True, False
            r.attempt_id = uuid.uuid4().hex
            intent = {'attempt_id': r.attempt_id, 'account_key': key, 'tickets': list(account['tickets']), 'revision': self.revision}
            try:
                self._event(f'{rule}_triggered', **intent, profit=account['profit'], equity=account['equity'])
            except Exception as exc:
                r.busy = False
                r.last_error = f'audit_failed: {exc}'
                return {'triggered': False, 'reason': r.last_error}
        # No automatic retry, including timeout or partial execution. Unknown
        # outcome remains latched until operator reconciliation and reset.
        try:
            result = execute(intent)
            confirmed = (isinstance(result, dict) and result.get('success') is True
                         and result.get('confirmed') is True and result.get('remaining_tickets') == [])
            with self._lock:
                r.last_error = None if confirmed else 'close_unconfirmed: ' + str(result)
                self._event(f'{rule}_close_confirmed' if confirmed else f'{rule}_close_failed', result=result)
            return {'triggered': True, 'rule': rule, 'result': result}
        except Exception as exc:
            with self._lock:
                r.last_error = str(exc)
                try:
                    self._event(f'{rule}_close_failed')
                except Exception:
                    r.last_error += '; audit_failed'
            return {'triggered': True, 'rule': rule, 'error': r.last_error}
        finally:
            with self._lock:
                r.busy = False
                # A failed close must remain visibly recoverable. The next
                # watch cycle can re-arm and retry without hiding open risk.
                if r.last_error and r.fired_rule:
                    r.armed = False

    def snapshot(self, account=None, *, worker_alive=True, mt5_connected=True, circuit_state=None):
        with self._lock:
            r, p = self.runtime, self.plan
            account = account or {}
            limits = thresholds(p, account.get('equity'))
            count = account.get('positions_count', 0)
            def state(enabled):
                if not enabled: return 'unconfigured'
                if r.busy: return 'triggered'
                if r.last_error: return 'error'
                if r.fired_rule: return 'cooldown'
                if not r.armed: return 'configured'
                if not worker_alive or not mt5_connected: return 'degraded'
                if not account: return 'waiting_data'
                if not count: return 'waiting_position'
                return 'monitoring'
            protections = {}
            for name in ('stop_loss', 'take_profit', 'equity_seeker', 'seek_zero'):
                value = limits.get(name)
                side = r.equity_side if name == 'equity_seeker' else r.seek_zero_side if name == 'seek_zero' else None
                if name == 'seek_zero':
                    value = 0 if side else p.seek_zero_trigger_negative_value if p.seek_zero_trigger_negative_enabled else p.seek_zero_trigger_positive_value
                current = account.get('equity' if name == 'equity_seeker' else 'profit')
                distance = abs(current - value) if current is not None and value is not None else None
                enabled = getattr(p, name + '_enabled')
                rule_state = state(enabled)
                if rule_state == 'monitoring' and name in ('seek_zero', 'equity_seeker') and side is None:
                    rule_state = 'waiting_direction'
                protections[name] = {'enabled': enabled, 'configured': enabled, 'state': rule_state,
                                     'threshold': value, 'current': current, 'distance': distance,
                                     'remaining_pct': min(100, distance / max(abs(value), 1) * 100) if distance is not None else None,
                                     'triggered': r.fired_rule == name, 'side': side}
            return {'format': 'automation-control/3', 'plan': asdict(p), 'revision': self.revision,
                    'armed': r.armed, 'enabled': p.enabled, 'busy': r.busy,
                    'state': state(bool(p.rules())), 'protections': protections,
                    'configured_vs_armed': {'configured': bool(p.rules()), 'armed': r.armed},
                    'last_check_at': r.last_checked_at, 'last_checked_at': r.last_checked_at,
                    'last_event': r.last_event, 'last_event_at': r.last_event_at, 'last_error': r.last_error,
                    'fired_rule': r.fired_rule, 'seek_zero_side': r.seek_zero_side,
                    'equity_seeker_side': r.equity_side, 'equity_seeker_initial': r.initial_equity,
                    'attempt_id': r.attempt_id, 'circuit_state': circuit_state or ('open' if r.last_error else 'closed'),
                    'worker_alive': worker_alive, 'mt5_connected': mt5_connected}
