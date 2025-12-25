"""Core Strategy Protocols"""
from typing import Protocol, Optional, Dict, List, Any
from datetime import datetime
from dataclasses import dataclass
import pandas as pd

@dataclass
class Signal:
    """Standardized trading signal"""
    symbol: str
    timeframe: str
    action: str  # "BUY", "SELL"
    entry_price: float
    stop_loss: float
    take_profit: float
    timestamp: datetime
    reasoning: str = ""
    confluences: List[str] = None
    volume: float = 0.01
    expiry: Optional[datetime] = None
    metadata: Optional[Dict[str, Any]] = None

class BacktestStrategy(Protocol):
    """Protocol for all backtest-compatible strategies"""
    
    @property
    def name(self) -> str:
        """Strategy display name"""
        ...
        
    @property
    def description(self) -> str:
        """Strategy description"""
        ...
        
    @property
    def warmup_bars(self) -> int:
        """Number of bars needed for indicator stabilization"""
        ...

    def prepare_data(self, df_entry: pd.DataFrame, df_context: pd.DataFrame = None) -> tuple[pd.DataFrame, Optional[pd.DataFrame]]:
        """
        Pre-calculate all indicators before backtest loop.
        
        Args:
            df_entry: DataFrame for the entry timeframe
            df_context: DataFrame for the context timeframe (optional)
            
        Returns:
            Tuple of (processed_entry_df, processed_context_df)
        """
        ...

    def check_entry(self, 
                   df_entry: pd.DataFrame, 
                   df_context: pd.DataFrame = None, 
                   idx: int = -1,
                   symbol: str = "") -> Optional[Signal]:
        """
        Check for entry signal on a specific bar.
        
        Args:
            df_entry: Processed entry DataFrame
            df_context: Processed context DataFrame (optional)
            idx: Index of current bar to check
            symbol: Trading symbol
            
        Returns:
            Signal object if conditions met, None otherwise
        """
        ...

    def reset(self) -> None:
        """Reset internal state (if any) between backtests"""
        ...
