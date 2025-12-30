
import pandas as pd
import numpy as np
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import MetaTrader5 as mt5

def manual_ema(series, span):
    values = series.values
    n = len(values)
    if n == 0: return []
    alpha = 2 / (span + 1)
    emas = np.zeros(n)
    emas[0] = values[0]
    for i in range(1, n):
        emas[i] = (values[i] * alpha) + (emas[i-1] * (1 - alpha))
    return emas

def test_ema_convergence():
    print("Initializing MT5...")
    if not mt5.initialize():
        print("MT5 Init Failed")
        return

    symbol = "EURUSD"
    tf = mt5.TIMEFRAME_H1
    span = 50
    
    # Fetch different amounts of history to test convergence
    counts = [1000, 5000, 10000]
    
    for count in counts:
        rates = mt5.copy_rates_from_pos(symbol, tf, 0, count)
        if rates is None: continue
        
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        prices = df['close']
        
        # Calculate
        ema = prices.ewm(span=span, adjust=False).mean()
        
        last_time = df['time'].iloc[-1]
        last_ema = ema.iloc[-1]
        prev_time = df['time'].iloc[-2]
        prev_ema = ema.iloc[-2]
        
        print(f"\n--- History: {count} bars ---")
        print(f"Last Bar Time: {last_time}")
        print(f"Last Bar EMA:  {last_ema:.5f}")
        print(f"Prev Bar Time: {prev_time}")
        print(f"Prev Bar EMA:  {prev_ema:.5f}")
        
    mt5.shutdown()

if __name__ == "__main__":
    test_ema_convergence()
