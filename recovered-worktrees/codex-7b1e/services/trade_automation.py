"""Trade Automation Service - Stop Loss and Take Profit based on account values

Thread-safe implementation for concurrent access from background service and UI.
"""
import logging
import math
import threading
from typing import Dict, Any, Optional
from services.mt5_service import MT5Service
from services.position_manager import PositionManager
from services.alert_service import AlertService
from services.data_storage import DataStorage
from services.config_manager import ConfigManager

logger = logging.getLogger(__name__)


def _stored_bool(value: Any) -> bool:
    """Normalize legacy JSON values without treating arbitrary text as true."""
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


class TradeAutomation:
    """Manages automated trade actions based on account value thresholds"""
    
    def __init__(self, mt5_service: MT5Service, position_manager: PositionManager, 
                 alert_service: AlertService, data_storage: Optional[DataStorage] = None):
        """Initialize TradeAutomation
        
        Args:
            mt5_service: MT5Service instance
            position_manager: PositionManager instance
            alert_service: AlertService instance
            data_storage: DataStorage instance (uses alert_service's if not provided)
        """
        self.mt5_service = mt5_service
        self.position_manager = position_manager
        self.alert_service = alert_service
        # Use alert_service's data_storage if not provided (they share the same config)
        self.data_storage = data_storage if data_storage is not None else alert_service.data_storage
        self.config_manager = ConfigManager(self.data_storage, 'alerts')
        
        # Configuration may be persisted, but execution is fail-closed after
        # every worker restart until the operator explicitly arms it.
        self.armed = False
        # Track triggered states to prevent alert loops
        self.stop_loss_triggered = False
        self.stop_loss_last_profit = None
        self.take_profit_triggered = False
        self.take_profit_last_profit = None
        self.seek_zero_triggered = False
        
        # Zero Seeker Dual Trigger state (positive AND negative can be active simultaneously)
        # Negative Trigger: Activates Zero Seeker when profit drops to threshold (recovery mode)
        self.seek_zero_trigger_negative_enabled = False
        self.seek_zero_trigger_negative_value = 0.0  # e.g., -50
        self.seek_zero_trigger_negative_fired = False
        
        # Positive Trigger: Activates Zero Seeker when profit rises to threshold (protection mode)
        self.seek_zero_trigger_positive_enabled = False
        self.seek_zero_trigger_positive_value = 0.0  # e.g., +50
        self.seek_zero_trigger_positive_fired = False
        
        # Equity Seeker state
        self.equity_seeker_enabled = False
        self.equity_seeker_target = None
        self.equity_seeker_triggered = False
        self.equity_seeker_side = None # 'above' (protect) or 'below' (target)
        
        # Execution flags to prevent re-entry
        self._stop_loss_execution_in_progress = False
        self._take_profit_execution_in_progress = False
        self._seek_zero_execution_in_progress = False
        self._equity_seeker_execution_in_progress = False
        
        

        # Legacy properties for backward compatibility (mapped to negative trigger)
        self.seek_zero_trigger_enabled = False
        self.seek_zero_trigger_value = 0.0
        self.seek_zero_trigger_fired = False

        
        # Thread safety lock for concurrent access from background service
        self._lock = threading.RLock()
        
        # Settings are persistent by design. They are loaded from the shared
        # config and remain unchanged when the dashboard/runtime restarts.
        self.load_settings()
    
    def load_settings(self):
        """Load automation settings from storage"""
        automation = self.config_manager.get_section('automation')
        self.stop_loss_enabled = _stored_bool(automation.get('stop_loss_enabled', False))
        self.stop_loss_value = automation.get('stop_loss_value', 0.0)
        self.stop_loss_percentage = automation.get('stop_loss_percentage', None)  # % of account
        
        self.take_profit_enabled = _stored_bool(automation.get('take_profit_enabled', False))
        self.take_profit_value = automation.get('take_profit_value', None)
        self.take_profit_percentage = automation.get('take_profit_percentage', None)  # % of account
        
        self.seek_zero_enabled = _stored_bool(automation.get('seek_zero_enabled', False))
        
        # Zero Seeker Dual Trigger settings
        self.seek_zero_trigger_negative_enabled = _stored_bool(automation.get('seek_zero_trigger_negative_enabled', False))
        self.seek_zero_trigger_negative_value = automation.get('seek_zero_trigger_negative_value', 0.0)
        self.seek_zero_trigger_positive_enabled = _stored_bool(automation.get('seek_zero_trigger_positive_enabled', False))
        self.seek_zero_trigger_positive_value = automation.get('seek_zero_trigger_positive_value', 0.0)
        
        # Equity Seeker settings. Invalid persisted values are fail-closed:
        # never arm a target of zero, NaN, infinity, or a non-numeric value.
        raw_equity_target = automation.get('equity_seeker_target', None)
        try:
            normalized_equity_target = float(raw_equity_target)
        except (TypeError, ValueError):
            normalized_equity_target = 0.0
        self.equity_seeker_target = normalized_equity_target if math.isfinite(normalized_equity_target) and normalized_equity_target > 0 else None
        self.equity_seeker_enabled = (
            _stored_bool(automation.get('equity_seeker_enabled', False))
            and self.equity_seeker_target is not None
            and self.equity_seeker_target > 0
        )
        
        # Legacy compatibility: Map old single trigger to negative
        if _stored_bool(automation.get('seek_zero_trigger_enabled', False)) and not self.seek_zero_trigger_negative_enabled:
            old_value = automation.get('seek_zero_trigger_value', 0.0)
            if old_value < 0:
                self.seek_zero_trigger_negative_enabled = True
                self.seek_zero_trigger_negative_value = old_value
            elif old_value > 0:
                self.seek_zero_trigger_positive_enabled = True
                self.seek_zero_trigger_positive_value = old_value

        # Repair invalid persisted Equity Seeker configuration once, so a
        # bad value cannot silently reappear after the next worker restart.
        if _stored_bool(automation.get('equity_seeker_enabled', False)) and not self.equity_seeker_enabled:
            logger.error("Invalid persisted Equity Seeker target; disabling it fail-closed")
            self.save_settings()
    
    def save_settings(self):
        """Save automation settings using ConfigManager"""
        self.config_manager.update(
            'automation',
            schema_version=2,
            stop_loss_enabled=self.stop_loss_enabled,
            stop_loss_value=self.stop_loss_value,
            stop_loss_percentage=self.stop_loss_percentage,
            take_profit_enabled=self.take_profit_enabled,
            take_profit_value=self.take_profit_value,
            take_profit_percentage=self.take_profit_percentage,
            seek_zero_enabled=self.seek_zero_enabled,
            seek_zero_trigger_negative_enabled=self.seek_zero_trigger_negative_enabled,
            seek_zero_trigger_negative_value=self.seek_zero_trigger_negative_value,
            seek_zero_trigger_positive_enabled=self.seek_zero_trigger_positive_enabled,
            seek_zero_trigger_positive_value=self.seek_zero_trigger_positive_value,
            equity_seeker_enabled=self.equity_seeker_enabled,
            equity_seeker_target=self.equity_seeker_target,
        )

    def configuration_snapshot(self) -> dict[str, Any]:
        """Return only persisted operator configuration, without runtime flags."""
        return {
            "schema_version": 2,
            "stop_loss_enabled": bool(self.stop_loss_enabled),
            "stop_loss_value": self.stop_loss_value,
            "stop_loss_percentage": self.stop_loss_percentage,
            "take_profit_enabled": bool(self.take_profit_enabled),
            "take_profit_value": self.take_profit_value,
            "take_profit_percentage": self.take_profit_percentage,
            "seek_zero_enabled": bool(self.seek_zero_enabled),
            "seek_zero_trigger_negative_enabled": bool(self.seek_zero_trigger_negative_enabled),
            "seek_zero_trigger_negative_value": self.seek_zero_trigger_negative_value,
            "seek_zero_trigger_positive_enabled": bool(self.seek_zero_trigger_positive_enabled),
            "seek_zero_trigger_positive_value": self.seek_zero_trigger_positive_value,
            "equity_seeker_enabled": bool(self.equity_seeker_enabled),
            "equity_seeker_target": self.equity_seeker_target,
        }

    def set_configuration(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Apply the complete configuration atomically, avoiding partial UI writes."""
        if not isinstance(payload, dict):
            raise ValueError("automation configuration must be an object")
        self._normalize_protection_input("Stop Loss", bool(payload.get("stop_loss_enabled")), payload.get("stop_loss_value"), payload.get("stop_loss_percentage"))
        self._normalize_protection_input("Take Profit", bool(payload.get("take_profit_enabled")), payload.get("take_profit_value"), payload.get("take_profit_percentage"))
        negative_enabled = bool(payload.get("seek_zero_trigger_negative_enabled"))
        positive_enabled = bool(payload.get("seek_zero_trigger_positive_enabled"))
        negative_value = float(payload.get("seek_zero_trigger_negative_value") or 0)
        positive_value = float(payload.get("seek_zero_trigger_positive_value") or 0)
        if negative_enabled and negative_value >= 0: raise ValueError("Recovery trigger must be negative")
        if positive_enabled and positive_value <= 0: raise ValueError("Protection trigger must be positive")
        target = payload.get("equity_seeker_target")
        if bool(payload.get("equity_seeker_enabled")) and (target is None or float(target) <= 0):
            raise ValueError("Equity target must be positive")
        with self._lock:
            sl_value, sl_percentage = self._normalize_protection_input("Stop Loss", bool(payload.get("stop_loss_enabled")), payload.get("stop_loss_value"), payload.get("stop_loss_percentage"))
            tp_value, tp_percentage = self._normalize_protection_input("Take Profit", bool(payload.get("take_profit_enabled")), payload.get("take_profit_value"), payload.get("take_profit_percentage"))
            self.stop_loss_enabled, self.stop_loss_value, self.stop_loss_percentage = bool(payload.get("stop_loss_enabled")), sl_value, sl_percentage
            self.take_profit_enabled, self.take_profit_value, self.take_profit_percentage = bool(payload.get("take_profit_enabled")), tp_value, tp_percentage
            self.seek_zero_enabled = bool(payload.get("seek_zero_enabled"))
            self.seek_zero_trigger_negative_enabled, self.seek_zero_trigger_negative_value = negative_enabled, negative_value if negative_enabled else None
            self.seek_zero_trigger_positive_enabled, self.seek_zero_trigger_positive_value = positive_enabled, positive_value if positive_enabled else None
            self.equity_seeker_enabled = bool(payload.get("equity_seeker_enabled"))
            self.equity_seeker_target = float(target) if target not in (None, "") else None
            self.save_settings()
            return self.configuration_snapshot()
    
    @staticmethod
    def _normalize_protection_input(name: str, enabled: bool, value: Optional[float], percentage: Optional[float]) -> tuple[Optional[float], Optional[float]]:
        """Normalize and validate values before any state or disk mutation."""
        if value is not None and percentage is not None:
            raise ValueError(f"{name} accepts either value or percentage, not both")
        normalized_value = None if value is None else float(value)
        normalized_percentage = None if percentage is None else float(percentage)
        if normalized_value is not None and not math.isfinite(normalized_value):
            raise ValueError(f"{name} value must be finite")
        if normalized_percentage is not None and (
            not math.isfinite(normalized_percentage) or abs(normalized_percentage) > 1000
        ):
            raise ValueError(f"{name} percentage must be finite and within +/-1000")
        if enabled and normalized_value == 0:
            raise ValueError(f"{name} value cannot be zero; use Seek Zero for a zero target")
        if enabled and normalized_percentage == 0:
            raise ValueError(f"{name} percentage cannot be zero")
        return normalized_value, normalized_percentage

    def set_stop_loss(self, enabled: bool, value: Optional[float] = None,
                     percentage: Optional[float] = None):
        """Set stop loss threshold atomically after validating its input."""
        normalized_value, normalized_percentage = self._normalize_protection_input(
            "Stop Loss", bool(enabled), value, percentage
        )
        with self._lock:
            self.stop_loss_enabled = bool(enabled)
            if normalized_value is not None:
                self.stop_loss_value = normalized_value
                self.stop_loss_percentage = None
            elif normalized_percentage is not None:
                self.stop_loss_percentage = normalized_percentage
                self.stop_loss_value = None
            self.save_settings()

    def set_take_profit(self, enabled: bool, value: Optional[float] = None,
                       percentage: Optional[float] = None):
        """Set take profit threshold atomically after validating its input."""
        normalized_value, normalized_percentage = self._normalize_protection_input(
            "Take Profit", bool(enabled), value, percentage
        )
        with self._lock:
            self.take_profit_enabled = bool(enabled)
            if normalized_value is not None:
                self.take_profit_value = normalized_value
                self.take_profit_percentage = None
            elif normalized_percentage is not None:
                self.take_profit_percentage = normalized_percentage
                self.take_profit_value = None
            self.save_settings()

    def set_seek_zero(self, enabled: bool):
        """Set Seek Zero Protection enabled state"""
        self.seek_zero_enabled = enabled
        
        if enabled:
            # Reset state for new activation - side will be inferred on first check
            self.seek_zero_side = None
            self.seek_zero_triggered = False
        
        self.save_settings()

    def set_equity_seeker(self, enabled: bool, target: float):
        """Set Equity Seeker state and target atomically after validation."""
        if type(enabled) is not bool:
            raise ValueError("Equity Seeker enabled must be boolean")
        try:
            normalized_target = float(target)
        except (TypeError, ValueError):
            normalized_target = float("nan")

        if enabled and (not math.isfinite(normalized_target) or normalized_target <= 0):
            raise ValueError("Equity target must be a positive finite number")

        with self._lock:
            if not enabled and (not math.isfinite(normalized_target) or normalized_target <= 0):
                # Disarming must always be possible, even when an old or
                # corrupted target is present. Preserve a valid prior target
                # for auditability; otherwise store 0 while remaining off.
                previous = self.equity_seeker_target
                try:
                    previous_value = float(previous)
                except (TypeError, ValueError):
                    previous_value = 0.0
                normalized_target = previous_value if math.isfinite(previous_value) and previous_value > 0 else 0.0
            self.equity_seeker_enabled = enabled
            self.equity_seeker_target = normalized_target
            # Reset state for every activation, and clear stale direction when
            # disabling so the next activation is inferred from a fresh sample.
            self.equity_seeker_side = None
            self.equity_seeker_triggered = False
            self.save_settings()

    def set_seek_zero_trigger_negative(self, enabled: bool, value: float = 0.0):
        """Configure negative trigger for Zero Seeker (Recovery mode)
        
        Activates Zero Seeker when profit drops to or below the threshold.
        Example: value=-50 means activate when profit <= -50
        
        Args:
            enabled: Enable/disable the negative trigger
            value: Threshold (should be negative or 0)
        """
        self.seek_zero_trigger_negative_enabled = enabled
        self.seek_zero_trigger_negative_value = min(value, 0) if value != 0 else value
        self.seek_zero_trigger_negative_fired = False
        self.save_settings()
    
    def set_seek_zero_triggers(self, negative_enabled: bool, negative_value: float, positive_enabled: bool, positive_value: float):
        """Configure both Zero Seeker triggers and persist them in one write."""
        if negative_enabled and negative_value >= 0:
            raise ValueError("Recovery trigger must be negative")
        if positive_enabled and positive_value <= 0:
            raise ValueError("Protection trigger must be positive")
        with self._lock:
            self.seek_zero_trigger_negative_enabled = negative_enabled
            self.seek_zero_trigger_negative_value = negative_value
            self.seek_zero_trigger_negative_fired = False
            self.seek_zero_trigger_positive_enabled = positive_enabled
            self.seek_zero_trigger_positive_value = positive_value
            self.seek_zero_trigger_positive_fired = False
        self.save_settings()

    def set_seek_zero_trigger_positive(self, enabled: bool, value: float = 0.0):
        """Configure positive trigger for Zero Seeker (Protection mode)
        
        Activates Zero Seeker when profit rises to or above the threshold.
        Example: value=50 means activate when profit >= 50
        
        Args:
            enabled: Enable/disable the positive trigger
            value: Threshold (should be positive or 0)
        """
        self.seek_zero_trigger_positive_enabled = enabled
        self.seek_zero_trigger_positive_value = max(value, 0) if value != 0 else value
        self.seek_zero_trigger_positive_fired = False
        self.save_settings()
    
    def reset_seek_zero_triggers(self):
        """Reset all Zero Seeker trigger fired states"""
        self.seek_zero_trigger_negative_fired = False
        self.seek_zero_trigger_positive_fired = False
        self.seek_zero_trigger_fired = False
    
    def set_seek_zero_trigger(self, enabled: bool, value: float = 0.0):
        """LEGACY: Configure automatic trigger for Zero Seeker
        
        This method is kept for backward compatibility.
        Prefer using set_seek_zero_trigger_negative or set_seek_zero_trigger_positive.
        """
        # Map to appropriate trigger based on value sign
        if value < 0:
            self.set_seek_zero_trigger_negative(enabled, value)
        elif value > 0:
            self.set_seek_zero_trigger_positive(enabled, value)
        else:
            # Value is 0, disable both (legacy behavior)
            self.seek_zero_trigger_negative_enabled = False
            self.seek_zero_trigger_positive_enabled = False
        self.seek_zero_trigger_enabled = enabled
        self.seek_zero_trigger_value = value
        self.seek_zero_trigger_fired = False

    def validate_sl_tp_settings(
        self, 
        sl_value: float, 
        tp_value: float, 
        current_profit: float,
        sl_enabled: bool = False,
        tp_enabled: bool = False
    ) -> Dict[str, Any]:
        """Validate SL/TP settings against current profit to prevent accidental closures.
        
        Rules:
        - Positive SL (Stop in Profit): Only valid if current_profit > sl_value
        - Negative TP (Recovery): Only valid if current_profit < tp_value
        
        Args:
            sl_value: Stop Loss value (positive = protect profit, negative = limit loss)
            tp_value: Take Profit value (positive = take profit, negative = recovery)
            current_profit: Current account profit
            sl_enabled: Whether SL is being enabled
            tp_enabled: Whether TP is being enabled
            
        Returns:
            Dict with 'valid' bool and 'warnings' list
        """
        warnings = []
        try:
            sl_value = float(sl_value)
            tp_value = float(tp_value)
            current_profit = float(current_profit)
        except (TypeError, ValueError):
            return {
                'valid': False,
                'warnings': [{
                    'field': 'stop_loss_and_take_profit',
                    'message': 'Os valores de proteção devem ser numéricos e finitos.',
                    'severity': 'error',
                }],
            }
        if not all(math.isfinite(item) for item in (sl_value, tp_value, current_profit)):
            return {
                'valid': False,
                'warnings': [{
                    'field': 'stop_loss_and_take_profit',
                    'message': 'Os valores de proteção devem ser numéricos e finitos.',
                    'severity': 'error',
                }],
            }
        
        if sl_enabled and current_profit <= sl_value:
            warnings.append({
                'field': 'stop_loss',
                'message': f'Stop Loss ({sl_value:.2f}) já foi atingido pelo profit ({current_profit:.2f}); ativá-lo fecharia as operações imediatamente.',
                'severity': 'error'
            })

        if tp_enabled and current_profit >= tp_value:
            warnings.append({
                'field': 'take_profit',
                'message': f'Take Profit ({tp_value:.2f}) já foi atingido pelo profit ({current_profit:.2f}); ativá-lo fecharia as operações imediatamente.',
                'severity': 'error'
            })
        
        return {
            'valid': len(warnings) == 0,
            'warnings': warnings
        }
    
    def _confirm_positions_closed(self) -> bool:
        """Return True only after a valid, forced MT5 snapshot is empty."""
        try:
            positions = self.mt5_service.get_positions(force_refresh=True)
        except TypeError:
            # Compatibility with simple test doubles and older adapters.
            positions = self.mt5_service.get_positions()
        valid = bool(getattr(self.mt5_service, "last_positions_snapshot_valid", False))
        return valid and positions is not None and len(positions) == 0

    def check_stop_loss(self, account_equity: float, current_profit: float) -> Dict[str, Any]:
        """Check if stop loss should trigger (thread-safe)
        
        Stop Loss works with a positive value - when profit falls to this threshold,
        all positions are closed. This protects profits by closing positions if profit
        drops to a certain level.
        
        Example: If stop loss is set to $500, positions will close when profit <= $500
        """
        with self._lock:
            if self._stop_loss_execution_in_progress:
                return {'triggered': False, 'in_progress': True}
            if not self.stop_loss_enabled:
                # Reset triggered state if stop loss is disabled
                self.stop_loss_triggered = False
                self.stop_loss_last_profit = None
                return {'triggered': False}
            
            # Calculate threshold (can be positive or negative)
            if self.stop_loss_percentage is not None:
                # If percentage is used, it's relative to equity (usually negative for SL)
                # But here we stick to the value logic for simplicity or existing behavior
                threshold = account_equity * (self.stop_loss_percentage / 100)
            else:
                threshold = self.stop_loss_value
            
            # REMOVED abs() to allow positive Stop Loss (protect profit)
            # threshold = abs(threshold)
            
            # Check if profit fell to or below the threshold
            # Stop loss triggers when current profit <= threshold
            should_trigger = current_profit <= threshold
            
            # Reset triggered state if profit has recovered above threshold
            if self.stop_loss_triggered and current_profit > threshold:
                logger.info(f"Stop Loss condition cleared: Profit ({current_profit}) recovered above threshold ({threshold})")
                self.stop_loss_triggered = False
                self.stop_loss_last_profit = None
            
            # Only trigger if condition is met AND we haven't already triggered for this condition
            triggered = should_trigger and not self.stop_loss_triggered
            
            result = {
                'triggered': triggered,
                'threshold': threshold,
                'current_profit': current_profit,
                'type': 'percentage' if self.stop_loss_percentage is not None else 'value',
            }
            if triggered:
                self._stop_loss_execution_in_progress = True

        if triggered:
            try:
                logger.info(f"Stop Loss triggered: Profit ({current_profit}) fell to or below threshold ({threshold})")
                close_result = self.mt5_service.close_all_positions()
                result['close_result'] = close_result
                close_success = bool((close_result or {}).get('success')) and self._confirm_positions_closed()
                if not close_success:
                    errors = (close_result or {}).get('errors') or ["A valid empty position snapshot was not confirmed"]
                    logger.error(f"Stop Loss triggered but close was not confirmed: {errors}")
                    self.alert_service.send_desktop_notification(
                        "Stop Loss Triggered - Close Not Confirmed",
                        f"Stop Loss was triggered but the terminal did not confirm closure. Profit: {current_profit:.2f}"
                    )
                    self.alert_service.send_sound_alert(500, 1000, alert_type='loss_threshold')
                else:
                    self.alert_service.alert_all_positions_closed(
                        (close_result or {}).get('closed', 0), current_profit
                    )
                    with self._lock:
                        self.stop_loss_triggered = True
                        self.stop_loss_last_profit = current_profit
            finally:
                with self._lock:
                    self._stop_loss_execution_in_progress = False

        return result
    
    def check_take_profit(self, account_equity: float, current_profit: float) -> Dict[str, Any]:
        """Check if take profit should trigger (thread-safe)"""
        with self._lock:
            # Prevent re-entry
            if self._take_profit_execution_in_progress:
                return {'triggered': False, 'in_progress': True}

            if not self.take_profit_enabled:
                self.take_profit_triggered = False
                self.take_profit_last_profit = None
                return {'triggered': False}
            
            # Calculate threshold
            if self.take_profit_percentage is not None:
                threshold = account_equity * (self.take_profit_percentage / 100)
            else:
                threshold = self.take_profit_value
            
            # Check condition
            should_trigger = current_profit >= threshold
            
            # Reset triggered state if profit falls below threshold, BUT NOT if triggered.
            # Rationale: If we triggered, we should have closed. If we didn't close (failed),
            # we want to RETRY, not reset and wait for it to cross UP again (which it might not).
            # So, only reset if we successfully processed it?
            # Or reset if logic dictates it's no longer valid?
            # Current decision: If triggered=True, we rely on the manual reset or successful close logic.
            # We do NOT auto-reset here if triggered=True.
            if self.take_profit_triggered and current_profit < threshold:
                 # Check if we assume 'triggered' means 'done'.
                 # If we mark triggered=True ONLY on success (as per recent change), 
                 # then this reset logic applies to cleared conditions AFTER success?
                 # Actually, if triggered=True, it means we closed everything.
                 # If profit reappears (new trades) and is < threshold, we reset.
                 logger.info(f"Take Profit condition cleared: Profit ({current_profit}) fell below threshold ({threshold})")
                 self.take_profit_triggered = False
                 self.take_profit_last_profit = None
            
            triggered = should_trigger and not self.take_profit_triggered
            
            result = {
                'triggered': triggered,
                'threshold': threshold,
                'current_profit': current_profit,
                'type': 'percentage' if self.take_profit_percentage is not None else 'value',
            }
            
            if triggered:
                 logger.info(f"Take profit triggered: {current_profit} >= {threshold}")
                 self._take_profit_execution_in_progress = True
        
        # Execute close OUTSIDE lock
        if triggered:
            try:
                close_result = self.mt5_service.close_all_positions()
                result['close_result'] = close_result
                if not (close_result or {}).get('success'):
                    with self._lock:
                        self.take_profit_triggered = True
                    return result
                
                # Verify success only from a valid forced snapshot. An empty
                # DataFrame produced by a timeout is not proof of closure.
                close_success = bool((close_result or {}).get('success')) and self._confirm_positions_closed()

                if not close_success:
                    error_msg = (close_result or {}).get('errors') or "Positions still remain open"
                    logger.error(f"Take Profit triggered but failed to close positions (Retrying). Error: {error_msg}")
                    
                    self.alert_service.send_desktop_notification(
                        "Take Profit Triggered - Close Failed",
                        f"Take Profit triggered but positions could not be closed. Retrying... Profit: {current_profit:.2f}"
                    )
                    self.alert_service.send_sound_alert(1000, 500, alert_type='profit_threshold')
                    # Do NOT set triggered=True, allowing retry
                else:
                    self.alert_service.alert_all_positions_closed(
                        close_result.get('closed', 0),
                        current_profit
                    )
                    with self._lock:
                        self.take_profit_triggered = True
                        self.take_profit_last_profit = current_profit
            except (ConnectionError, TimeoutError) as e:
                logger.error(f"Network error during Take Profit execution: {e}", exc_info=True)
            except RuntimeError as e:
                logger.error(f"Runtime error during Take Profit execution: {e}", exc_info=True)
            except Exception as e:
                # Catch-all for unexpected errors - log full traceback for debugging
                logger.critical(f"Unexpected error during Take Profit execution: {e}", exc_info=True)
            finally:
                with self._lock:
                    self._take_profit_execution_in_progress = False
        
        return result
    
    def check_seek_zero(self, account_equity: float, current_profit: float) -> Dict[str, Any]:
        """Check if Seek Zero Protection should trigger (thread-safe)
        
        Triggers when:
        1. Profit was negative and recovers to >= 0
        2. Profit was positive and drops to <= 0
        Essentially, it tries to exit flat when profit hits 0 from either direction.
        """
        with self._lock:
            if not self.seek_zero_enabled:
                self.seek_zero_triggered = False
                return {'triggered': False}

            if not hasattr(self, 'seek_zero_side'):
                self.seek_zero_side = None
            
            if self.seek_zero_side is None:
                if current_profit > 0:
                    self.seek_zero_side = 'positive'
                else:
                    self.seek_zero_side = 'negative'
                logger.info(f"Seek Zero initialized in {self.seek_zero_side} mode (Profit: {current_profit})")
            
            # Check triggers
            should_trigger = False
            threshold = 0.0
            SLIPPAGE_TOLERANCE = 1.0
            
            if self.seek_zero_side == 'positive':
                # Protection
                if current_profit <= SLIPPAGE_TOLERANCE:
                    should_trigger = True
                    threshold = SLIPPAGE_TOLERANCE
            else:  # negative
                # Recovery
                if current_profit >= SLIPPAGE_TOLERANCE:
                     should_trigger = True
                     threshold = SLIPPAGE_TOLERANCE
            
            triggered = should_trigger and not self.seek_zero_triggered
            
            result = {
                'triggered': triggered,
                'threshold': threshold,
                'current_profit': current_profit,
                'type': 'seek_zero'
            }
            
            if triggered:
                 self._seek_zero_execution_in_progress = True
                 
        # Execute close outside lock (with correct locking for execution flag)
        if triggered:
            try:
                with self._lock:
                    side_snapshot = self.seek_zero_side
                
                logger.info(f"Seek Zero triggered: Profit {current_profit} crossed 0 from {side_snapshot} side")
                
                close_result = self.mt5_service.close_all_positions()
                result['close_result'] = close_result
                
                # Check actual success only from a valid forced snapshot.
                close_success = bool((close_result or {}).get('success')) and self._confirm_positions_closed()

                if not close_success:
                     logger.error(f"Seek Zero triggered but failed to close positions. Error: {(close_result or {}).get('errors')}")
                     self.alert_service.send_desktop_notification(
                        "Seek Zero Triggered - Close Failed",
                        f"Target 0 reached but close failed. Retrying... Profit: {current_profit:.2f}"
                    )
                else:
                    direction = "down" if side_snapshot == 'positive' else "up"
                    alert_sound = "zero_cross_down" if direction == "down" else "zero_cross_up"
                    
                    self.alert_service.alert_all_positions_closed(
                        close_result.get('closed', 0),
                        current_profit
                    )
                    self.alert_service.send_sound_alert(alert_type=alert_sound)
                    
                    # Disable Seek Zero after SUCCESSFUL triggering
                    self.set_seek_zero(False)
                    with self._lock:
                        self.seek_zero_triggered = True
            except (ConnectionError, TimeoutError) as e:
                logger.error(f"Network error during Seek Zero execution: {e}", exc_info=True)
            except RuntimeError as e:
                logger.error(f"Runtime error during Seek Zero execution: {e}", exc_info=True)
            except Exception as e:
                # Catch-all for unexpected errors - log full traceback
                logger.critical(f"Unexpected error during Seek Zero execution: {e}", exc_info=True)
            finally:
                with self._lock:
                    self._seek_zero_execution_in_progress = False
            
        return result

    def check_seek_zero_trigger(self, current_profit: float) -> Dict[str, Any]:
        """Check if Zero Seeker should be automatically activated
        
        Supports DUAL triggers (both can be active simultaneously):
        - Negative trigger: Activates when profit <= threshold (recovery mode)
        - Positive trigger: Activates when profit >= threshold (protection mode)
        
        Returns:
            Dict with 'activated' bool, 'trigger_type' ('negative'/'positive'/None),
            'trigger_value', and 'profit'
        """
        with self._lock:
            # If Seek Zero is already enabled, we don't need to trigger it again
            if self.seek_zero_enabled:
                return {'activated': False, 'trigger_type': None}
            
            activated = False
            trigger_type = None
            trigger_value = None
            
            # Check NEGATIVE trigger (Recovery mode)
            if (self.seek_zero_trigger_negative_enabled 
                and not self.seek_zero_trigger_negative_fired
                and self.seek_zero_trigger_negative_value < 0):
                
                if current_profit <= self.seek_zero_trigger_negative_value:
                    activated = True
                    trigger_type = 'negative'
                    trigger_value = self.seek_zero_trigger_negative_value
                    self.seek_zero_trigger_negative_fired = True
                    # Set the seek_zero_side to 'negative' for recovery mode
                    self.seek_zero_side = 'negative'
            
            # Check POSITIVE trigger (Protection mode) - only if negative didn't fire
            if (not activated
                and self.seek_zero_trigger_positive_enabled 
                and not self.seek_zero_trigger_positive_fired
                and self.seek_zero_trigger_positive_value > 0):
                
                if current_profit >= self.seek_zero_trigger_positive_value:
                    activated = True
                    trigger_type = 'positive'
                    trigger_value = self.seek_zero_trigger_positive_value
                    self.seek_zero_trigger_positive_fired = True
                    # Set the seek_zero_side to 'positive' for protection mode
                    self.seek_zero_side = 'positive'
            
            result = {
                'activated': activated,
                'trigger_type': trigger_type,
                'trigger_value': trigger_value,
                'profit': current_profit
            }
        
        # Perform action outside lock to avoid potential deadlocks
        if activated:
            # Preserve the side we just set before calling set_seek_zero (which resets it)
            preserved_side = self.seek_zero_side
            self.set_seek_zero(True)
            # Restore the side that was determined by the trigger
            self.seek_zero_side = preserved_side
            
            mode = "Recovery" if trigger_type == 'negative' else "Protection"
            logger.info(f"Zero Seeker auto-activated ({mode} mode): profit {current_profit:.2f} hit {trigger_type} trigger {trigger_value:.2f}")
            
            # Send notification about trigger activation
            self.alert_service.send_desktop_notification(
                f"Zero Seeker Ativado ({mode})",
                f"Profit {current_profit:.2f} atingiu trigger {trigger_value:.2f}. Objetivo: fechar no 0."
            )
            
        return result

    # [END OF check_seek_zero]

    def check_urgency(self, current_profit: float, account_equity: float) -> bool:
        """Check if profit is within High Frequency Monitoring zone (Dynamic Polling).
        
        Returns True if profit is close to any critical threshold (approx 90% of the way),
        suggesting we should increase polling rate to reduce slippage.
        """
        with self._lock:
            if not self.armed:
                return False
            # 1. Take Profit
            if self.take_profit_enabled:
                tp_target = self.take_profit_value
                if self.take_profit_percentage is not None:
                    tp_target = account_equity * (self.take_profit_percentage / 100)
                
                # Close to TP? (within 10% valid range)
                # If Target > 0: |Profit| >= |Target| * 0.9
                if tp_target > 0 and current_profit >= tp_target * 0.9:
                    return True
                # If Target < 0 (Recovery): Profit >= Target * 1.1 (e.g. -50 * 1.1 = -55. Profit -54 is close)
                # Note: For negatives, * 1.1 makes it MORE negative (further from 0).
                # Start: -100. Target: -50.
                # 90% progress from -100 to -50? 
                # Diff = 50. 90% = 45. Point = -100 + 45 = -55.
                # So if profit >= -55.
                # Heuristic: If profit >= target * 1.1 (approx 10% buffer)
                if tp_target < 0 and current_profit >= tp_target * 1.1:
                    return True

            # 2. Stop Loss
            if self.stop_loss_enabled:
                sl_target = self.stop_loss_value
                if self.stop_loss_percentage is not None:
                    sl_target = account_equity * (self.stop_loss_percentage / 100)
                
                # Close to SL?
                # If SL < 0 (Normal): Profit <= SL * 0.9 (e.g. -100 * 0.9 = -90. Profit -91 is close)
                if sl_target < 0 and current_profit <= sl_target * 0.9:
                    return True
                # If SL > 0 (Protect): Profit <= SL * 1.1 (e.g. 50 * 1.1 = 55. Profit 54 is lower/close)
                if sl_target > 0 and current_profit <= sl_target * 1.1:
                    return True
            
            # 3. Seek Zero
            if self.seek_zero_enabled:
                # If within $5 of zero
                if abs(current_profit) < 5.0:
                    return True
            
            return False

    def arm(self, enabled: bool = True) -> None:
        """Arm or disarm execution without deleting persisted configuration."""
        with self._lock:
            self.armed = bool(enabled)
            if not self.armed:
                self.stop_loss_triggered = False
                self.take_profit_triggered = False
                self.seek_zero_triggered = False
                self.equity_seeker_triggered = False

    def disable_all_automation(self):
        """Disable every automatic protection and re-arm state safely."""
        with self._lock:
            self.armed = False
            self.stop_loss_enabled = False
            self.take_profit_enabled = False
            self.stop_loss_triggered = False
            self.stop_loss_last_profit = None
            self.take_profit_triggered = False
            self.take_profit_last_profit = None
            self.seek_zero_enabled = False
            self.seek_zero_triggered = False
            self.seek_zero_trigger_negative_enabled = False
            self.seek_zero_trigger_positive_enabled = False
            self.seek_zero_trigger_negative_fired = False
            self.seek_zero_trigger_positive_fired = False
            self.seek_zero_trigger_enabled = False
            self.seek_zero_trigger_fired = False
            self.equity_seeker_enabled = False
            self.equity_seeker_triggered = False
            self.equity_seeker_side = None
            if hasattr(self, 'seek_zero_side'):
                self.seek_zero_side = None
        self.save_settings()
        logger.info("All trade automation disabled")

    def check_equity_seeker(self, current_equity: float) -> Dict[str, Any]:
        """Check if Equity Seeker should trigger (thread-safe)
        
        Closes all positions when equity reaches target.
        Smartly infers direction:
        - If engaged when Equity < Target: Triggers when rising >= Target (TP mode)
        - If engaged when Equity > Target: Triggers when falling <= Target (SL mode)
        """
        with self._lock:
            # Prevent re-entry
            if self._equity_seeker_execution_in_progress:
                return {'triggered': False, 'in_progress': True}

            if not self.equity_seeker_enabled:
                return {'triggered': False}
            
            if not math.isfinite(float(current_equity)):
                return {
                    'triggered': False,
                    'target': self.equity_seeker_target,
                    'current': current_equity,
                    'side': self.equity_seeker_side,
                    'waiting_for_move': True,
                }

            # Equality is an unsafe activation boundary: if the target is set
            # to the current equity, direction cannot be inferred and closing
            # immediately would be an accidental operation. Wait for one move
            # away from the target before arming the direction.
            if self.equity_seeker_side is None and math.isclose(
                float(current_equity),
                float(self.equity_seeker_target),
                rel_tol=0.0,
                abs_tol=0.01,
            ):
                return {
                    'triggered': False,
                    'target': self.equity_seeker_target,
                    'current': current_equity,
                    'side': None,
                    'waiting_for_move': True,
                }

            # Infer direction on first run if not set
            if self.equity_seeker_side is None:
                if current_equity < self.equity_seeker_target:
                    self.equity_seeker_side = 'below' # Target is above (Rising/TP)
                else:
                    self.equity_seeker_side = 'above' # Target is below (Falling/SL)
                logger.info(f"Equity Seeker initialized. Current: {current_equity}, Target: {self.equity_seeker_target}, Mode: {self.equity_seeker_side}")

            triggered = False
            if self.equity_seeker_side == 'below':
                # Rising to target
                if current_equity >= self.equity_seeker_target:
                    triggered = True
            else: # above
                # Falling to target
                if current_equity <= self.equity_seeker_target:
                    triggered = True
            
            # Only trigger once per activation
            should_act = triggered and not self.equity_seeker_triggered
            
            result = {
                'triggered': should_act,
                'target': self.equity_seeker_target,
                'current': current_equity,
                'side': self.equity_seeker_side
            }
            
            if should_act:
                 self._equity_seeker_execution_in_progress = True
            
        # Perform action outside lock
        if result['triggered']:
            try:
                with self._lock:
                    side = self.equity_seeker_side
                
                logger.info(f"Equity Seeker Triggered! Equity {current_equity} hit target {self.equity_seeker_target}")
                
                close_result = self.mt5_service.close_all_positions()
                result['close_result'] = close_result
                
                close_success = bool((close_result or {}).get('success')) and self._confirm_positions_closed()

                if not close_success:
                    logger.error(f"Equity Seeker triggered but failed to close positions (Retrying): {(close_result or {}).get('errors')}")
                    self.alert_service.send_desktop_notification(
                        "Equity Seeker Failed",
                        f"Equity target hit but close failed. Retrying... Equity: {current_equity}"
                    )
                    # Retry next cycle
                else:
                    # Alerts
                    mode = "Take Profit" if side == 'below' else "Stop Loss"
                    self.alert_service.send_desktop_notification(
                        f"Equity Seeker Triggered ({mode})",
                        f"Equity reached target ${self.equity_seeker_target:.2f}. Closing all positions."
                    )
                    self.alert_service.send_sound_alert(alert_type="tp_hit" if side == 'below' else "loss_threshold")
                    
                    # Auto-disable after SUCCESSFUL triggering
                    self.set_equity_seeker(False, self.equity_seeker_target)
                    with self._lock:
                        self.equity_seeker_triggered = True
            except (ConnectionError, TimeoutError) as e:
                logger.error(f"Network error in Equity Seeker execution: {e}", exc_info=True)
            except RuntimeError as e:
                logger.error(f"Runtime error in Equity Seeker execution: {e}", exc_info=True)
            except Exception as e:
                # Catch-all for unexpected errors - log full traceback
                logger.critical(f"Unexpected error in Equity Seeker execution: {e}", exc_info=True)
            finally:
                with self._lock:
                    self._equity_seeker_execution_in_progress = False
            
        return result

