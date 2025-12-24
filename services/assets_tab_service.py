"""Asset Analysis tab service.

Encapsulates non-UI logic used by the Asset Analysis tab:
- Watchlist retrieval + broker validation/cleanup
- Add/remove watchlist symbols with strict broker validation
- Build price-alert view model for watchlist

This keeps `tabs/assets.py` focused on rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from utils.watchlist import validate_watchlist
from utils.symbols import validate_symbol


@dataclass(frozen=True)
class AddSymbolResult:
    ok: bool
    symbol: str
    message: str


class AssetsTabService:
    def __init__(self, *, data_storage, asset_service, mt5_service, price_alert_service):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.mt5_service = mt5_service
        self.price_alert_service = price_alert_service

    def get_available_symbols_for_autocomplete(self) -> List[str]:
        """Get all available symbols from broker for autocomplete."""
        if not self.mt5_service.connected:
            return []
        symbols = self.asset_service.get_available_symbols()
        return symbols  # Return ALL symbols for searchable dropdown

    def get_watchlist_validated(self) -> Tuple[List[str], List[str]]:
        """Return (watchlist, removed_invalid_symbols)."""
        watchlist = self.data_storage.load_watchlist()
        if not watchlist or not self.mt5_service.connected:
            return watchlist, []

        available = self.asset_service.get_available_symbols()
        valid, invalid = validate_watchlist(watchlist, available)
        if invalid:
            self.data_storage.save_watchlist(valid)
        return valid, invalid

    def add_to_watchlist_strict(self, symbol: str) -> AddSymbolResult:
        sym = (symbol or "").strip().upper()
        if not sym:
            return AddSymbolResult(False, sym, "Please enter a symbol")

        if not self.mt5_service.connected:
            return AddSymbolResult(False, sym, "MT5 not connected. Connect first to validate symbols.")

        available = self.asset_service.get_available_symbols()
        res = validate_symbol(sym, available)
        if not res.ok:
            return AddSymbolResult(False, res.normalized, res.reason)

        watchlist = self.data_storage.load_watchlist()
        if res.normalized.upper() in [s.upper() for s in watchlist]:
            return AddSymbolResult(False, res.normalized, f"{res.normalized} is already in watchlist")

        self.data_storage.add_to_watchlist(res.normalized)
        return AddSymbolResult(True, res.normalized, f"Added {res.normalized} to watchlist")

    def remove_from_watchlist(self, symbol: str) -> None:
        self.data_storage.remove_from_watchlist(symbol)

    def get_watchlist_price_alerts(self, watchlist: List[str]) -> List[dict]:
        all_alerts = self.price_alert_service.get_price_alerts()
        return [a for a in all_alerts if a.get('symbol') in (watchlist or [])]

    def add_price_alert(self, symbol: str, price: float, condition: str) -> str:
        return self.price_alert_service.add_price_alert(symbol, price, condition)

    def remove_price_alert(self, alert_id: str) -> None:
        self.price_alert_service.remove_price_alert(alert_id)

    def reset_price_alert(self, alert_id: str) -> None:
        self.price_alert_service.reset_alert(alert_id)

    def get_current_price_ref(self, symbol: str) -> float:
        price_data = self.asset_service.get_current_price(symbol)
        if not price_data:
            return 0.0
        return float(price_data.get('last') or price_data.get('bid') or 0.0)
