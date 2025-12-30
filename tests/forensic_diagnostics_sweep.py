
import pandas as pd
import numpy as np
import logging
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
from services.smart_money_automation.strategy_smt_divergence import SMTDivergenceStrategy
from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
from services.smart_money_automation.strategy_orb_institutional import ORBInstitutionalStrategy
from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy
from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_automation.strategy_btc_liquidation_raid import BTCLiquidationRaidStrategy
from services.smart_money_automation.strategy_lmv_protocol import LMVProtocolStrategy
from core.modes import ModeConfig

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ForensicSweep")

def create_dummy_data(rows=500):
    """Create sufficient dummy data for warmup."""
    dates = pd.date_range(start="2024-01-01", periods=rows, freq="15min")
    df = pd.DataFrame({
        "time": dates,
        "open": np.random.uniform(100, 200, rows),
        "high": np.random.uniform(200, 210, rows),
        "low": np.random.uniform(90, 100, rows),
        "close": np.random.uniform(100, 200, rows),
        "tick_volume": np.random.randint(100, 1000, rows),
        "real_volume": np.random.randint(100, 1000, rows),
        "spread": np.full(rows, 10)
    })
    # Add UTC timezone
    df['time'] = df['time'].dt.tz_localize('UTC')
    return df

def test_strategy(strategy_name, strategy_class, test_indices=[-1, -2, -5]):
    logger.info(f"Testing {strategy_name}...")
    try:
        strategy = strategy_class()
        df = create_dummy_data(1000) # Sufficient data
        
        # Prepare data first
        if hasattr(strategy, 'prepare_data'):
            try:
                # Some strategies return tuple, some single df
                res = strategy.prepare_data(df)
                if isinstance(res, tuple):
                    df_prepared = res[0]
                else:
                    df_prepared = res
            except Exception as e:
                logger.error(f"  [Failed Prepare] {e}")
                return

        # Test Diagnose Entry
        if hasattr(strategy, 'diagnose_entry'):
            for idx in test_indices:
                try:
                    result = strategy.diagnose_entry(df_prepared, idx=idx)
                    # Check if result indicates warmup error
                    if result.success == False and result.reason == "Warmup" and idx < 0:
                        # Before fix: idx=-2 would compare -2 < 500 -> True (Error)
                        # After fix: idx=-2 converts to 998 -> 998 < 500 -> False (Correct)
                         logger.error(f"  [FAIL] idx={idx} triggered Warmup error! (Reason: {result.message})")
                    else:
                        logger.info(f"  [PASS] diagnose_entry(idx={idx}) -> {result.status} (Reason: {result.message})")
                except Exception as e:
                    logger.error(f"  [CRASH] diagnose_entry(idx={idx}): {e}")

        # Test Check Entry (if separate)
        if hasattr(strategy, 'check_entry'):
            for idx in test_indices:
                try:
                    # LMV check_entry needs internal state setup usually, but we try basic call
                    strategy.check_entry(df_entry=df_prepared, idx=idx, symbol="TEST")
                    logger.info(f"  [PASS] check_entry(idx={idx}) ran without error")
                except Exception as e:
                    logger.error(f"  [CRASH] check_entry(idx={idx}): {e}")
                    
    except Exception as e:
        logger.error(f"  [CRASH] Strategy Init: {e}")

if __name__ == "__main__":
    test_strategy("VolatilityBreakout", VolatilityBreakoutStrategy)
    test_strategy("SMTDivergence", SMTDivergenceStrategy)
    test_strategy("SMCLiquidity", SMCLiquidityRaidsStrategy)
    test_strategy("ORBInstitutional", ORBInstitutionalStrategy)
    test_strategy("MeanReversion", MeanReversionStrategy)
    test_strategy("IVR", IVRStrategy) # Note: IVR might need context df setup
    test_strategy("BTCLiquidation", BTCLiquidationRaidStrategy)
    test_strategy("LMVProtocol", LMVProtocolStrategy)
    
    print("\nSweep Complete.")
