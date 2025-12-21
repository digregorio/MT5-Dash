"""Backtest Service Facade - Main entry point for backtesting"""
import logging
from typing import Dict, Callable, Optional
from datetime import datetime

from .engine import BacktestEngine
from .reporting import generate_report
from .models import BacktestResult

logger = logging.getLogger(__name__)

class BacktestService:
    """Service for backtesting Smart Money trading strategy"""
    
    def __init__(self, smart_money_service, asset_service):
        """Initialize BacktestService
        
        Args:
            smart_money_service: SmartMoneyService instance
            asset_service: AssetService instance
        """
        self.smart_money_service = smart_money_service
        self.asset_service = asset_service
        self.engine = BacktestEngine(smart_money_service, asset_service)
    
    def run_backtest(self, symbol: str, timeframe: int, 
                    start_date: datetime, end_date: datetime,
                    initial_balance: float = 10000.0,
                    volume: float = 0.01,
                    min_confluence_score: int = 60,
                    spread_points: float = 0.0,
                    strategy: Optional[object] = None,
                    progress_callback: Optional[Callable[[int, int, str], None]] = None) -> BacktestResult:
        """Run backtest on historical data"""
        return self.engine.run(
            symbol=symbol,
            timeframe=timeframe,
            start_date=start_date,
            end_date=end_date,
            initial_balance=initial_balance,
            volume=volume,
            min_confluence_score=min_confluence_score,
            spread_points=spread_points,
            strategy=strategy,
            progress_callback=progress_callback
        )
    
    def generate_report(self, result: BacktestResult) -> Dict:
        """Generate detailed report from backtest result"""
        return generate_report(result)
    
    def _diagnose_data_issue(self, symbol: str, timeframe: int, 
                             start_date: datetime, end_date: datetime) -> Dict:
        """Diagnose data issues"""
        from .diagnostics import diagnose_data_issue
        return diagnose_data_issue(symbol, timeframe, start_date, end_date)
