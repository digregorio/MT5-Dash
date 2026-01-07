"""Signals service.

Keeps non-UI signal logic out of Streamlit tabs:
- Retrieve recent Smart Money signals
- Deduplicate signals
- Compute current status (active/completed/unknown)

Designed to be stored in `st.session_state` and reused across refreshes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Tuple, Optional
import time
from utils.converters import parse_timestamp, safe_float

logger = logging.getLogger(__name__)

@dataclass
class SignalStatus:
    status: str  # active/completed/unknown/invalid
    current_price: float
    pnl_pct: float
    reached_sl: bool = False
    reached_tp: bool = False


class SignalsService:
    def __init__(self, data_storage, asset_service, signal_archive_service=None):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.signal_archive_service = signal_archive_service
        
        # Cache for View Model
        self._vm_cache: Dict[str, Any] = {}
        self._vm_last_update: float = 0.0
        self._vm_ttl: float = 1.0  # 1 second cache for view model

    def list_signals(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        """List recent signals.

        Ensures each signal has an `id` (backward compatibility for older stored entries).
        """
        signals = self.data_storage.get_smart_money_signals(limit=limit)
        # Fast fix for missing IDs
        for s in signals:
            if not s.get('id'):
                ts = s.get('timestamp', '')
                symbol = s.get('symbol', '')
                action = s.get('action', '')
                entry = s.get('entry_price', '')
                s['id'] = f"{symbol}_{action}_{entry}_{ts}"
        return signals

    def archive_signal(self, signal: Dict[str, Any]) -> None:
        """Archive a signal (moves it out of active/completed lists)."""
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

    def compute_status(self, signal: Dict[str, Any], price_data: Optional[Dict] = None) -> SignalStatus:
        """Compute status of a signal.
        
        Signal Lifecycle:
        1. ACTIVE: Signal is open, current price is between SL and TP
        2. COMPLETED: Price hit SL or TP - signal is permanently closed
        
        IMMUTABILITY GUARANTEE:
        Once a signal is marked as 'completed' and persisted to storage,
        it will NEVER be recalculated. This prevents completed signals
        from appearing as 'active' if price temporarily moves away from SL/TP.
        
        Args:
            signal: The signal data
            price_data: Optional pre-fetched price data to avoid DB/API calls
            
        Returns:
            SignalStatus with current state
        """
        # IMMUTABILITY: If signal is already persistently completed, return frozen status
        # This is critical - completed signals must NEVER be recalculated
        stored_status = signal.get('status')
        if stored_status == 'completed':
            logger.debug(f"Signal {signal.get('id')} is frozen as completed")
            return SignalStatus(
                status='completed',
                current_price=safe_float(signal.get('exit_price', 0)) or safe_float(signal.get('entry_price', 0)),
                pnl_pct=safe_float(signal.get('pnl_pct', 0)),
                reached_sl=signal.get('outcome') == 'sl',
                reached_tp=signal.get('outcome') == 'tp'
            )

        symbol = (signal.get("symbol") or "").strip()
        action = (signal.get("action") or "").strip().upper()
        entry_price = safe_float(signal.get("entry_price"))
        stop_loss = safe_float(signal.get("stop_loss"))
        take_profit = safe_float(signal.get("take_profit"))

        if not symbol or entry_price <= 0:
            return SignalStatus(status="invalid", current_price=0.0, pnl_pct=0.0)

        # Use provided price data only - NO FALLBACK to MT5 calls!
        # This is critical to prevent blocking in Streamlit fragments.
        # If price_data is None, return 'unknown' status (UI can handle gracefully)
        if not price_data:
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
        """Return dict for UI consumption. Optimized for performance.
        
        IMPORTANT: Uses cached prices from StateStore (updated by NotificationService)
        to avoid blocking MT5 calls in Streamlit fragments.
        """
        
        # Check cache
        now = time.time()
        if self._vm_cache and (now - self._vm_last_update < self._vm_ttl):
            return self._vm_cache

        raw = self.list_signals(limit=limit)
        deduped = self._dedupe(raw)

        # 1. Collect all symbols needed (Only for ACTIVE signals)
        # Optimization: Don't fetch prices for completed signals
        symbols_needed = set()
        for s in deduped:
            if s.get("symbol") and s.get("status") != 'completed':
                symbols_needed.add(s.get("symbol"))
        
        # 2. Get prices from StateStore cache (NON-BLOCKING)
        # This is the key fix: we read from cache updated by background NotificationService
        # instead of making blocking MT5 calls in the UI thread
        from services.state_store import get_state_store
        state_store = get_state_store()
        cached_prices = state_store.get_prices_data()
        prices_map = cached_prices.prices_map

        # 3. Confirmation Logic (Optimized)
        confirm_window_s = float(confirm_within_s)
        confirmed_ids: dict[str, bool] = {}
        
        # Group by (symbol, action)
        by_sa: dict[Tuple[str, str], List[Dict]] = {}
        for s in deduped:
            sym = s.get('symbol')
            act = s.get('action')
            if sym and act:
                by_sa.setdefault((sym, act), []).append(s)

        for (sym, act), group in by_sa.items():
            if len(group) < 2: continue # Can't confirm if only 1 signal

            # Separate by logic type
            legacy = []
            trend = []
            for s in group:
                l_type = s.get('logic_type') or 'legacy_confluence'
                if l_type == 'legacy_confluence':
                    legacy.append(s)
                elif l_type == 'smc_trend_following':
                    trend.append(s)
            
            if not legacy or not trend:
                continue

            # Sort both by timestamp
            legacy.sort(key=lambda x: parse_timestamp(x.get('timestamp')))
            trend.sort(key=lambda x: parse_timestamp(x.get('timestamp')))
            
            # Linear scan for matches (O(N+M))
            j = 0
            for l_sig in legacy:
                l_ts = parse_timestamp(l_sig.get('timestamp'))
                if l_ts <= 0: continue
                
                # Advance j to start of window
                while j < len(trend) and parse_timestamp(trend[j].get('timestamp')) < l_ts - confirm_window_s:
                    j += 1
                
                # Check signals in window
                k = j
                while k < len(trend):
                    t_sig = trend[k]
                    t_ts = parse_timestamp(t_sig.get('timestamp'))
                    if t_ts <= 0: 
                        k += 1
                        continue
                        
                    if t_ts > l_ts + confirm_window_s:
                        break # Outside window
                    
                    # Match found
                    if l_sig.get('id'): confirmed_ids[str(l_sig['id'])] = True
                    if t_sig.get('id'): confirmed_ids[str(t_sig['id'])] = True
                    k += 1

        # 4. Build Result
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

            sid = s.get('id')
            s['confirmed'] = bool(sid and confirmed_ids.get(str(sid)))
            s['confirm_window_s'] = confirm_window_s

            # Pass pre-fetched price data
            price_data = prices_map.get(s.get("symbol", ""))
            
            # Compute status
            st_obj = self.compute_status(s, price_data=price_data)
            
            # PERSISTENCE CHECK: If status changed to completed dynamically, save it!
            # Only if it wasn't already stored as completed
            if st_obj.status == 'completed' and s.get('status') != 'completed' and sid:
                # Determine outcome
                outcome = 'tp' if st_obj.reached_tp else ('sl' if st_obj.reached_sl else 'closed')
                
                updates = {
                    'status': 'completed',
                    'outcome': outcome,
                    'exit_price': st_obj.current_price,
                    'pnl_pct': st_obj.pnl_pct,
                    'completed_at': datetime.now().isoformat()
                }
                # Update storage
                try:
                    self.data_storage.update_smart_money_signal(sid, updates)
                    # Update local object too so UI sees it immediately
                    s.update(updates)
                except Exception as e:
                    # Log but continue
                    logger.error(f"Error persisting signal completion: {e}")
            
            status_by_key[key] = st_obj
            if st_obj.status == "active":
                active.append(s)
            else:
                completed.append(s)

        result = {
            "active": active,
            "completed": completed,
            "status_by_key": status_by_key,
            "confirmed_ids": confirmed_ids,
            "confirm_window_s": confirm_window_s,
        }
        
        self._vm_cache = result
        self._vm_last_update = now
        return result