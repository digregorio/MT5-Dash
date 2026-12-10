"""The notification thread must execute the scanner's real no-arg target."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import config
from services.notification_service import NotificationService
from services.realtime_scanner import RealtimeScanner


class ImmediateThread:
    def __init__(self, target, args=(), kwargs=None, name=None, daemon=None):
        self.target = target
        self.args = args
        self.kwargs = kwargs or {}
        self.name = name
        self.daemon = daemon

    def start(self):
        return self.target(*self.args, **self.kwargs)


class Watchlists:
    def __init__(self, *values):
        self.values = list(values)
        self.calls = 0

    def load_watchlist(self):
        index = min(self.calls, len(self.values) - 1)
        self.calls += 1
        return self.values[index]


def _scanner(storage, *, connected=True):
    scanner = RealtimeScanner(
        data_storage=storage,
        asset_service=MagicMock(),
        price_alert_service=MagicMock(),
        smart_money_service=MagicMock(),
        smart_money_automation=MagicMock(),
        mt5_service=SimpleNamespace(connected=connected),
    )
    calls = []
    for name in (
        "_check_price_alerts_for_watchlist",
        "_run_multi_strategy_scan",
        "_run_indicator_scan",
    ):
        setattr(scanner, name, lambda watchlist, _name=name: calls.append((_name, watchlist)))
    return scanner, calls


def _notification(scanner, storage, legacy=None):
    service = object.__new__(NotificationService)
    service._last_signal_scan_time = 0.0
    service._signal_scan_interval = 60.0
    service._realtime_scanner = scanner
    service._data_storage = storage
    service._smart_money_automation = legacy
    return service


def test_notification_thread_executes_scanner_watchlist_tasks(monkeypatch):
    storage = Watchlists(["X"])
    scanner, calls = _scanner(storage)
    legacy = MagicMock()
    service = _notification(scanner, storage, legacy)
    monkeypatch.setattr(config, "ENABLE_SIGNALS", True)
    monkeypatch.setattr("services.notification_service.threading.Thread", ImmediateThread)

    service._run_signal_scan_safe()

    assert calls == [
        ("_check_price_alerts_for_watchlist", ["X"]),
        ("_run_multi_strategy_scan", ["X"]),
        ("_run_indicator_scan", ["X"]),
    ]
    legacy.scan_active_symbols.assert_not_called()
    assert service._last_signal_scan_time > 0


def test_watchlist_changed_after_precheck_is_loaded_by_scanner(monkeypatch):
    storage = Watchlists(["X"], ["Y"])
    scanner, calls = _scanner(storage)
    service = _notification(scanner, storage)
    monkeypatch.setattr(config, "ENABLE_SIGNALS", True)
    monkeypatch.setattr("services.notification_service.threading.Thread", ImmediateThread)

    service._run_signal_scan_safe()

    assert storage.calls == 2
    assert [watchlist for _, watchlist in calls] == [["Y"], ["Y"], ["Y"]]


def test_disabled_flag_does_not_create_scan_thread(monkeypatch):
    storage = Watchlists(["X"])
    scanner, calls = _scanner(storage)
    service = _notification(scanner, storage)
    thread = MagicMock()
    monkeypatch.setattr(config, "ENABLE_SIGNALS", False)
    monkeypatch.setattr("services.notification_service.threading.Thread", thread)

    service._run_signal_scan_safe()

    thread.assert_not_called()
    assert calls == [] and storage.calls == 0


def test_empty_watchlist_does_not_create_scan_thread(monkeypatch):
    storage = Watchlists([])
    scanner, calls = _scanner(storage)
    service = _notification(scanner, storage)
    thread = MagicMock()
    monkeypatch.setattr(config, "ENABLE_SIGNALS", True)
    monkeypatch.setattr("services.notification_service.threading.Thread", thread)

    service._run_signal_scan_safe()

    thread.assert_not_called()
    assert calls == []


def test_disconnected_mt5_does_not_run_scanner_steps(monkeypatch):
    storage = Watchlists(["X"])
    scanner, calls = _scanner(storage, connected=False)
    service = _notification(scanner, storage)
    monkeypatch.setattr(config, "ENABLE_SIGNALS", True)
    monkeypatch.setattr("services.notification_service.threading.Thread", ImmediateThread)

    service._run_signal_scan_safe()

    assert calls == []


def test_enable_signals_defaults_false_in_fresh_process():
    env = os.environ.copy()
    env.pop("ENABLE_SIGNALS", None)
    completed = subprocess.run(
        [sys.executable, "-c", "import config; print(config.ENABLE_SIGNALS)"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert completed.stdout.strip().splitlines()[-1] == "False"
