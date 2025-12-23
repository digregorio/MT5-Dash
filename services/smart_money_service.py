"""Smart Money Service - Calculate Smart Money Concepts indicators"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING
from datetime import datetime, timedelta

# Import shared models from automation module to avoid circular imports
from services.smart_money_automation.models_smc import (
    Bias, Pivot, OrderBlock, FairValueGap, Structure
)

if TYPE_CHECKING:
    from services.smart_money_automation.state import SMCState

logger = logging.getLogger(__name__)

# Re-export for backward compatibility
__all__ = ['Bias', 'Pivot', 'OrderBlock', 'FairValueGap', 'Structure', 'SmartMoneyService']


class SmartMoneyService:
    """Service for calculating Smart Money Concepts indicators
    
    This service now uses SMCEngine internally and manages state per symbol/timeframe
    to prevent state mixing between different symbols.
    """
    
    def __init__(self, asset_service):
        """Initialize SmartMoneyService
        
        Args:
            asset_service: AssetService instance for getting OHLCV data
        """
        self.asset_service = asset_service
        
        # Use SMCEngine for pure logic
        from services.smart_money_automation.engine import SMCEngine
        from services.smart_money_automation.state import SMCState
        
        self.engine = SMCEngine(swing_size=50, internal_size=5)
        
        # State management: key = f"{symbol}_{timeframe}"
        self._states: Dict[str, 'SMCState'] = {}
        
        # Backward compatibility: maintain single state for default behavior
        # This will be used when no symbol/timeframe is specified
        self._default_state = SMCState()  # Imported above
        
        # Legacy attributes for backward compatibility
        self.max_order_blocks = 100  # For backward compatibility
        
        # These will sync with the default state
        self._sync_legacy_attributes()
        
        # Cache for current calculations
        self._current_data: Optional[Dict] = None
        self._last_bar_time: Optional[datetime] = None
    
    def _get_state(self, symbol: str, timeframe: int):
        """Get or create state for a symbol/timeframe combination"""
        from services.smart_money_automation.state import SMCState
        
        key = f"{symbol}_{timeframe}"
        
        if key not in self._states:
            state = SMCState()
            state.set_key(key)
            self._states[key] = state
        
        return self._states[key]
    
    def _sync_legacy_attributes(self):
        """Sync legacy instance attributes with default state for backward compatibility"""
        state = self._default_state
        self.swing_high = state.swing_high
        self.swing_low = state.swing_low
        self.internal_high = state.internal_high
        self.internal_low = state.internal_low
        self.swing_trend = state.swing_trend
        self.internal_trend = state.internal_trend
        self.swing_order_blocks = state.swing_order_blocks
        self.internal_order_blocks = state.internal_order_blocks
        self.fair_value_gaps = state.fair_value_gaps
        self.swing_structures = state.swing_structures
        self.internal_structures = state.internal_structures
        self.trailing_top = state.trailing_top
        self.trailing_bottom = state.trailing_bottom
        self.trailing_time = state.trailing_time
        
    def calculate_structure(self, df: pd.DataFrame, size: int = 50, 
                           internal: bool = False) -> Dict:
        """Calculate market structure (swing or internal)
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Args:
            df: DataFrame with OHLCV data
            size: Number of bars for structure calculation (default 50 for swing, 5 for internal)
            internal: If True, calculate internal structure
            
        Returns:
            Dict with structure information including pivots and breaks
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Temporarily update engine size if needed
        original_swing_size = self.engine.swing_size
        original_internal_size = self.engine.internal_size
        
        if not internal:
            self.engine.swing_size = size
        else:
            self.engine.internal_size = size
        
        try:
            result = self.engine._calculate_structure(state, df, size=size, internal=internal)
            self._sync_legacy_attributes()
            return result
        finally:
            # Restore original sizes
            self.engine.swing_size = original_swing_size
            self.engine.internal_size = original_internal_size
    
    def detect_order_blocks(self, df: pd.DataFrame, pivot: Pivot, 
                           bias: Bias, internal: bool = False) -> Optional[OrderBlock]:
        """Detect order blocks based on pivot points
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Args:
            df: DataFrame with OHLCV data
            pivot: Pivot point that triggered structure break
            bias: Bias of the structure (BULLISH or BEARISH)
            internal: If True, detect internal order blocks
            
        Returns:
            OrderBlock if detected, None otherwise
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Delegate to engine
        result = self.engine._detect_order_block(state, df, pivot, bias, internal)
        
        # Sync legacy attributes
        self._sync_legacy_attributes()
        
        return result
    
    def update_order_block_mitigation(self, df: pd.DataFrame):
        """Check and update order block mitigation status
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Args:
            df: Current DataFrame with latest price data
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Delegate to engine
        self.engine._update_order_block_mitigation(state, df)
        
        # Sync legacy attributes
        self._sync_legacy_attributes()
    
    def detect_fair_value_gaps(self, df: pd.DataFrame) -> List[FairValueGap]:
        """Detect Fair Value Gaps in the data
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Args:
            df: DataFrame with OHLCV data
            
        Returns:
            List of detected Fair Value Gaps
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Delegate to engine
        result = self.engine._detect_fair_value_gaps(state, df)
        
        # Sync legacy attributes
        self._sync_legacy_attributes()
        
        return result
    
    def update_fvg_mitigation(self, df: pd.DataFrame):
        """Check and update FVG mitigation status
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Args:
            df: Current DataFrame with latest price data
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Delegate to engine
        self.engine._update_fvg_mitigation(state, df)
        
        # Sync legacy attributes
        self._sync_legacy_attributes()
    
    def calculate_atr(self, df: pd.DataFrame, period: int = 14) -> float:
        """Calculate Average True Range (ATR) for volatility-based calculations
        
        Args:
            df: DataFrame with OHLCV data
            period: ATR period (default 14)
            
        Returns:
            Current ATR value, or 0.0 if insufficient data
        """
        if df.empty or len(df) < period + 1:
            return 0.0
        
        # Calculate True Range (TR)
        # TR = max of:
        #   - High - Low
        #   - abs(High - Previous Close)
        #   - abs(Low - Previous Close)
        df = df.copy()
        df['prev_close'] = df['close'].shift(1)
        
        df['tr1'] = df['high'] - df['low']
        df['tr2'] = abs(df['high'] - df['prev_close'])
        df['tr3'] = abs(df['low'] - df['prev_close'])
        df['true_range'] = df[['tr1', 'tr2', 'tr3']].max(axis=1)
        
        # Calculate ATR as rolling average of True Range
        atr = df['true_range'].rolling(window=period, min_periods=period).mean()
        
        # Return current ATR (last value)
        current_atr = atr.iloc[-1] if not pd.isna(atr.iloc[-1]) else 0.0
        
        return float(current_atr)
    
    def calculate_premium_discount_zones(self) -> Dict:
        """Calculate Premium/Discount zones based on trailing extremes
        
        This method now delegates to SMCEngine but maintains backward compatibility.
        
        Returns:
            Dict with premium, discount, and equilibrium zones
        """
        # Use default state for backward compatibility
        state = self._default_state
        
        # Delegate to engine
        result = self.engine._calculate_premium_discount_zones(state)
        
        # Add trailing info for backward compatibility
        if result:
            result['trailing_top'] = state.trailing_top
            result['trailing_bottom'] = state.trailing_bottom
            result['trailing_time'] = state.trailing_time
        
        return result
    
    def get_all_data(self, symbol: str, timeframe: int, count: int = 1000) -> Dict:
        """Get all Smart Money data for a symbol and timeframe
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            count: Number of bars to retrieve
            
        Returns:
            Dict with all Smart Money data, or empty dict if no data
        """
        # Get OHLCV data
        df = self.asset_service.get_historical_rates(symbol, timeframe, count)
        if df is None or (hasattr(df, 'empty') and df.empty):
            return {}
        
        # Get or create state for this symbol/timeframe
        state = self._get_state(symbol, timeframe)
        
        # Process data using engine
        result = self.engine.process_dataframe(state, df)
        
        if not result:
            return {}
        
        # Add symbol and timeframe to result
        result['symbol'] = symbol
        result['timeframe'] = timeframe
        
        # Update default state for backward compatibility
        self._default_state = state
        self._sync_legacy_attributes()
        
        return result
    
    def update_on_new_bar(self, symbol: str, timeframe: int) -> bool:
        """Check if there's a new bar and update calculations
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            
        Returns:
            True if new bar detected, False otherwise
        """
        df = self.asset_service.get_historical_rates(symbol, timeframe, count=2)
        if df.empty or len(df) < 2:
            return False
        
        latest_bar_time = df.iloc[-1]['time']
        
        if self._last_bar_time is None:
            self._last_bar_time = latest_bar_time
            return False
        
        if latest_bar_time > self._last_bar_time:
            self._last_bar_time = latest_bar_time
            return True
        
        return False

