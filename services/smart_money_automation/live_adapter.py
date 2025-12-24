"""Live Signal Adapter - Unifies SMC Engine for Real-Time Trading"""
import logging
import pandas as pd
from typing import Dict, Optional, List
from datetime import datetime

from services.smart_money_automation.engine import SMCEngine
from services.smart_money_automation.state import SMCState
from services.smart_money_automation.strategy import StandardSMCStrategy
from services.smart_money_automation.models import TradingSignal

logger = logging.getLogger(__name__)

class LiveSignalAdapter:
    """Adapter to use SMCEngine and StandardSMCStrategy for live trading
    
    This class manages the state for multiple symbols/timeframes and provides
    a simple interface to process new candles and get signals.
    """
    
    def __init__(self, use_incremental: bool = True):
        self.engine = SMCEngine(swing_size=50, internal_size=5)
        self.strategy = StandardSMCStrategy()
        self.states: Dict[str, SMCState] = {}
        self.use_incremental = use_incremental
        
    def process_live_candle(self, symbol: str, timeframe: int, 
                           df: pd.DataFrame) -> Optional[TradingSignal]:
        """Process a new live candle/update
        
        Args:
            symbol: Symbol name
            timeframe: Timeframe in minutes (MT5 int)
            df: DataFrame containing typically ONE or MORE recent candles.
                Ideally pass the last N candles (e.g. 200) for context.
                The engine handles incremental updates automatically.
        
        Returns:
            TradingSignal if generated, None otherwise.
        """
        key = f"{symbol}_{timeframe}"
        
        # Initialize state if needed
        if key not in self.states:
            self.states[key] = SMCState()
            logger.info(f"Initialized new SMC State for {key}")
            
        state = self.states[key]
        
        # 1. Update State (Incremental)
        # The engine will skip already processed bars based on state.last_bar_time
        smc_data = self.engine.process_dataframe(state, df)
        
        if not smc_data:
            return None
            
        # 2. Check for Strategy Signal
        # We check signal based on the LATEST candle in the DF
        current_price = df.iloc[-1]['close']
        current_time = df.iloc[-1]['time']
        
        signal = self.strategy.check_entry(
            state=state,
            current_price=current_price,
            current_time=current_time,
            symbol=symbol,
            timeframe=timeframe,
            df=df
        )
        
        if signal:
            logger.info(f"SIGNAL GENERATED for {symbol}: {signal.action} @ {signal.entry_price}")
            
        return signal

    def get_state(self, symbol: str, timeframe: int) -> Optional[SMCState]:
        """Get the current internal state for debugging/visualization"""
        return self.states.get(f"{symbol}_{timeframe}")

    def reset_state(self, symbol: str, timeframe: int):
        """Reset state (useful for forcing recalculation)"""
        key = f"{symbol}_{timeframe}"
        if key in self.states:
            del self.states[key]
