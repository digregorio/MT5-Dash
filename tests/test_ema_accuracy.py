
import pandas as pd
import numpy as np
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import MetaTrader5 as mt5

def manual_ema(series, span):
    """
    Calculate EMA manually using the recursive formula:
    EMA_t = Price_t * k + EMA_{t-1} * (1 - k)
    where k = 2 / (span + 1)
    """
    values = series.values
    n = len(values)
    if n == 0:
        return []
    
    alpha = 2 / (span + 1)
    emas = np.zeros(n)
    
    # Initialization: Pandas adjust=False sets EMA[0] = Price[0]
    emas[0] = values[0]
    
    for i in range(1, n):
        emas[i] = (values[i] * alpha) + (emas[i-1] * (1 - alpha))
        
    return emas

def test_ema_calculation():
    print("Initializing MT5...")
    if not mt5.initialize():
        print("MT5 Init Failed")
        return

    symbol = "EURUSD"
    tf = mt5.TIMEFRAME_H1
    span = 50
    
    print(f"Fetching 1000 bars for {symbol} H1...")
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, 1000)
    if rates is None:
        print("Failed to fetch data")
        mt5.shutdown()
        return

    df = pd.DataFrame(rates)
    prices = df['close']
    
    # 1. System Calculation (Pandas)
    # Using adjust=False is key for standard EMA
    ema_pandas = prices.ewm(span=span, adjust=False).mean()
    
    # 2. Reference Calculation (Manual Iterative)
    ema_manual = manual_ema(prices, span)
    
    # 3. Compare
    diff = np.abs(ema_pandas.values - ema_manual)
    max_diff = diff.max()
    
    print(f"\nCorrection Check (Span={span}):")
    print(f"Sample Pandas [-1]: {ema_pandas.iloc[-1]:.5f}")
    print(f"Sample Manual [-1]: {ema_manual[-1]:.5f}")
    print(f"Max Difference: {max_diff:.10f}")
    
    if max_diff < 1e-9:
        print("✅ EMA Calculation VALID (Matches Standard Formula)")
    else:
        print("❌ EMA Calculation MISMATCH")
        
    mt5.shutdown()

if __name__ == "__main__":
    test_ema_calculation()
