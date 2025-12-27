"""Profit Background Service - Daemon thread for continuous profit monitoring.

This service runs independently of the Streamlit UI, ensuring that critical
SL/TP checks execute regardless of which tab is active or whether the
browser is minimized.

Key Features:
- True daemon thread that runs continuously
- Executes SL/TP checks every 500ms (configurable)
- Updates StateStore for UI consumption
- Publishes events for alert notifications
- Uses circuit breaker for MT5 resilience
- Graceful shutdown support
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
    EventType,
    MT5ErrorEvent,
    MT5ReconnectedEvent,
    ProfitUpdatedEvent,
    SLTPTriggeredEvent,
)
from services.metrics import MetricsService, get_metrics_service
from services.state_store import StateStore, get_state_store

logger = logging.getLogger(__name__)


class ProfitBackgroundService:
    """Daemon thread for continuous profit monitoring and SL/TP execution.
    
    This service decouples critical trading operations from the UI lifecycle,
    ensuring they run reliably regardless of user interaction.
    
    Lifecycle:
    - Created once during app initialization
    - Starts automatically when start() is called
    - Runs until stop() is called or app terminates
    - Uses daemon thread so it won't block app shutdown
    
    Example:
        # In app.py initialization
        background_service = ProfitBackgroundService(
            mt5_service=mt5_service,
            profit_manager=profit_manager,
            trade_automation=trade_automation,
            alert_service=alert_service
        )
        background_service.start()
        
        # Service now runs independently of UI
        # SL/TP checks happen every 500ms regardless of tab visibility
    """
    
    _instance: Optional['ProfitBackgroundService'] = None
    _instance_lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs) -> 'ProfitBackgroundService':
        """Singleton pattern to ensure only one background service runs."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(
        self,
        mt5_service: Any = None,
        profit_manager: Any = None,
        trade_automation: Any = None,
        alert_service: Any = None,
        event_manager: Optional[EventManager] = None,
        state_store: Optional[StateStore] = None,
        circuit_breaker: Optional[CircuitBreaker] = None,
        metrics_service: Optional[MetricsService] = None,
        check_interval: float = 0.5,
        price_alert_service: Any = None,
        data_storage: Any = None,
        history_service: Any = None,
        smart_money_automation: Any = None,
        smart_money_service: Any = None,
        indicator_scanner: Any = None
    ):
        """Initialize the background service.
        
        Args:
            mt5_service: MT5Service instance for profit data
            profit_manager: ProfitManager instance for tracking
            trade_automation: TradeAutomation instance for SL/TP
            alert_service: AlertService for notifications
            event_manager: Optional EventManager (creates new if not provided)
            state_store: Optional StateStore (uses singleton if not provided)
            circuit_breaker: Optional CircuitBreaker (uses MT5 default if not provided)
            metrics_service: Optional MetricsService (uses singleton if not provided)
            check_interval: Seconds between checks (default 0.5 = 500ms)
            price_alert_service: PriceAlertService instance
            data_storage: DataStorage instance
            history_service: HistoryService instance (for TP detection)
            smart_money_automation: SmartMoneyAutomation instance for signal generation
            smart_money_service: SmartMoneyService instance for fetching analysis data
        """
        # Skip re-initialization if already done
        if self._initialized and self._thread is not None:
            # Just update services if provided (allows late binding)
            if mt5_service is not None:
                self._mt5_service = mt5_service
            if profit_manager is not None:
                self._profit_manager = profit_manager
            if trade_automation is not None:
                self._trade_automation = trade_automation
            if alert_service is not None:
                self._alert_service = alert_service
            if price_alert_service is not None:
                self._price_alert_service = price_alert_service
            if data_storage is not None:
                self._data_storage = data_storage
            if history_service is not None:
                self._history_service = history_service
            if smart_money_automation is not None:
                self._smart_money_automation = smart_money_automation
            if smart_money_service is not None:
                self._smart_money_service = smart_money_service
            if indicator_scanner is not None:
                self._indicator_scanner = indicator_scanner
            return
        
        # Core services (injected)
        self._mt5_service = mt5_service
        self._profit_manager = profit_manager
        self._trade_automation = trade_automation
        self._alert_service = alert_service
        self._price_alert_service = price_alert_service
        self._data_storage = data_storage
        self._history_service = history_service
        self._smart_money_automation = smart_money_automation
        self._smart_money_service = smart_money_service
        self._indicator_scanner = indicator_scanner
        
        # Infrastructure services (use singletons if not provided)
        self._event_manager = event_manager or EventManager()
        self._state_store = state_store or get_state_store()
        self._circuit_breaker = circuit_breaker or get_mt5_circuit_breaker()
        self._metrics = metrics_service or get_metrics_service()
        
        # Threading
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._check_interval = check_interval
        
        # State
        self._running = False
        self._last_check_time = 0.0
        self._check_count = 0
        self._last_mt5_connected = False
        self._last_alert_check_time = 0.0
        
        # New Alert State
        self._previous_global_profit = 0.0
        self._is_profit_positive = False  # Track if currently > 0
        self._last_profit_cross_0_time = 0.0  # Cooldown
        self._profit_cross_cooldown = 10.0    # Seconds
        
        self._last_tp_check_time = 0.0
        self._processed_tp_tickets = set()
        
        # Auto-Reset State
        self._zero_profit_start_time: Optional[float] = None
        self._auto_reset_primed: bool = False
        self._auto_reset_threshold: float = 60.0  # Seconds at zero to prime reset
        
        # Position tracking for auto-disable TP/SL
        self._last_position_count: int = 0
        
        # Signal scanning state
        self._last_signal_scan_time: float = 0.0
        self._signal_scan_interval: float = 30.0  # Seconds between signal scans
        
        # Indicator scanning state
        self._last_indicator_scan_time: float = 0.0
        self._indicator_scan_interval: float = 60.0  # Seconds between indicator scans
        
        # Register cleanup on app exit
        atexit.register(self._cleanup)
        
        self._initialized = True
        logger.info("ProfitBackgroundService initialized")
    
    @property
    def is_running(self) -> bool:
        """Check if background service is running."""
        return self._running and self._thread is not None and self._thread.is_alive()
    
    @property
    def check_count(self) -> int:
        """Get total number of checks performed."""
        return self._check_count
    
    @property
    def check_interval(self) -> float:
        """Get current check interval in seconds."""
        return self._check_interval
    
    @check_interval.setter
    def check_interval(self, value: float) -> None:
        """Set check interval (minimum 0.1 seconds)."""
        self._check_interval = max(0.1, value)
    
    def start(self) -> bool:
        """Start the background monitoring thread.
        
        Returns:
            True if started successfully, False if already running or failed
        """
        if self.is_running:
            logger.warning("Background service already running")
            return False
        
        if not self._validate_services():
            logger.error("Cannot start: required services not configured")
            return False
        
        self._stop_event.clear()
        self._running = True
        
        self._thread = threading.Thread(
            target=self._run_loop,
            name="ProfitBackgroundService",
            daemon=True  # Won't block app shutdown
        )
        self._thread.start()
        
        self._metrics.set_background_service_status(True, self._check_interval)
        logger.info(f"Background service started (interval: {self._check_interval}s)")
        
        return True
    
    def stop(self, timeout: float = 2.0) -> bool:
        """Stop the background monitoring thread.
        
        Args:
            timeout: Seconds to wait for thread to stop
            
        Returns:
            True if stopped successfully
        """
        if not self.is_running:
            return True
        
        self._stop_event.set()
        self._running = False
        
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            if self._thread.is_alive():
                logger.warning("Background thread did not stop within timeout")
                return False
        
        self._metrics.set_background_service_status(False, self._check_interval)
        logger.info("Background service stopped")
        return True
    
    def _validate_services(self) -> bool:
        """Validate that required services are configured."""
        if self._mt5_service is None:
            logger.error("MT5Service not configured")
            return False
        if self._profit_manager is None:
            logger.error("ProfitManager not configured")
            return False
        if self._trade_automation is None:
            logger.error("TradeAutomation not configured")
            return False
        return True
    
    def _run_loop(self) -> None:
        """Main monitoring loop - runs independently of UI.
        
        This is the heart of the background service. It:
        1. Polls MT5 for profit data
        2. Updates profit tracking
        3. Checks SL/TP triggers
        4. Publishes events
        5. Updates state store
        
        All with circuit breaker protection and comprehensive error handling.
        """
        logger.info("Background monitoring loop started")
        
        while not self._stop_event.is_set():
            try:
                self._execute_check_cycle()
            except Exception as e:
                logger.error(f"Error in background check cycle: {e}", exc_info=True)
                self._metrics.record_error(str(e))
            
            # Wait for next cycle (interruptible)
            self._stop_event.wait(self._check_interval)
        
        logger.info("Background monitoring loop exited")
    
    def _execute_check_cycle(self) -> None:
        """Execute a single check cycle."""
        self._check_count += 1
        self._last_check_time = time.time()
        
        # Check MT5 connection status
        mt5_connected = getattr(self._mt5_service, 'connected', False)
        self._metrics.set_mt5_connected(mt5_connected)
        
        # Detect reconnection
        if mt5_connected and not self._last_mt5_connected:
            self._event_manager.publish(MT5ReconnectedEvent(timestamp=time.time()))
            self._circuit_breaker.reset()
        self._last_mt5_connected = mt5_connected
        
        if not mt5_connected:
            self._metrics.record_poll(success=False)
            return
        
        # Use circuit breaker for MT5 operations
        if not self._circuit_breaker.is_available():
            logger.debug("Circuit breaker is open, skipping check cycle")
            self._metrics.record_poll(success=False)
            return
        
        try:
            # 1. Get current profit from MT5
            with self._metrics.measure_latency("get_profit"):
                current_profit = self._mt5_service.get_global_profit()
            
            # 2. Get account info for equity
            with self._metrics.measure_latency("get_account"):
                account_info = self._mt5_service.get_account_info()
            
            equity = account_info.get('equity', 0) if account_info else 0
            
            # Record success
            self._circuit_breaker.record_success()
            self._metrics.record_poll(success=True)
            
            # 3. Update profit tracking
            self._update_profit_tracking(current_profit)
            
            # 4. Update account data in state store
            if account_info:
                self._state_store.update_account_data(
                    balance=account_info.get('balance'),
                    equity=account_info.get('equity'),
                    margin=account_info.get('margin'),
                    free_margin=account_info.get('free_margin'),
                    margin_level=account_info.get('margin_level'),
                    currency=account_info.get('currency'),
                    leverage=account_info.get('leverage'),
                    server=account_info.get('server')
                )
                self._metrics.increment_account_updates()
            
            # 5. Check SL/TP triggers (CRITICAL - runs regardless of UI)
            self._check_sltp_triggers(equity, current_profit)
            
            # 5.5. Check Zero Seeker Trigger (before seek zero applies)
            self._check_seek_zero_trigger(current_profit)
            
            # 6. Check price alerts (throttled)
            self._check_price_alerts_safe()

            # 7. Check special profit alerts (Cross 0)
            self._check_profit_cross_zero(current_profit)

            # 8. Check for TP hits (History Polling)
            self._check_tp_execution()
            
            # 9. Check for Auto-Reset (New Trade Session)
            self._check_auto_reset(current_profit)
            
            # 10. Check if positions went to 0 - auto-disable TP/SL
            self._check_positions_closed()
            
            # 11. Run Smart Money signal scanning (throttled ~30s)
            self._run_signal_scan_safe()
            
            # 12. Run Indicator scanning (throttled ~60s)
            self._run_indicator_scan_safe()
            
        except Exception as e:
            self._circuit_breaker.record_failure()
            self._metrics.record_error(str(e))
            self._event_manager.publish(MT5ErrorEvent(
                operation="check_cycle",
                error_message=str(e),
                timestamp=time.time()
            ))
            logger.error(f"MT5 operation failed: {e}")
    
    def _update_profit_tracking(self, current_profit: float) -> None:
        """Update profit tracking and publish events."""
        # Callbacks for new max/min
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
        
        # Update tracking
        tracking_result = self._profit_manager.update_profit_tracking(
            on_new_max=on_new_max,
            on_new_min=on_new_min
        )
        
        # Get current stats
        stats = self._profit_manager.get_profit_statistics()
        profit_history = getattr(self._profit_manager, 'profit_history', [])
        equity_history = getattr(self._profit_manager, 'equity_history', [])
        
        # Update state store
        self._state_store.update_profit_data(
            current_profit=current_profit,
            max_profit=stats.get('max_profit'),
            min_profit=stats.get('min_profit'),
            profit_history=profit_history,
            equity_history=equity_history,
            new_max=tracking_result.get('new_max', False),
            new_min=tracking_result.get('new_min', False)
        )
        self._metrics.increment_profit_updates()
        
        # Publish event
        self._event_manager.publish(ProfitUpdatedEvent(
            current_profit=current_profit,
            max_profit=stats.get('max_profit'),
            min_profit=stats.get('min_profit'),
            timestamp=time.time(),
            new_max=tracking_result.get('new_max', False),
            new_min=tracking_result.get('new_min', False),
            profit_history=list(profit_history[-100:])  # Last 100 for event
        ))
    
    def _check_sltp_triggers(self, equity: float, current_profit: float) -> None:
        """Check Stop Loss and Take Profit triggers.
        
        This is the critical section that MUST run regardless of UI state.
        """
        # Check Stop Loss
        try:
            sl_result = self._trade_automation.check_stop_loss(equity, current_profit)
            
            if sl_result.get('triggered'):
                logger.warning(f"STOP LOSS TRIGGERED: profit={current_profit}, threshold={sl_result.get('threshold')}")
                
                # Update state
                self._state_store.update_automation_state(stop_loss_triggered=True)
                
                # Publish event
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='stop_loss',
                    current_profit=current_profit,
                    threshold=sl_result.get('threshold', 0),
                    result=sl_result,
                    timestamp=time.time()
                ))
        except Exception as e:
            logger.error(f"Error checking stop loss: {e}", exc_info=True)
        
        # Check Take Profit (from TradeAutomation)
        try:
            tp_result = self._trade_automation.check_take_profit(equity, current_profit)
            
            if tp_result.get('triggered'):
                logger.info(f"TAKE PROFIT TRIGGERED: profit={current_profit}, threshold={tp_result.get('threshold')}")
                
                # Update state
                self._state_store.update_automation_state(take_profit_triggered=True)
                
                # Publish event
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='take_profit',
                    current_profit=current_profit,
                    threshold=tp_result.get('threshold', 0),
                    result=tp_result,
                    timestamp=time.time()
                ))
        except Exception as e:
            logger.error(f"Error checking take profit: {e}", exc_info=True)
        
        # NOTE: ProfitManager.check_take_profit() was removed here.
        # It had its own take_profit_target that could become stale/out-of-sync,
        # causing positions to close at old TP values. TradeAutomation is the 
        # single source of truth for TP/SL automation.
            
        # Check Seek Zero Protection (New Feature)
        try:
            sz_result = self._trade_automation.check_seek_zero(equity, current_profit)
            
            if sz_result.get('triggered'):
                logger.info(f"SEEK ZERO TRIGGERED: profit={current_profit}")
                
                # Update state
                self._state_store.update_automation_state(seek_zero_triggered=True)
                
                # Publish event
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='seek_zero',
                    current_profit=current_profit,
                    threshold=sz_result.get('threshold', 0),
                    result=sz_result,
                    timestamp=time.time()
                ))
        except Exception as e:
            logger.error(f"Error checking seek zero: {e}", exc_info=True)
    
    def _cleanup(self) -> None:
        """Cleanup on app exit."""
        if self.is_running:
            self.stop(timeout=1.0)
    
    def get_status(self) -> Dict[str, Any]:
        """Get current service status for debugging."""
        return {
            "running": self.is_running,
            "check_count": self._check_count,
            "last_check_time": self._last_check_time,
            "check_interval": self._check_interval,
            "mt5_connected": self._last_mt5_connected,
            "circuit_breaker_available": self._circuit_breaker.is_available(),
            "circuit_state": self._circuit_breaker.state.value
        }
    
    def _check_price_alerts_safe(self) -> None:
        """Check price alerts for watchlist symbols safely."""
        # Only check every 2 seconds to avoid overloading
        if time.time() - self._last_alert_check_time < 2.0:
            return

        if not getattr(self, '_price_alert_service', None) or not getattr(self, '_data_storage', None):
            return

        try:
            watchlist = self._data_storage.load_watchlist()
            if not watchlist:
                return

            for symbol in watchlist:
                try:
                    tick = self._mt5_service.get_symbol_tick(symbol)
                    if tick:
                        current_price = tick.bid if tick.bid > 0 else tick.last
                        if current_price > 0:
                            self._price_alert_service.check_price_alerts(symbol, current_price)
                except Exception as e:
                    # Log debug only to avoid spam
                    pass
            
            self._last_alert_check_time = time.time()
            
        except Exception as e:
            logger.error(f"Error in background price alert check: {e}")

    def _check_profit_cross_zero(self, current_profit: float) -> None:
        """Check if profit crossed zero and trigger alert.
        
        Alerts when profit transitions from negative to positive or vice versa.
        Has cooldown to prevent alert spam.
        """
        try:
            now = time.time()
            
            # Check cooldown
            if now - self._last_profit_cross_0_time < self._profit_cross_cooldown:
                return
            
            is_positive_now = current_profit > 0
            
            # Detect transition
            if is_positive_now != self._is_profit_positive:
                # Crossed zero!
                direction = "up" if is_positive_now else "down"
                
                if self._alert_service:
                    self._alert_service.alert_profit_cross_zero(
                        current_profit=current_profit,
                        direction=direction
                    )
                
                logger.info(f"Profit crossed {direction}: ${current_profit:.2f}")
                
                self._is_profit_positive = is_positive_now
                self._last_profit_cross_0_time = now
                
        except Exception as e:
            logger.error(f"Error checking profit cross zero: {e}")
    
    def _check_tp_execution(self) -> None:
        """Check if any take profit orders were executed by polling history.
        
        This detects when MT5 executes a TP order and triggers alerts.
        Throttled to run every 5 seconds to reduce overhead.
        """
        try:
            now = time.time()
            
            # Only check every 5 seconds
            if now - self._last_tp_check_time < 5.0:
                return
            
            self._last_tp_check_time = now
            
            if not self._history_service:
                return
            
            # Get recent closed trades (last 5 minutes)
            from datetime import datetime, timedelta
            end_time = datetime.now()
            start_time = end_time - timedelta(minutes=5)
            
            try:
                recent_deals = self._history_service.get_deals_history(
                    from_date=start_time,
                    to_date=end_time
                )
            except Exception:
                return  # History not available
            
            if not recent_deals:
                return
            
            # Check for TP exits
            for deal in recent_deals:
                ticket = deal.get('ticket', 0)
                if ticket in self._processed_tp_tickets:
                    continue
                
                # Check if this is a TP close
                comment = str(deal.get('comment', '')).lower()
                reason = deal.get('reason', 0)
                
                # MT5 reason codes: 3 = TP, 4 = SL
                is_tp = reason == 3 or 'tp' in comment or 'take profit' in comment
                
                if is_tp and deal.get('profit', 0) > 0:
                    symbol = deal.get('symbol', 'Unknown')
                    profit = deal.get('profit', 0)
                    
                    if self._alert_service:
                        self._alert_service.add_alert(
                            alert_type='profit_threshold',
                            message=f"Take Profit hit on {symbol}: +${profit:.2f}",
                            data={'symbol': symbol, 'profit': profit, 'ticket': ticket}
                        )
                    logger.info(f"TP executed: {symbol} profit=${profit:.2f}")
                    
                    self._processed_tp_tickets.add(ticket)
            
            # Cleanup old tickets (keep last 100)
            if len(self._processed_tp_tickets) > 100:
                self._processed_tp_tickets = set(list(self._processed_tp_tickets)[-50:])
                
        except Exception as e:
            logger.error(f"Error checking TP execution: {e}")

    def _check_auto_reset(self, current_profit: float) -> None:
        """Check if profit stats should be auto-reset.
        
        Logic:
        1. If profit is 0.00 (inactive):
           - Start timer if not running
           - If timer > 60s, Prime the reset (mark as ready)
        2. If profit != 0.00 (active):
           - If Primed: RESET STATS and Clear Prime
           - Clear timer
        """
        try:
            # Check if profit is effectively zero (allow small float error)
            is_zero = abs(current_profit) < 0.001
            
            if is_zero:
                # MARK INACTIVE START
                if self._zero_profit_start_time is None:
                    self._zero_profit_start_time = time.time()
                
                # CHECK DURATION
                duration = time.time() - self._zero_profit_start_time
                if duration > self._auto_reset_threshold and not self._auto_reset_primed:
                    self._auto_reset_primed = True
                    logger.info(f"Auto-reset primed: Profit has been zero for {duration:.1f}s")
            
            else:
                # PROFIT IS ACTIVE (NON-ZERO)
                if self._auto_reset_primed:
                    # TRIGGER RESET
                    logger.info(f"Auto-reset triggering! Profit moved to {current_profit:.2f} after long zero period.")
                    
                    if self._profit_manager:
                        self._profit_manager.reset_tracking()
                        
                        # Log event for user visibility
                        if self._event_manager:
                            self._event_manager.publish(SLTPTriggeredEvent(
                                trigger_type='auto_reset',
                                current_profit=current_profit,
                                threshold=0.0,
                                result={'message': 'Profit tracking auto-reset (New Trade)'},
                                timestamp=time.time()
                            ))
                            
                    self._auto_reset_primed = False
                
                # Active trade means timer is cleared
                self._zero_profit_start_time = None
                
        except Exception as e:
            logger.error(f"Error in auto-reset check: {e}")

    def _check_positions_closed(self) -> None:
        """Check if all positions were closed and auto-disable automation.
        
        When the number of open positions goes from >0 to 0, this automatically
        disables Take Profit, Stop Loss, and Zero Seeker to prevent stale 
        automation settings from triggering on the next trading session.
        """
        try:
            # Get current position count
            positions_df = self._mt5_service.get_positions()
            
            if positions_df is None or positions_df.empty:
                current_position_count = 0
            else:
                current_position_count = len(positions_df)
            
            # Detect transition from having positions to zero positions
            if self._last_position_count > 0 and current_position_count == 0:
                # All positions closed - disable all automation
                logger.info(
                    f"All positions closed ({self._last_position_count} -> 0). "
                    "Auto-disabling Take Profit, Stop Loss, and Zero Seeker."
                )
                
                if self._trade_automation:
                    # Disable TP and SL
                    self._trade_automation.set_take_profit(enabled=False)
                    self._trade_automation.set_stop_loss(enabled=False)
                    
                    # Disable Zero Seeker and reset its trigger
                    self._trade_automation.set_seek_zero(enabled=False)
                    self._trade_automation.set_seek_zero_trigger(enabled=False, value=0.0)
                    
                    # Also reset the internal states
                    self._trade_automation.seek_zero_triggered = False
                    self._trade_automation.seek_zero_trigger_fired = False
                    if hasattr(self._trade_automation, 'seek_zero_side'):
                        self._trade_automation.seek_zero_side = None
                    
                    # Add alert to notify user
                    if self._alert_service:
                        self._alert_service.add_alert(
                            alert_type='system_action',
                            message="Automação desabilitada (TP, SL, Zero Seeker) - 0 operações abertas.",
                            data={'action': 'auto_disable_all', 'reason': 'positions_closed'}
                        )
            
            # Update last known position count
            self._last_position_count = current_position_count
            
        except Exception as e:
            logger.error(f"Error checking positions closed: {e}")

    def _check_seek_zero_trigger(self, current_profit: float) -> None:
        """Check if Zero Seeker should be auto-activated by trigger."""
        try:
            if not self._trade_automation:
                return
            
            result = self._trade_automation.check_seek_zero_trigger(current_profit)
            
            if result.get('activated'):
                logger.info(f"Zero Seeker trigger activated at profit={current_profit}")
                
                # Send notification
                if self._alert_service:
                    self._alert_service.add_alert(
                        alert_type='profit_threshold',
                        message=f"Zero Seeker ativado automaticamente! Profit atingiu ${result.get('trigger_value', 0):.2f}",
                        data={'action': 'seek_zero_trigger', 'profit': current_profit}
                    )
        except Exception as e:
            # Prevent loop crash
            logger.error(f"Error checking seek zero trigger: {e}")

    def _run_signal_scan_safe(self) -> None:
        """Run Smart Money signal scanning for watchlist symbols.
        
        This method is throttled to run every ~30 seconds to avoid:
        - Excessive MT5 data requests
        - CPU/memory overhead from indicator calculations
        - Alert spam from rapid signal generation
        
        For each symbol in watchlist, it:
        1. Fetches Smart Money data via smart_money_service
        2. Generates signals via smart_money_automation
        3. Signals are automatically persisted and alerted by SmartMoneyAutomation
        """
        try:
            now = time.time()
            
            # Throttle: only scan every signal_scan_interval seconds
            if now - self._last_signal_scan_time < self._signal_scan_interval:
                return
            
            self._last_signal_scan_time = now
            
            # Check dependencies
            if not self._smart_money_automation or not self._smart_money_service:
                return
            
            if not self._data_storage:
                return
            
            # Load watchlist
            watchlist = self._data_storage.load_watchlist()
            if not watchlist:
                return
            
            # Load Smart Money config for timeframe settings
            sm_config = self._data_storage.load_smart_money_config()
            signal_alerts_enabled = bool(sm_config.get('signal_alerts_enabled', True))
            
            if not signal_alerts_enabled:
                logger.debug("Signal alerts disabled in config, skipping scan")
                return
            
            # Get configured timeframe
            tf_label = sm_config.get('default_timeframe', 'H1')
            
            # Use strategy's required bars (dynamic) or fall back to config
            # This ensures each strategy gets enough data for its warmup
            config_candles = int(sm_config.get('default_candles_count', 2000))
            strategy_bars = self._smart_money_automation.required_bars if self._smart_money_automation else 600
            candles = max(config_candles, strategy_bars)  # Use whichever is higher
            
            # Map timeframe label to MT5 constant
            from utils.constants import TIMEFRAME_MAP
            timeframe = TIMEFRAME_MAP.get(tf_label)
            
            if timeframe is None:
                logger.warning(f"Invalid timeframe label: {tf_label}")
                return
            
            logger.info(f"Signal scan: {len(watchlist)} symbols on {tf_label}, {candles} bars (strategy needs {strategy_bars})")
            signals_found = 0
            
            # Get list of active strategies for signal generation
            active_strategies = sm_config.get('active_strategies_for_signals', ['IVRStrategy'])
            
            # Strategy mode mapping
            strategy_to_mode = {
                'IVRStrategy': 'IVR',
                'IVRScalpStrategy': 'IVR',  # Uses IVR adapter
                'SMCLiquidityRaidsStrategy': 'SMC',
                'BTCLiquidationRaidStrategy': 'SMC',  # Uses SMC adapter
            }
            
            # Scan each symbol with each active strategy
            for symbol in watchlist:
                try:
                    # Fetch Smart Money data (once per symbol)
                    sm_data = self._smart_money_service.get_all_data(
                        symbol, timeframe, count=candles
                    )
                    
                    if not sm_data:
                        continue
                    
                    # Try each active strategy
                    for strategy_name in active_strategies:
                        mode = strategy_to_mode.get(strategy_name, 'IVR')
                        original_mode = self._smart_money_automation.strategy_mode
                        
                        try:
                            # Temporarily switch strategy mode
                            self._smart_money_automation.strategy_mode = mode
                            
                            # Generate signal
                            signal = self._smart_money_automation.generate_signal(
                                symbol, timeframe, sm_data, data_storage=self._data_storage
                            )
                            
                            if signal and not signal.alerted:
                                signals_found += 1
                                logger.debug(f"Signal from {strategy_name}: {signal.action} {symbol}")
                                
                        finally:
                            # Restore original mode
                            self._smart_money_automation.strategy_mode = original_mode
                        
                except Exception as e:
                    logger.debug(f"Error scanning {symbol}: {e}")
            
            if signals_found > 0:
                logger.info(f"Signal scan complete: {signals_found} new signals generated")
            else:
                logger.debug(f"Signal scan complete: no new signals")
                
        except Exception as e:
            logger.error(f"Error in signal scan: {e}")

    def _run_indicator_scan_safe(self) -> None:
        """Run indicator scans for watchlist symbols (divergence, patterns, etc.).
        
        This method is throttled to run every ~60 seconds to avoid:
        - Excessive MT5 data requests
        - CPU overhead from indicator calculations
        - Alert spam from rapid detection
        
        For each symbol in watchlist, it:
        1. Delegates to IndicatorScanner.scan_all()
        2. IndicatorScanner handles throttling per indicator
        3. Alerts are automatically triggered and persisted
        """
        try:
            now = time.time()
            
            # Throttle: only scan every indicator_scan_interval seconds
            if now - self._last_indicator_scan_time < self._indicator_scan_interval:
                return
            
            self._last_indicator_scan_time = now
            
            # Check dependencies
            if not self._indicator_scanner:
                return
            
            if not self._data_storage:
                return
            
            # Load watchlist
            watchlist = self._data_storage.load_watchlist()
            if not watchlist:
                return
            
            # Run indicator scans via IndicatorScanner
            # IndicatorScanner handles per-indicator throttling internally
            alerts = self._indicator_scanner.scan_all(watchlist)
            
            if alerts:
                logger.info(f"Indicator scan complete: {len(alerts)} alerts triggered")
            else:
                logger.debug("Indicator scan complete: no alerts")
                
        except Exception as e:
            logger.error(f"Error in indicator scan: {e}")

# Convenience function for getting the singleton instance
def get_profit_background_service() -> ProfitBackgroundService:
    """Get the singleton ProfitBackgroundService instance.
    
    Note: Must be initialized with services before first use.
    """
    return ProfitBackgroundService()





