"""Backtest Report Service - Persistent backtest report storage

Provides save/load/delete functionality for backtest results with full trade details.
Reports are stored as JSON files in the data directory.
"""
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from dataclasses import asdict

logger = logging.getLogger(__name__)


class BacktestReportService:
    """
    Service for managing persistent backtest reports.
    
    Reports include:
    - Full backtest metrics
    - Complete trade history with entry/exit details
    - PnL in USD (calculated with lot size and leverage)
    - Configuration used for the backtest
    """
    
    def __init__(self, data_dir: Optional[Path] = None):
        """
        Initialize report service.
        
        Args:
            data_dir: Directory for storing reports. Defaults to ./data/backtest_reports
        """
        if data_dir is None:
            # Default to project data directory
            self.data_dir = Path(__file__).parent.parent / "data" / "backtest_reports"
        else:
            self.data_dir = Path(data_dir)
        
        # Ensure directory exists
        self.data_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"BacktestReportService initialized. Data dir: {self.data_dir}")
    
    def save_report(self, result, config: Dict) -> str:
        """
        Save a backtest result as a persistent report.
        
        Args:
            result: BacktestResult object from backtesting engine
            config: Dict of configuration used (symbol, timeframe, params, etc.)
            
        Returns:
            Report ID (UUID string)
        """
        report_id = str(uuid.uuid4())
        created_at = datetime.now().isoformat()
        
        # Convert trades to detailed records with PnL
        lot_size = config.get('volume', 0.01)
        trades_data = []
        
        for trade in (result.trades or []):
            trade_record = self._trade_to_record(trade, lot_size)
            trades_data.append(trade_record)
        
        # Build report document
        report = {
            'id': report_id,
            'created_at': created_at,
            'symbol': config.get('symbol', result.symbol if hasattr(result, 'symbol') else 'Unknown'),
            'timeframe': config.get('timeframe', str(result.timeframe) if hasattr(result, 'timeframe') else 'Unknown'),
            'start_date': str(config.get('start_date', '')),
            'end_date': str(config.get('end_date', '')),
            'strategy': 'IVR',
            'lot_size': lot_size,
            'leverage': 1000,
            'config': {
                'sl_tp_mode': config.get('sl_tp_mode', 'fixed_rr'),
                'risk_reward': config.get('risk_reward', 3.0),
                'atr_period': config.get('atr_period', 14),
                'sl_atr_mult': config.get('sl_atr_mult', 1.5),
                'tp_atr_mult': config.get('tp_atr_mult', 4.5),
                'swing_length': config.get('swing_length', 20),
                'rsi_len': config.get('rsi_len', 14),
                'ema_len': config.get('ema_len', 50),
                'warmup_bars': config.get('warmup_bars', 500),
            },
            'metrics': {
                'total_trades': result.total_trades,
                'winning_trades': result.winning_trades,
                'losing_trades': result.losing_trades,
                'win_rate': result.win_rate,
                'total_profit': result.total_profit,
                'total_profit_pct': getattr(result, 'total_profit_pct', 0),
                'profit_factor': result.profit_factor,
                'max_drawdown': result.max_drawdown,
                'max_drawdown_pct': result.max_drawdown_pct,
                'sharpe_ratio': result.sharpe_ratio,
                'avg_profit': result.avg_profit,
                'avg_loss': result.avg_loss,
            },
            'trades': trades_data,
            'total_pnl_usd': sum(t.get('pnl_usd', 0) for t in trades_data)
        }
        
        # Save to file
        file_path = self.data_dir / f"{report_id}.json"
        with open(file_path, 'w') as f:
            json.dump(report, f, indent=2, default=str)
        
        logger.info(f"Saved backtest report: {report_id} ({len(trades_data)} trades)")
        return report_id
    
    def _trade_to_record(self, trade, lot_size: float) -> Dict:
        """Convert a Trade object to a detailed record dict with PnL in USD."""
        entry_price = trade.entry_price
        exit_price = trade.exit_price or entry_price
        action = trade.action
        
        # Calculate pips (standard pairs)
        # For JPY pairs, multiply by 100 instead of 10000
        symbol = getattr(trade, 'symbol', '')
        pip_factor = 100 if 'JPY' in symbol.upper() else 10000
        
        if action == "BUY":
            pnl_pips = (exit_price - entry_price) * pip_factor
        else:
            pnl_pips = (entry_price - exit_price) * pip_factor
        
        # PnL in USD: For 0.01 lot (mini lot), ~$0.10 per pip for most pairs
        # Scale based on actual lot size
        pip_value_per_mini = 0.10
        actual_pip_value = pip_value_per_mini * (lot_size / 0.01)
        pnl_usd = pnl_pips * actual_pip_value
        
        # Duration
        duration_minutes = 0
        if trade.duration:
            duration_minutes = int(trade.duration.total_seconds() / 60)
        
        return {
            'entry_time': trade.entry_time.isoformat() if trade.entry_time else None,
            'exit_time': trade.exit_time.isoformat() if trade.exit_time else None,
            'action': action,
            'entry_price': round(entry_price, 5),
            'exit_price': round(exit_price, 5),
            'stop_loss': round(trade.stop_loss, 5),
            'take_profit': round(trade.take_profit, 5),
            'exit_reason': trade.exit_reason or 'EOD',
            'pnl_pips': round(pnl_pips, 1),
            'pnl_usd': round(pnl_usd, 2),
            'duration_minutes': duration_minutes
        }
    
    def load_report(self, report_id: str) -> Dict:
        """
        Load a saved report by ID.
        
        Args:
            report_id: UUID string of the report
            
        Returns:
            Report dictionary
            
        Raises:
            FileNotFoundError: If report doesn't exist
        """
        file_path = self.data_dir / f"{report_id}.json"
        if not file_path.exists():
            raise FileNotFoundError(f"Report not found: {report_id}")
        
        with open(file_path, 'r') as f:
            report = json.load(f)
        
        logger.info(f"Loaded report: {report_id}")
        return report
    
    def list_reports(self) -> List[Dict]:
        """
        List all saved reports (summary only).
        
        Returns:
            List of report summaries sorted by created_at (newest first)
        """
        reports = []
        
        for file_path in self.data_dir.glob("*.json"):
            try:
                with open(file_path, 'r') as f:
                    report = json.load(f)
                
                # Return summary only
                reports.append({
                    'id': report.get('id'),
                    'created_at': report.get('created_at', ''),
                    'symbol': report.get('symbol', 'Unknown'),
                    'timeframe': report.get('timeframe', ''),
                    'total_trades': report.get('metrics', {}).get('total_trades', 0),
                    'win_rate': report.get('metrics', {}).get('win_rate', 0),
                    'profit_factor': report.get('metrics', {}).get('profit_factor', 0),
                    'total_pnl_usd': report.get('total_pnl_usd', 0),
                })
            except Exception as e:
                logger.warning(f"Failed to read report {file_path}: {e}")
                continue
        
        # Sort by created_at descending (newest first)
        reports.sort(key=lambda x: x.get('created_at', ''), reverse=True)
        return reports
    
    def delete_report(self, report_id: str) -> bool:
        """
        Delete a saved report.
        
        Args:
            report_id: UUID string of the report
            
        Returns:
            True if deleted, False if not found
        """
        file_path = self.data_dir / f"{report_id}.json"
        if not file_path.exists():
            logger.warning(f"Report not found for deletion: {report_id}")
            return False
        
        file_path.unlink()
        logger.info(f"Deleted report: {report_id}")
        return True
    
    def clear_all_reports(self) -> int:
        """
        Delete all saved reports.
        
        Returns:
            Number of reports deleted
        """
        count = 0
        for file_path in self.data_dir.glob("*.json"):
            try:
                file_path.unlink()
                count += 1
            except Exception as e:
                logger.warning(f"Failed to delete {file_path}: {e}")
        
        logger.info(f"Cleared {count} reports")
        return count
