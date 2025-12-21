"""Profit Updater Service - Background profit data updates without UI rerun"""
import logging
import time
from typing import Dict, Optional, Callable
from services.mt5_service import MT5Service
from services.profit_manager import ProfitManager

logger = logging.getLogger(__name__)


class ProfitUpdater:
    """Service for updating profit data in background without triggering UI reruns"""
    
    def __init__(self, profit_manager: ProfitManager, mt5_service: MT5Service):
        """Initialize ProfitUpdater
        
        Args:
            profit_manager: ProfitManager instance
            mt5_service: MT5Service instance
        """
        self.profit_manager = profit_manager
        self.mt5_service = mt5_service
        self._last_update_time = 0.0
        self._cached_data: Optional[Dict] = None
    
    def should_update(self, interval: float = 1.0) -> bool:
        """Check if data should be updated based on interval
        
        Args:
            interval: Minimum seconds between updates
            
        Returns:
            True if update is needed
        """
        current_time = time.time()
        return (current_time - self._last_update_time) >= interval
    
    def update_profit_data(self, 
                          refresh_interval: float = 1.0,
                          on_new_max: Optional[Callable] = None,
                          on_new_min: Optional[Callable] = None) -> Dict:
        """Update profit data in background (non-blocking, no UI rerun)
        
        Args:
            refresh_interval: Minimum seconds between updates
            on_new_max: Optional callback when new max profit is reached
            on_new_min: Optional callback when new min profit is reached
            
        Returns:
            Dictionary with current profit data (from cache if recent, otherwise updated)
        """
        current_time = time.time()
        
        # Only update if enough time has passed
        if not self.should_update(refresh_interval):
            # Return cached data if available
            if self._cached_data:
                return self._cached_data
        
        try:
            # Update profit tracking (this updates internal state, not UI)
            tracking_result = self.profit_manager.update_profit_tracking(
                on_new_max=on_new_max,
                on_new_min=on_new_min
            )
            
            # Get updated statistics
            stats = self.profit_manager.get_profit_statistics()
            
            # Get profit_history and equity_history directly from profit_manager
            # (get_profit_statistics doesn't return these, they're stored as attributes)
            profit_history = getattr(self.profit_manager, 'profit_history', [])
            equity_history = getattr(self.profit_manager, 'equity_history', [])
            
            # Ensure profit_history is a list
            if not isinstance(profit_history, list):
                profit_history = []
            if not isinstance(equity_history, list):
                equity_history = []
            
            # Cache the data
            self._cached_data = {
                'current_profit': stats.get('current_profit', 0.0),
                'max_profit': stats.get('max_profit'),
                'min_profit': stats.get('min_profit'),
                'profit_history': profit_history,  # Get directly from profit_manager
                'equity_history': equity_history,  # Get directly from profit_manager
                'last_update_time': current_time,
                'new_max': tracking_result.get('new_max', False),
                'new_min': tracking_result.get('new_min', False),
            }
            
            self._last_update_time = current_time
            
            logger.debug(f"Profit data updated: current={self._cached_data['current_profit']:.2f}, history_count={len(profit_history)}")
            
            return self._cached_data
            
        except Exception as e:
            logger.error(f"Error updating profit data: {e}", exc_info=True)
            # Return cached data or empty dict on error
            return self._cached_data or {
                'current_profit': 0.0,
                'max_profit': None,
                'min_profit': None,
                'profit_history': [],
                'equity_history': [],
                'last_update_time': current_time,
                'new_max': False,
                'new_min': False,
            }
    
    def get_cached_data(self) -> Optional[Dict]:
        """Get cached profit data without triggering update
        
        Returns:
            Cached data dictionary or None if not available
        """
        return self._cached_data
    
    def invalidate_cache(self):
        """Force cache invalidation - next call will update"""
        self._last_update_time = 0.0
        self._cached_data = None

