"""Backtest Models - Data structures for backtesting"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional, Tuple, Any

@dataclass
class Trade:
    """Represents a simulated trade"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_time: datetime
    entry_price: float
    exit_time: Optional[datetime]
    exit_price: Optional[float]
    stop_loss: float
    take_profit: float
    volume: float
    profit: Optional[float] = None
    profit_pct: Optional[float] = None
    exit_reason: Optional[str] = None  # "TP", "SL", "END"
    duration: Optional[timedelta] = None


@dataclass
class BacktestResult:
    """Backtest results for a symbol"""
    symbol: str
    timeframe: str
    start_date: datetime
    end_date: datetime
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_profit: float
    total_profit_pct: float
    avg_profit: float
    avg_loss: float
    profit_factor: Optional[float]
    max_drawdown: float
    max_drawdown_pct: float
    sharpe_ratio: Optional[float]
    trades: List[Trade]
    equity_curve: List[Tuple[datetime, float]]
    error: Optional[str] = None
    signals_generated: int = 0
    signals_accepted: int = 0
    max_ohlc_adverse_drawdown: Optional[float] = None
    drawdown_basis: str = 'observed_close'
    breakeven_trades: int = 0
    metrics_version: str = '2'
    sharpe_basis: str = 'observed_daily_close_252'
    economics_version: str = '1'
    economics_basis: str = 'blocked'
    costs: str = 'gross'
    spread_points: float = 0.0
