from unittest.mock import MagicMock
import pandas as pd
import pytest


def automation_with_storage(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower())
    from services.data_storage import DataStorage
    from services.trade_automation import TradeAutomation
    storage = DataStorage()
    mt5 = MagicMock()
    positions = MagicMock()
    alerts = MagicMock(data_storage=storage)
    return TradeAutomation(mt5, positions, alerts, storage), storage


def test_protection_configuration_is_saved_and_reloaded(tmp_path, monkeypatch):
    automation, storage = automation_with_storage(tmp_path, monkeypatch)
    automation.set_stop_loss(True, value=-50)
    automation.set_take_profit(True, percentage=2)
    automation.set_seek_zero_triggers(True, -25, True, 30)
    automation.set_equity_seeker(True, 1000)
    reloaded = type(automation)(automation.mt5_service, automation.position_manager, automation.alert_service, storage)
    assert reloaded.stop_loss_enabled is True
    assert reloaded.stop_loss_value == -50
    assert reloaded.take_profit_percentage == 2
    assert reloaded.seek_zero_trigger_negative_value == -25
    assert reloaded.seek_zero_trigger_positive_value == 30
    assert reloaded.equity_seeker_target == 1000


def test_invalid_enabled_protection_is_rejected(tmp_path, monkeypatch):
    automation, _ = automation_with_storage(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        automation.set_stop_loss(True, value=0)
    with pytest.raises(ValueError):
        automation.set_take_profit(True, value=10, percentage=2)


def test_complete_configuration_is_atomic_and_has_no_operational_defaults(tmp_path, monkeypatch):
    automation, storage = automation_with_storage(tmp_path, monkeypatch)
    assert automation.take_profit_value is None
    assert automation.equity_seeker_target is None

    result = automation.set_configuration({
        "stop_loss_enabled": True,
        "stop_loss_value": -75,
        "stop_loss_percentage": None,
        "take_profit_enabled": True,
        "take_profit_value": 240,
        "take_profit_percentage": None,
        "seek_zero_enabled": True,
        "seek_zero_trigger_negative_enabled": True,
        "seek_zero_trigger_negative_value": -30,
        "seek_zero_trigger_positive_enabled": True,
        "seek_zero_trigger_positive_value": 80,
        "equity_seeker_enabled": True,
        "equity_seeker_target": 1250,
    })
    assert result["take_profit_value"] == 240
    assert result["equity_seeker_target"] == 1250
    persisted = storage.load_alerts_config()["automation"]
    assert persisted["schema_version"] == 2
    assert persisted["take_profit_value"] == 240

    with pytest.raises(ValueError):
        automation.set_configuration({
            "stop_loss_enabled": True,
            "stop_loss_value": -50,
            "stop_loss_percentage": 2,
        })
    assert automation.take_profit_value == 240
