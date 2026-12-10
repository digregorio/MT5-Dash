"""Backtest Reporting - Report generation logic"""
import logging
from typing import Dict
from .models import BacktestResult

logger = logging.getLogger(__name__)

def generate_report(result: BacktestResult) -> Dict:
    """Generate detailed report from backtest result
    
    Args:
        result: BacktestResult object
        
    Returns:
        Dict with report data
    """
    return {
        'symbol': result.symbol,
        'timeframe': result.timeframe,
        'period': f"{result.start_date.strftime('%Y-%m-%d')} to {result.end_date.strftime('%Y-%m-%d')}",
        'total_trades': result.total_trades,
        'winning_trades': result.winning_trades,
        'losing_trades': result.losing_trades,
        'win_rate': f"{result.win_rate:.2f}%",
        'total_profit': f"${result.total_profit:.2f}",
        'total_profit_pct': f"{result.total_profit_pct:.2f}%",
        'avg_profit': f"${result.avg_profit:.2f}",
        'avg_loss': f"${result.avg_loss:.2f}",
        'profit_factor': (
            f"{result.profit_factor:.2f}" if result.profit_factor is not None
            else "N/D (sem perdas)"
        ),
        'max_drawdown': f"${result.max_drawdown:.2f}",
        'max_drawdown_pct': f"{result.max_drawdown_pct:.2f}%",
        'sharpe_ratio': (
            f"{result.sharpe_ratio:.2f}" if result.sharpe_ratio is not None else "N/D"
        ),
        'trades_count': len(result.trades),
        'economics_version': result.economics_version,
        'economics_basis': result.economics_basis,
        'costs': result.costs,
        'spread_points': result.spread_points,
        'error': result.error,
    }
