
import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime
import time

def check_dxy():
    if not mt5.initialize():
        print(f"MT5 Init Failed: {mt5.last_error()}")
        return


    import sys
    import os
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
    import config

    target_symbol = config.DXY_SYMBOL
    print(f"Checking configured symbol: {target_symbol}...")
    
    # Check if symbol exists
    info = mt5.symbol_info(target_symbol)
    if info is None:
        print(f"❌ Symbol {target_symbol} NOT FOUND.")
        
        # Search for alternatives
        print("\nSearching for potential DXY symbols...")
        symbols = mt5.symbols_get()
        candidates = [s.name for s in symbols if "USD" in s.name and ("Y" in s.name or "X" in s.name) or "DXY" in s.name or "DX" in s.name]
        
        # Filter for likely candidates
        dxy_likes = [c for c in candidates if "DXY" in c or "DX" in c or "USDY" in c]
        print(f"Found {len(dxy_likes)} candidates: {dxy_likes[:20]}")
    else:
        print(f"✅ Symbol {target_symbol} FOUND.")
        print(f"  - Visible: {info.visible}")
        print(f"  - Path: {info.path}")
        
        if not info.visible:
            print(f"Attempting to select {target_symbol} in Market Watch...")
            if mt5.symbol_select(target_symbol, True):
                print("  - Selected successfully.")
            else:
                print(f"  - Failed to select: {mt5.last_error()}")

        # Try to fetch rates
        print("\nFetching last 10 M15 bars...")
        rates = mt5.copy_rates_from_pos(target_symbol, mt5.TIMEFRAME_M15, 0, 10)
        if rates is None:
            print(f"❌ Failed to fetch rates: {mt5.last_error()}")
        elif len(rates) == 0:
             print(f"⚠️ Rates fetched but empty.")
        else:
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            print(f"✅ Data fetched successfully:\n{df[['time', 'close', 'tick_volume']]}")

    mt5.shutdown()

if __name__ == "__main__":
    check_dxy()
