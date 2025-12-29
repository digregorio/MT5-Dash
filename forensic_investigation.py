
import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from services.mt5_service import MT5Service
from services.asset_service import AssetService
from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy

def run_investigation():
    print("=== FORENSIC INVESTIGATION: REAL DATA INDICATOR CHECK ===\n")

    # 1. Initialize Services
    mt5_service = MT5Service()
    if not mt5_service.initialize():
        print("CRITICAL: Failed to connect to MT5. Ensure MT5 is running.")
        return

    asset_service = AssetService(mt5_service)
    
    # Symbols to test (from user report + standard)
    symbols = ["AUDNZD", "AUDUSD", "EURUSD"]
    
    for symbol in symbols:
        print(f"\n--- Investigating {symbol} ---")
        
        # 2. Fetch Data (H4 for Context, M15 for Entry)
        print("Fetching H4 data (Context)...")
        df_h4 = asset_service.get_ohlcv(symbol, mt5.TIMEFRAME_H4, count=500)
        
        print("Fetching M15 data (Entry)...")
        df_m15 = asset_service.get_ohlcv(symbol, mt5.TIMEFRAME_M15, count=1000)
        
        if df_h4 is None or df_m15 is None:
            print(f"FAILED to fetch data for {symbol}")
            continue
            
        print(f"Data Fetched: H4={len(df_h4)} bars, M15={len(df_m15)} bars")
        
        # 3. Inspect Data Types
        print("Data Types (H4):")
        print(df_h4.dtypes)
        print("First row (H4):")
        print(df_h4.iloc[0])
        
        # 4. Run Strategy Logic (SMC Liquidity)
        print("\nRunning SMCLiquidityRaidsStrategy logic...")
        strategy = SMCLiquidityRaidsStrategy()
        
        try:
            # We call prepare_data directly to bypass the loop
            df_entry, df_context = strategy.prepare_data(df_m15, df_h4)
            
            # 5. Inspect Indicators
            # Check Context (H4) indicators
            if df_context is not None:
                last_ctx = df_context.iloc[-1]
                print(f"\n[Context H4 Data - Last Bar]")
                print(f"Time: {last_ctx['time']}")
                print(f"Close: {last_ctx['close']}")
                print(f"EMA 50: {last_ctx.get('ema_50', 'N/A')}")
                print(f"Slope: {last_ctx.get('ema_slope', 'N/A')}")
                print(f"Bias: {last_ctx.get('bias', 'N/A')}")
            
            # Check Entry (merged) indicators
            last_entry = df_entry.iloc[-1]
            print(f"\n[Entry M15 Data - Last Bar]")
            print(f"Time: {last_entry['time']}")
            print(f"CTX EMA 50 (Merged): {last_entry.get('ctx_ema_50', 'N/A')}")
            print(f"ATR: {last_entry.get('atr', 'N/A')}")
            
            # CHECK FOR ZERO VALUES
            ema = last_ctx.get('ema_50', 0)
            if ema == 0 or ema == 0.0:
                print("!!! ALERT: EMA IS ZERO !!!")
            
            slope = last_ctx.get('ema_slope', 0)
            if slope == 0 or slope == 0.0:
                print("!!! ALERT: SLOPE IS ZERO !!!")

        except Exception as e:
            print(f"ERROR calculating indicators: {e}")
            import traceback
            traceback.print_exc()

    mt5_service.shutdown()

if __name__ == "__main__":
    run_investigation()
