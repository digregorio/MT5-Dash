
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
    print("=" * 80)
    print("FORENSIC INVESTIGATION: REAL DATA INDICATOR CHECK")
    print("=" * 80)
    print()

    # 1. Initialize Services
    mt5_service = MT5Service()
    if not mt5_service.initialize():
        print("CRITICAL: Failed to connect to MT5. Ensure MT5 is running.")
        return

    asset_service = AssetService(mt5_service)
    
    # Symbols to test (from user report + standard)
    symbols = ["AUDNZD", "AUDUSD", "EURUSD"]
    
    for symbol in symbols:
        print()
        print("-" * 80)
        print(f"INVESTIGATING: {symbol}")
        print("-" * 80)
        
        # 2. Fetch Data (H4 for Context, M15 for Entry)
        print("Fetching H4 data (Context)...")
        df_h4 = asset_service.get_historical_rates(symbol, mt5.TIMEFRAME_H4, count=500)
        
        print("Fetching M15 data (Entry)...")
        df_m15 = asset_service.get_historical_rates(symbol, mt5.TIMEFRAME_M15, count=2000)
        
        if df_h4 is None or df_m15 is None:
            print(f"FAILED to fetch data for {symbol}")
            continue
            
        print(f"Data Fetched: H4={len(df_h4)} bars, M15={len(df_m15)} bars")
        
        # 3. Inspect Data Types (should all be float64 for OHLC)
        print("\n[Data Type Check]")
        for col in ['open', 'high', 'low', 'close']:
            dtype = df_h4[col].dtype
            has_zero = (df_h4[col] == 0).any()
            print(f"  H4.{col}: {dtype} | Contains Zero: {has_zero}")
        
        # 4. Run Strategy Logic (SMC Liquidity)
        print("\n[Strategy Processing]")
        strategy = SMCLiquidityRaidsStrategy()
        
        try:
            # Run prepare_data which merges context
            df_entry, df_context = strategy.prepare_data(df_m15.copy(), df_h4.copy())
            
            # 5. Inspect Context Indicators (H4)
            if df_context is not None and not df_context.empty:
                last_ctx = df_context.iloc[-1]
                print(f"\n[H4 Context - Last Bar]")
                print(f"  Time:       {last_ctx['time']}")
                print(f"  Close:      {last_ctx['close']:.5f}")
                print(f"  EMA 50:     {last_ctx.get('ema_50', 'N/A')}")
                print(f"  Slope:      {last_ctx.get('ema_slope', 'N/A')}")
                print(f"  Slope %:    {last_ctx.get('ema_slope_pct', 'N/A')}")
                print(f"  Bias:       {last_ctx.get('bias', 'N/A')}")
            
            # 6. Inspect Merged Entry DataFrame (M15 with ctx_* columns)
            last_entry = df_entry.iloc[-1]
            print(f"\n[M15 Entry (Merged) - Last Bar]")
            print(f"  Time:           {last_entry['time']}")
            
            # Check ALL ctx_* columns
            ctx_cols = [c for c in df_entry.columns if c.startswith('ctx_')]
            print(f"  Available ctx_* columns: {ctx_cols}")
            
            for col in ctx_cols:
                val = last_entry.get(col, 'MISSING')
                if isinstance(val, (int, float)) and not pd.isna(val):
                    print(f"  {col}: {val:.5f}")
                else:
                    print(f"  {col}: {val}")
            
            # 7. CHECK FOR ZERO VALUES (The User's Issue)
            print(f"\n[ZERO VALUE CHECK]")
            ctx_ema = last_entry.get('ctx_ema', 0)
            ctx_ema_50 = last_entry.get('ctx_ema_50', 0)
            ctx_slope = last_entry.get('ctx_ema_slope', 0)
            ctx_slope_pct = last_entry.get('ctx_ema_slope_pct', 0)
            
            issues = []
            if ctx_ema == 0 or ctx_ema_50 == 0:
                issues.append("ctx_ema/ctx_ema_50 is ZERO!")
            if ctx_slope == 0:
                issues.append("ctx_ema_slope is ZERO!")
            if ctx_slope_pct == 0:
                issues.append("ctx_ema_slope_pct is ZERO!")
                
            if issues:
                print(f"  ❌ ISSUES FOUND:")
                for issue in issues:
                    print(f"     - {issue}")
            else:
                print(f"  ✓ All indicator values are non-zero")
            
            # 8. Run Diagnostics (to mirror what UI does)
            print(f"\n[Diagnostics Path Test]")
            diag = strategy.diagnose_entry(df_entry, idx=-1)
            print(f"  Success: {diag.success}")
            print(f"  Stage:   {diag.stage}")
            print(f"  Message: {diag.message}")
            if diag.passed_conditions:
                print(f"  Passed Conditions:")
                for cond in diag.passed_conditions:
                    print(f"    {cond}")

        except Exception as e:
            print(f"ERROR calculating indicators: {e}")
            import traceback
            traceback.print_exc()

    mt5_service.shutdown()
    print()
    print("=" * 80)
    print("INVESTIGATION COMPLETE")
    print("=" * 80)

if __name__ == "__main__":
    run_investigation()
