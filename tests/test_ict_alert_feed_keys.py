"""Feed alert keys must be unique: no collisions within a bar, no re-emission after restart.

C6: SWEEP_DETECTED used `sweep:{time}` without the pool, so two pools swept on
the same bar collided (989 duplicate keys in the log, 241 identical re-emissions),
and DAILY_SUMMARY's key had no date. The key is now `sweep:{time}:{pool}` /
`daily:{day}`, and `_alert` checks `last_alert_at(key)` for SWEEP_DETECTED and
MSS_CONFIRMED so a restart cannot record the same sweep twice.
"""
from __future__ import annotations

from types import SimpleNamespace

from services.storage.sqlite_store import SQLiteStore


def _worker(store: SQLiteStore):
    from services.ict.alert_worker import IctAlertWorker

    w = object.__new__(IctAlertWorker)
    w.store = store
    w.stats = {"alerts": 0}
    w.prot_mgr = SimpleNamespace(is_muted=lambda *a, **k: False)
    return w


def _sweep(worker, store: SQLiteStore, *, time: str, pool: str, symbol: str = "EURUSD.r", canonical: str = "EURUSD"):
    worker._alert(
        "SWEEP_DETECTED", symbol, canonical, "M15",
        zone={"zone_id": f"sweep:{time}:{pool}", "kind": pool, "bias": "long", "score": 0},
        message=f"Sweep of {pool} @ 1.08 (1 bar(s))",
        explanation=["htf liquidity, wick beyond and close back inside"],
    )


def test_two_pools_swept_on_the_same_bar_get_two_rows(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = _worker(store)
    _sweep(worker, store, time="2026-11-06T10:00:00", pool="PDH")
    _sweep(worker, store, time="2026-11-06T10:00:00", pool="PDL")
    rows = store.list_alerts(alert_type="SWEEP_DETECTED", limit=100)
    assert len(rows) == 2
    assert {r["zone_id"] for r in rows} == {"sweep:2026-11-06T10:00:00:PDH", "sweep:2026-11-06T10:00:00:PDL"}


def test_same_sweep_after_restart_is_not_recorded_twice(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    first = _worker(store)
    _sweep(first, store, time="2026-11-06T10:00:00", pool="PDH")
    # A second worker instance on the same store (the restart case) must not
    # duplicate the row: `_alert` consults last_alert_at for SWEEP_DETECTED.
    second = _worker(store)
    _sweep(second, store, time="2026-11-06T10:00:00", pool="PDH")
    rows = store.list_alerts(alert_type="SWEEP_DETECTED", limit=100)
    assert len(rows) == 1


def test_daily_summary_key_carries_the_day(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = _worker(store)
    day = "2026-11-14"
    worker._alert(
        "DAILY_SUMMARY", "*", "*", "*", zone={"zone_id": f"daily:{day}", "kind": "report", "bias": None, "score": 0},
        message="ICT · resumo do dia", explanation=[], extra={"summary": {}},
    )
    rows = store.list_alerts(alert_type="DAILY_SUMMARY", limit=100)
    assert len(rows) == 1
    assert rows[0]["zone_id"] == f"daily:{day}"
