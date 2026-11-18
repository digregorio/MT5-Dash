from types import SimpleNamespace

from services.ict.alert_worker import IctAlertWorker
from services.storage.sqlite_store import SQLiteStore


def test_closure_evidence_survives_mute_and_duplicate_is_counted(tmp_path):
    worker = IctAlertWorker.__new__(IctAlertWorker)
    worker.store = SQLiteStore(tmp_path / "ops.sqlite")
    worker.prot_mgr = SimpleNamespace(is_muted=lambda *args: True)
    worker.stats = {"alerts": 0}
    worker._append_jsonl = lambda alert: None
    kwargs = dict(zone={"zone_id": "dst-close:dst-1"}, message="closed", explanation=[])
    worker._alert("DST_TRADE_CLOSED", "X", "X", "M15", **kwargs)
    worker._alert("DST_TRADE_CLOSED", "X", "X", "M15", **kwargs)
    assert len(worker.store.list_alerts()) == 1
    assert worker.stats["dedup_drops"] == 1
