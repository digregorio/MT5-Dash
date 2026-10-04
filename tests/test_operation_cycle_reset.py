import pytest
import pandas as pd
from unittest.mock import MagicMock


def test_automations_start_completely_disabled(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower())
    from services.data_storage import DataStorage
    
    storage = DataStorage()
    mt5 = MagicMock()
    positions = MagicMock()
    alerts = MagicMock(data_storage=storage)
    
    assert 'automation' not in storage.load_alerts_config()


def test_operation_cycle_detects_new_assets_and_resets(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower())
    from services.data_storage import DataStorage
    from services.profit_manager import ProfitManager
    from services.operational_runtime import OperationalRuntime

    storage = DataStorage()
    mt5 = MagicMock()
    mt5.connected = True
    mt5.last_positions_snapshot_valid = True
    mt5.get_account_info.return_value = {'balance': 1000.0, 'equity': 1000.0, 'profit': 0.0, 'currency': 'USD'}
    
    pos_mgr = MagicMock()
    profit = ProfitManager(mt5, pos_mgr, storage)
    alerts = MagicMock(data_storage=storage)
    auto = MagicMock()
    journal = MagicMock()
    safety = MagicMock()

    runtime = OperationalRuntime(
        storage=storage, mt5=mt5, positions=pos_mgr, profit=profit,
        alerts=alerts, automation=auto, journal=journal, notifications=None
    )
    runtime.running = True
    runtime.state = "MONITORING"

    # 1. Start flat (0 positions)
    flat_df = pd.DataFrame()
    reset = runtime._check_new_trade_cycle(flat_df, account={'balance': 1000, 'equity': 1000, 'profit': 0})
    assert reset is False
    assert runtime._cycle_positions_count == 0

    # 2. Enter EURUSD operation
    eur_df = pd.DataFrame([{'ticket': 101, 'symbol': 'EURUSD', 'profit': 15.0}])
    reset = runtime._check_new_trade_cycle(eur_df, account={'balance': 1000, 'equity': 1015, 'profit': 15.0})
    assert reset is True  # flat -> open resets metrics
    assert runtime.profit.max_profit == 15.0
    assert runtime.profit.max_equity == 1015.0

    # Update profit while trading EURUSD
    runtime.profit.update_profit_tracking(current_profit=45.0)
    runtime.profit.update_account_tracking(balance=1000, equity=1045, profit=45.0)
    assert runtime.profit.max_profit == 45.0
    assert runtime.profit.max_equity == 1045.0

    # Next poll on same asset EURUSD - should not reset
    reset = runtime._check_new_trade_cycle(eur_df, account={'balance': 1000, 'equity': 1045, 'profit': 45.0})
    assert reset is False

    # 3. New asset operated: USDJPY (switched or new asset)
    jpy_df = pd.DataFrame([{'ticket': 202, 'symbol': 'USDJPY', 'profit': 5.0}])
    reset = runtime._check_new_trade_cycle(jpy_df, account={'balance': 1000, 'equity': 1005, 'profit': 5.0})
    assert reset is True  # new asset detected!
    # Extremes must be reset to the new operation's baseline!
    assert runtime.profit.max_profit == 5.0
    assert runtime.profit.min_profit == 5.0
    assert runtime.profit.max_equity == 1005.0
    assert runtime.profit.min_equity == 1005.0

    # 4. Operation ends (open -> flat): extremes and curve PERSIST for review.
    runtime.profit.update_profit_tracking(current_profit=-8.0)
    runtime.profit.update_account_tracking(balance=1000, equity=992, profit=-8.0)
    closed_max = runtime.profit.max_profit
    closed_min = runtime.profit.min_profit
    closed_max_eq = runtime.profit.max_equity
    reset = runtime._check_new_trade_cycle(pd.DataFrame(), account={'balance': 1000, 'equity': 992, 'profit': -8.0})
    assert reset is True  # cycle closed (timestamp advances)...
    assert runtime.profit.max_profit == closed_max  # ...but extremes preserved
    assert runtime.profit.min_profit == closed_min
    assert runtime.profit.max_equity == closed_max_eq

    # 5. A NEW trade starts (flat -> open): NOW the extremes reset.
    reset = runtime._check_new_trade_cycle(
        pd.DataFrame([{'ticket': 303, 'symbol': 'XAUUSD', 'profit': 2.0}]),
        account={'balance': 1000, 'equity': 1002, 'profit': 2.0},
    )
    assert reset is True
    assert runtime.profit.max_profit == 2.0
    assert runtime.profit.min_profit == 2.0
    assert runtime.profit.max_equity == 1002.0
    assert runtime.profit.min_equity == 1002.0


def test_command_reset_tracking(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower())
    from services.data_storage import DataStorage
    from services.profit_manager import ProfitManager
    from services.operational_runtime import OperationalRuntime

    storage = DataStorage()
    mt5 = MagicMock()
    mt5.connected = True
    mt5.last_positions_snapshot_valid = True
    mt5.get_account_info.return_value = {'balance': 1000.0, 'equity': 1020.0, 'profit': 20.0, 'currency': 'USD'}
    mt5.get_positions.return_value = pd.DataFrame([{'ticket': 303, 'symbol': 'BTCUSD', 'profit': 20.0}])

    pos_mgr = MagicMock()
    profit = ProfitManager(mt5, pos_mgr, storage)
    alerts = MagicMock(data_storage=storage)
    auto = MagicMock()
    journal = MagicMock()
    safety = MagicMock()

    runtime = OperationalRuntime(
        storage=storage, mt5=mt5, positions=pos_mgr, profit=profit,
        alerts=alerts, automation=auto, journal=journal, notifications=None
    )
    runtime.running = True

    # Simulate accumulated extremes
    profit.update_profit_tracking(current_profit=150.0)
    profit.update_account_tracking(balance=1000, equity=1150, profit=150.0)
    assert profit.max_profit == 150.0
    assert profit.max_equity == 1150.0

    # User clicks "Zerar métricas" -> executes RESET_TRACKING
    res = runtime.execute_command("RESET_TRACKING")
    assert res["reset"] is True
    assert profit.max_profit == 20.0
    assert profit.min_profit == 20.0
    assert profit.max_equity == 1020.0
    assert profit.min_equity == 1020.0


def test_operation_cycle_persisted_and_in_snapshot(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE', 'OPERATION_CYCLE_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower(), raising=False)
    import pandas as pd
    from unittest.mock import MagicMock
    from services.data_storage import DataStorage
    from services.profit_manager import ProfitManager
    from services.operational_runtime import OperationalRuntime

    storage = DataStorage()
    mt5 = MagicMock()
    mt5.connected = True
    mt5.last_positions_snapshot_valid = True
    mt5.get_account_info.return_value = {'balance': 1000.0, 'equity': 1000.0, 'profit': 0.0, 'currency': 'USD'}
    mt5.get_positions.return_value = pd.DataFrame()
    mt5.queue_depths.return_value = {"high": 0, "bulk": 0}

    profit = ProfitManager(mt5, MagicMock(), storage)
    runtime = OperationalRuntime(
        storage=storage, mt5=mt5, positions=MagicMock(), profit=profit,
        alerts=MagicMock(data_storage=storage), automation=MagicMock(), journal=MagicMock(),
        notifications=None,
    )
    runtime.running = True
    runtime.state = "MONITORING"

    runtime._check_new_trade_cycle(pd.DataFrame(), account={'profit': 0})
    assert storage.load_operation_cycle().get("started_at") is None
    runtime._check_new_trade_cycle(pd.DataFrame([{'ticket': 1, 'symbol': 'XAUUSD', 'profit': 3.0}]), account={'profit': 3.0})
    cycle = storage.load_operation_cycle()
    assert cycle["started_at"] is not None
    assert "flat -> open" in cycle["reason"]
    snap = runtime.snapshot()
    assert snap["operation_cycle"]["started_at"] == cycle["started_at"]


def test_history_cycle_filter(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.main as module

    client = TestClient(module.app)
    res = client.get("/api/history?limit=10&cycle=true")
    assert res.status_code == 200
    body = res.json()
    assert "cycle" in body and "scoped" in body and "items" in body


def test_cycle_reset_clears_persisted_snapshots(tmp_path, monkeypatch):
    """RESET_TRACKING must clear the SQLite snapshot curve, not just in-memory extremes."""
    import services.data_storage as ds
    monkeypatch.setattr(ds, 'DATA_DIR', tmp_path)
    for name in ('ALERTS_FILE', 'PROFIT_TRACKING_FILE', 'ACCOUNT_RECORDS_FILE', 'TRADE_JOURNAL_FILE', 'OPERATION_CYCLE_FILE'):
        monkeypatch.setattr(ds, name, tmp_path / name.lower(), raising=False)
    from services.data_storage import DataStorage
    from services.profit_manager import ProfitManager
    from services.operational_runtime import OperationalRuntime
    from services.storage.sqlite_store import SQLiteStore

    storage = DataStorage()
    sql = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(storage, "_sql", sql, raising=False)
    # Seed old snapshots so the curve has historical points
    for i in range(5):
        sql.append_snapshot({"timestamp": f"2026-09-29T00:0{i}:00", "account": {}, "profit": float(i), "positions": []})
    assert len(sql.list_snapshots(limit=10)) == 5

    mt5 = MagicMock()
    mt5.connected = True
    mt5.last_positions_snapshot_valid = True
    mt5.get_account_info.return_value = {'balance': 1000.0, 'equity': 1000.0, 'profit': 0.0, 'currency': 'USD'}
    profit = ProfitManager(mt5, MagicMock(), storage)
    runtime = OperationalRuntime(
        storage=storage, mt5=mt5, positions=MagicMock(), profit=profit,
        alerts=MagicMock(data_storage=storage), automation=MagicMock(), journal=MagicMock(),
        notifications=None,
    )
    runtime.running = True
    runtime.state = "MONITORING"
    # Force a fresh cycle via manual reset
    cycle = runtime._start_operation_cycle("manual reset", set(), set(), account={'balance': 1000.0, 'equity': 1000.0, 'profit': 0.0})
    remaining = sql.list_snapshots(limit=10)
    # Old snapshots cleared; only the new cycle baseline remains
    assert len(remaining) == 1
    assert remaining[0]["timestamp"] == cycle["started_at"]
    assert storage.load_operation_cycle()["started_at"] == cycle["started_at"]



def test_sync_history_async_endpoints():
    from fastapi.testclient import TestClient
    import api.main as module

    client = TestClient(module.app)
    res = client.get("/api/trade-history/sync/bad-id!")
    assert res.status_code == 400
