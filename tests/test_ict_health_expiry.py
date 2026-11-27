"""HTTP health is evaluated at request time, not frozen at worker publication."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import time

import pytest
import api.main as main
from test_ict_api import client


NOW = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("old_success", [False, True])
def test_health_reclassifies_watermarks_with_now_and_broker_bar_close(client, monkeypatch, legacy, old_success):
    api, store = client
    offset = 5.5
    published = NOW - timedelta(hours=2)
    row = {"symbol": "GOLD", "timeframe": "M15", "status": "fresh", "ok": True,
           "last_success": (published if old_success else NOW).isoformat(),
           "last_closed_bar": (published.replace(tzinfo=None) + timedelta(hours=offset, minutes=-15)).isoformat()}
    status = {"state": "RUNNING", "mode": "full", "updated_at": published.isoformat(),
              "server_utc_offset_hours": offset}
    if not legacy:
        status.update(watermarks={"fresh": 1, "stale": 0, "total": 1}, watermark_rows=[row])
    store.set_value("ict_worker_status", status)
    monkeypatch.setattr(store, "list_watermarks", lambda: [deepcopy(row)])
    monkeypatch.setattr(main, "bridge", SimpleNamespace(read_snapshot=lambda **kw:
                        {"state": "MONITORING", "connected": True, "stale": False, "worker_alive": True}))
    monkeypatch.setattr(main, "alias_health", lambda: {})
    monkeypatch.setattr(main, "_context_payload", lambda **kw: {})
    monkeypatch.setattr(time, "time", lambda: NOW.timestamp())
    response = api.get("/api/ict/health")
    assert response.status_code == 200
    body = response.json()
    assert body["watermarks"]["fresh"] == 0
    assert body["watermarks"]["stale"] == 1
    assert body["watermark_rows"][0]["status"] == "stale"
    assert body["watermarks"]["checked_at"] == NOW.isoformat(timespec="seconds")
    assert body["worker"]["state"] == "RUNNING"  # Recorded state is not process liveness.
    assert body["worker_heartbeat"]["status"] == "stale"
    assert body["worker_heartbeat"]["age_seconds"] == 7200
    assert store.get_value("ict_worker_status") == status  # Read-only classification.


def test_health_reports_fresh_heartbeat_and_fresh_broker_close_independently(client, monkeypatch):
    api, store = client
    row = {"symbol": "GOLD", "timeframe": "M15", "last_success": NOW.isoformat(),
           "last_closed_bar": "2026-11-27T17:15:00"}  # +5:30 => closes at 12:00 UTC.
    store.set_value("ict_worker_status", {"state": "DEGRADED", "heartbeat_at": NOW.isoformat(),
                    "updated_at": "old-invalid", "server_utc_offset_hours": 5.5})
    monkeypatch.setattr(store, "list_watermarks", lambda: [row])
    monkeypatch.setattr(main, "bridge", SimpleNamespace(read_snapshot=lambda **kw:
                        {"state": "MONITORING", "connected": True, "stale": False}))
    monkeypatch.setattr(main, "alias_health", lambda: {})
    monkeypatch.setattr(main, "_context_payload", lambda **kw: {})
    monkeypatch.setattr(time, "time", lambda: NOW.timestamp())
    body = api.get("/api/ict/health").json()
    assert body["watermarks"]["fresh"] == 1
    assert body["worker"]["state"] == "DEGRADED"
    assert body["worker_heartbeat"]["status"] == "fresh"
    assert body["worker_heartbeat"]["age_seconds"] == 0
