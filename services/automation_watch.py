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
        if not self._reconcile_server_side_protection(sample):
            return
        result = self.control.evaluate(sample, self.mt5.execute_automation_close)
        if result.get('error') or (result.get('result') or {}).get('confirmed') is False:
            # Re-arm only after a failed attempt and only against a fresh
            # sample. This is a bounded recovery path, not a blind duplicate
            # order retry: execute_automation_close captures the current
            # ticket set and validates the account before sending.
            refreshed = self.mt5.get_automation_sample()
            if refreshed is not None:
                try:
                    self.control.arm(True, refreshed, revision=self.control.revision)
                except (RuntimeError, ValueError):
                    logger.exception('Automation recovery re-arm failed')

    def _reconcile_server_side_protection(self, sample):
        plan = getattr(self.control, "plan", None)
        if plan is None:
            return True
        target = None
        if getattr(plan, "take_profit_enabled", False) and getattr(plan, "take_profit_value", None) is not None:
            target = plan.take_profit_value
        elif getattr(plan, "equity_seeker_enabled", False) and getattr(plan, "equity_seeker_target", None) is not None:
            target = plan.equity_seeker_target - sample.get('balance', 0.0) - sample.get('credit', 0.0)
        if target is None or sample.get('positions_count', 0) == 0:
            return True
        installer = getattr(self.mt5, "install_aggregate_take_profit", None)
        if installer is None:
            return True
        try:
            result = installer(target)
            if not isinstance(result, dict) or not result.get('success'):
                self.control.unavailable('server_side_tp_unconfirmed: ' + str((result or {}).get('errors') or (result or {}).get('missing')))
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
