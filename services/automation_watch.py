"""Worker-only automation monitor. No legacy close-all callbacks."""
import logging
import threading
import time

from services.automation_domain import equity_seeker_profit_target, validate_sample

logger = logging.getLogger(__name__)


class AutomationWatch:
    def __init__(self, mt5_service, control, interval=0.5):
        self.mt5, self.control, self.interval = mt5_service, control, interval
        self._stop = threading.Event()
        self._thread = None
        # Assinatura (revisão do plano, alvo, tickets do escopo) da última
        # tentativa de instalação do TP. Mesma assinatura = TP congelado:
        # preço/spread/profit mudam todo ciclo e nunca disparam recálculo
        # nem modificação de ordem na corretora.
        self._tp_install_signature = None
        # Rate limit (broker modification-spam guard, 2026-12-12): scope churn
        # from grid open/close activity must not reinstall more often than
        # every 30 s for the same plan revision. Revision changes bypass it.
        self._tp_last_install_at = None
        self._tp_last_revision = None

    @property
    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if self.is_running: return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='AutomationWatch', daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread: self._thread.join(timeout)
        return not self.is_running

    def cycle(self):
        if not self.mt5.connected:
            self.control.unavailable('mt5_disconnected')
            return
        sample = self.mt5.get_automation_sample()
        if sample is None:
            self.control.unavailable('account_or_positions_unavailable')
            return
        if not self._ensure_armed(sample):
            return
        runtime = getattr(self.control, 'runtime', None)
        expected = getattr(runtime, 'account_key', None)
        if getattr(runtime, 'armed', False) and expected is not None:
            try:
                if validate_sample(sample) != expected:
                    raise ValueError('account_changed_rearm_required')
            except ValueError as exc:
                self.control.unavailable(str(exc))
                return
        # Sempre tenta sincronizar o TP do servidor; uma falha de instalação
        # (ex.: conversão cambial indisponível) não pode bloquear o fechamento
        # pelo app (Equity Seeker / regra global), que é a proteção de reserva.
        self._reconcile_server_side_protection(sample)
        self.control.evaluate(sample, self.mt5.execute_automation_close)

    def _scope_tickets(self, sample=None, recalculate=True):
        """Tickets that must carry the automated TP on this cycle.

        With automatic recalculation enabled (default), the asset scope is
        frozen at arm time but the ticket set is resolved against the current
        snapshot so positions opened later in a scoped asset are protected too
        (see AutomationControl.tp_scope_tickets). With recalculation disabled,
        the scope is the arm-time ticket set only: a new operation on the same
        asset never enters the automated TP calculation.
        """
        runtime = getattr(self.control, 'runtime', None)
        if not recalculate:
            return tuple(t for t in (getattr(runtime, 'scope_tickets', None) or ()) if type(t) is int)
        resolver = getattr(self.control, 'tp_scope_tickets', None)
        if callable(resolver):
            return tuple(t for t in (resolver(sample) or ()) if type(t) is int)
        return tuple(t for t in (getattr(runtime, 'scope_tickets', None) or ()) if type(t) is int)

    def _ensure_armed(self, sample):
        """An enabled, saved plan is operational without a second operator step.

        Normal saves arm synchronously in the worker; this is the restart and
        reconnect path. It never re-arms a latched failed close.
        """
        plan = getattr(self.control, 'plan', None)
        runtime = getattr(self.control, 'runtime', None)
        if plan is None or runtime is None:
            return True
        rules = plan.rules() if hasattr(plan, 'rules') else []
        if not getattr(plan, 'enabled', False) or not rules:
            return True
        if getattr(runtime, 'armed', False) or getattr(runtime, 'fired_rule', None) or getattr(runtime, 'busy', False):
            return True
        # Recusado pelo risco pré-trade: re-arme automático aqui passaria por
        # fora do gate. Só um save/arm explícito do operador pode destravar.
        if getattr(plan, 'risk_blocked', False):
            return True
        # An explicit operator disarm must stick: only a fresh plan save (the
        # AUTOMATION_PLAN_REPLACE path, which resets the runtime) or a worker
        # restart may re-arm. Without this, the disarm is overwritten on the
        # next cycle and the deleted TP keeps coming back.
        if getattr(runtime, 'last_event', None) == 'disarmed':
            return True
        # A plan that already saw a position and is flat again belongs to a
        # finished operation. Do not re-arm it here: evaluate() must clear the
        # scope instead, otherwise a stale plan could protect the next entry.
        if getattr(plan, 'operation_started', False) and not sample.get('positions_count'):
            return True
        try:
            self.control.arm(True, sample, revision=getattr(self.control, 'revision', None))
        except (RuntimeError, ValueError) as exc:
            # A concurrent save/deactivate may have replaced the plan between
            # the read above and arm(). That is a benign race: evaluate the
            # current plan on the next cycle instead of latching a false error
            # against a plan that is no longer enabled (or is already armed).
            current = getattr(self.control, 'plan', None)
            current_runtime = getattr(self.control, 'runtime', None)
            current_rules = current.rules() if hasattr(current, 'rules') else []
            if ('plan_revision_changed' in str(exc) or current is not plan
                    or not getattr(current, 'enabled', False) or not current_rules
                    or getattr(current_runtime, 'armed', False)
                    or getattr(current_runtime, 'fired_rule', None)):
                return True
            self.control.unavailable(f'auto_arm_blocked: {exc}')
            return False
        return True

    def _reconcile_server_side_protection(self, sample):
        plan = getattr(self.control, "plan", None)
        if plan is None:
            return True
        # Disarm is respected unconditionally: a disarmed plan never installs or
        # refreshes a server-side TP, no matter what the persisted plan says.
        runtime = getattr(self.control, "runtime", None)
        if not getattr(runtime, "armed", False):
            self._tp_install_signature = None
            return True
        recalculate = bool(getattr(plan, "recalculate_on_new_operation", True))
        target = None
        if getattr(plan, "take_profit_enabled", False) and getattr(plan, "take_profit_value", None) is not None:
            target = plan.take_profit_value
        elif getattr(plan, "equity_seeker_enabled", False) and getattr(plan, "equity_seeker_target", None) is not None:
            # The target is a withdrawable (ex-credit) equity target and
            # balance is already ex-credit: profit needed is target - balance.
            # The bonus is excluded by construction — subtracting credit
            # again would install the TP too early.
            target = equity_seeker_profit_target(plan.equity_seeker_target, sample.get('balance', 0.0) or 0.0)
        if sample.get('positions_count', 0) == 0:
            # Flat: nothing to install. Remove any aggregate TP left by a
            # previous operation when the broker integration supports it.
            self._tp_install_signature = None
            if target is not None:
                remover = getattr(self.mt5, "remove_aggregate_take_profit", None)
                if remover:
                    try:
                        result = remover()
                        if isinstance(result, dict) and not result.get('success', True):
                            logger.warning("Failed to remove aggregate take profit on flat: %s", result)
                    except Exception as exc:
                        logger.warning("Error removing aggregate take profit on flat: %s", exc)
            return True
        if target is None:
            self._tp_install_signature = None
            return True
        installer = getattr(self.mt5, "install_aggregate_take_profit", None)
        if installer is None:
            return True
        scope = self._scope_tickets(sample, recalculate=recalculate)
        # Signature of the aggregate calculation. Only real inputs enter it:
        # the plan revision (target/rules as saved by the operator), the
        # monetary target derived from them, and the scoped ticket set.
        # Live price, spread and floating profit change every 0.5s cycle and
        # must never trigger a recalculation or a broker order modification,
        # so they are deliberately absent. A new scoped operation (or one
        # leaving the scope) changes the ticket set and recalculates exactly
        # once; with recalculation off the scope stays the arm-time set, so a
        # new operation never enters the signature at all.
        signature = (getattr(self.control, "revision", None),
                     round(float(target), 8), tuple(sorted(scope)))
        if signature == self._tp_install_signature:
            return True
        revision_now = signature[0]
        now_mono = time.monotonic()
        if (revision_now == self._tp_last_revision
                and self._tp_last_install_at is not None
                and now_mono - self._tp_last_install_at < 30):
            return True  # defer: retry next cycle after the window
        # Record the attempt before trying: success or failure, this
        # signature gets one shot. A failed install must not degrade into a
        # 0.5s retry loop of calculations and modification attempts; the
        # app-side evaluate() remains the fallback protection meanwhile.
        self._tp_install_signature = signature
        self._tp_last_install_at = now_mono
        self._tp_last_revision = revision_now
        try:
            result = installer(target, tickets=scope or None)
            if not isinstance(result, dict) or not result.get('success'):
                errors = (result or {}).get('errors') or []
                # The broker cannot install a TP that the market has already
                # reached. That is not a failed protection: evaluate() must
                # still run so the app-side coordinator closes the operation.
                if any('target_already_reached' in str(error) for error in errors):
                    return True
                self.control.unavailable('server_side_tp_unconfirmed: ' + str(errors or (result or {}).get('missing')))
                return False
        except Exception as exc:
            self.control.unavailable('server_side_tp_error: ' + str(exc))
            return False
        return True

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self.cycle()
            except Exception as exc:
                self.control.unavailable(str(exc))
                logger.exception('Automation cycle failed')
