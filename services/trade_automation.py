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
        self.take_profit_value = automation.get('take_profit_value', 0.0)
        self.take_profit_percentage = automation.get('take_profit_percentage', None)  # % of account
    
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
        )
    
    def set_stop_loss(self, enabled: bool, value: Optional[float] = None, 
                     percentage: Optional[float] = None):
        """Set stop loss threshold"""
        self.stop_loss_enabled = enabled
        if value is not None:
            self.stop_loss_value = value
            self.stop_loss_percentage = None
        elif percentage is not None:
            self.stop_loss_percentage = percentage
            self.stop_loss_value = None
        self.save_settings()
    
    def set_take_profit(self, enabled: bool, value: Optional[float] = None,
                       percentage: Optional[float] = None):
        """Set take profit threshold"""
        self.take_profit_enabled = enabled
        if value is not None:
            self.take_profit_value = value
            self.take_profit_percentage = None
        elif percentage is not None:
            self.take_profit_percentage = percentage
            self.take_profit_value = None
        self.save_settings()
    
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
            
            # Calculate threshold (positive value)
            if self.stop_loss_percentage is not None:
                threshold = account_equity * (self.stop_loss_percentage / 100)
            else:
                threshold = self.stop_loss_value
            
            # Ensure threshold is positive
            threshold = abs(threshold)
            
            # Check if profit fell to or below the threshold
            # Stop loss triggers when current profit <= threshold (where threshold is positive)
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
    
    def disable_all_automation(self):
        """Disable all automation (Stop Loss and Take Profit) - thread-safe"""
        with self._lock:
            self.stop_loss_enabled = False
            self.take_profit_enabled = False
            self.stop_loss_triggered = False
            self.stop_loss_last_profit = None
            self.take_profit_triggered = False
            self.take_profit_last_profit = None
        self.save_settings()
        logger.info("All trade automation disabled (all positions closed)")

