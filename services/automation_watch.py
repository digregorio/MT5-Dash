"""Worker-only automation monitor. No legacy close-all callbacks."""
import logging
import threading

logger = logging.getLogger(__name__)


class AutomationWatch:
    def __init__(self, mt5_service, control, interval=0.5):
        self.mt5, self.control, self.interval = mt5_service, control, interval
        self._stop = threading.Event()
        self._thread = None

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
        if not self._reconcile_server_side_protection(sample):
            return
        self.control.evaluate(sample, self.mt5.execute_automation_close)

    def _scope_tickets(self):
        """The first asset's tickets, frozen at arm time (TP/SL scope)."""
        runtime = getattr(self.control, 'runtime', None)
        return tuple(t for t in (getattr(runtime, 'scope_tickets', None) or ()) if isinstance(t, int))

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
            return True
        target = None
        if getattr(plan, "take_profit_enabled", False) and getattr(plan, "take_profit_value", None) is not None:
            target = plan.take_profit_value
        elif getattr(plan, "equity_seeker_enabled", False) and getattr(plan, "equity_seeker_target", None) is not None:
            target = plan.equity_seeker_target - sample.get('balance', 0.0) - sample.get('credit', 0.0)
        if sample.get('positions_count', 0) == 0:
            # Flat: nothing to install. Remove any aggregate TP left by a
            # previous operation when the broker integration supports it.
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
            return True
        installer = getattr(self.mt5, "install_aggregate_take_profit", None)
        if installer is None:
            return True
        try:
            scope = self._scope_tickets()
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
