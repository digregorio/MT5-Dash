from types import SimpleNamespace

import pandas as pd


def test_automation_watch_recovers_after_mt5_reconnect():
    from services.automation_watch import AutomationWatch

    class MT5:
        connected = False
        last_positions_snapshot_valid = True

        def get_automation_sample(self):
            return {"profit": 0, "equity": 1000, "positions_count": 0}

        def execute_automation_close(self, intent):
            raise AssertionError('flat account must never close')

    class Control:
        runtime = SimpleNamespace(last_error=None, last_event=None)

        def evaluate(self, account, close):
            self.evaluated = account

        def unavailable(self, error):
            self.runtime.last_error = error

    mt5 = MT5()
    control = Control()
    watch = AutomationWatch(mt5, control, interval=0.01)
    watch.start()
    try:
        import time
        time.sleep(0.03)
        assert not hasattr(control, "evaluated")
        mt5.connected = True
        deadline = time.monotonic() + 1
        while not hasattr(control, "evaluated") and time.monotonic() < deadline:
            time.sleep(0.01)
        assert control.evaluated["positions_count"] == 0
    finally:
        watch.stop()


def test_watch_treats_a_concurrent_plan_revision_change_as_benign():
    from services.automation_watch import AutomationWatch

    class Plan:
        enabled = True
        operation_started = False
        stop_loss_enabled = True

        def rules(self):
            return ['stop_loss']

    class Control:
        plan = Plan()
        runtime = SimpleNamespace(armed=False, fired_rule=None, busy=False)
        revision = 'before-save'

        def arm(self, *args, **kwargs):
            raise ValueError('plan_revision_changed')

        def unavailable(self, error):
            self.error = error

    control = Control()
    watch = AutomationWatch(SimpleNamespace(connected=True), control)

    assert watch._ensure_armed({'positions_count': 1}) is True
    assert not hasattr(control, 'error')


def test_watch_does_not_latch_auto_arm_errors_after_a_plan_is_deactivated():
    from services.automation_watch import AutomationWatch

    class EnabledPlan:
        enabled = True
        operation_started = False
        stop_loss_enabled = True

        def rules(self):
            return ['stop_loss']

    class DisabledPlan:
        enabled = False
        operation_started = False
        stop_loss_enabled = False

        def rules(self):
            return []

    class Control:
        plan = EnabledPlan()
        runtime = SimpleNamespace(armed=False, fired_rule=None, busy=False)
        revision = 'enabled-plan'

        def arm(self, *args, **kwargs):
            self.plan = DisabledPlan()
            raise ValueError('Habilite ao menos uma proteção')

        def unavailable(self, error):
            self.error = error

    control = Control()
    watch = AutomationWatch(SimpleNamespace(connected=True), control)

    assert watch._ensure_armed({'positions_count': 1}) is True
    assert not hasattr(control, 'error')


def test_boot_reconciliation_does_not_clear_a_plan_without_a_confirmed_flat_read():
    from services.operational_runtime import OperationalRuntime

    calls = []
    runtime = object.__new__(OperationalRuntime)
    runtime.automation = SimpleNamespace(
        plan=SimpleNamespace(enabled=True, operation_started=True),
        revert_to_disabled=lambda: calls.append('reverted'),
    )
    runtime.mt5 = SimpleNamespace(
        get_positions=lambda force_refresh=False: pd.DataFrame(),
        last_positions_snapshot_valid=False,
    )

    runtime._reconcile_on_boot()
    assert calls == []

    runtime.mt5.last_positions_snapshot_valid = True
    runtime._reconcile_on_boot()
    assert calls == ['reverted']


def test_runtime_snapshot_does_not_claim_dead_poll_thread_is_alive():
    from services.operational_runtime import OperationalRuntime

    runtime = object.__new__(OperationalRuntime)
    runtime.running = True
    runtime.state = "DEGRADED"
    runtime.last_error = "poll stopped"
    runtime.mt5 = SimpleNamespace(connected=False, last_positions_snapshot_valid=False)
    runtime._thread = SimpleNamespace(is_alive=lambda: False)
    runtime._last_good_account = {}
    runtime._last_good_positions = []
    runtime._last_ok_time = None
    runtime.storage = SimpleNamespace(load_operation_cycle=lambda: {})
    runtime.profit = SimpleNamespace(get_profit_statistics=lambda value: {}, get_account_statistics=lambda: {})
    runtime.journal = SimpleNamespace(summaries=lambda limit: [], statistics=lambda: {})
    runtime.alerts = SimpleNamespace(enable_sound=False, get_sound_settings=lambda: {}, get_alert_history=lambda: [])
    runtime.automation = SimpleNamespace(snapshot=lambda *args, **kwargs: {})
    runtime.mt5.queue_depths = lambda: {}

    snapshot = runtime.snapshot(account={}, positions=pd.DataFrame(), valid_override=False)
    assert snapshot["poll_thread_alive"] is False
    assert snapshot["worker_alive"] is False
