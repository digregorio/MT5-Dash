"""Profit Updater Service - Background profit data updates without UI rerun

This service provides backward compatibility with the old update pattern.
Primary data now comes from StateStore (updated by ProfitBackgroundService).
ProfitUpdater can still be used for UI-triggered updates as a fallback.
"""
import logging
import time
from typing import Dict, Optional, Callable
from services.mt5_service import MT5Service
from services.profit_manager import ProfitManager

logger = logging.getLogger(__name__)


class ProfitUpdater:
    """Service for updating profit data in background without triggering UI reruns.
    
    Architecture:
    - Primary data source is now StateStore (updated by ProfitBackgroundService)
    - This class provides backward compatibility for legacy code
    - Can still perform direct updates if StateStore data is stale
    """
    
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
        self._state_store = None  # Lazy init to avoid circular imports
    
    def should_update(self, interval: float = 1.0) -> bool:
        """Check if data should be updated based on interval
        
        Args:
            interval: Minimum seconds between updates
            
        Returns:
            True if update is needed
        """
        current_time = time.time()
        return (current_time - self._last_update_time) >= interval
    
    def _get_state_store(self):
        """Lazy initialization of StateStore to avoid circular imports."""
        if self._state_store is None:
            try:
                from services.state_store import get_state_store
                self._state_store = get_state_store()
            except ImportError:
                logger.warning("StateStore not available, using legacy mode")
        return self._state_store
    
    def _try_get_from_state_store(self) -> Optional[Dict]:
        """Try to get data from StateStore if available and fresh.
        
        Returns:
            Dict with profit data from StateStore, or None if unavailable/stale
        """
        state_store = self._get_state_store()
        if state_store is None:
            return None
        
        # Check if StateStore data is fresh (updated within last 2 seconds)
        data_age = state_store.get_profit_data_age()
        if data_age > 2.0:
            logger.debug(f"StateStore data is stale ({data_age:.1f}s), will use direct update")
            return None
        
        profit_data = state_store.get_profit_data()
        
        return {
            'current_profit': profit_data.current_profit,
            'max_profit': profit_data.max_profit,
            'min_profit': profit_data.min_profit,
            'profit_history': profit_data.profit_history,
            'equity_history': profit_data.equity_history,
            'last_update_time': profit_data.last_update_time,
            'new_max': profit_data.new_max,
            'new_min': profit_data.new_min,
        }
    
    def update_profit_data(self, 
                          refresh_interval: float = 1.0,
                          on_new_max: Optional[Callable] = None,
                          on_new_min: Optional[Callable] = None) -> Dict:
        """Update profit data in background (non-blocking, no UI rerun)
        
        Architecture:
        - First tries to get data from StateStore (updated by background service)
        - Falls back to direct update if StateStore is stale or unavailable
        - Callbacks are executed by background service, not here (to avoid duplicates)
        
        Args:
            refresh_interval: Minimum seconds between updates
            on_new_max: Optional callback when new max profit is reached (legacy)
            on_new_min: Optional callback when new min profit is reached (legacy)
            
        Returns:
            Dictionary with current profit data (from StateStore or direct update)
        """
        current_time = time.time()
        
        # First, try to get fresh data from StateStore
        state_store_data = self._try_get_from_state_store()
        if state_store_data is not None:
            self._cached_data = state_store_data
            self._last_update_time = current_time
            return state_store_data
        
        # Fallback: Only update if enough time has passed
        if not self.should_update(refresh_interval):
            # Return cached data if available
            if self._cached_data:
                return self._cached_data
        
        try:
            # Update profit tracking (this updates internal state, not UI)
            # Note: Background service handles callbacks now, but we keep them
            # for backward compatibility with code that might rely on them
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
                'profit_history': profit_history,
                'equity_history': equity_history,
                'last_update_time': current_time,
                'new_max': tracking_result.get('new_max', False),
                'new_min': tracking_result.get('new_min', False),
            }
            
            self._last_update_time = current_time
            
            logger.debug(f"Profit data updated (direct): current={self._cached_data['current_profit']:.2f}, history_count={len(profit_history)}")
            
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

