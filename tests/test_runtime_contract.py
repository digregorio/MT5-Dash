from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pandas as pd


def test_runtime_snapshot_contract():
    with patch("services.operational_runtime.MT5Service") as mt5_cls:
        mt5 = mt5_cls.return_value
        mt5.connected = True
        mt5.last_positions_snapshot_valid = True
        mt5.get_account_info.return_value = {"balance": 100, "equity": 110, "profit": 10, "currency": "USD"}
        mt5.get_positions.return_value = pd.DataFrame()
        from services.operational_runtime import OperationalRuntime
        runtime = OperationalRuntime.create()
        runtime.running = True
        runtime.state = "MONITORING"
        snapshot = runtime.snapshot()
        assert snapshot["valid"] is True
        assert snapshot["account"]["equity"] == 110
        assert snapshot["positions"] == []


def test_api_health_without_runtime():
    from api.main import health
    assert "ok" in health()


def test_failed_poll_keeps_last_published_journal_and_alerts():
    from services.operational_runtime import OperationalRuntime
    bridge = MagicMock()
    bridge.read_snapshot.return_value = {"published_at": __import__("time").time(), "journal": {"items": [{"trade_id": "one"}]},
                                         "alerts": {"history": [{"id": "alert"}]}, "account": {"balance": 1}, "positions": []}
    runtime = OperationalRuntime(storage=MagicMock(), mt5=MagicMock(), positions=MagicMock(),
                                 alerts=MagicMock(), automation=MagicMock(), journal=MagicMock(), bridge=bridge)
    runtime._thread = MagicMock()
    runtime._thread.is_alive.return_value = True
    runtime.running = True
    runtime.state = "DEGRADED"
    runtime._publish_status()
    payload = bridge.publish_snapshot.call_args.args[0]
    assert payload["journal"]["items"] == [{"trade_id": "one"}]
    assert payload["alerts"]["history"] == [{"id": "alert"}]
    assert payload["stale_data"] is True


def test_runtime_poll_does_not_race_notification_journal_observer():
    from services.operational_runtime import OperationalRuntime
    mt5 = MagicMock()
    mt5.get_account_info.return_value = {"login": 1, "balance": 100}
    mt5.get_positions.return_value = pd.DataFrame()
    mt5.last_positions_snapshot_valid = True
    journal = MagicMock()
    runtime = OperationalRuntime(storage=MagicMock(), mt5=mt5, positions=MagicMock(),
                                 alerts=MagicMock(), automation=MagicMock(), journal=journal)
    runtime.snapshot = MagicMock(return_value={})
    runtime.poll_once()
    journal.observe.assert_not_called()
