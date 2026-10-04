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
        with patch("services.operational_runtime.TradeSafetyService") as safety_cls:
            safety = safety_cls.return_value
            safety.is_running = True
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
    assert health()["ok"] is False
