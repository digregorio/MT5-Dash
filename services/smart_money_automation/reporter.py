"""Smart Money Concepts - Backtest Reporter

Generates reports and visualizations from backtest results.
"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Optional
from datetime import datetime

from .backtest import BacktestMetrics, BacktestTrade, BacktestEngine

logger = logging.getLogger(__name__)


class BacktestReporter:
    """Generates formatted reports and analysis from backtest results"""
    
    def __init__(self, metrics: BacktestMetrics, trades: List[BacktestTrade], 
                 equity_curve: pd.DataFrame = None):
        """
        Initialize reporter with backtest results.
        
        Args:
            metrics: BacktestMetrics from backtest run
            trades: List of BacktestTrade objects
            equity_curve: Optional equity curve DataFrame
        """
        self.metrics = metrics
        self.trades = trades
        self.equity_curve = equity_curve
        
    def generate_summary_report(self) -> str:
        """Generate a text summary report"""
        m = self.metrics
        
        report = f"""
╔══════════════════════════════════════════════════════════════════╗
║                    SMC BACKTEST REPORT                           ║
╚══════════════════════════════════════════════════════════════════╝

📊 CORE PERFORMANCE
───────────────────────────────────────────────────────────────────
  Total Trades:        {m.total_trades:>8}
  Winning Trades:      {m.winning_trades:>8}  ({m.win_rate:.1%})
  Losing Trades:       {m.losing_trades:>8}  ({1-m.win_rate:.1%})
  Breakeven Trades:    {m.breakeven_trades:>8}

💰 PROFITABILITY
───────────────────────────────────────────────────────────────────
  Gross Profit:       ${m.gross_profit:>10,.2f}
  Gross Loss:         ${m.gross_loss:>10,.2f}
  Net Profit:         ${m.net_profit:>10,.2f}
  Profit Factor:      {m.profit_factor:>10.2f}

📈 TRADE QUALITY
───────────────────────────────────────────────────────────────────
  Average Win:        ${m.avg_win:>10,.2f}
  Average Loss:       ${m.avg_loss:>10,.2f}
  Largest Win:        ${m.largest_win:>10,.2f}
  Largest Loss:       ${m.largest_loss:>10,.2f}
  Avg R:R Achieved:   {m.avg_rr_achieved:>10.2f}R
  Expectancy:         ${m.expectancy:>10,.2f}

⚠️ RISK METRICS
───────────────────────────────────────────────────────────────────
  Max Drawdown:       ${m.max_drawdown:>10,.2f} ({m.max_drawdown_percent:.1f}%)
  Avg Drawdown:       ${m.avg_drawdown:>10,.2f}
  Recovery Factor:    {m.recovery_factor:>10.2f}
  Sharpe Ratio:       {m.sharpe_ratio:>10.2f}
  Sortino Ratio:      {m.sortino_ratio:>10.2f}

🎯 EXIT BREAKDOWN
───────────────────────────────────────────────────────────────────
  TP1 Exits (1R):     {m.tp1_exits:>8}
  TP2 Exits (2R):     {m.tp2_exits:>8}
  TP3 Exits (3R):     {m.tp3_exits:>8}
  Stop Loss Exits:    {m.sl_exits:>8}
  Invalidation Exits: {m.invalidation_exits:>8}

═══════════════════════════════════════════════════════════════════
"""
        return report
    
    def generate_trade_table(self, limit: int = 20) -> str:
        """Generate formatted trade table"""
        if not self.trades:
            return "No trades to display."
        
        closed_trades = [t for t in self.trades if t.exit_time is not None][:limit]
        
        lines = [
            "┌─────┬────────┬────────────┬──────────┬──────────┬──────────┬────────┐",
            "│  #  │ Action │   Entry    │    SL    │    TP    │   PnL    │  R:R   │",
            "├─────┼────────┼────────────┼──────────┼──────────┼──────────┼────────┤"
        ]
        
        for t in closed_trades:
            pnl_str = f"${t.realized_pnl:+.2f}"
            lines.append(
                f"│ {t.id:>3} │ {t.action:>6} │ {t.entry_price:>10.2f} │ "
                f"{t.stop_loss:>8.2f} │ {t.take_profit:>8.2f} │ {pnl_str:>8} │ "
                f"{t.rr_achieved:>5.2f}R │"
            )
        
        lines.append("└─────┴────────┴────────────┴──────────┴──────────┴──────────┴────────┘")
        
        return "\n".join(lines)
    
    def get_metrics_dict(self) -> Dict:
        """Get metrics as a dictionary for JSON/API output"""
        m = self.metrics
        return {
            'core_performance': {
                'total_trades': m.total_trades,
                'winning_trades': m.winning_trades,
                'losing_trades': m.losing_trades,
                'win_rate': round(m.win_rate, 4),
            },
            'profitability': {
                'gross_profit': round(m.gross_profit, 2),
                'gross_loss': round(m.gross_loss, 2),
                'net_profit': round(m.net_profit, 2),
                'profit_factor': round(m.profit_factor, 2),
            },
            'trade_quality': {
                'avg_win': round(m.avg_win, 2),
                'avg_loss': round(m.avg_loss, 2),
                'avg_rr_achieved': round(m.avg_rr_achieved, 2),
                'expectancy': round(m.expectancy, 2),
                'largest_win': round(m.largest_win, 2),
                'largest_loss': round(m.largest_loss, 2),
            },
            'risk_metrics': {
                'max_drawdown': round(m.max_drawdown, 2),
                'max_drawdown_percent': round(m.max_drawdown_percent, 2),
                'recovery_factor': round(m.recovery_factor, 2),
                'sharpe_ratio': round(m.sharpe_ratio, 2),
                'sortino_ratio': round(m.sortino_ratio, 2),
            },
            'exit_breakdown': {
                'tp1_exits': m.tp1_exits,
                'tp2_exits': m.tp2_exits,
                'tp3_exits': m.tp3_exits,
                'sl_exits': m.sl_exits,
                'invalidation_exits': m.invalidation_exits,
            }
        }
    
    def analyze_by_action(self) -> Dict:
        """Analyze performance by trade action (BUY vs SELL)"""
        closed = [t for t in self.trades if t.exit_time is not None]
        
        buys = [t for t in closed if t.action == "BUY"]
        sells = [t for t in closed if t.action == "SELL"]
        
        def analyze_group(trades):
            if not trades:
                return {'count': 0, 'win_rate': 0, 'avg_pnl': 0, 'total_pnl': 0}
            wins = sum(1 for t in trades if t.realized_pnl > 0)
            return {
                'count': len(trades),
                'win_rate': round(wins / len(trades), 4) if trades else 0,
                'avg_pnl': round(np.mean([t.realized_pnl for t in trades]), 2),
                'total_pnl': round(sum(t.realized_pnl for t in trades), 2),
                'avg_rr': round(np.mean([t.rr_achieved for t in trades]), 2)
            }
        
        return {
            'BUY': analyze_group(buys),
            'SELL': analyze_group(sells)
        }
    
    def analyze_by_exit_type(self) -> Dict:
        """Analyze performance by exit type"""
        closed = [t for t in self.trades if t.exit_time is not None]
        
        tp_exits = [t for t in closed if 'TP' in (t.exit_reason or '')]
        sl_exits = [t for t in closed if t.status and 'SL' in t.status.value.upper()]
        inv_exits = [t for t in closed if t.status and 'INVALIDATION' in t.status.value.upper()]
        
        return {
            'take_profit': {
                'count': len(tp_exits),
                'avg_rr': round(np.mean([t.rr_achieved for t in tp_exits]), 2) if tp_exits else 0,
                'total_pnl': round(sum(t.realized_pnl for t in tp_exits), 2)
            },
            'stop_loss': {
                'count': len(sl_exits),
                'avg_rr': round(np.mean([t.rr_achieved for t in sl_exits]), 2) if sl_exits else 0,
                'total_pnl': round(sum(t.realized_pnl for t in sl_exits), 2)
            },
            'invalidation': {
                'count': len(inv_exits),
                'avg_rr': round(np.mean([t.rr_achieved for t in inv_exits]), 2) if inv_exits else 0,
                'total_pnl': round(sum(t.realized_pnl for t in inv_exits), 2)
            }
        }


def create_backtest_tab_content(metrics: BacktestMetrics, trades: List[BacktestTrade]) -> Dict:
    """
    Create data suitable for Streamlit dashboard display.
    
    Returns dict with formatted data for metrics cards, charts, and tables.
    """
    reporter = BacktestReporter(metrics, trades)
    
    return {
        'summary_cards': [
            {'label': 'Total Trades', 'value': str(metrics.total_trades), 'delta': None},
            {'label': 'Win Rate', 'value': f"{metrics.win_rate:.1%}", 
             'delta': 'Good' if metrics.win_rate >= 0.5 else 'Low'},
            {'label': 'Net Profit', 'value': f"${metrics.net_profit:,.2f}",
             'delta': 'Profit' if metrics.net_profit > 0 else 'Loss'},
            {'label': 'Profit Factor', 'value': f"{metrics.profit_factor:.2f}",
             'delta': 'Good' if metrics.profit_factor >= 1.5 else 'Low'},
            {'label': 'Max Drawdown', 'value': f"{metrics.max_drawdown_percent:.1f}%",
             'delta': 'Safe' if metrics.max_drawdown_percent < 10 else 'High'},
            {'label': 'Expectancy', 'value': f"${metrics.expectancy:.2f}",
             'delta': 'Positive' if metrics.expectancy > 0 else 'Negative'},
        ],
        'metrics_dict': reporter.get_metrics_dict(),
        'by_action': reporter.analyze_by_action(),
        'by_exit': reporter.analyze_by_exit_type(),
        'text_report': reporter.generate_summary_report()
    }
