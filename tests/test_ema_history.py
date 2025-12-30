
import pandas as pd
import sys
import os

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import MetaTrader5 as mt5

def test_history_convergence():
    if not mt5.initialize(): return
    
    symbol = "EURUSD"
    target = 1.17692
    
    # 1. Check H4 Timeframe
    print("\n🔍 Checking H4 EMA 50...")
    rates_h4 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, 1000)
    if rates_h4 is not None:
        df_h4 = pd.DataFrame(rates_h4)
        ema_h4 = df_h4['close'].ewm(span=50, adjust=False).mean().iloc[-1]
        print(f"H4 EMA: {ema_h4:.5f} (Diff: {abs(ema_h4-target):.5f})")
        
    # 2. Check H1 with Limited History
    print("\n🔍 Checking H1 EMA 50 with Limited History...")
    rates_h1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, 1000)
    if rates_h1 is None: return
    
    df_h1_full = pd.DataFrame(rates_h1)
    
    # Test history lengths from 50 to 500
    lengths = [55, 60, 70, 80, 100, 150, 200, 250, 300, 500]
    
    for length in lengths:
        # Slice only the last 'length' bars
        # Simulates opening a chart with limited pre-load
        if length > len(df_h1_full): continue
        
        subset = df_h1_full.iloc[-length:].copy()
        
        # Recalculate EMA on this subset
        # Note: adjust=False uses Price[0] of the subset as seed
        ema = subset['close'].ewm(span=50, adjust=False).mean().iloc[-1]
        
        diff = abs(ema - target)
        marker = "⭐ CLOSE!" if diff < 0.0001 else ""
        match = "✅ MATCH!" if diff < 0.00003 else ""
        
        print(f"History {length}: EMA {ema:.5f} (Diff: {diff:.5f}) {marker}{match}")
        
    mt5.shutdown()

if __name__ == "__main__":
    test_history_convergence()
