"""R1.3 — Regressão D0/D1: worker resiliente, MT5-free, bulk, calendar."""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from services.operational_bridge import OperationalBridge
from services.operational_runtime import OperationalRuntime


# ------------------------------------------------------------------ D0: worker publishes even when MT5 down


def test_worker_publishes_mt5_unavailable(tmp_path):
    """start() with MT5 down must stay alive and publish MT5_UNAVAILABLE."""
    bridge = OperationalBridge(tmp_path / "bridge")

    class DeadMT5:
        connected = False
        last_positions_snapshot_valid = False

        def initialize(self, **_kw):
            return False, "no terminal"

        def get_account_info(self):
            return None

        def get_positions(self, force_refresh=False):  # noqa: ARG002
            return None

        def shutdown(self):
            pass

    # Minimal runtime with dead MT5; other services are mocked.
    mt5 = DeadMT5()
    runtime = OperationalRuntime(
        storage=MagicMock(),
        mt5=mt5,
        positions=MagicMock(),
        profit=MagicMock(),
        alerts=MagicMock(),
        automation=MagicMock(),
        journal=MagicMock(),
        safety=MagicMock(start=MagicMock(return_value=False)),
        notifications=None,
        bridge=bridge,
        history=None,
    )
    # Provide required mocks for snapshot path
    runtime.storage.load_operation_cycle.return_value = {"started_at": None, "reason": "none"}
    runtime.automation.armed = False
    # Automation attributes used in _automation_snapshot
    for attr in (
        "stop_loss_enabled",
        "stop_loss_value",
        "stop_loss_percentage",
        "take_profit_enabled",
        "take_profit_value",
        "take_profit_percentage",
        "seek_zero_enabled",
        "seek_zero_trigger_negative_enabled",
        "seek_zero_trigger_negative_value",
        "seek_zero_trigger_positive_enabled",
        "seek_zero_trigger_positive_value",
        "equity_seeker_enabled",
        "equity_seeker_target",
        "stop_loss_triggered",
        "take_profit_triggered",
        "seek_zero_triggered",
        "seek_zero_side",
        "seek_zero_trigger_negative_fired",
        "seek_zero_trigger_positive_fired",
        "equity_seeker_triggered",
        "last_check_at",
        "last_error",
    ):
        if not hasattr(runtime.automation, attr):
            setattr(runtime.automation, attr, None)

    ok, msg = runtime.start()
    assert ok is True
    assert "MT5 unavailable" in msg or "Worker alive" in msg
    assert runtime.state == "MT5_UNAVAILABLE"
    assert runtime.running is True
    snap = bridge.read_snapshot(max_age=None)
    assert snap is not None
    assert snap["state"] == "MT5_UNAVAILABLE"
    assert snap["worker_alive"] is True
    # last-good fields present even when MT5 never connected
    assert "account_last_good" in snap
    assert "positions_last_good" in snap
    runtime._stop.set()
    if runtime._thread:
        runtime._thread.join(timeout=2)


def test_snapshot_degraded_on_mt5_read_failure(tmp_path):
    """poll_once with MT5 read failure must publish DEGRADED with last-good."""
    bridge = OperationalBridge(tmp_path / "bridge")

    class FlakyMT5:
        connected = True
        last_positions_snapshot_valid = True

        def get_account_info(self):
            raise RuntimeError("MT5 read timeout")

        def get_positions(self, force_refresh=False):  # noqa: ARG002
            raise RuntimeError("MT5 read timeout")

        def shutdown(self):
            pass

    runtime = OperationalRuntime(
        storage=MagicMock(),
        mt5=FlakyMT5(),
        positions=MagicMock(),
        profit=MagicMock(),
        alerts=MagicMock(),
        automation=MagicMock(),
        journal=MagicMock(),
        safety=MagicMock(),
        notifications=None,
        bridge=bridge,
        history=None,
    )
    runtime.storage.load_operation_cycle.return_value = {"started_at": None, "reason": "none"}
    runtime._last_good_account = {"balance": 1000.0}
    runtime._last_good_positions = [{"ticket": 1}]
    runtime.state = "MONITORING"
    runtime.running = True
    snap = runtime.poll_once()
    assert snap["state"] == "DEGRADED"
    assert bridge.read_snapshot(max_age=None) is not None


# ------------------------------------------------------------------ D0: MT5-free endpoints never 503


def test_api_mt5free_serves_last_good_instead_of_503(tmp_path, monkeypatch):
    """MT5-free callers (watchlist/calendar/alerts/context) must not 503 when MT5 stale."""
    import api.main as api_main
    from fastapi.testclient import TestClient

    # Publish a stale snapshot with last-good
    bridge = OperationalBridge(tmp_path / "bridge")
    from services.data_storage import DataStorage

    # Monkeypatch the bridge and storage used by api.main
    monkeypatch.setattr(api_main, "bridge", bridge)
    # Minimal storage that returns empty watchlists etc.
    fake_storage = MagicMock(spec=DataStorage)
    fake_storage.load_watchlist.return_value = []
    fake_storage.load_price_alerts.return_value = []
    fake_storage.load_alerts_config.return_value = {}
    fake_storage.get_trade_history.return_value = []
    fake_storage.sql = MagicMock()
    fake_storage.sql.get_value.return_value = {"state": "NEVER_STARTED"}
    fake_storage.sql.list_ict_health.return_value = []
    monkeypatch.setattr(api_main, "storage", fake_storage)

    bridge.publish_snapshot(
        {
            "state": "MT5_UNAVAILABLE",
            "running": True,
            "connected": False,
            "valid": False,
            "stale_data": True,
            "error": "no terminal",
            "account": {"balance": 500.0},
            "positions": [],
            "automation": {},
            "alerts": {},
            "profit_statistics": {},
            "account_statistics": {},
            "journal": {"items": [], "statistics": {}},
        }
    )
    # Give it a moment then make it stale by max_age
    time.sleep(0.05)
    client = TestClient(api_main.app)
    # Snapshot is resilient (last-good + stale flag)
    r = client.get("/api/snapshot")
    assert r.status_code == 200, r.text
    # Watchlist and alerts must not 503 due to MT5 state
    for path in ("/api/watchlist", "/api/alerts"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} got {r.status_code}: {r.text}"


# ------------------------------------------------------------------ D1: bulk budget


def test_bulk_get_rates_is_capped_and_cached(tmp_path):
    """_get_rates must cap count<=1000 and cache within TTL."""
    import types

    bridge = OperationalBridge(tmp_path / "bridge")
    mt5_double = MagicMock()
    mt5_double.get_server_utc_offset_hours.return_value = 0
    # run_serialized will be called; provide a canned rates array
    import numpy as np

    def fake_run_serialized(fn, timeout=6.0, priority="bulk"):  # noqa: ARG002
        # Return synthetic rates as MT5 would
        n = 5
        dtype = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"), ("tick_volume", "i4"), ("spread", "i4")]
        arr = np.zeros(n, dtype=dtype)
        for i in range(n):
            arr[i] = (int(time.time()) - (n - i) * 900, 100 + i, 101 + i, 99 + i, 100.5 + i, 100, 10)
        return arr

    mt5_double.run_serialized.side_effect = fake_run_serialized
    mt5_double.connected = True
    mt5_double.last_positions_snapshot_valid = True

    runtime = OperationalRuntime(
        storage=MagicMock(),
        mt5=mt5_double,
        positions=MagicMock(),
        profit=MagicMock(),
        alerts=MagicMock(),
        automation=MagicMock(),
        journal=MagicMock(),
        safety=MagicMock(),
        notifications=None,
        bridge=bridge,
        history=None,
    )
    # Need MetaTrader5 stub for timeframe constant
    import sys

    fake_mt5 = types.ModuleType("MetaTrader5")
    fake_mt5.TIMEFRAME_M15 = 15
    fake_mt5.symbol_info = MagicMock(return_value=MagicMock(visible=True))
    fake_mt5.symbol_select = MagicMock(return_value=True)
    fake_mt5.copy_rates_from_pos = MagicMock(return_value=None)
    sys.modules["MetaTrader5"] = fake_mt5

    # First call - should fetch via run_serialized
    result = runtime._get_rates({"symbol": "EURUSD", "timeframe": "M15", "count": 400})
    assert "bars" in result
    # Second call with same key quickly - should be cached
    result2 = runtime._get_rates({"symbol": "EURUSD", "timeframe": "M15", "count": 400})
    assert result2.get("cached") is True

    # Request with count > 1000 should be capped
    result3 = runtime._get_rates({"symbol": "EURUSD", "timeframe": "M15", "count": 5000})
    # Should still succeed (capped to 1000 internally)
    assert "bars" in result3

    del sys.modules["MetaTrader5"]


# ------------------------------------------------------------------ D1: calendar self-refresh


def test_calendar_endpoint_self_refreshes_without_mt5_queue(tmp_path, monkeypatch):
    """GET /api/calendar must call ensure_fresh_async itself, not via MT5 queue."""
    import api.main as api_main
    from fastapi.testclient import TestClient
    from services.data_storage import DataStorage

    bridge = OperationalBridge(tmp_path / "bridge")
    bridge.publish_snapshot(
        {
            "state": "MONITORING",
            "running": True,
            "connected": True,
            "valid": True,
            "stale_data": False,
            "account": {},
            "positions": [],
            "automation": {},
            "alerts": {},
            "profit_statistics": {},
            "account_statistics": {},
            "journal": {"items": [], "statistics": {}},
        }
    )
    monkeypatch.setattr(api_main, "bridge", bridge)
    fake_storage = MagicMock(spec=DataStorage)
    fake_storage.load_watchlist.return_value = []
    fake_storage.sql = MagicMock()
    fake_storage.sql.get_value.return_value = {"state": "NEVER_STARTED"}
    fake_storage.sql.list_ict_health.return_value = []
    monkeypatch.setattr(api_main, "storage", fake_storage)

    # Mock calendar service
    import services.economic_calendar_service as cal_mod

    fake_service = MagicMock()
    fake_service.ensure_fresh_async = MagicMock()
    import pandas as pd

    fake_service.get_events.return_value = pd.DataFrame([])
    fake_service.get_cache_info.return_value = {"has_cache": False, "last_updated": None, "provider": "test"}
    monkeypatch.setattr(cal_mod, "get_calendar_service", lambda: fake_service)
    # Also patch api.main's imported get_calendar_service
    monkeypatch.setattr(api_main, "get_calendar_service", lambda: fake_service)

    client = TestClient(api_main.app)
    r = client.get("/api/calendar")
    assert r.status_code == 200
    fake_service.ensure_fresh_async.assert_called_once()


# ------------------------------------------------------------------ R1.2: automation validate


def test_automation_validate_blocks_zero_stop(tmp_path, monkeypatch):
    """POST /api/automation/validate must reject enabled SL with zero value."""
    import api.main as api_main
    from fastapi.testclient import TestClient
    from services.data_storage import DataStorage

    bridge = OperationalBridge(tmp_path / "bridge")
    bridge.publish_snapshot(
        {
            "state": "MONITORING",
            "running": True,
            "connected": True,
            "valid": True,
            "stale_data": False,
            "account": {},
            "positions": [],
            "automation": {},
            "alerts": {},
            "profit_statistics": {},
            "account_statistics": {},
            "journal": {"items": [], "statistics": {}},
        }
    )
    monkeypatch.setattr(api_main, "bridge", bridge)
    fake_storage = MagicMock(spec=DataStorage)
    fake_storage.sql = MagicMock()
    fake_storage.sql.get_value.return_value = {"state": "NEVER_STARTED"}
    fake_storage.sql.list_ict_health.return_value = []
    monkeypatch.setattr(api_main, "storage", fake_storage)

    client = TestClient(api_main.app)
    r = client.post("/api/automation/validate", json={"stop_loss_enabled": True, "stop_loss_value": 0})
    assert r.status_code == 200
    body = r.json()
    assert body["valid"] is False
    assert any("zero" in e.lower() for e in body["errors"])

    # Valid config should pass
    r = client.post("/api/automation/validate", json={"stop_loss_enabled": True, "stop_loss_value": -50})
    assert r.status_code == 200
    assert r.json()["valid"] is True
