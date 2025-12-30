
import pandas as pd
import numpy as np
import sys
import os

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import MetaTrader5 as mt5

def test_bid_ask_variants():
    print("Initializing MT5...")
    if not mt5.initialize(): return

    symbol = "EURUSD"
    tf = mt5.TIMEFRAME_H1
    span = 50
    target = 1.17692
    
    # Fetch data (includes spread)
    print("Fetching rates with spread...")
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, 1000)
    if rates is None: return
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    # 1. Standard Close (Usually Bid)
    bid = df['close']
    
    # 2. Ask (Approximate: Bid + Spread)
    # Note: MT5 spread is integer points. EURUSD point=0.00001
    info = mt5.symbol_info(symbol)
    point = info.point if info else 0.00001
    
    df['ask'] = df['close'] + (df['spread'] * point)
    
    # 3. Mid Price
    df['mid'] = (df['close'] + df['ask']) / 2
    
    print(f"\nSymbol Point: {point:.5f}")
    
    variants = {
        'BID (Standard)': bid,
        'ASK': df['ask'],
        'MID': df['mid']
    }
    
    print(f"\n🔍 Searching for EMA 50 = {target}...\n")
    
    for name, series in variants.items():
        ema = series.ewm(span=span, adjust=False).mean()
        
        # Check last 3 bars
        for i in range(1, 4):
            idx = -i
            val = ema.iloc[idx]
            time = df['time'].iloc[idx]
            diff = abs(val - target)
            
            # Simple visual check
            match = "✅ MATCH!" if diff < 0.00003 else ""
            print(f"EMA({name}) @ {time}: {val:.5f} (Diff: {diff:.5f}) {match}")
            
    mt5.shutdown()

if __name__ == "__main__":
    test_bid_ask_variants()
