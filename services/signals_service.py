"""Signals service.

Keeps non-UI signal logic out of Streamlit tabs:
- Retrieve recent Smart Money signals
- Deduplicate signals
- Compute current status (active/completed/unknown)

Designed to be stored in `st.session_state` and reused across refreshes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Tuple


@dataclass
class SignalStatus:
    status: str  # active/completed/unknown/invalid
    current_price: float
    pnl_pct: float
    reached_sl: bool = False
    reached_tp: bool = False


def _parse_ts(ts: Any) -> float:
    """Parse stored timestamp into epoch seconds.

    Stored signals typically use "%Y-%m-%d %H:%M:%S".
    Returns 0.0 if parsing fails.
    """

    if not ts:
        return 0.0

    if isinstance(ts, (int, float)):
        return float(ts)

    if isinstance(ts, datetime):
        return ts.timestamp()

    if isinstance(ts, str):
        # Fast path for the known format
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(ts, fmt).timestamp()
            except Exception:
                pass

        # Best-effort: try fromisoformat
        try:
            return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
        except Exception:
            return 0.0

    return 0.0


class SignalsService:
    def __init__(self, data_storage, asset_service, signal_archive_service=None):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.signal_archive_service = signal_archive_service

    def list_signals(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        """List recent signals.

        Ensures each signal has an `id` (backward compatibility for older stored entries).
        """
        signals = self.data_storage.get_smart_money_signals(limit=limit)
        for s in signals:
            if not s.get('id'):
                ts = s.get('timestamp', '')
                symbol = s.get('symbol', '')
                action = s.get('action', '')
                entry = s.get('entry_price', '')
                s['id'] = f"{symbol}_{action}_{entry}_{ts}"
        return signals

    def archive_signal(self, signal: Dict[str, Any]) -> None:
        """Archive a signal (moves it out of active/completed lists).

        Captures realized pnl_pct at archive time based on last known price.
        """
        if not self.signal_archive_service:
            return

        status = self.compute_status(signal)
        to_store = dict(signal)
        to_store['archived_pnl_pct'] = status.pnl_pct
        to_store['archived_status'] = status.status
        self.signal_archive_service.archive(to_store)

    @staticmethod
    def _dedupe(signals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # Keep first occurrence (newest-first ordering is handled by storage)
        unique: dict[Tuple[Any, Any, Any, Any], Dict[str, Any]] = {}
        for sig in signals:
            key = (
                sig.get("symbol"),
                sig.get("action"),
                sig.get("entry_price"),
                sig.get("logic_type") or "legacy_confluence",
            )
            if key not in unique:
                unique[key] = sig
        return list(unique.values())

    def compute_status(self, signal: Dict[str, Any]) -> SignalStatus:
        def _to_float(v: Any) -> float:
            try:
                if v is None:
                    return 0.0
                return float(v)
            except Exception:
                return 0.0

        symbol = (signal.get("symbol") or "").strip()
        action = (signal.get("action") or "").strip().upper()

        entry_price = _to_float(signal.get("entry_price"))
        # logic_type is used for dedupe/UI separation; it does not affect PnL math
        _logic_type = signal.get("logic_type") or "legacy_confluence"
        stop_loss = _to_float(signal.get("stop_loss"))
        take_profit = _to_float(signal.get("take_profit"))

        if not symbol or entry_price <= 0:
            return SignalStatus(status="invalid", current_price=0.0, pnl_pct=0.0)

        price_data = self.asset_service.get_current_price(symbol)
        if not price_data:
            # Fallback: show entry as "current" so UI doesn't display N/A.
            # Status is unknown because we couldn't fetch a live price.
            return SignalStatus(status="unknown", current_price=float(entry_price), pnl_pct=0.0)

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

    def build_view_model(self, *, limit: int = 100, confirm_within_s: float = 30 * 60) -> dict:
        """Return dict for UI consumption.

        Also computes a cross-logic "confirmed" flag per signal:
        a signal is confirmed if the *other* logic produced a signal with the same
        symbol + action within `confirm_within_s`.

        Returns:
            {
              'active': [signal...],
              'completed': [signal...],
              'status_by_key': {(symbol, action, entry, logic_type): SignalStatus, ...},
              'confirmed_ids': {signal_id: True, ...},
              'confirm_window_s': float,
            }
        """

        raw = self.list_signals(limit=limit)
        deduped = self._dedupe(raw)

        # Confirmation: match across logic types per (symbol, action)
        # using timestamp proximity.
        confirm_window_s = float(confirm_within_s)
        by_symbol_action: dict[Tuple[str, str], list[Dict[str, Any]]] = {}
        for s in deduped:
            symbol = (s.get('symbol') or '').strip()
            action = (s.get('action') or '').strip().upper()
            if not symbol or action not in ('BUY', 'SELL'):
                continue
            by_symbol_action.setdefault((symbol, action), []).append(s)

        confirmed_ids: dict[str, bool] = {}
        for (symbol, action), group in by_symbol_action.items():
            # Split by logic type
            legacy = [g for g in group if (g.get('logic_type') or 'legacy_confluence') == 'legacy_confluence']
            trend = [g for g in group if (g.get('logic_type') or 'legacy_confluence') == 'smc_trend_following']

            if not legacy or not trend:
                continue

            # Sort by time
            legacy.sort(key=lambda x: _parse_ts(x.get('timestamp')))
            trend.sort(key=lambda x: _parse_ts(x.get('timestamp')))

            # Two-pointer scan for any matches within window
            j = 0
            for a_sig in legacy:
                a_t = _parse_ts(a_sig.get('timestamp'))
                if a_t <= 0:
                    continue

                while j < len(trend) and _parse_ts(trend[j].get('timestamp')) < a_t - confirm_window_s:
                    j += 1

                k = j
                while k < len(trend):
                    b_sig = trend[k]
                    b_t = _parse_ts(b_sig.get('timestamp'))
                    if b_t <= 0:
                        k += 1
                        continue
                    if b_t > a_t + confirm_window_s:
                        break

                    # Found confirmation
                    a_id = a_sig.get('id')
                    b_id = b_sig.get('id')
                    if a_id:
                        confirmed_ids[str(a_id)] = True
                    if b_id:
                        confirmed_ids[str(b_id)] = True
                    k += 1

        status_by_key: dict[Tuple[Any, Any, Any, Any], SignalStatus] = {}
        active: list[Dict[str, Any]] = []
        completed: list[Dict[str, Any]] = []

        for s in deduped:
            logic_type = s.get("logic_type") or "legacy_confluence"
            key = (
                s.get("symbol"),
                s.get("action"),
                s.get("entry_price"),
                logic_type,
            )

            # attach confirmation info (non-persistent)
            sid = s.get('id')
            s['confirmed'] = bool(sid and confirmed_ids.get(str(sid)))
            s['confirm_window_s'] = confirm_window_s

            st = self.compute_status(s)
            status_by_key[key] = st
            if st.status == "active":
                active.append(s)
            else:
                completed.append(s)

        return {
            "active": active,
            "completed": completed,
            "status_by_key": status_by_key,
            "confirmed_ids": confirmed_ids,
            "confirm_window_s": confirm_window_s,
        }
