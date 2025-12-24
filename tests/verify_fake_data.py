"""
Verification Script: Fake Data Backtest
"""
import sys
import os
import logging
import pandas as pd
from datetime import datetime, timedelta

# Add project root to path
# Try to use current working directory first if running from root
if os.getcwd() not in sys.path:
    sys.path.append(os.getcwd())
# Also add relative path just in case
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Configure Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from services.backtest.engine import BacktestEngine
from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_service import SmartMoneyService
from services.asset_service import AssetService

# Mock Services
class MockAssetService:
    def get_spread(self, symbol): return 10
    def get_point(self, symbol): return 0.00001 # EURUSD like

class MockSmartMoneyService:
    def __init__(self, asset_service): pass
    def calculate_structure(self, *args, **kwargs): return {}
    def detect_order_blocks(self, *args, **kwargs): pass
    def update_order_block_mitigation(self, *args, **kwargs): pass
    def detect_fair_value_gaps(self, *args, **kwargs): pass
    def update_fvg_mitigation(self, *args, **kwargs): pass
    def calculate_premium_discount_zones(self, *args, **kwargs): return {}

def run_verify():
    logger.info("Starting Forensic Verification...")
    
    # 1. Setup Engine
    asset_service = MockAssetService()
    sm_service = MockSmartMoneyService(asset_service)
    engine = BacktestEngine(sm_service, asset_service)
    
    # 2. Setup Strategy (IVR)
    # IVR Logic: RSI Cross + Trend
    strategy = IVRStrategy(
        swing_length=20,
        rsi_length=14,
        rsi_overbought=70,
        rsi_oversold=30,
        ema_length=50,
        risk_reward_ratio=2.0
    )
    
    # 3. Parameters
    symbol = "FAKE_DATA_VERIFY"
    timeframe = 15 # M15
    # Generate less data for faster debug loop
    start_date = datetime.now() - timedelta(days=10) 
    end_date = datetime.now()
    
    # 4. Run Backtest
    # This will trigger _get_historical_data which calls generate_fake_market_data
    result = engine.run(
        symbol=symbol,
        timeframe=timeframe,
        start_date=start_date,
        end_date=end_date,
        strategy=strategy,
        min_confluence_score=0 # IVR doesn't use confluence score usually
    )
    
    # 5. Analyze Results
    logger.info(f"Total Trades Generated: {result.total_trades}")
    logger.info(f"Total Profit: {result.total_profit}")
    
    if result.total_trades == 0:
        logger.error("FAILURE: Zero trades generated!")
        
        # DEBUG: Generate data manually to inspect it
        from utils.fake_data import generate_fake_market_data
        df = generate_fake_market_data(num_bars=5000)
        
        # Calculate Indicators manually to check
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df['rsi'] = 100 - (100 / (1 + rs))
        df['ema'] = df['close'].ewm(span=50).mean()
        
        # Check if ANY condition *should* have triggered
        # IVR Long: Close > EMA AND RSI crosses above Oversold (30)
        # Simplified check
        
        potential_longs = df[
            (df['close'] > df['ema']) & 
            (df['rsi'] < 30) # Just checking if we hit oversold area at all
        ]
        
        logger.info(f"Bars with RSI < 30 and Close > EMA: {len(potential_longs)}")
        if not potential_longs.empty:
            logger.info("Sample bar:")
            logger.info(potential_longs.iloc[0])
            
    else:
        logger.info("SUCCESS: Trades generated.")

if __name__ == "__main__":
    run_verify()
