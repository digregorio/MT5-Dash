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
    
    _instance: Optional['NotificationService'] = None
    _instance_lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs) -> 'NotificationService':
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(
        self,
        mt5_service: Any = None,
        profit_manager: Any = None,
        alert_service: Any = None,
        price_alert_service: Any = None,
        data_storage: Any = None,
        history_service: Any = None,
        smart_money_automation: Any = None,
        smart_money_service: Any = None,
        indicator_scanner: Any = None,
        realtime_scanner: Any = None,  # NEW: Multi-strategy scanner
        event_manager: Optional[EventManager] = None,
        state_store: Optional[StateStore] = None,
        check_interval: float = 1.0  # Can be slower than Safety Service
    ):
        if self._initialized and self._thread is not None:
            # Late binding updates
            if mt5_service: self._mt5_service = mt5_service
            if profit_manager: self._profit_manager = profit_manager
            if alert_service: self._alert_service = alert_service
            if price_alert_service: self._price_alert_service = price_alert_service
            return

        self._mt5_service = mt5_service
        self._profit_manager = profit_manager
        self._alert_service = alert_service
        self._price_alert_service = price_alert_service
        self._data_storage = data_storage
        self._history_service = history_service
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
        
        self._is_profit_positive = False
        self._last_profit_cross_0_time = 0.0
        self._profit_cross_cooldown = 60.0 # 1 minute cooldown to prevent spam on fluctuation
        
        self._zero_profit_start_time = None
        self._auto_reset_primed = False
        self._auto_reset_threshold = 60.0
        
        self._last_signal_scan_time = 0.0
        self._signal_scan_interval = 60.0  # 60s for multi-strategy scan
        
        self._last_indicator_scan_time = 0.0
        self._indicator_scan_interval = 60.0
        
        self._last_calendar_check_time = 0.0
        self._calendar_check_interval = 60.0
        
        # Session transition tracking
        self._last_session_check_time = 0.0
        self._session_check_interval = 60.0  # Check every minute
        self._alerted_session_transitions: set = set() 
        
        atexit.register(self._cleanup)
        self._initialized = True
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
            
            # Update Profit Manager & State Store
            self._update_profit_tracking(current_profit)
            
            if account_info:
                # Calculate total swap from open positions
                positions = self._mt5_service.get_positions()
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
                
                # Critical Safety Check: Negative Margin
                if self._alert_service:
                    self._alert_service.check_negative_margin(account_info.get('free_margin', 0.0))
                
            # 3. Check Price Alerts (Throttled 2s)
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
            self._check_economic_calendar()
            
            # 9. Check Session Transitions
            self._check_session_transitions()
            
        except (AttributeError, KeyError, TypeError) as e:
            logger.error(f"Notification Cycle Error: {e}", exc_info=True)
            # We rarely trip circuit breaker here to avoid blocking critical safety if this fails?
            # Actually, if getters fail, they likely fail for everything.

    def _update_profit_tracking(self, current_profit: float):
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
            on_new_min=on_new_min
        )
        
        stats = self._profit_manager.get_profit_statistics()
        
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
        except (AttributeError, KeyError, TypeError):
            pass  # Expected during normal operation

    def _check_profit_cross_zero(self, current_profit: float):
        now = time.time()
        if now - self._last_profit_cross_0_time < self._profit_cross_cooldown: return
        
        is_pos = current_profit > 0
        if is_pos != self._is_profit_positive:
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
                is_tp = reason == 3 or 'tp' in comment or 'take profit' in comment
                
                if is_tp and deal.get('profit', 0) > 0:
                    symbol = deal.get('symbol')
                    profit = deal.get('profit')
                    if self._alert_service:
                        self._alert_service.add_alert(
                            'profit_threshold',
                            f"Take Profit hit on {symbol}: +${profit:.2f}",
                            {'symbol': symbol, 'profit': profit, 'ticket': ticket}
                        )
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
                threading.Thread(
                    target=self._realtime_scanner.run_watchlist_tasks,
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
        from config import ENABLE_SIGNALS
        if not ENABLE_SIGNALS:
            return  # Indicator scanning disabled
        if not self._indicator_scanner: return
        if not self._data_storage: return
        if time.time() - self._last_indicator_scan_time < self._indicator_scan_interval: return
        
        try:
            watchlist = self._data_storage.load_watchlist()
            if not watchlist: return
            
            threading.Thread(
                target=self._indicator_scanner.scan_all,
                args=(watchlist,),
                name="IndicatorScanner",
                daemon=True
            ).start()
            self._last_indicator_scan_time = time.time()
        except (RuntimeError, AttributeError) as e:
            logger.error(f"Indicator scan failed: {e}", exc_info=True)

    def _check_economic_calendar(self):
        """Check for economic events and trigger alerts"""
        if time.time() - self._last_calendar_check_time < self._calendar_check_interval:
            return
            
        try:
            # Check for ANY open positions
            positions = self._mt5_service.get_positions()
            has_open_positions = not positions.empty
            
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

