"""Smart Money Concepts - State Management"""
from dataclasses import dataclass, field
from typing import List, Optional, Dict
from datetime import datetime

from .models_smc import Bias, Pivot, OrderBlock, FairValueGap, Structure


@dataclass
class SMCState:
    """Holds all mutable state for a single symbol/timeframe analysis"""
    
    # Swing structure pivots
    swing_high: Pivot = field(default_factory=lambda: Pivot())
    swing_low: Pivot = field(default_factory=lambda: Pivot())
    
    # Internal structure pivots
    internal_high: Pivot = field(default_factory=lambda: Pivot())
    internal_low: Pivot = field(default_factory=lambda: Pivot())
    
    # Trend bias
    swing_trend: Bias = Bias.NEUTRAL
    internal_trend: Bias = Bias.NEUTRAL
    
    # Order blocks storage
    swing_order_blocks: List[OrderBlock] = field(default_factory=list)
    internal_order_blocks: List[OrderBlock] = field(default_factory=list)
    max_order_blocks: int = 100
    
    # Fair Value Gaps storage
    fair_value_gaps: List[FairValueGap] = field(default_factory=list)
    max_fvgs: int = 100
    
    # Equal Highs/Lows (liquidity pools)
    equal_highs: List = field(default_factory=list)  # EqualHighLow objects
    equal_lows: List = field(default_factory=list)   # EqualHighLow objects
    eqhl_threshold: float = 0.1  # ATR multiplier for EQH/EQL detection
    
    # Structures history
    swing_structures: List[Structure] = field(default_factory=list)
    internal_structures: List[Structure] = field(default_factory=list)
    
    # Premium/Discount zones
    trailing_top: float = 0.0
    trailing_bottom: float = 0.0
    trailing_time: Optional[datetime] = None
    
    # Last processed bar info
    last_bar_time: Optional[datetime] = None
    last_bar_index: int = 0
    
    def get_key(self) -> str:
        """Generate a unique key for this state (symbol_timeframe)"""
        # This will be set by SmartMoneyService when managing states
        return getattr(self, '_key', 'default')
    
    def set_key(self, key: str):
        """Set the unique key for this state"""
        self._key = key

