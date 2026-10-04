"""Notification Service - Background monitor for Alerts, UI Updates, and Signals.

This service handles non-critical background tasks:
1. Updating UI State Store (Profit, Account Info)
2. Checking Price Alerts
3. Scanning for Signals (Smart Money, Indicators)
4. Monitoring Trade History for TP fills
5. Managing Profit "Cross Zero" alerts
"""

from __future__ import annotations

import atexit
import logging
import threading
import time
from typing import Any, Dict, Optional

from services.circuit_breaker import CircuitBreaker, get_mt5_circuit_breaker
from services.events import (
    EventManager,
    ProfitUpdatedEvent,
    SLTPTriggeredEvent, # For Auto-Reset events
)
from services.metrics import MetricsService, get_metrics_service
from services.state_store import StateStore, get_state_store

from services.economic_calendar_service import get_calendar_service

logger = logging.getLogger(__name__)


class NotificationService:
    """Daemon thread for Non-Critical monitoring and alerts."""
    
    def __init__(
        self,
        mt5_service: Any = None,
        profit_manager: Any = None,
        alert_service: Any = None,
        price_alert_service: Any = None,
        data_storage: Any = None,
        history_service: Any = None,
        trade_journal: Any = None,
        smart_money_automation: Any = None,
        smart_money_service: Any = None,
        indicator_scanner: Any = None,
        realtime_scanner: Any = None,  # NEW: Multi-strategy scanner
        event_manager: Optional[EventManager] = None,
        state_store: Optional[StateStore] = None,
        check_interval: float = 1.0  # Can be slower than Safety Service
    ):
        self._mt5_service = mt5_service
        self._profit_manager = profit_manager
        self._alert_service = alert_service
        self._price_alert_service = price_alert_service
        self._data_storage = data_storage
        self._history_service = history_service
        self._trade_journal = trade_journal
        self._smart_money_automation = smart_money_automation
        self._smart_money_service = smart_money_service
        self._indicator_scanner = indicator_scanner
        self._realtime_scanner = realtime_scanner  # Multi-strategy scanner
        
        self._event_manager = event_manager or EventManager()
        self._state_store = state_store or get_state_store()
        self._metrics = get_metrics_service()
        self._circuit_breaker = get_mt5_circuit_breaker()
        self._calendar_service = get_calendar_service()
        
        # Threading
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._check_interval = check_interval
        self._running = False
        
        # State
        self._last_alert_check_time = 0.0
        self._last_tp_check_time = 0.0
        self._processed_tp_tickets = set()
        
        # Unknown initial state must not generate a fake alert on the first poll.
        self._is_profit_positive: Optional[bool] = None
        self._last_profit_cross_0_time = 0.0
        self._profit_cross_cooldown = 60.0
        self._last_margin_warning_at = 0.0
        self._margin_warning_cooldown = 60.0
        
        self._zero_profit_start_time = None
        self._auto_reset_primed = False
        self._auto_reset_threshold = 60.0
        
        self._last_signal_scan_time = 0.0
        self._signal_scan_interval = 60.0  # 60s for multi-strategy scan
        
        self._last_indicator_scan_time = 0.0
        self._indicator_scan_interval = 60.0
        
        self._last_calendar_check_time = 0.0
        self._calendar_check_interval = 60.0

        # Trade history persistence (only on meaningful change)
        self._last_trade_snapshot_time = 0.0
        self._last_trade_snapshot_tickets = set()
        self._last_trade_snapshot_profit = None

        # New trade cycle detection: when every position closes (flat) and a
        # new position opens, max/min extremes are re-seeded so the dashboard
        # only reflects the new trades, not the previous cycle.
        self._cycle_positions_count = None
        self._cycle_position_tickets = None
        self._cycle_position_symbols = None
        
        # Session transition tracking
        self._last_session_check_time = 0.0
        self._session_check_interval = 60.0  # Check every minute
        self._alerted_session_transitions: set = set() 
        
        atexit.register(self._cleanup)
        logger.info("NotificationService initialized")

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.is_running: return False
        
        if not self._mt5_service or not self._profit_manager:
            logger.error("NotificationService: Missing core dependencies")
            return False
            
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            name="NotificationService",
            daemon=True
        )
        self._thread.start()
        logger.info(f"NotificationService started (interval: {self._check_interval}s)")
        return True

    def stop(self, timeout: float = 2.0) -> bool:
        if not self.is_running: return True
        self._stop_event.set()
        self._running = False
        if self._thread:
            self._thread.join(timeout=timeout)
        logger.info("NotificationService stopped")
        return True

    def _cleanup(self):
        self.stop(timeout=1.0)
        if self._trade_journal:
            try:
                self._trade_journal.flush()
            except Exception:
                logger.exception("Failed to flush trade journal during shutdown")
        
    def _run_loop(self):
        logger.info("NotificationService monitoring loop running")
        while not self._stop_event.is_set():
            try:
                self._execute_cycle()
            except Exception as e:
                # Catch ALL exceptions to prevent thread death
                logger.error(f"Error in NotificationService: {e}", exc_info=True)
                self._metrics.record_error(f"Notification: {e}")
            self._stop_event.wait(self._check_interval)

    def _execute_cycle(self):
        # 1. Connection Check (skip if down)
        if not getattr(self._mt5_service, 'connected', False):
            return
            
        if not self._circuit_breaker.is_available():
            return
            
        try:
            # 2. Update UI Data (Profit/Account)
            # PERF: Get account_info first and extract profit from it
            # This avoids calling get_global_profit() which internally calls get_account_info() again
            account_info = self._mt5_service.get_account_info()
            current_profit = account_info.get('profit', 0.0) if account_info else 0.0
            
            if account_info:
                # Fetch one valid position snapshot before updating session metrics.
                positions = self._mt5_service.get_positions(force_refresh=True)
                # Detect entry/exit transitions before recording this sample so
                # the first sample of a new operation seeds fresh extremes.
                self._check_new_trade_cycle(positions, account_info)
                # Update only after a possible new-operation reset.
                self._update_profit_tracking(current_profit)
                # Track highest/lowest balance & equity with timestamps.
                if self._profit_manager and self._is_valid_positions_snapshot():
                    try:
                        self._profit_manager.update_account_tracking(
                            balance=float(account_info.get('balance', 0.0) or 0.0),
                            equity=float(account_info.get('equity', 0.0) or 0.0),
                            profit=current_profit,
                        )
                    except (AttributeError, TypeError, ValueError) as exc:
                        logger.error(f"Account tracking error: {exc}")

                # Calculate total swap from open positions
                total_swap = 0.0
                if positions is not None and not positions.empty:
                    total_swap = positions['swap'].sum() if 'swap' in positions.columns else 0.0
                
                self._state_store.update_account_data(
                    balance=account_info.get('balance'),
                    equity=account_info.get('equity'),
                    margin=account_info.get('margin'),
                    free_margin=account_info.get('free_margin'),
                    margin_level=account_info.get('margin_level'),
                    credit=account_info.get('credit'),
                    total_swap=total_swap,
                    currency=account_info.get('currency'),
                    leverage=account_info.get('leverage'),
                    server=account_info.get('server')
                )
                
                # Cache positions for non-blocking UI access (fixes fragment blocking issue)
                self._state_store.update_positions_data(positions_df=positions if positions is not None else None)

                # The journal is driven only by a valid positions snapshot. It
                # finalizes tickets that disappeared and flushes closed entries
                # atomically for the operator's trade diary.
                self._update_trade_journal(account_info, positions)

                # Persist trade snapshots so the operator can review history.
                # Throttled: immediate on position set change, otherwise every 60s.
                self._save_trade_snapshot_throttled(account_info, positions, current_profit)

                # Critical Safety Check: Negative Margin
                if self._alert_service:
                    # Pass raw readings (None when missing): the checks ignore
                    # unknown data instead of treating it as 0.0, which fired
                    # phantom beeps on transient MT5 gaps.
                    self._alert_service.check_negative_margin(account_info.get('free_margin'))
                    now = time.time()
                    if now - self._last_margin_warning_at >= self._margin_warning_cooldown:
                        if self._alert_service.check_margin_warning(
                            account_info.get('margin_level'),
                            positions_open=positions is not None and not positions.empty,
                        ):
                            self._last_margin_warning_at = now
                    self._alert_service.check_financial_alerts(current_profit, float(account_info.get('equity', 0.0) or 0.0))
                
            # 3. Check Price Alerts (Throttled 2s) + new-position beep.
            # check_new_positions was dead code (defined, never wired): new
            # trades opened silently. It diffs counts against last seen, so a
            # worker restart replays at most one beep per genuinely new ticket.
            if account_info and self._is_valid_positions_snapshot():
                try:
                    count = 0 if positions is None or getattr(positions, 'empty', True) else len(positions)
                    self._alert_service.check_new_positions(count, positions)
                except (AttributeError, KeyError, TypeError, ValueError) as exc:
                    logger.debug("New-position check skipped: %s", exc)
            self._check_price_alerts_safe()
            
            # 4. Check Special Profit Alerts (Cross 0)
            self._check_profit_cross_zero(current_profit)
            
            # 5. Check History for Filled TPs (Throttled 5s)
            self._check_tp_execution()
            
            # 6. Check Auto-Reset (New Session)
            self._check_auto_reset(current_profit)
            
            # 7. Background Scanning
            self._run_signal_scan_safe()
            self._run_indicator_scan_safe()
            
            # 8. Check Economic Calendar (1m interval)
            self._check_economic_calendar(positions=positions if account_info else None)
            
            # 9. Check Session Transitions
            self._check_session_transitions()
            
        except (AttributeError, KeyError, TypeError) as e:
            logger.error(f"Notification Cycle Error: {e}", exc_info=True)
            # We rarely trip circuit breaker here to avoid blocking critical safety if this fails?
            # Actually, if getters fail, they likely fail for everything.

    def _update_trade_journal(self, account_info, positions) -> None:
        """Observe positions and enrich newly closed tickets with MT5 deals."""
        if not self._trade_journal or positions is None:
            return
        try:
            snapshot_valid = bool(getattr(self._mt5_service, "last_positions_snapshot_valid", True))
            if not snapshot_valid:
                return
            position_records = positions.to_dict(orient="records") if not positions.empty else []
            open_ids = self._trade_journal.open_trade_ids()
            current_ids = {f"position:{int(item.get('ticket'))}" for item in position_records if item.get('ticket') is not None}
            closed_ids = open_ids - current_ids
            close_deals = self._load_trade_close_deals(closed_ids)
            self._trade_journal.observe(
                account_info,
                position_records,
                close_deals=close_deals,
                snapshot_valid=snapshot_valid,
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.error("Trade journal observation failed: %s", exc, exc_info=True)

    def _load_trade_close_deals(self, closed_ids):
        """Fetch deals only when a position disappeared; idle cycles do no IO."""
        if not closed_ids or not self._history_service:
            return {}
        try:
            from datetime import timedelta, datetime
            entry_times = self._trade_journal.entry_times_for(closed_ids)
            date_from = min(entry_times) - timedelta(minutes=1) if entry_times else datetime.now() - timedelta(days=30)
            deals_df = self._history_service.get_deals(date_from=date_from, date_to=datetime.now())
            if deals_df is None or deals_df.empty or "position_id" not in deals_df.columns:
                return {}
            result = {}
            position_ids = self._trade_journal.position_ids_for(closed_ids)
            for trade_id in closed_ids:
                position_id = position_ids.get(trade_id, int(str(trade_id).split(":")[-1]))
                rows = deals_df[deals_df["position_id"].astype(str) == str(position_id)]
                if not rows.empty:
                    result[position_id] = {"deals": rows.to_dict(orient="records")}
            return result
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.warning("Could not enrich closed trade with MT5 deals: %s", exc)
            return {}

    def _save_trade_snapshot_throttled(self, account_info, positions, current_profit: float):
        """Persist trade snapshots only when something actually changed.

        A snapshot is written when the set of open tickets changes (entry/exit)
        or when the floating profit moved meaningfully (>= 0.01). Idle cycles
        with no change write nothing — there is no heartbeat. A 5s minimum
        interval avoids hammering the disk when values change every cycle.
        """
        if not self._data_storage:
            return
        try:
            tickets = set()
            records = []
            if positions is not None and not positions.empty:
                position_records = positions.to_dict(orient="records")
                records = position_records
                tickets = {str(p.get("ticket")) for p in position_records}
            now = time.time()
            # Throttle disk writes to at most one per 5s even when values are
            # changing every cycle; idle cycles still produce zero writes.
            # A real entry/exit landing inside the window is picked up by the
            # next cycle past the throttle (max ~5s delay), never lost.
            if now - self._last_trade_snapshot_time < 5.0:
                return
            profit = float(current_profit or 0.0)
            profit_moved = (
                self._last_trade_snapshot_profit is None
                or abs(profit - self._last_trade_snapshot_profit) >= 0.01
            )
            if tickets != self._last_trade_snapshot_tickets or profit_moved:
                self._data_storage.save_trade_snapshot(account_info, records, current_profit)
                self._last_trade_snapshot_tickets = tickets
                self._last_trade_snapshot_profit = profit
                self._last_trade_snapshot_time = now
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.error(f"Error saving trade snapshot: {exc}")

    def _is_valid_positions_snapshot(self):
        return bool(getattr(self._mt5_service, "last_positions_snapshot_valid", False))

    def _check_new_trade_cycle(self, positions, account_info=None):
        """Re-seed max/min tracking when a new trade cycle begins.

        When every open position closes (account flat) and then a new position
        opens, the profit/equity extremes and chart history are reset so the
        dashboard only considers the new trades. The first observation never
        resets (the worker may start mid-cycle).

        Only a *valid* positions snapshot may count as "flat": a transient MT5
        failure returns an empty DataFrame with ``last_positions_snapshot_valid``
        False, which must never be mistaken for an account-wide close (that
        would wipe the session's max/min mid-cycle).
        """
        if positions is None:
            return  # No snapshot this cycle: do not change the flat state
        snapshot_valid = bool(
            getattr(self._mt5_service, "last_positions_snapshot_valid", True)
        )
        if not snapshot_valid:
            return  # Failed read: never treat it as "all positions closed"
        count = 0 if getattr(positions, 'empty', True) else len(positions)
        tickets = set() if count == 0 else {str(v) for v in positions['ticket'].tolist() if 'ticket' in positions.columns}
        symbols = set() if count == 0 else {str(v).strip().upper() for v in positions['symbol'].tolist() if 'symbol' in positions.columns}
        if self._cycle_positions_count is None:
            # A process can start with open positions. Seed the current
            # operation from the first valid snapshot, never old disk values.
            self._cycle_positions_count = count
            self._cycle_position_tickets = tickets
            self._cycle_position_symbols = symbols
            # Do not reset on worker/dashboard restart. Persisted metrics are
            # authoritative until a real flat -> open transition is observed.
            return
        should_reset = False
        if self._cycle_positions_count == 0 and count > 0:
            logger.info("New trade cycle detected (flat -> open): resetting session metrics")
            should_reset = True
        elif self._cycle_positions_count > 0 and count > 0:
            if self._cycle_position_tickets and tickets and not (tickets & self._cycle_position_tickets):
                logger.info("New trade tickets detected: resetting session metrics")
                should_reset = True
            elif self._cycle_position_symbols and symbols and symbols != self._cycle_position_symbols:
                logger.info("New assets being operated: resetting session metrics")
                should_reset = True
        elif self._cycle_positions_count > 0 and count == 0:
            logger.info("Trade cycle closed: preserving history until next operation")
        self._cycle_positions_count = count
        self._cycle_position_tickets = tickets
        self._cycle_position_symbols = symbols

        if should_reset and self._profit_manager:
            self._profit_manager.reset_tracking(account_info=account_info, force_flush=True)

    def _update_profit_tracking(self, current_profit: float):
        if not self._profit_manager or not self._alert_service:
            return
        """Update profit tracking and UI state."""
        new_max_profit = None
        new_min_profit = None
        
        def on_new_max(current, old):
            nonlocal new_max_profit
            new_max_profit = current
            if self._alert_service:
                self._alert_service.alert_new_max_profit(current, old)
        
        def on_new_min(current, old):
            nonlocal new_min_profit
            new_min_profit = current
            if self._alert_service:
                self._alert_service.alert_new_min_profit(current, old)
        
        tracking_result = self._profit_manager.update_profit_tracking(
            on_new_max=on_new_max,
            on_new_min=on_new_min,
            current_profit=current_profit,
        )
        
        stats = self._profit_manager.get_profit_statistics(current_profit=current_profit)
        
        # Only update history lists if tracking result indicates a change
        # This reduces StateStore writes and observer notifications
        update_kwargs = {
            'current_profit': current_profit,
            'max_profit': stats.get('max_profit'),
            'min_profit': stats.get('min_profit'),
            'new_max': tracking_result.get('new_max', False),
            'new_min': tracking_result.get('new_min', False)
        }
        
        # Only update history if profit tracking found a change (new max/min or profit changed)
        if tracking_result.get('profit_changed', True):  # Default True for safety
            update_kwargs['profit_history'] = getattr(self._profit_manager, 'profit_history', [])
            update_kwargs['equity_history'] = getattr(self._profit_manager, 'equity_history', [])
        
        self._state_store.update_profit_data(**update_kwargs)
        
        self._event_manager.publish(ProfitUpdatedEvent(
            current_profit=current_profit,
            max_profit=stats.get('max_profit'),
            min_profit=stats.get('min_profit'),
            timestamp=time.time(),
            new_max=tracking_result.get('new_max', False),
            new_min=tracking_result.get('new_min', False)
        ))

    def _check_price_alerts_safe(self):
        if time.time() - self._last_alert_check_time < 2.0: return
        if not self._price_alert_service or not self._data_storage: return
        
        try:
            watchlist = self._data_storage.load_watchlist()
            if not watchlist: return
            
            # Collect prices for StateStore cache (fixes fragment blocking issue)
            prices_map = {}
            
            for symbol in watchlist:
                tick = self._mt5_service.get_symbol_tick(symbol)
                if tick:
                    price = tick.bid if tick.bid > 0 else tick.last
                    if price > 0:
                        self._price_alert_service.check_price_alerts(symbol, price)
                        # Cache price data for SignalsService (non-blocking UI access)
                        prices_map[symbol] = {
                            'symbol': symbol,
                            'bid': tick.bid,
                            'ask': tick.ask,
                            'last': tick.last,
                            'source': 'MT5'
                        }
            
            # Update StateStore price cache for SignalsService to use
            if prices_map:
                self._state_store.update_prices_data(prices_map=prices_map)
                
            self._last_alert_check_time = time.time()
        except (AttributeError, KeyError, TypeError) as exc:
            logger.debug("Price alert check skipped: %s", exc)

    def _check_profit_cross_zero(self, current_profit: float):
        now = time.time()
        if now - self._last_profit_cross_0_time < self._profit_cross_cooldown: return
        
        is_pos = current_profit > 0
        # Establish the baseline silently. A newly started worker must never
        # announce a transition merely because its initial profit is positive
        # or negative.
        if self._is_profit_positive is None:
            self._is_profit_positive = is_pos
            return
        if is_pos != self._is_profit_positive:
            # Cooldown applies only after a real transition, not to baseline.
            if now - self._last_profit_cross_0_time < self._profit_cross_cooldown:
                return
            direction = "up" if is_pos else "down"
            if self._alert_service:
                self._alert_service.alert_profit_cross_zero(current_profit, direction)
            self._is_profit_positive = is_pos
            self._last_profit_cross_0_time = now

    def _check_tp_execution(self):
        if time.time() - self._last_tp_check_time < 5.0: return
        self._last_tp_check_time = time.time()
        
        if not self._history_service: return
        
        try:
            from datetime import timedelta
            from core.time_service import TimeService
            # Use UTC for MT5 history queries (MT5 stores in server time)
            end = TimeService.get_current_utc()
            start = end - timedelta(minutes=5)
            # Fix: get_deals returns DataFrame, convert to records for iteration
            deals_df = self._history_service.get_deals(date_from=start, date_to=end)
            
            if deals_df.empty: return
            deals = deals_df.to_dict('records')
            
            for deal in deals:
                ticket = deal.get('ticket')
                if ticket in self._processed_tp_tickets: continue

                comment = str(deal.get('comment', '')).lower()
                reason = deal.get('reason', 0)
                is_tp = 'tp' in comment or 'take profit' in comment
                # reason 3 == DEAL_REASON_EXPERT (EA/automation close), NOT a
                # take-profit; anything closed at a loss is an SL-class fill.
                is_sl = 'sl' in comment or 'stop loss' in comment or 'stop out' in comment or 'stopout' in comment

                if is_tp and deal.get('profit', 0) > 0:
                    symbol = deal.get('symbol')
                    profit = deal.get('profit')
                    if self._alert_service:
                        self._alert_service.alert_tp_hit(ticket, symbol, profit)
                    self._processed_tp_tickets.add(ticket)
                elif (is_sl or reason == 3) and deal.get('profit', 0) < 0:
                    symbol = deal.get('symbol')
                    profit = deal.get('profit')
                    if self._alert_service:
                        self._alert_service.alert_sl_hit(ticket, symbol, profit)
                    self._processed_tp_tickets.add(ticket)
                    
            if len(self._processed_tp_tickets) > 100:
                self._processed_tp_tickets = set(list(self._processed_tp_tickets)[-50:])
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking TP execution: {e}", exc_info=True)

    def _check_auto_reset(self, current_profit: float):
        is_zero = abs(current_profit) < 0.001
        
        if is_zero:
            if self._zero_profit_start_time is None:
                self._zero_profit_start_time = time.time()
            elif (time.time() - self._zero_profit_start_time > self._auto_reset_threshold 
                  and not self._auto_reset_primed):
                self._auto_reset_primed = True
                logger.info("Auto-reset primed (Profit 0 for 60s)")
        else:
            if self._auto_reset_primed:
                logger.info(f"Auto-reset triggering! Profit {current_profit}")
                self._profit_manager.reset_tracking()
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='auto_reset',
                    current_profit=current_profit,
                    threshold=0.0,
                    result={'message': 'Profit tracking auto-reset'},
                    timestamp=time.time()
                ))
                self._auto_reset_primed = False
            self._zero_profit_start_time = None

    def _run_signal_scan_safe(self):
        """Run multi-strategy signal scan using RealtimeScanner."""
        from config import ENABLE_SIGNALS
        if not ENABLE_SIGNALS:
            return  # Signal scanning disabled
        if time.time() - self._last_signal_scan_time < self._signal_scan_interval:
            return
        
        # Use RealtimeScanner for ALL strategies (preferred)
        if self._realtime_scanner:
            try:
                watchlist = self._data_storage.load_watchlist() if self._data_storage else []
                if watchlist:
                    threading.Thread(
                        target=self._realtime_scanner.run_watchlist_tasks,
                        args=(watchlist,),
                        name="MultiStrategyScanner",
                        daemon=True
                    ).start()
                    self._last_signal_scan_time = time.time()
                    return
            except (RuntimeError, AttributeError) as e:
                logger.error(f"Multi-strategy scan failed: {e}", exc_info=True)

        # Fallback to legacy SmartMoneyAutomation (only IVR/SMC)
        if self._smart_money_automation:
            try:
                threading.Thread(
                    target=self._smart_money_automation.scan_active_symbols,
                    name="SignalScanner",
                    daemon=True
                ).start()
                self._last_signal_scan_time = time.time()
            except (RuntimeError, AttributeError) as e:
                logger.error(f"Legacy signal scan failed: {e}", exc_info=True)

    def _run_indicator_scan_safe(self):
        """Indicator scanning is now handled by RealtimeScanner.run_watchlist_tasks
        which delegates to IndicatorScanner.scan_all(). This method is kept as a
        no-op for logging/debugging of the scan interval but performs no duplicate scan.
        """
        if time.time() - self._last_indicator_scan_time < self._indicator_scan_interval:
            return
        self._last_indicator_scan_time = time.time()

    def _check_economic_calendar(self, positions=None):
        """Check for economic events and trigger alerts"""
        if time.time() - self._last_calendar_check_time < self._calendar_check_interval:
            return
            
        try:
            # Reuse the position snapshot already fetched for this cycle.
            # Calendar alerts are non-critical and must not issue another MT5 call.
            if positions is None:
                positions = self._mt5_service.get_positions()
            has_open_positions = positions is not None and not positions.empty

            # D1: calendar is MT5-free and weekly. Never use the priority MT5
            # queue here; the dedicated job / API refresh owns native fetches.
            try:
                self._calendar_service.ensure_fresh_async(mt5_service=None)
            except (AttributeError, TypeError, ValueError) as exc:
                logger.error(f"Calendar refresh error: {exc}")

            alerts = self._calendar_service.check_upcoming_events(has_open_positions=has_open_positions)
            
            for alert in alerts:
                if self._alert_service:
                    is_urgent = alert.get('type') == 'economic_event_15m'
                    self._alert_service.alert_economic_event(
                        event_title=alert['event']['event'],
                        message=alert['message'],
                        is_urgent=is_urgent
                    )
            
            self._last_calendar_check_time = time.time()
            
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking economic calendar: {e}", exc_info=True)

    def _check_session_transitions(self):
        """Check for upcoming session transitions and send notifications.
        
        Notifications:
        - 15 minutes before session START
        - 30 minutes before session END
        """
        if time.time() - self._last_session_check_time < self._session_check_interval:
            return
        
        self._last_session_check_time = time.time()
        
        try:
            from services.session_service import SessionService
            from datetime import datetime
            
            # Get transitions within next 35 minutes (to catch 30-min warnings)
            transitions = SessionService.get_upcoming_transitions(minutes_ahead=35)
            
            for t in transitions:
                minutes = t['minutes_until']
                session_name = t['label']
                emoji = t['emoji']
                transition_type = t['type']
                
                # Create unique key to avoid duplicate alerts
                # Include date to reset daily (use NY time for consistency)
                from core.time_service import TimeService
                today = TimeService.get_ny_time_from_mt5().strftime('%Y-%m-%d')
                alert_key = f"{today}_{t['session']}_{transition_type}_{t['mt5_hour']}"
                
                if alert_key in self._alerted_session_transitions:
                    continue
                
                # Determine if we should alert
                should_alert = False
                message = ""
                
                if transition_type == 'start' and 10 <= minutes <= 20:
                    # 15 min before start (window: 10-20 min)
                    should_alert = True
                    message = f"{emoji} {session_name} começa em ~15 min ({t['mt5_hour']:02d}:{t.get('mt5_minute', 0):02d} MT5)"
                    if t['session'] == 'overlap':
                        message = f"⚔️ KILLZONE (London/NY Overlap) começa em ~15 min!"
                
                elif transition_type == 'end' and 25 <= minutes <= 35:
                    # 30 min before end (window: 25-35 min)
                    should_alert = True
                    message = f"{emoji} {session_name} termina em ~30 min ({t['mt5_hour']:02d}:{t.get('mt5_minute', 0):02d} MT5)"
                    if t['session'] == 'overlap':
                        message = f"⚔️ KILLZONE termina em ~30 min - Prepare para reduzir exposição"
                
                if should_alert and self._alert_service:
                    self._alert_service.add_alert(
                        alert_type='session_transition',
                        message=message,
                        data={'session': t['session'], 'type': transition_type}
                    )
                    self._alerted_session_transitions.add(alert_key)
                    logger.info(f"Session transition alert: {message}")
            
            # Cleanup old alert keys (keep only today's)
            from core.time_service import TimeService
            today = TimeService.get_ny_time_from_mt5().strftime('%Y-%m-%d')
            self._alerted_session_transitions = {
                k for k in self._alerted_session_transitions 
                if k.startswith(today)
            }
            
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking session transitions: {e}", exc_info=True)

