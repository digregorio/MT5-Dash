"""Regression: the notification monitor must survive a boot with MT5 unavailable.

`NotificationService` is the only producer of two things the operator sees:

* the operational curve snapshots (`save_trade_snapshot` -> the home chart), and
* the session min/max profit alerts (`_announce_session_extremes`).

`OperationalRuntime.start()` returned early when MT5 was unavailable at boot,
*after* `_publish_status()` but *before* `notifications.start()`. The poll loop
recovered `automation_watch` on reconnect but had no equivalent recovery for the
notifications, so a worker that booted while the terminal was still starting
stayed silent — no curve, no min/max alerts — for its whole lifetime.

Observed in production: worker.log showed "NotificationService initialized" and
then "MT5 initialization timed out", and never "NotificationService started".
The last snapshot was written days earlier.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pandas as pd

from services.operational_runtime import OperationalRuntime


def _bare_runtime() -> OperationalRuntime:
    """A runtime with only the attributes ``start`` / ``poll_once`` touch."""
    runtime = object.__new__(OperationalRuntime)
    runtime._lock = threading.RLock()
    runtime.running = False
    runtime.state = "STOPPED"
    runtime.last_error = None
    runtime.bridge = None
    runtime.automation_watch = None
    runtime.notifications = None
    runtime._thread = None
    runtime._publish_status = lambda: None
    runtime._start_poll_thread = lambda: None
    return runtime


class _Monitor:
    """Stands in for NotificationService: records start() calls."""

    def __init__(self, running: bool = False, raises: bool = False):
        self.is_running = running
        self.raises = raises
        self.starts = 0

    def start(self) -> bool:
        self.starts += 1
        if self.raises:
            raise RuntimeError("thread could not be created")
        self.is_running = True
        return True


def test_boot_with_mt5_unavailable_still_starts_the_notification_monitor():
    """The monitor must not depend on MT5 answering within the boot timeout."""
    runtime = _bare_runtime()
    runtime.mt5 = SimpleNamespace(initialize=lambda **kwargs: (False, "MT5 initialization timed out"))
    monitor = _Monitor()
    runtime.notifications = monitor

    ok, message = runtime.start()

    assert ok is True
    assert "MT5 unavailable" in message
    assert monitor.starts == 1, "o monitor precisa subir mesmo com o MT5 indisponível no boot"


def test_boot_with_mt5_available_still_starts_the_notification_monitor():
    """Guard the happy path that already worked."""
    runtime = _bare_runtime()
    runtime.mt5 = SimpleNamespace(initialize=lambda **kwargs: (True, "ok"))
    runtime._reconcile_on_boot = lambda: None
    runtime.automation_watch = SimpleNamespace(start=lambda: True)
    monitor = _Monitor()
    runtime.notifications = monitor

    ok, message = runtime.start()

    assert ok is True
    assert message == "Runtime started"
    assert monitor.starts == 1


def _poll_runtime(monitor: _Monitor) -> OperationalRuntime:
    runtime = _bare_runtime()
    runtime.mt5 = SimpleNamespace(
        get_account_info=lambda: {"profit": 1.0, "equity": 100.0},
        get_positions=lambda force_refresh=False: pd.DataFrame(),
        last_positions_snapshot_valid=True,
    )
    runtime.notifications = monitor
    runtime.journal = SimpleNamespace(observe=lambda *args, **kwargs: None)
    runtime.cycle = None
    runtime.snapshot = lambda **kwargs: {}
    runtime._remember_status_sections = lambda snapshot: None
    return runtime


def test_poll_once_restarts_a_dead_notification_monitor():
    """A monitor that never started (or died) is recovered on the next good poll."""
    monitor = _Monitor(running=False)
    runtime = _poll_runtime(monitor)

    runtime.poll_once()

    assert monitor.starts == 1
    assert monitor.is_running is True


def test_poll_once_leaves_a_live_notification_monitor_alone():
    """The recovery must be idempotent: no restart storm on every poll."""
    monitor = _Monitor(running=True)
    runtime = _poll_runtime(monitor)

    runtime.poll_once()
    runtime.poll_once()

    assert monitor.starts == 0


def test_a_failing_monitor_start_never_kills_the_worker():
    """Best-effort: a broken monitor degrades the worker instead of raising."""
    monitor = _Monitor(raises=True)
    runtime = _poll_runtime(monitor)

    runtime.poll_once()  # must not raise

    assert monitor.starts == 1
