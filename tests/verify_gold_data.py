"""
Verify BacktestEngine on GOLD data to debug exit logic.
"""
import sys
import os
import logging

# Path Setup
if os.getcwd() not in sys.path:
    sys.path.append(os.getcwd())

import pandas as pd
from datetime import datetime
from services.backtest.engine import BacktestEngine
from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_service import SmartMoneyService
from services.asset_service import AssetService
import MetaTrader5 as mt5

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_verify():
    # Initialize services
    asset_service = AssetService()
    sm_service = SmartMoneyService(asset_service)
    engine = BacktestEngine(sm_service, asset_service)
    
    symbol = "GOLD"
    timeframe = mt5.TIMEFRAME_M15
    
    # Use the period where we know there's a trade
    end_date = datetime.now()
    start_date = datetime(2025, 11, 24) # 30 days before approx
    
    logger.info(f"Starting backtest for {symbol}...")
    
    strategy = IVRStrategy(warmup_bars=500)
    
    result = engine.run(
        symbol=symbol,
        timeframe=timeframe,
        start_date=start_date,
        end_date=end_date,
        initial_balance=10000.0,
        volume=0.01,
        strategy=strategy
    )
    
    logger.info(f"Total Trades: {result.total_trades}")
    for t in result.trades:
        logger.info(f"Trade: {t.action} Entry={t.entry_price} Exit={t.exit_price} Reasons={t.exit_reason}")
    
    if result.total_trades < 2:
        logger.warning("Still only 1 trade (or 0)! Check debug logs.")

if __name__ == "__main__":
    run_verify()
