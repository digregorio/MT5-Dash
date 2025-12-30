
import pandas as pd
import numpy as np
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import MetaTrader5 as mt5

def test_ema_variants():
    print("Initializing MT5...")
    if not mt5.initialize(): return

    symbol = "EURUSD"
    tf = mt5.TIMEFRAME_H1
    span = 50
    target = 1.17692  # The user's value
    
    # 1. Fetch 1000 bars
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, 1000)
    if rates is None: return
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    # 2. Prepare Price Variants
    df['median'] = (df['high'] + df['low']) / 2
    df['typical'] = (df['high'] + df['low'] + df['close']) / 3
    df['weighted'] = (df['high'] + df['low'] + df['close'] * 2) / 4
    
    sources = ['open', 'high', 'low', 'close', 'median', 'typical', 'weighted']
    
    print(f"\n🔍 Searching for EMA 50 = {target} in last 3 bars...\n")
    
    match_found = False
    
    for src in sources:
        ema = df[src].ewm(span=span, adjust=False).mean()
        
        # Check last 3 bars (Current, Last Closed, Prev Closed)
        for i in range(1, 4):
            idx = -i
            val = ema.iloc[idx]
            time = df['time'].iloc[idx]
            
            diff = abs(val - target)
            match_marker = "✅ MATCH!" if diff < 0.00005 else ""
            
            print(f"EMA({src.upper()}) @ {time} (idx {idx}): {val:.5f} {match_marker}")
            
            if match_marker:
                match_found = True
                
    if not match_found:
        print("\n❌ No exact match found. Possible reasons:")
        print("1. Broker Data Difference (Price feed deviations)")
        print("2. 'Applied Price' is exotic (e.g. Previous Indicator's Data)")
        print("3. User's reading might be slightly delayed/different bar")
        
    mt5.shutdown()

if __name__ == "__main__":
    test_ema_variants()
