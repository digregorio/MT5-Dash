import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_profit_tracking_persists_until_new_cycle(tmp_path, monkeypatch):
    import services.data_storage as storage_module
    monkeypatch.setattr(storage_module, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(storage_module, 'PROFIT_TRACKING_FILE', tmp_path / 'profit_tracking.json')
    monkeypatch.setattr(storage_module, 'ACCOUNT_RECORDS_FILE', tmp_path / 'account_records.json')
    from services.data_storage import DataStorage
    try:
        from services.profit_manager import ProfitManager
    except ModuleNotFoundError as exc:
        pytest.skip(f"Runtime dependency unavailable: {exc}")

    class MT5:
        def get_account_info(self):
            return {'profit': 10, 'balance': 1000, 'equity': 1010}

    class Positions:
        pass

    first = ProfitManager(MT5(), Positions(), DataStorage())
    first.reset_tracking({'profit': 10, 'balance': 1000, 'equity': 1010})
    first.update_profit_tracking(current_profit=30)
    first.update_account_tracking(1000, 1030, 30)
    first._save_tracking()
    first._save_account_records()

    second = ProfitManager(MT5(), Positions(), DataStorage())
    assert second.max_profit == 30
    assert second.max_equity == 1030

    second.reset_tracking({'profit': 2, 'balance': 1000, 'equity': 1002})
    assert second.max_profit == 2
    assert second.min_profit == 2
    assert second.max_equity == 1002
    assert second.min_equity == 1002
