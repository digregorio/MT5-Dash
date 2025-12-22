"""Alerts tab service.

Encapsulates non-UI logic used by Alerts & Automation tab:
- Watchlist access
- Price alert view model for watchlist
- Helpers for financial alert display normalization

The goal is to keep `tabs/alerts.py` primarily focused on rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class PriceAlertContext:
    symbol: str
    current_price_ref: float


class AlertsTabService:
    def __init__(self, *, data_storage, asset_service, price_alert_service, alert_service):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.price_alert_service = price_alert_service
        self.alert_service = alert_service

    def get_watchlist(self) -> List[str]:
        return self.data_storage.load_watchlist()

    def get_price_alerts_for_watchlist(self, watchlist: List[str]) -> List[dict]:
        alerts = self.price_alert_service.get_price_alerts()
        return [a for a in alerts if a.get('symbol') in (watchlist or [])]

    def add_price_alert(self, symbol: str, price: float, condition: str) -> str:
        return self.price_alert_service.add_price_alert(symbol, price, condition)

    def remove_price_alert(self, alert_id: str) -> None:
        self.price_alert_service.remove_price_alert(alert_id)

    def reset_price_alert(self, alert_id: str) -> None:
        self.price_alert_service.reset_alert(alert_id)

    def load_alerts_config(self) -> dict:
        return self.data_storage.load_alerts_config()

    def save_alerts_config(self, config: dict) -> None:
        self.data_storage.save_alerts_config(config)

    def get_price_context(self, symbol: str) -> PriceAlertContext:
        current_price_data = self.asset_service.get_current_price(symbol)
        current_price_ref = 0.0
        if current_price_data:
            current_price_ref = float(current_price_data.get('last') or current_price_data.get('bid') or 0.0)
        return PriceAlertContext(symbol=symbol, current_price_ref=current_price_ref)

    @staticmethod
    def normalize_financial_alert_value(alert_type: str, value: float) -> float:
        """Normalize financial alert value for display.

        - Profit thresholds are displayed positive.
        - Loss thresholds are displayed negative.
        """
        if alert_type == 'loss':
            return -abs(value)
        return abs(value)

    def get_financial_alerts(self) -> list:
        return self.alert_service.get_financial_alerts()

    def add_financial_alert(self, alert_type: str, value: float, sound_config: dict) -> str:
        return self.alert_service.add_financial_alert(alert_type, value, sound_config)

    def remove_financial_alert(self, alert_id: str) -> None:
        self.alert_service.remove_financial_alert(alert_id)

    def clear_all_financial_alerts(self) -> None:
        self.alert_service.clear_all_financial_alerts()
