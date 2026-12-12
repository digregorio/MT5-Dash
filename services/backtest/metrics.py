"""Backtest Metrics - Calculation logic for performance metrics"""
import logging
import numpy as np
from datetime import datetime
from typing import Any, List, Optional, Tuple, Dict
import MetaTrader5 as mt5

from services.backtest_contract import (
    METRICS_VERSION,
    SHARPE_BASIS,
    daily_sharpe,
    sharpe_v1,
)
from .models import Trade, BacktestResult

logger = logging.getLogger(__name__)

_ECONOMICS_DEFAULTS = {
    "economics_version": None,
    "economics_basis": None,
    "economics_reason": None,
    "evidence": None,
    "evidence_scope": None,
    "directional": None,
    "costs": "gross",
    "spread_points": None,
    "account_currency": None,
    "symbol_info_snapshot": None,
}


def _economics_fields(economics: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Publish supplied economics without deriving or validating monetary values."""
    supplied = economics or {}
    return {
        field: supplied.get(field, default)
        for field, default in _ECONOMICS_DEFAULTS.items()
    }


def calculate_metrics(symbol: str, timeframe: int,
                     start_date: datetime, end_date: datetime,
                     initial_balance: float, final_balance: float,
                     trades: List[Trade], equity_curve: List[Tuple[datetime, float]],
                     max_drawdown: float, max_drawdown_pct: float,
                     max_ohlc_adverse_drawdown: Optional[float] = None,
                     rf_annual: float = 0.0,
                     economics: Optional[Dict[str, Any]] = None) -> BacktestResult:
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
    winning_trades = [t for t in trades if t.profit and t.profit > 0]
    losing_trades = [t for t in trades if t.profit is not None and t.profit < 0]
    breakeven_trades = [t for t in trades if t.profit == 0]

    rated_trades = len(winning_trades) + len(losing_trades)
    # Legacy percentage; canonical contract publishes the same ratio as a fraction.
    win_rate = (len(winning_trades) / rated_trades * 100) if rated_trades > 0 else 0
    
    total_profit = final_balance - initial_balance
    total_profit_pct = (total_profit / initial_balance * 100) if initial_balance > 0 else 0
    
    avg_profit = np.mean([t.profit for t in winning_trades]) if winning_trades else 0
    avg_loss = np.mean([t.profit for t in losing_trades]) if losing_trades else 0
    
    gross_profit = sum([t.profit for t in winning_trades]) if winning_trades else 0
    # B3/B5: never use gross_loss = 1 artificially. Undefined without losses.
    gross_loss = abs(sum([t.profit for t in losing_trades])) if losing_trades else 0.0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else None
    if gross_loss > 0:
        pf_state = "ok"
    elif gross_profit > 0:
        pf_state = "no_losses"
    elif breakeven_trades:
        pf_state = "all_breakeven"
    else:
        pf_state = "no_trades"

    # B4b: one risk envelope and one mirrored legacy value, never two formulas.
    closed_for_sharpe = sum(
        1 for trade in trades
        if (
            trade.profit is not None
            and not trade.forced_end
            and trade.exit_kind != "end"
            and trade.exit_reason != "END"
            and trade.stop_loss
            and abs(trade.entry_price - trade.stop_loss) > 0
        )
    )
    risk_stats = sharpe_v1(equity_curve, closed_trades=closed_for_sharpe,
                           rf_annual=rf_annual)
    sharpe_ratio = risk_stats["sharpe"]
    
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
    economics_fields = _economics_fields(economics)
    failed = economics_fields["economics_basis"] == "blocked"
    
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
        pf_state=pf_state,
        sharpe_basis=SHARPE_BASIS,
        metrics_version=METRICS_VERSION,
        sharpe_sample_days=risk_stats["n_returns"],
        risk_stats=risk_stats,
        max_ohlc_adverse_drawdown=max_ohlc_adverse_drawdown,
        status="failed" if failed else "succeeded",
        **economics_fields,
    )

def create_empty_result(symbol: str, timeframe: int,
                     start_date: datetime, end_date: datetime,
                     error: Optional[str] = None,
                     error_code: Optional[str] = None,
                     economics: Optional[Dict[str, Any]] = None) -> BacktestResult:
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
    economics_fields = _economics_fields(economics)
    failed = (error is not None or error_code is not None
              or economics_fields["economics_basis"] == "blocked")
    if failed:
        economics_fields["economics_basis"] = "blocked"
    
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
        profit_factor=None,
        max_drawdown=0.0,
        max_drawdown_pct=0.0,
        sharpe_ratio=None,
        trades=[],
        equity_curve=[],
        breakeven_trades=0,
        pf_state="no_trades",
        sharpe_basis=SHARPE_BASIS,
        metrics_version=METRICS_VERSION,
        sharpe_sample_days=0,
        risk_stats=sharpe_v1([], closed_trades=0),
        status="failed" if failed else "succeeded",
        error=error,
        error_code=error_code,
        **economics_fields,
    )
