"""Backtest Metrics - Calculation logic for performance metrics"""
import logging
import math
import numpy as np
from datetime import datetime
from typing import List, Optional, Tuple, Dict
import MetaTrader5 as mt5

from .models import Trade, BacktestResult

logger = logging.getLogger(__name__)


def daily_sharpe(equity_curve: List[Tuple[datetime, float]]) -> Optional[float]:
    """Annualized Sharpe from the last observed close of each day."""
    if not equity_curve:
        return None
    daily = {}
    for timestamp, value in sorted(equity_curve, key=lambda point: point[0]):
        value = float(value)
        if not math.isfinite(value):
            return None
        daily[timestamp.date()] = value

    returns = []
    previous = None
    for value in daily.values():
        if previous is not None:
            if previous <= 0:
                return None
            returns.append(value / previous - 1)
        previous = value
    if len(returns) < 2:
        return None
    std_return = float(np.std(returns, ddof=1))
    if std_return <= 0 or not math.isfinite(std_return):
        return None
    return float(np.mean(returns) / std_return * math.sqrt(252))


def calculate_metrics(symbol: str, timeframe: int,
                     start_date: datetime, end_date: datetime,
                     initial_balance: float, final_balance: float,
                     trades: List[Trade], equity_curve: List[Tuple[datetime, float]],
                     max_drawdown: float, max_drawdown_pct: float) -> BacktestResult:
    """Calculate backtest metrics
    
    Args:
        symbol: Symbol name
        timeframe: Timeframe
        start_date: Start date
        end_date: End date
        initial_balance: Starting balance
        final_balance: Final balance
        trades: List of completed trades
        equity_curve: Equity curve data
        max_drawdown: Maximum drawdown
        max_drawdown_pct: Maximum drawdown percentage
        
    Returns:
        BacktestResult object
    """
    total_trades = len(trades)
    winning_trades = [t for t in trades if t.profit is not None and t.profit > 0]
    losing_trades = [t for t in trades if t.profit is not None and t.profit < 0]
    breakeven_trades = [t for t in trades if t.profit == 0]

    win_rate = (len(winning_trades) / total_trades * 100) if total_trades > 0 else 0

    total_profit = final_balance - initial_balance
    total_profit_pct = (total_profit / initial_balance * 100) if initial_balance > 0 else 0

    avg_profit = np.mean([t.profit for t in winning_trades]) if winning_trades else 0
    avg_loss = np.mean([t.profit for t in losing_trades]) if losing_trades else 0

    gross_profit = sum(t.profit for t in winning_trades)
    gross_loss = abs(sum(t.profit for t in losing_trades))
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = None
    else:
        profit_factor = 0.0

    sharpe_ratio = daily_sharpe(equity_curve)
    
    # Map MT5 constants to labels
    tf_map = {
        mt5.TIMEFRAME_M5: "M5",
        mt5.TIMEFRAME_M15: "M15", 
        mt5.TIMEFRAME_M30: "M30",
        mt5.TIMEFRAME_H1: "H1",
        mt5.TIMEFRAME_H4: "H4",
        mt5.TIMEFRAME_D1: "D1",
        # Fallback for integer values
        5: "M5",
        15: "M15",
        30: "M30",
        60: "H1",
        240: "H4",
        1440: "D1"
    }
    tf_label = tf_map.get(timeframe, str(timeframe))
    
    return BacktestResult(
        symbol=symbol,
        timeframe=tf_label,
        start_date=start_date,
        end_date=end_date,
        total_trades=total_trades,
        winning_trades=len(winning_trades),
        losing_trades=len(losing_trades),
        win_rate=win_rate,
        total_profit=total_profit,
        total_profit_pct=total_profit_pct,
        avg_profit=avg_profit,
        avg_loss=avg_loss,
        profit_factor=profit_factor,
        max_drawdown=max_drawdown,
        max_drawdown_pct=max_drawdown_pct,
        sharpe_ratio=sharpe_ratio,
        trades=trades,
        equity_curve=equity_curve,
        breakeven_trades=len(breakeven_trades),
    )

def create_empty_result(symbol: str, timeframe: int,
                     start_date: datetime, end_date: datetime,
                     *, error: Optional[str] = None) -> BacktestResult:
    """Create empty backtest result"""
    tf_map = {
        mt5.TIMEFRAME_M5: "M5",
        mt5.TIMEFRAME_M15: "M15",
        mt5.TIMEFRAME_M30: "M30",
        mt5.TIMEFRAME_H1: "H1",
        mt5.TIMEFRAME_H4: "H4",
        mt5.TIMEFRAME_D1: "D1",
        5: "M5", 15: "M15", 30: "M30", 60: "H1", 240: "H4", 1440: "D1"
    }
    tf_label = tf_map.get(timeframe, str(timeframe))
    
    return BacktestResult(
        symbol=symbol,
        timeframe=tf_label,
        start_date=start_date,
        end_date=end_date,
        total_trades=0,
        winning_trades=0,
        losing_trades=0,
        win_rate=0.0,
        total_profit=0.0,
        total_profit_pct=0.0,
        avg_profit=0.0,
        avg_loss=0.0,
        profit_factor=0.0,
        max_drawdown=0.0,
        max_drawdown_pct=0.0,
        sharpe_ratio=None,
        trades=[],
        equity_curve=[],
        error=error,
    )
