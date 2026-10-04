import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_alert_history_keeps_more_than_ten_and_reloads(tmp_path, monkeypatch):
    import services.data_storage as storage_module
    monkeypatch.setattr(storage_module, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(storage_module, 'ALERT_HISTORY_FILE', tmp_path / 'alert_history.json')
    from services.data_storage import DataStorage
    from services.alert_service import AlertService

    storage = DataStorage()
    service = AlertService(storage)
    for index in range(25):
        service._add_to_history({'type': 'test', 'title': f'Alert {index}', 'timestamp': f'2026-01-01 00:00:{index:02d}'})

    reloaded = AlertService(DataStorage())
    history = reloaded.get_alert_history()
    assert len(history) == 25
    assert history[0]['title'] == 'Alert 0'
    assert history[-1]['title'] == 'Alert 24'
