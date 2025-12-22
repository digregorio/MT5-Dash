"""Profit Manager - Global profit tracking and automation"""
from typing import Dict, Any, Optional, Callable
from services.mt5_service import MT5Service
from services.position_manager import PositionManager
from services.data_storage import DataStorage
from services.config_manager import ConfigManager
import logging

logger = logging.getLogger(__name__)


class ProfitManager:
    """Manages profit tracking and take profit automation"""
    
    def __init__(self, mt5_service: MT5Service, position_manager: PositionManager, 
                 data_storage: Optional[DataStorage] = None):
        """Initialize ProfitManager
        
        Args:
            mt5_service: MT5Service instance
            position_manager: PositionManager instance
            data_storage: DataStorage instance (creates new one if not provided for backward compatibility)
        """
        self.mt5_service = mt5_service
        self.position_manager = position_manager
        self.data_storage = data_storage if data_storage is not None else DataStorage()
        self.config_manager = ConfigManager(self.data_storage, 'alerts')
        
        self.take_profit_target: Optional[float] = None
        self.auto_close_enabled: bool = False
        
        # Track if target was already triggered to prevent loops
        self.take_profit_triggered = False
        self.take_profit_last_profit = None
        
        # Load saved tracking data
        saved_data = self.data_storage.load_profit_tracking()
        self.max_profit = saved_data.get('max_profit')
        self.min_profit = saved_data.get('min_profit')
        self.profit_history: list = saved_data.get('profit_history', [])
        self.equity_history: list = saved_data.get('equity_history', [])
        
        # Load take profit settings from alerts config (for backward compatibility)
        automation = self.config_manager.get_section('automation')
        if automation.get('take_profit_value') is not None:
            self.take_profit_target = automation.get('take_profit_value')
        elif automation.get('take_profit_percentage'):
            # If percentage, we don't set a fixed value here - it's handled by TradeAutomation
            self.take_profit_target = None
        self.auto_close_enabled = automation.get('take_profit_enabled', False)
    
    def get_global_profit(self) -> float:
        """Get current global profit value"""
        return self.mt5_service.get_global_profit()
    
    def set_take_profit_target(self, target: Optional[float]):
        """Set take profit target value and save to persistent storage
        
        Args:
            target: Take profit threshold (can be positive or negative, or None to clear)
        """
        if target is None or target == 0:
            # Clear take profit if target is 0 or None
            self.take_profit_target = None
            self.config_manager.set('automation', 'take_profit_value', value=None)
            logger.info("Take profit target cleared")
        else:
            # Accept any value (positive or negative)
            self.take_profit_target = target
            # Save to persistent storage using ConfigManager
            self.config_manager.update(
                'automation',
                take_profit_value=target,
                take_profit_percentage=None  # Clear percentage when using value
            )
            logger.info(f"Take profit target set to {target}")
    
    def enable_auto_close(self, enabled: bool = True):
        """Enable/disable automatic position closing on target and save to persistent storage"""
        self.auto_close_enabled = enabled
        # Save to persistent storage using ConfigManager
        self.config_manager.set('automation', 'take_profit_enabled', value=enabled)
        logger.info(f"Auto close {'enabled' if enabled else 'disabled'}")
    
    def update_profit_tracking(self, on_new_max: Optional[Callable] = None, 
                               on_new_min: Optional[Callable] = None) -> Dict[str, bool]:
        """Update max/min profit tracking
        
        Args:
            on_new_max: Callback when new maximum profit is reached (current_profit, old_max)
            on_new_min: Callback when new minimum profit is reached (current_profit, old_min)
        
        Returns:
            Dict with 'new_max' and 'new_min' boolean flags
        """
        current_profit = self.get_global_profit()
        
        # Track max/min - initialize both with first value if either is None
        new_max = False
        new_min = False
        
        # Fix inconsistent state: if max_profit is 0.0 but min_profit is negative (or vice versa),
        # it means max_profit was incorrectly initialized. Re-initialize both.
        if (self.max_profit == 0.0 and self.min_profit is not None and self.min_profit < 0.0) or \
           (self.min_profit == 0.0 and self.max_profit is not None and self.max_profit > 0.0):
            # Inconsistent state - reinitialize
            self.max_profit = None
            self.min_profit = None
        
        # If both are None, initialize both with current value (first value)
        if self.max_profit is None and self.min_profit is None:
            self.max_profit = current_profit
            self.min_profit = current_profit
        else:
            # Check for new maximum (current > max)
            if current_profit > self.max_profit:
                new_max = True
                old_max = self.max_profit
                self.max_profit = current_profit
                if on_new_max:
                    try:
                        on_new_max(current_profit, old_max)
                    except Exception as e:
                        logger.error(f"Error in new max callback: {e}")
            
            # Check for new minimum (current < min)
            if current_profit < self.min_profit:
                new_min = True
                old_min = self.min_profit
                self.min_profit = current_profit
                if on_new_min:
                    try:
                        on_new_min(current_profit, old_min)
                    except Exception as e:
                        logger.error(f"Error in new min callback: {e}")
        
        # Add to history (keep last 1000 records)
        self.profit_history.append(current_profit)
        if len(self.profit_history) > 1000:
            self.profit_history.pop(0)
        # Save to persistent storage periodically
        if len(self.profit_history) % 10 == 0:  # Save every 10 updates
            self._save_tracking()
        
        return {'new_max': new_max, 'new_min': new_min}
    
    def update_equity_tracking(self, equity: float):
        """Update equity history"""
        self.equity_history.append(equity)
        if len(self.equity_history) > 1000:
            self.equity_history.pop(0)
        # Save to persistent storage
        self._save_tracking()
    
    def _save_tracking(self):
        """Save profit tracking to persistent storage"""
        try:
            # Save None values as None (not 0.0) to preserve initialization state
            self.data_storage.save_profit_tracking(
                self.max_profit,
                self.min_profit,
                self.profit_history,
                self.equity_history
            )
        except Exception as e:
            logger.error(f"Error saving profit tracking: {e}")
    
    def check_take_profit(self, on_target_reached: Optional[Callable] = None) -> Dict[str, Any]:
        """
        Check if take profit target is reached and execute auto-close if enabled
        
        Take Profit triggers when profit REACHES OR EXCEEDS the threshold value:
        - Positive threshold: Closes when profit >= threshold (e.g., )
        - Negative threshold: Closes when profit >= threshold (e.g., -, meaning loss reduced to )
        - Zero threshold: Closes when profit >= 0 (break even)
        
        This is the inverse of Stop Loss logic (which triggers when profit <= threshold)
        
        Args:
            on_target_reached: Optional callback function to execute when target is reached
        
        Returns:
            Dictionary with check results
        """
        if self.take_profit_target is None:
            # Reset triggered state if take profit is disabled
            self.take_profit_triggered = False
            self.take_profit_last_profit = None
            return {'target_set': False, 'reached': False}
        
        current_profit = self.get_global_profit()
        # Update tracking (without callbacks here to avoid duplicate alerts)
        # The main tracking with callbacks is done in the main loop
        self.update_profit_tracking()
        
        # Take profit triggers when current profit REACHES OR EXCEEDS the threshold
        # Works for both positive and negative thresholds:
        # - threshold = 500: closes when profit >= 500
        # - threshold = -200: closes when profit >= -200 (loss reduced to 200 or less)
        # - threshold = 0: closes when profit >= 0 (break even or profit)
        should_trigger = current_profit >= self.take_profit_target
        
        # Reset triggered state if profit has fallen below threshold
        if self.take_profit_triggered and current_profit < self.take_profit_target:
            logger.info(f"Take Profit condition cleared: Profit ({current_profit}) fell below threshold ({self.take_profit_target})")
            self.take_profit_triggered = False
            self.take_profit_last_profit = None
        
        # Only trigger if condition is met AND we haven't already triggered for this condition
        reached = should_trigger and not self.take_profit_triggered
        
        result = {
            'target_set': True,
            'target': self.take_profit_target,
            'current_profit': current_profit,
            'reached': reached,
            'auto_close_enabled': self.auto_close_enabled,
        }
        
        if reached and self.auto_close_enabled:
            logger.info(f"Take profit target reached ({current_profit} >= {self.take_profit_target}). Closing all positions...")
            
            # Mark as triggered to prevent loop
            self.take_profit_triggered = True
            self.take_profit_last_profit = current_profit
            
            close_result = self.mt5_service.close_all_positions()
            result['close_action'] = close_result
            
            if on_target_reached:
                try:
                    on_target_reached(current_profit, self.take_profit_target)
                except Exception as e:
                    logger.error(f"Error in target reached callback: {e}")
            
            # Reset after successful close since positions are now closed
            if close_result.get('success') or close_result.get('closed', 0) > 0:
                self.take_profit_triggered = False
                self.take_profit_last_profit = None
        
        return result
    
    def get_profit_statistics(self) -> Dict[str, Any]:
        """Get profit statistics"""
        current_profit = self.get_global_profit()
        
        # Fix inconsistent state: if max_profit is 0.0 but min_profit is negative, reinitialize
        # This handles old saved data where max_profit was incorrectly saved as 0.0
        if (self.max_profit == 0.0 and self.min_profit is not None and self.min_profit < 0.0) or \
           (self.min_profit == 0.0 and self.max_profit is not None and self.max_profit > 0.0):
            # Inconsistent state detected - reinitialize both
            self.max_profit = None
            self.min_profit = None
        
        # Ensure max/min are initialized with current value if both are None
        # This handles the case where get_profit_statistics is called before update_profit_tracking
        if self.max_profit is None and self.min_profit is None:
            self.max_profit = current_profit
            self.min_profit = current_profit
        
        return {
            'current_profit': current_profit,
            'max_profit': self.max_profit if self.max_profit is not None else current_profit,
            'min_profit': self.min_profit if self.min_profit is not None else current_profit,
            'target': self.take_profit_target,
            'target_reached': current_profit >= self.take_profit_target if self.take_profit_target is not None else False,
            'auto_close_enabled': self.auto_close_enabled,
        }
    
    def get_profit_by_asset(self) -> Dict[str, float]:
        """Get profit breakdown by asset"""
        return self.position_manager.get_profit_by_symbol()
    
    def reset_tracking(self):
        """Reset profit tracking (max/min)"""
        current_profit = self.get_global_profit()
        self.max_profit = current_profit
        self.min_profit = current_profit
        self._save_tracking()
        logger.info("Profit tracking reset")
