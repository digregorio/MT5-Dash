"""Signals service.

Keeps non-UI signal logic out of Streamlit tabs:
- Retrieve recent Smart Money signals
- Deduplicate signals
- Compute current status (active/completed/unknown)

Designed to be stored in `st.session_state` and reused across refreshes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


@dataclass
class SignalStatus:
    status: str  # active/completed/unknown/invalid
    current_price: float
    pnl_pct: float
    reached_sl: bool = False
    reached_tp: bool = False


class SignalsService:
    def __init__(self, data_storage, asset_service):
        self.data_storage = data_storage
        self.asset_service = asset_service

    def list_signals(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        return self.data_storage.get_smart_money_signals(limit=limit)

    @staticmethod
    def _dedupe(signals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # Keep first occurrence (newest-first ordering is handled by storage)
        unique: dict[Tuple[Any, Any, Any], Dict[str, Any]] = {}
        for sig in signals:
            key = (sig.get("symbol"), sig.get("action"), sig.get("entry_price"))
            if key not in unique:
                unique[key] = sig
        return list(unique.values())

    def compute_status(self, signal: Dict[str, Any]) -> SignalStatus:
        symbol = signal.get("symbol") or ""
        action = signal.get("action") or ""
        entry_price = signal.get("entry_price") or 0
        stop_loss = signal.get("stop_loss") or 0
        take_profit = signal.get("take_profit") or 0

        if not symbol or not entry_price:
            return SignalStatus(status="invalid", current_price=0.0, pnl_pct=0.0)

        price_data = self.asset_service.get_current_price(symbol)
        if not price_data:
            return SignalStatus(status="unknown", current_price=0.0, pnl_pct=0.0)

        # Use bid for SELL, ask for BUY (fallback to last)
        if action == "BUY":
            current_price = float(price_data.get("ask") or price_data.get("last") or entry_price)
            pnl_pct = ((current_price - entry_price) / entry_price) * 100 if entry_price > 0 else 0.0
            reached_tp = take_profit > 0 and current_price >= take_profit
            reached_sl = stop_loss > 0 and current_price <= stop_loss
        else:  # SELL
            current_price = float(price_data.get("bid") or price_data.get("last") or entry_price)
            pnl_pct = ((entry_price - current_price) / entry_price) * 100 if entry_price > 0 else 0.0
            reached_tp = take_profit > 0 and current_price <= take_profit
            reached_sl = stop_loss > 0 and current_price >= stop_loss

        status = "completed" if (reached_tp or reached_sl) else "active"
        return SignalStatus(
            status=status,
            current_price=current_price,
            pnl_pct=pnl_pct,
            reached_sl=reached_sl,
            reached_tp=reached_tp,
        )

    def build_view_model(self, *, limit: int = 100) -> dict:
        """Return dict for UI consumption.

        Returns:
            {
              'active': [signal...],
              'completed': [signal...],
              'status_by_key': {(symbol, action, entry): SignalStatus, ...}
            }
        """
        raw = self.list_signals(limit=limit)
        deduped = self._dedupe(raw)

        status_by_key: dict[Tuple[Any, Any, Any], SignalStatus] = {}
        active: list[Dict[str, Any]] = []
        completed: list[Dict[str, Any]] = []

        for s in deduped:
            key = (s.get("symbol"), s.get("action"), s.get("entry_price"))
            st = self.compute_status(s)
            status_by_key[key] = st
            if st.status == "active":
                active.append(s)
            else:
                completed.append(s)

        return {"active": active, "completed": completed, "status_by_key": status_by_key}
