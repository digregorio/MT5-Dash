"""Trade Automation Service - Stop Loss and Take Profit based on account values

Thread-safe implementation for concurrent access from background service and UI.
"""
import logging
import threading
from typing import Dict, Any, Optional
from services.mt5_service import MT5Service
from services.position_manager import PositionManager
from services.alert_service import AlertService
from services.data_storage import DataStorage
from services.config_manager import ConfigManager

logger = logging.getLogger(__name__)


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
        self.equity_seeker_target = 0.0
        self.equity_seeker_triggered = False
        self.equity_seeker_side = None # 'above' (protect) or 'below' (target)
        
        # Legacy properties for backward compatibility (mapped to negative trigger)
        self.seek_zero_trigger_enabled = False
        self.seek_zero_trigger_value = 0.0
        self.seek_zero_trigger_fired = False

        
        # Thread safety lock for concurrent access from background service
        self._lock = threading.RLock()
        
        # Load saved automation settings
        self.load_settings()
    
    def load_settings(self):
        """Load automation settings from storage"""
        automation = self.config_manager.get_section('automation')
        self.stop_loss_enabled = automation.get('stop_loss_enabled', False)
        self.stop_loss_value = automation.get('stop_loss_value', 0.0)
        self.stop_loss_percentage = automation.get('stop_loss_percentage', None)  # % of account
        
        self.take_profit_enabled = automation.get('take_profit_enabled', False)
        self.take_profit_value = automation.get('take_profit_value', 100.0)
        self.take_profit_percentage = automation.get('take_profit_percentage', None)  # % of account
        
        self.seek_zero_enabled = automation.get('seek_zero_enabled', False)
        
        # Zero Seeker Dual Trigger settings
        self.seek_zero_trigger_negative_enabled = automation.get('seek_zero_trigger_negative_enabled', False)
        self.seek_zero_trigger_negative_value = automation.get('seek_zero_trigger_negative_value', 0.0)
        self.seek_zero_trigger_positive_enabled = automation.get('seek_zero_trigger_positive_enabled', False)
        self.seek_zero_trigger_positive_value = automation.get('seek_zero_trigger_positive_value', 0.0)
        
        # Equity Seeker settings
        self.equity_seeker_enabled = automation.get('equity_seeker_enabled', False)
        self.equity_seeker_target = automation.get('equity_seeker_target', 0.0)
        
        # Legacy compatibility: Map old single trigger to negative
        if automation.get('seek_zero_trigger_enabled', False) and not self.seek_zero_trigger_negative_enabled:
            old_value = automation.get('seek_zero_trigger_value', 0.0)
            if old_value < 0:
                self.seek_zero_trigger_negative_enabled = True
                self.seek_zero_trigger_negative_value = old_value
            elif old_value > 0:
                self.seek_zero_trigger_positive_enabled = True
                self.seek_zero_trigger_positive_value = old_value
    
    def save_settings(self):
        """Save automation settings using ConfigManager"""
        self.config_manager.update(
            'automation',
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
    
    def set_stop_loss(self, enabled: bool, value: Optional[float] = None, 
                     percentage: Optional[float] = None):
        """Set stop loss threshold. Zero not allowed (use Zero Seeker for zero target)."""
        self.stop_loss_enabled = enabled
        if value is not None:
            # Zero not allowed - use Zero Seeker for that
            # Any other value (positive or negative) is valid
            if value != 0:
                self.stop_loss_value = value
            # If zero passed, keep previous value
            self.stop_loss_percentage = None
        elif percentage is not None:
            self.stop_loss_percentage = percentage
            self.stop_loss_value = None
        self.save_settings()
    
    def set_take_profit(self, enabled: bool, value: Optional[float] = None,
                       percentage: Optional[float] = None):
        """Set take profit threshold. Zero not allowed (use Zero Seeker for zero target)."""
        self.take_profit_enabled = enabled
        if value is not None:
            # Zero not allowed - use Zero Seeker for that
            # Any other value (positive or negative) is valid
            if value != 0:
                self.take_profit_value = value
            # If zero passed, keep previous value
            self.take_profit_percentage = None
        elif percentage is not None:
            self.take_profit_percentage = percentage
            self.take_profit_value = None
        self.save_settings()

    def set_seek_zero(self, enabled: bool):
        """Set Seek Zero Protection enabled state"""
        self.seek_zero_enabled = enabled
        self.save_settings()

    def set_equity_seeker(self, enabled: bool, target: float):
        """Set Equity Seeker state and target"""
        self.equity_seeker_enabled = enabled
        self.equity_seeker_target = target
        
        if enabled:
            # Reset state for new activation - side will be inferred on first check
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
        
        # Validate Stop Loss
        if sl_enabled and sl_value > 0 and current_profit <= sl_value:
            warnings.append({
                'field': 'stop_loss',
                'message': f'Stop Loss positivo (${sl_value:.2f}) não pode ser ativado quando profit (${current_profit:.2f}) já está abaixo ou igual ao valor. Isso fecharia as operações imediatamente.',
                'severity': 'error'
            })
        
        # Validate Take Profit 
        if tp_enabled and tp_value < 0 and current_profit >= tp_value:
            warnings.append({
                'field': 'take_profit',
                'message': f'Take Profit negativo (${tp_value:.2f}) não pode ser ativado quando profit (${current_profit:.2f}) já está acima ou igual ao valor. Isso fecharia as operações imediatamente.',
                'severity': 'error'
            })
        
        return {
            'valid': len(warnings) == 0,
            'warnings': warnings
        }
    
    def check_stop_loss(self, account_equity: float, current_profit: float) -> Dict[str, Any]:
        """Check if stop loss should trigger (thread-safe)
        
        Stop Loss works with a positive value - when profit falls to this threshold,
        all positions are closed. This protects profits by closing positions if profit
        drops to a certain level.
        
        Example: If stop loss is set to $500, positions will close when profit <= $500
        """
        with self._lock:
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
                logger.info(f"Stop Loss triggered: Profit ({current_profit}) fell to or below threshold ({threshold})")
                # Mark as triggered to prevent loop
                self.stop_loss_triggered = True
                self.stop_loss_last_profit = current_profit
        
        # Execute close and alerts outside the lock to prevent deadlocks
        if triggered:
            # Close all positions - will use multiple fallback methods if needed
            close_result = self.mt5_service.close_all_positions()
            result['close_result'] = close_result
            
            if close_result.get('closed', 0) == 0 and close_result.get('errors'):
                logger.error(f"Stop Loss triggered but failed to close positions: {close_result.get('errors')}")
                # Alert only once - user should know stop loss was triggered
                # Use alert_service method which has loop prevention
                self.alert_service.send_desktop_notification(
                    "Stop Loss Triggered - Manual Action Required",
                    f"Stop Loss was triggered but positions could not be closed automatically. Profit: {current_profit:.2f}"
                )
                self.alert_service.send_sound_alert(500, 1000, alert_type='loss_threshold')
            else:
                # Successfully closed positions - use standard alert (which has loop prevention)
                self.alert_service.alert_all_positions_closed(
                    close_result.get('closed', 0),
                    current_profit
                )
                # Reset after successful close since positions are now closed
                with self._lock:
                    self.stop_loss_triggered = False
                    self.stop_loss_last_profit = None
        
        return result
    
    def check_take_profit(self, account_equity: float, current_profit: float) -> Dict[str, Any]:
        """Check if take profit should trigger (thread-safe)"""
        with self._lock:
            if not self.take_profit_enabled:
                # Reset triggered state if take profit is disabled
                self.take_profit_triggered = False
                self.take_profit_last_profit = None
                return {'triggered': False}
            
            # Calculate threshold
            if self.take_profit_percentage is not None:
                threshold = account_equity * (self.take_profit_percentage / 100)
            else:
                threshold = self.take_profit_value
            
            # Check if profit reached threshold
            should_trigger = current_profit >= threshold
            
            # Reset triggered state if profit has fallen below threshold
            if self.take_profit_triggered and current_profit < threshold:
                logger.info(f"Take Profit condition cleared: Profit ({current_profit}) fell below threshold ({threshold})")
                self.take_profit_triggered = False
                self.take_profit_last_profit = None
            
            # Only trigger if condition is met AND we haven't already triggered for this condition
            triggered = should_trigger and not self.take_profit_triggered
            
            result = {
                'triggered': triggered,
                'threshold': threshold,
                'current_profit': current_profit,
                'type': 'percentage' if self.take_profit_percentage is not None else 'value',
            }
            
            if triggered:
                logger.info(f"Take profit triggered: {current_profit} >= {threshold}")
                # Mark as triggered to prevent loop
                self.take_profit_triggered = True
                self.take_profit_last_profit = current_profit
        
        # Execute close and alerts outside the lock to prevent deadlocks
        if triggered:
            # Close all positions - will use multiple fallback methods if needed
            close_result = self.mt5_service.close_all_positions()
            result['close_result'] = close_result
            
            if close_result.get('closed', 0) == 0 and close_result.get('errors'):
                logger.error(f"Take Profit triggered but failed to close positions: {close_result.get('errors')}")
                # Alert only once - user should know take profit was triggered
                # Use alert_service method which has loop prevention
                self.alert_service.send_desktop_notification(
                    "Take Profit Triggered - Manual Action Required",
                    f"Take Profit was triggered but positions could not be closed automatically. Profit: {current_profit:.2f}"
                )
                self.alert_service.send_sound_alert(1000, 500, alert_type='profit_threshold')
            else:
                # Successfully closed positions - use standard alert (which has loop prevention)
                self.alert_service.alert_all_positions_closed(
                    close_result.get('closed', 0),
                    current_profit
                )
                # Reset after successful close since positions are now closed
                with self._lock:
                    self.take_profit_triggered = False
                    self.take_profit_last_profit = None
        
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

            # We want to trigger when profit is roughly 0 (or better)
            # But "better" depends on context.
            # Simplified logic: If Seek Zero is ON, and we encounter 0 profit (or slight positive close to 0), we close.
            # Actually, the user requirement is:
            # 1. Recovered above 0 (profit >= 0)
            # 2. Dropped below 0 (profit <= 0) (Protection of capital)
            # This covers basically ANY crossing of 0 line.
            
            # To avoid immediate triggering if we start at 0, we might need a state?
            # But usually we turn this on when we are in a trade.
            
            # Let's implement robust logic:
            # If we are >= 0, we close? No, that would prevent making profit.
            # The requirement says:
            # - "encerrar todas as operações quando o preço se recuperar acima de 0" (Recover from negative)
            # - "ou proteger o patrimonio quando estiver no positivo e cair baixo de 0" (Protect from positive)
            
            # This implies we want to exit at 0.0 effectively.
            # If we are slightly positive (e.g. 0.01), we should trigger? Yes, "recuperar ACIMA de 0".
            # If we are slightly negative (e.g. -0.01)? Maybe not yet.
            
            # Trigger conditions:
            # - If profit >= 0 AND we haven't triggered yet.
            # Wait, if we are making $100 profit, and enable this, it will close immediately?
            # Yes, "encerrar ... quando se recuperar acima de 0". It implies getting out at breakeven OR BETTER.
            # So if you are at +100 and turn this on, it closes. Correct.
            
            # AND "proteger ... quando cair baixo de 0". 
            # If you are at +100, turn this on. It closes (condition 1).
            # If you are at -100, turn this on. It waits. When it hits 0, it closes.
            
            # So logic is simply: profit >= 0 ??
            # But what about "cair baixo de 0"? If profit <= 0?
            # If I am at +100, I turn it on. It should PROBABLY wait for updated logic?
            # User description: "ambas as operações buscarão o 0 como net profit para proteção de capital."
            
            # Interpretation:
            # CASE A: Currently Negative. Goal: Exit when profit >= 0.
            # CASE B: Currently Positive. Goal: Exit when profit <= 0.
            
            # We need to know the State when we ENABLED it? Or can we infer from current state?
            # If I am at -50, I want to exit at 0.
            # If I am at +50, I want to exit at 0.
            
            # BUT user said: "encerrar ... quando o preço se recuperar acima de 0" (implies coming from negative)
            # AND "proteger ... quando estiver no positivo e cair baixo de 0" (implies coming from positive)
            
            # So the target is ALWAYS 0.
            # However, we can't just check "if profit == 0".
            # If we are at -50, we wait for >= 0.
            # If we are at +50, we wait for <= 0.
            
            # Implementation Strategy:
            # We need to know which "side" of 0 we are on to apply the right condition.
            # OR we simply define a small window around 0?
            # No, if we gap from -10 to +10, we want to close (Recovered).
            # If we gap from +10 to -10, we want to close (Protect).
            
            # So if we are "close enough" to zero?
            # Or effectively: "Target Profit = 0" AND "Stop Loss = 0"?
            # Yes! Seek Zero is effectively setting TP=0 and SL=0 dynamically based on current position?
            # Actually, no.
            # If I am at -50: TP=0. SL=Normal.
            # If I am at +50: SL=0. TP=Normal.
            
            # Simpler View:
            # If Seek Zero is enabled:
            # Check if we crossed 0?
            # If we are currently > 0, check if we drop to <= 0.
            # If we are currently < 0, check if we rise to >= 0.
            
            # Problem: If we enable it while at +50, and we want to "Protect when falls below 0",
            # we don't want to close NOW at +50.
            # But the first clause says: "encerrar ... quando se recuperar acima de 0".
            # This usually applies to drawdown recovery.
            
            # AMBIGUITY RESOLUTION:
            # "Seek Zero" usually means "Get me out at Breakeven".
            # If I am losing, get me out at 0.
            # If I am winning, don't let me lose (get me out at 0).
            # So if I am winning +50, and I enable "Seek Zero", loop logic:
            # - Am I > 0? Yes. Am I trying to recover? No. Am I trying to protect? Yes.
            # - So wait until <= 0.
            
            # If I am losing -50, and I enable "Seek Zero":
            # - Am I > 0? No. Am I trying to recover? Yes.
            # - So wait until >= 0.
            
            # So we need to track INITIAL state or assume based on current profit?
            # But profit fluctuates.
            # If I am -10, then +10. I crossed 0. Close.
            # If I am +10, then -10. I crossed 0. Close.
            
            # Robust Logic:
            # We need to track the 'start_side' when the feature was enabled?
            # Or simpler: The user enables it. One of two things happens:
            # 1. Profit crosses 0 from below (Recovery)
            # 2. Profit crosses 0 from above (Protection)
            
            # IMPORTANT: We need to avoid closing if we are JUST starting a trade at 0.
            # But this is usually enabled manually for management. 
            
            # Let's add 'seek_zero_start_side' state?
            # No, stateless is better for restarts.
            # But without state, if profit is +100, do we close?
            # If the user meant "Recover > 0", then yes +100 satisfies that.
            # But if they meant "Protect < 0", then +100 does NOT satisfy.
            
            # User phrase: "Dispositivo ... para encerrar todas as operações quando o preço se recuperar acima de 0"
            # AND "proteger o patrimonio quando estiver no positivo e cair baixo de 0".
            
            # It seems the INTENT is to close whenever 0 is touched/crossed.
            # But what if we are ALREADY at +100?
            # If I am at +100 and enable Seek Zero, do I want to close instantly? 
            # "Recover above 0" implies I was below.
            # If I am already above, I am probably in "Protect" mode.
            
            # So:
            # If current_profit < 0: Mode = Recovery. Trigger if profit >= 0.
            # If current_profit > 0: Mode = Protection. Trigger if profit <= 0.
            
            # What if current_profit is exactly 0? Close instantly.
            
            # THIS SEEMS TO BE THE LOGIC:
            # We need to persist the "mode" or infer it?
            # If we infer it every tick, and we are at +100:
            # - Infer: Positive. Wait for <= 0.
            # - THIS IS SAFE. It won't close winning trades instantly.
            
            # If we are at -100:
            # - Infer: Negative. Wait for >= 0.
            
            # BUT: What if we go -10 -> +10?
            # Tick 1: -10. Mode Recovery.
            # Tick 2: +10. Recovery Condition Met (>=0). TRIGGER CLOSE. Correct.
            
            # What if we go +10 -> -10?
            # Tick 1: +10. Mode Protection.
            # Tick 2: -10. Protection Condition Met (<=0). TRIGGER CLOSE. Correct.
            
            # What if we go +10 -> +20?
            # Tick 1: +10. Mode Protection. Wait for <= 0.
            # Tick 2: +20. Mode Protection. Wait for <= 0. No trigger. Correct.
            
            # What if we go -10 -> -20?
            # Tick 1: -10. Mode Recovery. Wait for >= 0.
            # Tick 2: -20. Mode Recovery. Wait for >= 0. No trigger. Correct.
            
            # POTENTIAL ISSUE: Oscillating around 0.
            # -1 -> +1 -> -1.
            # Only trigger ONCE.
            
            should_trigger = False
            threshold = 0.0
            
            # Determine trigger based on current state (assuming consistent trend for the tick)
            # Actually, we need to know where we WERE to know if we crossed.
            # But TradeAutomation is stateless between calls (except triggered flags).
            # If we don't have history, we can't detect "crossing" without state.
            
            # However!
            # If we assume the purpose is to "Close at 0":
            # Since we can't perfectly hit 0, we accept anything that "crossed" it.
            # But we identified a logic gap: If at +100, we don't want to close (Protection mode).
            # If at -100, we don't want to close (Recovery mode).
            
            # So the ONLY ambiguity is when we are at +100, do we trigger "Recover > 0"?
            # No, because we were not previously negative (in this logic session).
            
            # So the logic "If Positive wait for <= 0, If Negative wait for >= 0" seems robust enough
            # IF we update it dynamically.
            # Example: Start at -10. Target >= 0.
            # Price moves to +5.
            # Check: Current=+5. Logic says "If Positive wait for <= 0".
            # So at +5, we would switch to Protection mode and NOT close?!
            # FAILURE CASE!
            
            # We MUST know the "Starting Side" or "Intended Side".
            # We need to store `seek_zero_start_side` when enabled.
            # But `set_seek_zero` doesn't know the profit at that time.
            
            # Alternative: `check_seek_zero` maintains state.
            # If `self.seek_zero_side` is None, we set it based on first `current_profit`.
            # If `seek_zero_enabled` is False, we reset `seek_zero_side = None`.
            
            if not hasattr(self, 'seek_zero_side'):
                self.seek_zero_side = None
            
            if self.seek_zero_side is None:
                # Initialize side
                if current_profit > 0:
                    self.seek_zero_side = 'positive' # Protection mode
                else:
                    self.seek_zero_side = 'negative' # Recovery mode
                logger.info(f"Seek Zero initialized in {self.seek_zero_side} mode (Profit: {current_profit})")
            
            # Check triggers based on established side
            # SLIPPAGE TOLERANCE: Use $1 instead of exact 0 to account for market slippage
            SLIPPAGE_TOLERANCE = 1.0  # Close when within $1 of breakeven
            
            if self.seek_zero_side == 'positive':
                # Protection Mode: Started positive, exit when profit drops to $1
                # Trigger if profit <= $1 (protects capital + small buffer)
                if current_profit <= SLIPPAGE_TOLERANCE:
                    should_trigger = True
                    threshold = SLIPPAGE_TOLERANCE
            else:  # negative
                # Recovery Mode: Started negative, exit when profit recovers ABOVE 0 to $1
                # Trigger if profit >= $1 (ensures full recovery + small buffer)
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
                logger.info(f"Seek Zero triggered: Profit {current_profit} crossed 0 from {self.seek_zero_side} side")
                self.seek_zero_triggered = True
        
        # Execute close and alerts outside lock
        if triggered:
            close_result = self.mt5_service.close_all_positions()
            result['close_result'] = close_result
            
            direction = "down" if self.seek_zero_side == 'positive' else "up"
            alert_sound = "zero_cross_down" if direction == "down" else "zero_cross_up"
            
            if close_result.get('closed', 0) > 0:
                self.alert_service.alert_all_positions_closed(
                    close_result.get('closed', 0),
                    current_profit
                )
                self.alert_service.send_sound_alert(alert_type=alert_sound)
            else:
                 self.alert_service.send_desktop_notification(
                    "Seek Zero Triggered - Close Failed",
                    f"Tried to close positions at 0 but failed. Profit: {current_profit}"
                )
            
            # Disable Seek Zero after triggering (one-shot)
            self.set_seek_zero(False)
            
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
            self.set_seek_zero(True)
            mode = "Recovery" if trigger_type == 'negative' else "Protection"
            logger.info(f"Zero Seeker auto-activated ({mode} mode): profit {current_profit:.2f} hit {trigger_type} trigger {trigger_value:.2f}")
            
            # Send notification about trigger activation
            self.alert_service.send_desktop_notification(
                f"Zero Seeker Ativado ({mode})",
                f"Profit {current_profit:.2f} atingiu trigger {trigger_value:.2f}. Objetivo: fechar no 0."
            )
            
        return result

    def disable_all_automation(self):
        """Disable all automation (Stop Loss and Take Profit) - thread-safe"""
        with self._lock:
            self.stop_loss_enabled = False
            self.take_profit_enabled = False
            self.stop_loss_triggered = False
            self.stop_loss_last_profit = None
            self.take_profit_triggered = False
            self.take_profit_last_profit = None
            
            self.seek_zero_enabled = False
            self.seek_zero_triggered = False
            if hasattr(self, 'seek_zero_side'):
                self.seek_zero_side = None
                
        self.save_settings()
        logger.info("All trade automation disabled (all positions closed)")

    def check_equity_seeker(self, current_equity: float) -> Dict[str, Any]:
        """Check if Equity Seeker should trigger (thread-safe)
        
        Closes all positions when equity reaches target.
        Smartly infers direction:
        - If engaged when Equity < Target: Triggers when rising >= Target (TP mode)
        - If engaged when Equity > Target: Triggers when falling <= Target (SL mode)
        """
        with self._lock:
            if not self.equity_seeker_enabled:
                return {'triggered': False}
            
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
                self.equity_seeker_triggered = True
        
        # Perform action outside lock
        if result['triggered']:
            logger.info(f"Equity Seeker Triggered! Equity {current_equity} hit target {self.equity_seeker_target}")
            
            close_result = self.mt5_service.close_all_positions()
            result['close_result'] = close_result
            
            # Alerts
            mode = "Take Profit" if self.equity_seeker_side == 'below' else "Stop Loss"
            self.alert_service.send_desktop_notification(
                f"Equity Seeker Triggered ({mode})",
                f"Equity reached target ${self.equity_seeker_target:.2f}. Closing all positions."
            )
            self.alert_service.send_sound_alert(alert_type="tp_hit" if self.equity_seeker_side == 'below' else "loss_threshold")
            
            # Auto-disable after triggering
            self.set_equity_seeker(False, self.equity_seeker_target)
            
        return result

