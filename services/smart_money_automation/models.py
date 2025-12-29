"""Smart Money Automation - Data Models"""
from dataclasses import dataclass
from typing import List, Optional, Dict, Any, Union
from datetime import datetime

@dataclass
class TradingSignal:
    """Represents a trading signal"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_price: float
    stop_loss: float
    take_profit: float
    timeframe: str
    confluences: List[str]  # List of confluence factors
    confluence_score: int  # 0-100
    timestamp: datetime
    reasoning: str
    # Advanced fields
    entry_price_smart: Optional[float] = None  # Entry calculated by smart logic
    stop_loss_advanced: Optional[float] = None  # Stop loss with advanced logic
    take_profit_advanced: Optional[float] = None  # Take profit with advanced logic
    volume: float = 0.01  # Volume to use for trade
    entry_method: str = "current_price"  # Method used: "order_block", "fvg", "current_price"
    stop_loss_method: str = "default"  # Method used: "structure", "order_block", "fvg", "combined", "default"
    alerted: bool = False  # Whether signal has been alerted

@dataclass
class DiagnosticResult:
    """Result of a strategy diagnostic check"""
    success: bool
    stage: str          # e.g., "Trend Filter"
    message: str        # e.g., "Price below EMA 200"
    details: Dict[str, Any] = None
    passed_conditions: List[str] = None  # Conditions that passed before blocking
    
    def __post_init__(self):
        if self.details is None:
            self.details = {}
        if self.passed_conditions is None:
            self.passed_conditions = []
