"""Runtime wiring of the operation cycle: poll -> tracker -> snapshot / commands / API."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

ACCOUNT_KEY = "PEPPERSTONEBS:51567397:PepperstoneBS-MT5-Live01"


def test_automations_start_completely_disabled(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower())
    from services.data_storage import DataStorage

    storage = DataStorage()
    assert 'automation' not in storage.load_alerts_config()


class FakeMT5:
    connected = True

    def __init__(self):
        self.account = {"balance": 1000.0, "equity": 1000.0, "profit": 0.0, "currency": "USD", "account_key": ACCOUNT_KEY}
        self.positions = pd.DataFrame()
        self.last_positions_snapshot_valid = True

    def hold(self, profit, equity, *tickets, symbol="XAUUSD", balance=None):
        self.account = {**self.account, "profit": profit, "equity": equity,
                        "balance": balance if balance is not None else round(equity - profit, 2)}
        self.positions = pd.DataFrame([{"ticket": t, "symbol": symbol, "profit": profit} for t in tickets])

    def get_account_info(self):
        return dict(self.account)

    def get_positions(self, force_refresh=False):
        return self.positions.copy()

    def queue_depths(self):
        return {}

    def shutdown(self):
        pass


@pytest.fixture
def storage(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(ds, 'OPERATION_CYCLE_FILE', tmp_path / 'operation_cycle.json')
    return ds.DataStorage()


def _runtime(storage, mt5):
    from services.operational_runtime import OperationalRuntime
    runtime = OperationalRuntime(
        storage=storage, mt5=mt5, positions=MagicMock(), alerts=MagicMock(),
        automation=MagicMock(), journal=MagicMock(), notifications=None,
    )
    runtime.running = True
    runtime.state = "MONITORING"
    return runtime


def _extremes(snapshot):
    p, a = snapshot["profit_statistics"], snapshot["account_statistics"]
    return p["max_profit"], p["min_profit"], a["max_equity"], a["min_equity"]


def test_poll_publishes_one_cycle_with_its_own_extremes(storage):
    mt5 = FakeMT5()
    runtime = _runtime(storage, mt5)
    snap = runtime.poll_once()
    assert snap["operation_cycle"]["status"] == "none"

    mt5.hold(15.0, 1015.0, 101)
    snap = runtime.poll_once()
    first_cycle = snap["operation_cycle"]["cycle_id"]
    assert snap["operation_cycle"]["status"] == "open"
    assert _extremes(snap) == (15.0, 15.0, 1015.0, 1015.0)

    mt5.hold(45.0, 1045.0, 101)
    runtime.poll_once()
    mt5.hold(-8.0, 992.0, 101)
    snap = runtime.poll_once()
    assert _extremes(snap) == (45.0, -8.0, 1045.0, 992.0)

    mt5.hold(0.0, 992.0)  # operation closed
    snap = runtime.poll_once()
    assert snap["operation_cycle"]["status"] == "closed"
    assert _extremes(snap) == (45.0, -8.0, 1045.0, 992.0)  # kept for review

    mt5.hold(2.0, 994.0, 303, symbol="BTCUSD")  # next operation
    snap = runtime.poll_once()
    assert snap["operation_cycle"]["cycle_id"] != first_cycle
    assert snap["operation_cycle"]["status"] == "open"
    assert _extremes(snap) == (2.0, 2.0, 994.0, 994.0)


def test_worker_restart_between_flat_and_open_resets_the_metrics(storage):
    """The 23/10 incident end to end: two worker processes, one shared data dir."""
    mt5 = FakeMT5()
    first = _runtime(storage, mt5)
    mt5.hold(53.29, 104.10, 342365900, 342366013, balance=50.81)
    first.poll_once()
    mt5.hold(-32.51, 18.30, 342365900, 342366013, balance=50.81)
    first.poll_once()
    mt5.hold(0.0, 102.80, balance=102.80)
    first.poll_once()
    first.stop()

    # Positions opened while no worker was running.
    mt5.hold(1.25, 11.25, 342393183, 342393185, symbol="BTCUSD", balance=10.0)
    second = _runtime(storage, mt5)
    snap = second.poll_once()
    cycle = snap["operation_cycle"]
    assert cycle["status"] == "open" and cycle["start_kind"] == "new_operation"
    assert cycle["symbols"] == ["BTCUSD"]
    assert _extremes(snap) == (1.25, 1.25, 11.25, 11.25)


def test_reset_tracking_command_starts_a_new_cycle_from_a_fresh_reading(storage):
    mt5 = FakeMT5()
    runtime = _runtime(storage, mt5)
    mt5.hold(150.0, 1150.0, 303, symbol="BTCUSD")
    runtime.poll_once()
    mt5.hold(20.0, 1020.0, 303, symbol="BTCUSD")
    runtime.poll_once()

    result = runtime.execute_command("RESET_TRACKING")
    assert result["reset"] is True
    assert result["cycle"]["start_kind"] == "manual_reset"
    assert result["cycle"]["started_at"]
    snap = runtime.snapshot(account=mt5.get_account_info(), positions=mt5.get_positions(), valid_override=True)
    assert _extremes(snap) == (20.0, 20.0, 1020.0, 1020.0)
    assert storage.load_operation_cycle()["cycle_id"] == result["cycle"]["cycle_id"]

    # Same positions after the reset: no automatic reset on the next poll.
    mt5.hold(25.0, 1025.0, 303, symbol="BTCUSD")
    snap = runtime.poll_once()
    assert snap["operation_cycle"]["cycle_id"] == result["cycle"]["cycle_id"]
    assert _extremes(snap) == (25.0, 20.0, 1025.0, 1020.0)


def test_reset_tracking_rejects_an_invalid_positions_reading(storage):
    mt5 = FakeMT5()
    runtime = _runtime(storage, mt5)
    mt5.last_positions_snapshot_valid = False
    with pytest.raises(RuntimeError):
        runtime.execute_command("RESET_TRACKING")


def test_invalid_reading_never_reaches_the_tracker(storage):
    mt5 = FakeMT5()
    runtime = _runtime(storage, mt5)
    mt5.hold(5.0, 1005.0, 7)
    runtime.poll_once()
    mt5.hold(0.0, 1000.0)
    mt5.last_positions_snapshot_valid = False  # failed read that looks flat
    snap = runtime.poll_once()
    assert snap["operation_cycle"]["status"] == "open"


def test_history_cycle_filter_scopes_the_curve_and_hides_membership(tmp_path, monkeypatch):
    import services.data_storage as ds
    from fastapi.testclient import TestClient
    import api.main as module
    from services.storage.sqlite_store import SQLiteStore

    monkeypatch.setattr(ds, 'OPERATION_CYCLE_FILE', tmp_path / 'operation_cycle.json')
    sql = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(module.storage, "_sql", sql, raising=False)
    for stamp, profit in (("2026-10-23T22:00:00", -5.0), ("2026-10-23T23:40:00", 1.0), ("2026-10-23T23:41:00", 2.0)):
        # Real position rows: the scoped curve must strip them too (T1.2),
        # not just the unscoped path covered by test_api_contract.
        sql.append_snapshot({"timestamp": stamp, "account": {}, "profit": profit,
                             "positions": [{"ticket": 42, "symbol": "XAUUSD", "profit": profit}]})
    module.storage.save_operation_cycle_state({
        "schema_version": 2, "cycle_id": "abc", "status": "open", "started_at": "2026-10-23T23:35:35",
        "open_tickets": [1], "known_tickets": [1, 2, 3], "extremes": {},
    })

    body = TestClient(module.app).get("/api/history?limit=10&cycle=true").json()
    assert body["scoped"] is True
    assert [item["profit"] for item in body["items"]] == [2.0, 1.0]
    assert all(item.get("positions") is None for item in body["items"])
    assert body["cycle"]["cycle_id"] == "abc"
    assert "known_tickets" not in body["cycle"]


def test_notifications_alert_new_extremes_from_the_tracker_only():
    from services.notification_service import NotificationService
    from services.operation_cycle import OperationCycleTracker

    class Alerts:
        def __init__(self):
            self.calls = []

        def alert_new_max_profit(self, current, previous):
            self.calls.append(("max", current, previous))

        def alert_new_min_profit(self, current, previous):
            self.calls.append(("min", current, previous))

        def _flush_extreme_alerts(self):
            pass

    tracker = OperationCycleTracker(None, save_interval=0.0)
    service = object.__new__(NotificationService)
    service._operation_cycle = tracker
    service._alert_service = Alerts()
    service._state_store = MagicMock()
    service._event_manager = MagicMock()
    service._alert_cycle_id = None
    service._alert_max_profit = None
    service._alert_min_profit = None
    service._cycle_closed_count = 3
    service._cycle_closed_profit = 12.0

    def read(profit, *tickets):
        rows = pd.DataFrame([{"ticket": t, "symbol": "XAUUSD"} for t in tickets])
        tracker.observe({"profit": profit, "equity": 100 + profit}, rows)
        service._announce_session_extremes(profit)

    read(2.0, 1)  # first reading of an operation: silent baseline
    assert service._alert_service.calls == []
    assert (service._cycle_closed_count, service._cycle_closed_profit) == (0, 0.0)
    read(5.0, 1)
    read(-1.0, 1)
    assert service._alert_service.calls == [("max", 5.0, 2.0), ("min", -1.0, 2.0)]

    service._cycle_closed_count, service._cycle_closed_profit = 1, -4.0
    tracker.reset({"profit": 0.5, "equity": 100.5}, pd.DataFrame([{"ticket": 1, "symbol": "XAUUSD"}]))
    service._announce_session_extremes(0.5)  # manual reset: silent, realized result kept
    assert len(service._alert_service.calls) == 2
    assert (service._cycle_closed_count, service._cycle_closed_profit) == (1, -4.0)

    read(0.0)  # flat
    read(0.2, 9)  # next operation: silent baseline, realized result restarts
    assert len(service._alert_service.calls) == 2
    assert (service._cycle_closed_count, service._cycle_closed_profit) == (0, 0.0)
    read(0.9, 9)
    assert service._alert_service.calls[-1] == ("max", 0.9, 0.2)


def test_notification_service_starts_without_a_profit_manager():
    from services.notification_service import NotificationService
    service = object.__new__(NotificationService)
    service._thread = None
    service._running = False
    service._mt5_service = SimpleNamespace(connected=False)
    service._stop_event = MagicMock()
    service._check_interval = 3600.0
    service._run_loop = lambda: None
    assert service.start() is True


def test_sync_history_async_endpoints():
    from fastapi.testclient import TestClient
    import api.main as module

    client = TestClient(module.app)
    res = client.get("/api/trade-history/sync/bad-id!")
    assert res.status_code == 400
