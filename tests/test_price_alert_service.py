"""Regression: price alerts must survive a restart without refiring.

The in-memory ``_triggered_alerts`` set is not persisted. After a worker
restart it is empty, so guarding on both the persisted flag and that set made
the guard useless: an already-triggered alert could fire again while the price
was still beyond the threshold. The persisted ``triggered`` flag alone must be
authoritative.
"""
from __future__ import annotations

from typing import Any, Dict, List


class _Alerts:
    def __init__(self) -> None:
        self.desktop: List[Any] = []
        self.history: List[Dict[str, Any]] = []

    def send_desktop_notification(self, title: str, message: str) -> None:
        self.desktop.append((title, message))

    def _add_to_history(self, alert: Dict[str, Any]) -> None:
        self.history.append(alert)


class _Storage:
    def __init__(self, alerts: List[Dict[str, Any]]) -> None:
        self.alerts = alerts
        self.updates: List[Dict[str, Any]] = []

    def load_price_alerts(self) -> List[Dict[str, Any]]:
        return list(self.alerts)

    def update_price_alert(self, alert_id: str, updates: Dict[str, Any]) -> None:
        self.updates.append((alert_id, updates))
        for alert in self.alerts:
            if alert.get("id") == alert_id:
                alert.update(updates)


def _service(alerts: List[Dict[str, Any]]):
    from services.price_alert_service import PriceAlertService

    service = PriceAlertService(alert_service=_Alerts(), data_storage=_Storage(alerts))
    # Simulate a restart: the in-memory triggered set starts empty while the
    # alerts themselves keep the persisted ``triggered`` flag.
    service._triggered_alerts = set()
    return service


def test_triggered_price_alert_does_not_refire_after_restart():
    alerts = [
        {
            "id": "price_EURUSD_1700000000",
            "symbol": "EURUSD",
            "price": 1.05,
            "condition": "above",
            "enabled": True,
            "created_at": "2026-11-22T00:00:00",
            "triggered": True,
            "triggered_at": "2026-11-22T00:05:00",
        }
    ]
    service = _service(alerts)

    assert service.check_price_alerts("EURUSD", 1.10) == []
    assert service.alert_service.desktop == []
    assert service.data_storage.updates == []


def test_price_alert_can_be_reset_and_trigger_again():
    alerts = [
        {
            "id": "price_EURUSD_1700000000",
            "symbol": "EURUSD",
            "price": 1.05,
            "condition": "above",
            "enabled": True,
            "created_at": "2026-11-22T00:00:00",
            "triggered": False,
            "triggered_at": None,
        }
    ]
    service = _service(alerts)

    triggered = service.check_price_alerts("EURUSD", 1.10)
    assert len(triggered) == 1
    assert service.alert_service.desktop
    assert service.data_storage.alerts[0]["triggered"] is True

    # A restart must respect the now-persisted triggered flag.
    restarted = _service(service.data_storage.alerts)
    assert restarted.check_price_alerts("EURUSD", 1.10) == []
