"""Backtest Reporting - Report generation logic"""
import logging
from typing import Dict
from .models import BacktestResult

logger = logging.getLogger(__name__)

_PF_NULL_LABELS = {
    "no_trades": "N/D (sem trades)",
    "all_breakeven": "N/D (somente breakeven)",
    "no_losses": "N/D (sem perdas)",
}


def _blocked(result: BacktestResult) -> bool:
    return (result.status == "failed" or result.error is not None
            or result.error_code is not None or result.economics_basis == "blocked")


def _nd(value):
    return "N/D" if value is None else value


def _money(value, blocked=False):
    return "N/D" if blocked or value is None else f"${value:.2f}"


def _percent(value, blocked=False):
    return "N/D" if blocked or value is None else f"{value:.2f}%"


def generate_report(result: BacktestResult) -> Dict:
    """Generate detailed report from backtest result
    
    Args:
        result: BacktestResult object
        
    Returns:
        Dict with report data
    """
    blocked = _blocked(result)
    risk_stats = result.risk_stats
    if blocked and risk_stats is not None:
        risk_stats = {**risk_stats, "sharpe": None}
    return {
        'symbol': result.symbol,
        'timeframe': result.timeframe,
        'period': f"{result.start_date.strftime('%Y-%m-%d')} to {result.end_date.strftime('%Y-%m-%d')}",
        'total_trades': result.total_trades,
        'winning_trades': result.winning_trades,
        'losing_trades': result.losing_trades,
        'breakeven_trades': result.breakeven_trades,
        'pf_state': result.pf_state,
        'win_rate': _percent(result.win_rate, blocked),
        'total_profit': _money(result.total_profit, blocked),
        'total_profit_pct': _percent(result.total_profit_pct, blocked),
        'avg_profit': _money(result.avg_profit, blocked),
        'avg_loss': _money(result.avg_loss, blocked),
        'profit_factor': (
            "N/D" if blocked else
            f"{result.profit_factor:.2f}" if result.profit_factor is not None
            else _PF_NULL_LABELS.get(result.pf_state, "N/D")
        ),
        'max_drawdown': _money(result.max_drawdown, blocked),
        'max_drawdown_pct': _percent(result.max_drawdown_pct, blocked),
        'sharpe_ratio': (
            "N/D" if blocked or result.sharpe_ratio is None
            else f"{result.sharpe_ratio:.2f}"
        ),
        'sharpe_basis': result.sharpe_basis,
        'metrics_version': result.metrics_version,
        'sharpe_sample_days': result.sharpe_sample_days,
        'risk_stats': risk_stats,
        'max_ohlc_adverse_drawdown': _money(result.max_ohlc_adverse_drawdown, blocked),
        'status': result.status,
        'error': _nd(result.error),
        'error_code': _nd(result.error_code),
        'economics_version': _nd(result.economics_version),
        'economics_basis': _nd(result.economics_basis),
        'economics_reason': _nd(result.economics_reason),
        'evidence': _nd(result.evidence),
        'evidence_scope': _nd(result.evidence_scope),
        'directional': _nd(result.directional),
        'costs': _nd(result.costs),
        'spread_points': _nd(result.spread_points),
        'account_currency': _nd(result.account_currency),
        'symbol_info_snapshot': _nd(result.symbol_info_snapshot),
        'trades_count': len(result.trades)
    }
