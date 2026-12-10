"""Protection coordinator v3: durable intent, one dispatch, explicit recovery."""
from dataclasses import asdict, dataclass
import hashlib
import json
import logging
import threading
import time
import uuid

from services.automation_domain import AutomationPlan, account_credit, decide, thresholds, validate_sample, withdrawable_equity
from services.automation_repository import AutomationRepository

logger = logging.getLogger(__name__)


def scope_symbols(account):
    """Assets present in an arm-time snapshot — the frozen TP/SL scope.

    Returns an empty tuple whenever the snapshot carries no trustworthy symbol
    information, so callers fall back to the legacy ticket-only scope.
    """
    positions = account.get('positions') if isinstance(account, dict) else None
    tickets = account.get('tickets') if isinstance(account, dict) else None
    if not isinstance(positions, list) or not positions or not isinstance(tickets, list):
        return ()
    symbols, seen = [], set()
    for item in positions:
        if not isinstance(item, dict):
            return ()
        ticket, symbol = item.get('ticket'), item.get('symbol')
        if type(ticket) is not int or not isinstance(symbol, str) or not symbol:
            return ()
        seen.add(ticket)
        if symbol not in symbols:
            symbols.append(symbol)
    # Only trust the symbol map when it covers the whole snapshot.
    if seen != {t for t in tickets if type(t) is int}:
        return ()
    return tuple(sorted(symbols))


@dataclass
class AutomationRuntime:
    armed: bool = False
    busy: bool = False
    saw_position: bool = False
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
    scope_tickets: tuple[int, ...] = ()   # tickets seen at arm time (audit/fallback)
    scope_symbols: tuple[str, ...] = ()   # assets frozen at arm time (TP scope)


class AutomationControl:
    def __init__(self, repository=None, auto_disarm_when_flat=None, on_disarm=None):
        self.repository = repository or AutomationRepository()
        self._lock = threading.RLock()
        self.on_disarm = on_disarm   # worker-side cleanup callback (removes installed TP)
        if auto_disarm_when_flat is None:
            from config import OPERATIONAL_AUTO_DISABLE_WHEN_FLAT
            auto_disarm_when_flat = OPERATIONAL_AUTO_DISABLE_WHEN_FLAT
        self.auto_disarm_when_flat = bool(auto_disarm_when_flat)
        self.runtime = AutomationRuntime()
        self.plan = self.repository.load()
        self.runtime.last_error = self.repository.load_error

    # Volatile lifecycle markers change on every arm; they are not operator
    # configuration. Including them in the revision would make a concurrent
    # auto-arm (watch) change the revision underneath an in-flight plan save
    # and turn a valid save into a spurious plan_revision_changed + revert.
    _REVISION_EXCLUDED = frozenset({'has_been_armed', 'armed_at', 'operation_started', 'risk_blocked'})

    @property
    def revision(self):
        data = {k: v for k, v in asdict(self.plan).items() if k not in self._REVISION_EXCLUDED}
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def _notify_disarm(self):
        if self.on_disarm is not None:
            try:
                self.on_disarm()
            except Exception:
                logger.exception('disarm cleanup failed')

    def validate(self, payload=None):
        try:
            plan = AutomationPlan.parse(payload if payload is not None else asdict(self.plan))
            errors = plan.errors()
            if payload is None and self.repository.load_error:
                errors.append(self.repository.load_error)
            return {'valid': not errors, 'errors': errors, 'warnings': [], 'plan': asdict(plan), 'enabled_rules': plan.rules()}
        except ValueError as exc:
            return {'valid': False, 'errors': [str(exc)], 'warnings': [], 'plan': None, 'enabled_rules': []}

    def clear_stale_plan(self):
        """Clear a plan left behind by a finished operation after a restart.

        Runtime scope tracking is volatile. The persisted ``operation_started``
        marker lets a new worker process know that the plan belonged to an
        operation that has already ended, while a plan pre-configured on a flat
        account (``operation_started`` false) is preserved.
        """
        with self._lock:
            if not self.plan.enabled or not self.plan.operation_started:
                return False
            # Only clear if the plan was armed before and we're flat
            if not self.plan.has_been_armed:
                return False
            # If armed_at is in the future or unknown, don't clear yet
            if self.plan.armed_at is None:
                return False
            # If we recently armed (within 3 seconds), don't clear
            if time.time() - self.plan.armed_at < 3:
                return False
            # Save empty plan
            empty_plan = AutomationPlan()
            self.plan = self.repository.save(empty_plan)
            self.runtime = AutomationRuntime()
            self._event('auto_disarmed_flat', positions_count=0, plan_cleared=True)
            return True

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
            was_armed = self.runtime.armed
            self.runtime.armed = False
            # Salvar é o gesto explícito de ativação: um save novo sempre
            # destrava a recusa de risco anterior (o gate roda de novo aqui).
            data = dict(payload)
            data['risk_blocked'] = False
            self.plan = self.repository.save(AutomationPlan.parse(data))
            self.runtime = AutomationRuntime()
            self._event('plan_saved', enabled_rules=self.plan.rules())
            # A broker-side TP installed for the previous plan survives a
            # plan save unless it is explicitly removed. When the new plan
            # carries no TP-producing rule there is nothing to reinstall, so
            # the old TP must be cleared — otherwise a disabled plan still
            # exits positions on the broker.
            if was_armed and not (self.plan.take_profit_enabled or self.plan.equity_seeker_enabled):
                self._notify_disarm()
            return self.snapshot()

    def revert_to_disabled(self):
        """Persist current values with every switch off.

        A plan whose install/arm failed must not leave enabled rules in the
        file for the next trade (stale active rules). Values are kept so the
        operator can retry from the draft; nothing stays operational.
        """
        with self._lock:
            was_armed = self.runtime.armed
            had_tp_rule = bool(self.plan.take_profit_enabled or self.plan.equity_seeker_enabled)
            data = asdict(self.plan)
            for key in data:
                if key == 'enabled' or key.endswith('_enabled'):
                    data[key] = False
            # Reset armed markers for next trade
            data['has_been_armed'] = False
            data['armed_at'] = None
            data['operation_started'] = False
            data['risk_blocked'] = False
            self.plan = self.repository.save(AutomationPlan.parse(data))
            self.runtime = AutomationRuntime()
            self._event('plan_saved', enabled_rules=self.plan.rules())
            # An install that already touched the broker must not leave its
            # TP behind when the revert disables the plan.
            if was_armed or had_tp_rule:
                self._notify_disarm()
            return self.snapshot()

    def block_auto_arm(self, reason):
        """Trava o re-arme automático depois de uma recusa de risco pré-trade.

        O plano salvo continua intacto (switches e valores do operador), mas
        nada fica operacional: o watch não re-arma um plano travado e o
        armamento explícito (`AUTOMATION_ARM` / novo save) refaz o gate.
        """
        with self._lock:
            r = self.runtime
            if r.busy or r.fired_rule:
                return self.snapshot()
            if r.armed:
                # Proteção já viva: uma recusa redundante de armamento não a
                # desliga nem remove o TP do servidor. O watch também não
                # re-arma porque o runtime já está armado.
                return self.snapshot()
            r.armed = False
            r.last_error = str(reason)
            data = asdict(self.plan)
            data['risk_blocked'] = True
            blocked = AutomationPlan.parse(data)
            # A trava vale primeiro em memória; a persistência a torna
            # durável através de restart, mas uma falha de escrita não pode
            # reabrir o re-arme automático neste processo.
            self.plan = blocked
            try:
                self.plan = self.repository.save(blocked)
            except OSError:
                logger.exception('Failed to persist the pre-trade risk block')
            self._event('arm_blocked_risk', reason=str(reason))
            return self.snapshot()

    def tp_scope_tickets(self, sample=None):
        """Tickets that must carry the automated TP on this cycle.

        The ASSET scope is frozen at arm time (the operation's assets), but the
        TICKET set is recomputed from the current snapshot so positions opened
        later in a scoped asset also receive the TP. Assets that appeared after
        the arm stay out, and a snapshot without symbol information falls back
        to the tickets seen at arm time.
        """
        with self._lock:
            r = self.runtime
            frozen = tuple(t for t in r.scope_tickets if type(t) is int)
            symbols = tuple(s for s in r.scope_symbols if isinstance(s, str) and s)
            if not symbols or not isinstance(sample, dict):
                return frozen
            positions = sample.get('positions')
            if not isinstance(positions, list):
                return frozen
            current = []
            for item in positions:
                if not isinstance(item, dict):
                    return frozen
                ticket, symbol = item.get('ticket'), item.get('symbol')
                if type(ticket) is not int or ticket <= 0 or not isinstance(symbol, str):
                    return frozen
                if symbol in symbols:
                    current.append(ticket)
            # No scoped position open right now: keep the frozen set so the
            # installer no-ops instead of widening to every open position.
            return tuple(sorted(set(current))) or frozen

    def arm(self, value, account=None, revision=None):
        if type(value) is not bool:
            raise ValueError('armed must be boolean')
        with self._lock:
            r = self.runtime
            if not value:
                r.armed = False
                self._event('disarmed')
                self._notify_disarm()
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
            # Percentage and Equity Seeker bases exclude the non-withdrawable
            # bonus (credit). Arming on a bonus-only account would make the
            # percentage base meaningless, so refuse it explicitly.
            base_equity = withdrawable_equity(account)
            if base_equity <= 0:
                raise ValueError('Equity sacável (sem bônus) deve ser positivo; armamento recusado')
            limits = thresholds(self.plan, base_equity)
            if self.plan.stop_loss_enabled and account['profit'] <= limits['stop_loss']:
                raise ValueError('Stop Loss já atingido; armamento recusado')
            if self.plan.take_profit_enabled and account['profit'] >= limits['take_profit']:
                raise ValueError('Take Profit já atingido; armamento recusado')
            if r.armed:
                if key != r.account_key:
                    raise ValueError('account_changed')
                return self.snapshot(account)
            r.account_key = key
            r.saw_position = bool(account.get('positions_count'))
            # Asset scope: the assets open at arm time define which positions
            # receive automated TP/SL. Later assets are ignored by automation
            # and left for manual analysis. The ticket set is only the arm-time
            # fallback — tp_scope_tickets() refreshes it from each snapshot so
            # positions opened later in a scoped asset are protected too.
            r.scope_tickets = tuple(int(t) for t in account.get('tickets', []) if isinstance(t, int))
            r.scope_symbols = scope_symbols(account)
            # Withdrawable equity at arm time (ex-credit). Stored in
            # ``initial_equity`` for backward compatibility; the bonus is
            # never part of the Equity Seeker direction or target.
            r.initial_equity = base_equity
            target = self.plan.equity_seeker_target
            r.equity_side = ('up' if base_equity < target else 'down' if base_equity > target else None) if target else None
            r.seek_zero_side, r.last_error = None, None
            self._event('arm_authorized')  # audit must be durable before enabling
            r.armed = True
            self._event('armed')
            # Mark plan as having been armed for lifecycle tracking. A plan
            # armed while flat remains "pre-configured": operation_started is
            # only set once a position exists, so its first flat read does not
            # destroy it.
            data = asdict(self.plan)
            data['has_been_armed'] = True
            data['armed_at'] = time.time()
            data['operation_started'] = bool(self.plan.operation_started or r.saw_position)
            # Um armamento explícito que passou pelo gate limpa a trava.
            data['risk_blocked'] = False
            marked = AutomationPlan.parse(data)
            self.plan = marked
            try:
                self.plan = self.repository.save(marked)
            except OSError:
                # The in-memory arm is authoritative: a marker write failure
                # must not throw away protection that is already active. The
                # worst case is a lost restart hint, not a lost protection.
                logger.exception('Failed to persist automation lifecycle markers')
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

    def _mark_operation_started(self):
        """Persist that this plan has actually seen an open position.

        Runs once per operation. A persistence failure must not stop live
        protection; the volatile ``saw_position`` flag still guards this
        process, and a restart falls back to the conservative armed markers.
        """
        r = self.runtime
        if r.saw_position:
            return
        r.saw_position = True
        if self.plan.operation_started:
            return
        data = asdict(self.plan)
        data['operation_started'] = True
        try:
            self.plan = self.repository.save(AutomationPlan.parse(data))
        except OSError:
            pass

    def evaluate(self, account, execute):
        with self._lock:
            r = self.runtime
            r.last_checked_at = time.time()
            if r.busy:
                return {'triggered': False, 'reason': 'not_authorized'}
            # A confirmed-flat read ends the operation's scope ENTIRELY — but
            # only for a scope that actually contained an open position (or a
            # dispatched close). A plan armed while the account is flat is a
            # pre-configuration for the next operation and must survive.
            if account.get('positions_count') == 0 and self.auto_disarm_when_flat:
                try:
                    key = validate_sample(account)
                except ValueError as exc:
                    r.last_error = str(exc)
                    return {'triggered': False, 'reason': str(exc)}
                if r.saw_position or r.fired_rule:
                    if key == r.account_key:
                        r.armed = False
                        r.fired_rule = None
                        r.saw_position = False
                        r.attempt_id = None
                        r.seek_zero_side = None
                        r.equity_side = None
                        r.last_error = None
                        r.account_key = None
                        r.scope_tickets = ()
                        r.scope_symbols = ()
                        # Desativa completamente o que foi definido na operação
                        # anterior: um estado flat zera os switches do plano
                        # (enabled=False e cada regra desabilitada), impedindo
                        # que valores remanescentes (como TP/SL/Equity Seeker
                        # antigos) continuem configurados para a próxima
                        # operação.
                        self.plan = self.repository.save(AutomationPlan())
                        self._event('auto_disarmed_flat', positions_count=0, plan_cleared=True)
                        return {'triggered': False, 'reason': 'waiting_position'}
                else:
                    # A restarted worker has no volatile scope. The persisted
                    # operation_started marker distinguishes a plan left by a
                    # finished operation (clear) from a flat pre-configuration
                    # (keep).
                    try:
                        if self.clear_stale_plan():
                            return {'triggered': False, 'reason': 'waiting_position'}
                    except OSError:
                        pass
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
                return {'triggered': False, 'reason': 'waiting_position'}
            if not r.saw_position:
                self._mark_operation_started()
            rule, r.equity_side, r.seek_zero_side = decide(self.plan, account, r.equity_side, r.seek_zero_side)
            if rule is None:
                return {'triggered': False}
            base_equity = withdrawable_equity(account)
            r.fired_rule, r.busy, r.armed = rule, True, False
            r.attempt_id = uuid.uuid4().hex
            intent = {'attempt_id': r.attempt_id, 'account_key': key, 'tickets': list(account['tickets']), 'revision': self.revision}
            try:
                # ``equity`` is the withdrawable equity (ex-credit); the gross
                # MT5 equity and the bonus are kept separately for audit.
                self._event(f'{rule}_triggered', **intent, profit=account['profit'], equity=base_equity,
                            gross_equity=account.get('equity'), credit=account_credit(account))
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
                # A failed close remains latched and visibly recoverable; only
                # an explicit operator reset/retry may re-arm it.
                if r.last_error and r.fired_rule:
                    r.armed = False

    def snapshot(self, account=None, *, worker_alive=True, mt5_connected=True, circuit_state=None):
        with self._lock:
            r, p = self.runtime, self.plan
            account = account or {}
            # Display base is the withdrawable equity (ex-credit); a partial
            # sample without equity keeps the legacy None (no thresholds).
            try:
                base_equity = withdrawable_equity(account) if account.get('equity') is not None else None
            except ValueError:
                base_equity = None
            try:
                credit = account_credit(account) if account else 0.0
            except ValueError:
                credit = 0.0
            limits = thresholds(p, base_equity)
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
                current = base_equity if name == 'equity_seeker' else account.get('profit')
                distance = abs(current - value) if current is not None and value is not None else None
                enabled = bool(p.enabled and getattr(p, name + '_enabled'))
                rule_state = state(enabled)
                if rule_state == 'monitoring' and name in ('seek_zero', 'equity_seeker') and side is None:
                    rule_state = 'waiting_direction'
                protections[name] = {'enabled': enabled, 'configured': enabled, 'state': rule_state,
                                     'threshold': value, 'current': current, 'distance': distance,
                                     'remaining_pct': min(100, distance / max(abs(value), 1) * 100) if distance is not None else None,
                                     'triggered': r.fired_rule == name, 'side': side}
            return {'format': 'automation-control/3', 'plan': asdict(p), 'revision': self.revision,
                    'armed': r.armed, 'enabled': p.enabled, 'busy': r.busy,
                    'state': state(bool(p.enabled and p.rules())), 'protections': protections,
                    'configured_vs_armed': {'configured': bool(p.enabled and p.rules()), 'armed': r.armed},
                    'last_check_at': r.last_checked_at, 'last_checked_at': r.last_checked_at,
                    'last_event': r.last_event, 'last_event_at': r.last_event_at, 'last_error': r.last_error,
                    'fired_rule': r.fired_rule, 'seek_zero_side': r.seek_zero_side,
                    'equity_seeker_side': r.equity_side, 'equity_seeker_initial': r.initial_equity,
                    'withdrawable_equity': base_equity, 'credit': credit,
                    'attempt_id': r.attempt_id, 'circuit_state': circuit_state or ('open' if r.last_error else 'closed'),
                    'worker_alive': worker_alive, 'mt5_connected': mt5_connected}
