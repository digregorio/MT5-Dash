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
