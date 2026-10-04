"""Trade Safety Service - Critical daemon for SL/TP and Trade Protection.

This service isolates SAFETY-CRITICAL logic from UI and Alerting concerns.
It must remain lightweight and fail-safe to ensure positions are closed
according to user parameters (Stop Loss, Take Profit, Zero Seeker).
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
    MT5ErrorEvent,
    MT5ReconnectedEvent,
    SLTPTriggeredEvent,
)
from services.metrics import MetricsService, get_metrics_service
from services.state_store import StateStore, get_state_store
from config import OPERATIONAL_AUTO_DISABLE_WHEN_FLAT

logger = logging.getLogger(__name__)


class TradeSafetyService:
    """Daemon thread for CRITICAL trade safety execution (SL/TP/Zero Seeker).
    
    This service runs on a dedicated thread to ensure that safety checks
    are not delayed by non-critical operations (like alerts, scanning, or UI updates).
    """
    
    def __init__(
        self,
        mt5_service: Any = None,
        trade_automation: Any = None,
        event_manager: Optional[EventManager] = None,
        state_store: Optional[StateStore] = None,
        circuit_breaker: Optional[CircuitBreaker] = None,
        metrics_service: Optional[MetricsService] = None,
        check_interval: float = 0.5,
        alert_service: Any = None  # Needed for fallback notifications if safety fails
    ):
        """Initialize TradeSafetyService.
        
        Args:
            mt5_service: MT5Service for getting equity/profit and closing positions
            trade_automation: TradeAutomation for checking logic
            event_manager: For publishing critical events
            check_interval: Frequency of safety checks (default 0.5s)
            alert_service: For URGENT failure notifications (e.g. Close Failed)
        """
        self._mt5_service = mt5_service
        self._trade_automation = trade_automation
        self._alert_service = alert_service
        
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
        # Unknown until the first valid snapshot. Never infer a flat account
        # from startup state or a failed read.
        self._last_position_count: Optional[int] = None
        
        atexit.register(self._cleanup)
        logger.info("TradeSafetyService initialized (CRITICAL)")
        
    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.is_running: return False
        
        if not self._mt5_service or not self._trade_automation:
            logger.error("TradeSafetyService: Missing dependencies (MT5 or Automation)")
            return False
            
        self._stop_event.clear()
        self._running = True
        
        self._thread = threading.Thread(
            target=self._run_loop,
            name="TradeSafetyService",
            daemon=True
        )
        self._thread.start()
        logger.info(f"TradeSafetyService started (interval: {self._check_interval}s)")
        return True

    def stop(self, timeout: float = 2.0) -> bool:
        if not self.is_running: return True
        self._stop_event.set()
        self._running = False
        if self._thread:
            self._thread.join(timeout=timeout)
        logger.info("TradeSafetyService stopped")
        return True
        
    def _cleanup(self):
        self.stop(timeout=1.0)
        
    def _run_loop(self):
        logger.info("TradeSafetyService monitoring loop running")
        while not self._stop_event.is_set():
            start_time = time.time()
            high_urgency = False
            
            try:
                high_urgency = self._execute_safety_cycle()
            except Exception as e:
                logger.critical(f"CRITICAL ERROR in TradeSafetyService: {e}", exc_info=True)
                self._metrics.record_error(f"TradeSafety: {e}")
            
            # Dynamic Polling Rate:
            # If high urgency (profit close to target), check every 0.1s.
            # Otherwise use standard interval (0.5s).
            interval = 0.1 if high_urgency else self._check_interval
            
            # Account for execution time to maintain precise frequency
            elapsed = time.time() - start_time
            wait_time = max(0.01, interval - elapsed)
            
            self._stop_event.wait(wait_time)
            
    def _execute_safety_cycle(self) -> bool:
        """Execute one safety check cycle. Returns True if high urgency detected."""
        self._check_count += 1
        high_urgency = False
        
        # 1. Connectivity Check
        mt5_connected = getattr(self._mt5_service, 'connected', False)
        
        if mt5_connected and not self._last_mt5_connected:
            self._event_manager.publish(MT5ReconnectedEvent(timestamp=time.time()))
            self._circuit_breaker.reset()
        self._last_mt5_connected = mt5_connected
        
        if not mt5_connected:
            return False

        if not self._circuit_breaker.is_available():
            return False
            
        try:
            # 2. Get one account snapshot for all safety checks in this cycle.
            # This avoids an inconsistent profit/equity pair and a redundant MT5 call.
            account_info = self._mt5_service.get_account_info()
            if not account_info:
                logger.warning("Safety cycle skipped: MT5 account snapshot unavailable")
                self._circuit_breaker.record_failure()
                return False
            current_profit = float(account_info.get('profit', 0.0) or 0.0)
            equity = account_info.get('equity', 0)
            credit = account_info.get('credit', 0)
            # Real Equity = Equity - Credit (credit is non-withdrawable bonus)
            real_equity = equity - credit
            
            self._circuit_breaker.record_success()
            
            # 3. CRITICAL: Check SL/TP Triggers
            self._check_sltp_triggers(equity, current_profit)
            
            # 4. CRITICAL: Check Equity Seeker (uses Real Equity, not raw equity)
            self._check_equity_seeker(real_equity)
            
            # 5. Check Seek Zero Automatic Trigger (Activation)
            self._check_seek_zero_trigger(current_profit)
            
            # 6. Check if positions closed (Auto-disable Safety)
            # The position snapshot is fetched once and passed through this cycle.
            positions = self._mt5_service.get_positions(force_refresh=True)
            if not self._mt5_service.last_positions_snapshot_valid:
                logger.warning("Safety cycle skipped position-state transition: snapshot unavailable")
            else:
                self._check_positions_closed(positions)
            
            # 7. Check Urgency for Dynamic Polling
            # Returns True if we are close to a target, requesting higher frequency checks
            return self._trade_automation.check_urgency(current_profit, equity)
            
        except (ConnectionError, TimeoutError) as e:
            self._circuit_breaker.record_failure()
            self._event_manager.publish(MT5ErrorEvent(
                operation="safety_check_cycle",
                error_message=str(e),
                timestamp=time.time()
            ))
            logger.error(f"Safety Cycle Network Error: {e}", exc_info=True)
            return False
        except Exception as e:
            self._circuit_breaker.record_failure()
            self._event_manager.publish(MT5ErrorEvent(
                operation="safety_check_cycle",
                error_message=str(e),
                timestamp=time.time()
            ))
            logger.critical(f"Safety Cycle Unexpected Error: {e}", exc_info=True)
            return False

    def _check_sltp_triggers(self, equity: float, current_profit: float) -> None:
        """Check Stop Loss, Take Profit, and Zero Seeker execution."""
        if not getattr(self._trade_automation, "armed", False):
            return
        # Stop Loss
        try:
            sl_result = self._trade_automation.check_stop_loss(equity, current_profit)
            if sl_result.get('triggered'):
                logger.warning(f"STOP LOSS EXECUTED: profit={current_profit}")
                self._state_store.update_automation_state(stop_loss_triggered=True)
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='stop_loss',
                    current_profit=current_profit,
                    threshold=sl_result.get('threshold', 0),
                    result=sl_result,
                    timestamp=time.time()
                ))
        except (RuntimeError, ValueError) as e:
            logger.error(f"Error checking Stop Loss: {e}", exc_info=True)
        except Exception as e:
            logger.critical(f"Unexpected error in Stop Loss check: {e}", exc_info=True)

        # Take Profit
        try:
            tp_result = self._trade_automation.check_take_profit(equity, current_profit)
            if tp_result.get('triggered'):
                logger.info(f"TAKE PROFIT EXECUTED: profit={current_profit}")
                self._state_store.update_automation_state(take_profit_triggered=True)
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='take_profit',
                    current_profit=current_profit,
                    threshold=tp_result.get('threshold', 0),
                    result=tp_result,
                    timestamp=time.time()
                ))
        except (RuntimeError, ValueError) as e:
            logger.error(f"Error checking Take Profit: {e}", exc_info=True)
        except Exception as e:
            logger.critical(f"Unexpected error in Take Profit check: {e}", exc_info=True)
            
        # Zero Seeker Protection
        try:
            sz_result = self._trade_automation.check_seek_zero(equity, current_profit)
            if sz_result.get('triggered'):
                logger.info(f"SEEK ZERO EXECUTED: profit={current_profit}")
                self._state_store.update_automation_state(seek_zero_triggered=True)
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='seek_zero',
                    current_profit=current_profit,
                    threshold=sz_result.get('threshold', 0),
                    result=sz_result,
                    timestamp=time.time()
                ))
        except (RuntimeError, ValueError) as e:
             logger.error(f"Error checking Zero Seeker: {e}", exc_info=True)
        except Exception as e:
             logger.critical(f"Unexpected error in Zero Seeker check: {e}", exc_info=True)

    def _check_equity_seeker(self, equity: float) -> None:
        """Check Equity Seeker execution."""
        if not getattr(self._trade_automation, "armed", False):
            return
        try:
            es_result = self._trade_automation.check_equity_seeker(equity)
            if es_result.get('triggered'):
                target = es_result.get('target', 0)
                logger.info(f"EQUITY SEEKER EXECUTED: equity={equity}, target={target}")
                # Update Store if needed (e.g. triggered state) - already done in automation
                self._event_manager.publish(SLTPTriggeredEvent(
                    trigger_type='equity_seeker',
                    current_profit=0, # Not profit based, but equity
                    threshold=target,
                    result=es_result,
                    timestamp=time.time()
                ))
        except (RuntimeError, ValueError) as e:
            logger.error(f"Error checking Equity Seeker: {e}", exc_info=True)
        except Exception as e:
            logger.critical(f"Unexpected error in Equity Seeker check: {e}", exc_info=True)

    def _check_seek_zero_trigger(self, current_profit: float) -> None:
        """Check if Zero Seeker should be auto-activated."""
        if not getattr(self._trade_automation, "armed", False):
            return
        try:
            result = self._trade_automation.check_seek_zero_trigger(current_profit)
            # If activated, notifications are handled inside trade_automation currently.
            # Ideally, trade_automation should return 'activated' and we notify here?
            # Existing code has `alert_service` in `trade_automation`. That's fine for now.
        except (RuntimeError, ValueError) as e:
            logger.error(f"Error checking Zero Seeker Trigger: {e}", exc_info=True)
        except Exception as e:
            logger.critical(f"Unexpected error in Zero Seeker Trigger: {e}", exc_info=True)

    def _check_positions_closed(self, positions_df=None) -> None:
        """Auto-disable automation when all positions are closed."""
        try:
            if positions_df is None:
                positions_df = self._mt5_service.get_positions(force_refresh=True)
                if not self._mt5_service.last_positions_snapshot_valid:
                    return
            current_count = len(positions_df)
            
            if (
                OPERATIONAL_AUTO_DISABLE_WHEN_FLAT
                and self._last_position_count is not None
                and self._last_position_count > 0
                and current_count == 0
            ):
                logger.info("All positions closed. Auto-disabling safety automation.")
                
                # Disable all
                self._trade_automation.set_take_profit(enabled=False)
                self._trade_automation.set_stop_loss(enabled=False)
                self._trade_automation.set_seek_zero(enabled=False)
                self._trade_automation.set_seek_zero_trigger_negative(enabled=False)
                self._trade_automation.set_seek_zero_trigger_positive(enabled=False)
                self._trade_automation.set_equity_seeker(enabled=False, target=self._trade_automation.equity_seeker_target)
                
                # Clean state
                self._trade_automation.reset_seek_zero_triggers()
                
                if self._alert_service:
                    self._alert_service.add_alert(
                        alert_type='system_action',
                        message="Safety Disabled - No Open Positions",
                        data={'action': 'auto_disable_all'}
                    )
                    
            self._last_position_count = current_count
        except (RuntimeError, ValueError) as e:
            logger.error(f"Error checking positions closed: {e}", exc_info=True)
        except Exception as e:
            logger.critical(f"Unexpected error in positions closed check: {e}", exc_info=True)
