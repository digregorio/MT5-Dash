
import pandas as pd
import numpy as np
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import MetaTrader5 as mt5

def calculate_smma(series, period):
    return series.ewm(alpha=1/period, adjust=False).mean()

def calculate_lwma(series, period):
    weights = np.arange(1, period + 1)
    return series.rolling(period).apply(lambda x: np.dot(x, weights) / weights.sum(), raw=True)

def test_ma_types():
    print("Initializing MT5...")
    if not mt5.initialize(): return

    symbol = "EURUSD"
    tf = mt5.TIMEFRAME_H1
    period = 50
    target = 1.17692
    
    # Fetch data
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, 1000)
    if rates is None: return
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    close = df['close']
    
    # Calculate variants
    ma_types = {
        'SMA': close.rolling(period).mean(),
        'EMA': close.ewm(span=period, adjust=False).mean(),
        'SMMA': calculate_smma(close, period), # Smoothed is EWM with alpha=1/N
        'LWMA': calculate_lwma(close, period)
    }
    
    print(f"\n🔍 Searching for MA 50 = {target} in last 5 bars...\n")
    
    match_found = False
    
    for name, series in ma_types.items():
        for i in range(1, 6):
            idx = -i
            val = series.iloc[idx]
            time = df['time'].iloc[idx]
            
            diff = abs(val - target)
            match_marker = "✅ MATCH!" if diff < 0.00003 else "" # Tolerance 0.3 pips
            
            print(f"{name} @ {time} (idx {idx}): {val:.5f} {match_marker}")
            
            if match_marker: match_found = True
            
    mt5.shutdown()

if __name__ == "__main__":
    test_ma_types()
