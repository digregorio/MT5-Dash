"""
Script to probe MT5 API capabilities and limits.
1. Checks for availability of built-in indicator functions.
2. Determines the maximum historical data typically available for H4 timeframe.
"""
import sys
import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime

def run_probe():
    if not mt5.initialize():
        print(f"MT5 initialization failed: {mt5.last_error()}")
        return

    print("="*60)
    print("MT5 API CAPABILITY PROBE")
    print("="*60)

    # Question 1: Does MT5 provide EMA data directly?
    print("\n[1] Check for Native Indicator Access")
    # List all functions in mt5 module
    mt5_attrs = dir(mt5)
    indicator_related = [attr for attr in mt5_attrs if 'ma' in attr.lower() or 'indicator' in attr.lower() or 'ima' in attr.lower()]
    
    print(f"Functions potentially related to indicators/MA: {indicator_related}")
    
    # Check rates content
    print("\nChecking content of copy_rates_from_pos for fields...")
    symbol = "AUS200Cash"
    # Ensure symbol is selected
    if not mt5.symbol_select(symbol, True):
        # Fallback to EURUSD if custom symbol fails
        print(f"Failed to select {symbol}, trying EURUSD")
        symbol = "EURUSD"
        mt5.symbol_select(symbol, True)
        
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, 1)
    if rates is not None and len(rates) > 0:
         print(f"Fields available in rates structure: {rates.dtype.names}")
         if 'ema' in rates.dtype.names or 'ma' in rates.dtype.names:
             print(">> SUCCESS: Found indicator data in rates!")
         else:
             print(">> RESULT: No indicator data in standard rates (only OHLCV).")
    else:
        print("Failed to get rates.")

    # Question 2: How many H4 candles are provided?
    print("\n[2] Probing H4 History Limits")
    
    # Check Terminal Info first
    term_info = mt5.terminal_info()
    max_bars_config = 0
    if term_info:
        max_bars_config = term_info.maxbars
        print(f"Terminal Config 'max_bars': {max_bars_config}")
    
    # Try different sizes if the huge one fails
    test_sizes = [max_bars_config, 100_000, 50_000, 10_000]
    
    rates = None
    for size in test_sizes:
        if size <= 0: continue
        print(f"Attempting to fetch {size} bars...")
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, size)
        if rates is not None:
             print(f">> SUCCESS fetching {size} bars request.")
             break
        else:
             print(f"Failed to fetch {size} bars.")
    
    if rates is None:
        print("Could not fetch any significant H4 history.")
    else:
        count = len(rates)
        print(f"Received: {count} bars")
        
        if count > 0:
            first_bar = rates[0]
            last_bar = rates[-1]
            first_date = datetime.fromtimestamp(first_bar['time'])
            last_date = datetime.fromtimestamp(last_bar['time'])
            
            print(f"Oldest Bar: {first_date}")
            print(f"Newest Bar: {last_date}")
            duration = last_date - first_date
            print(f"Total Duration: {duration.days} days ({duration.days / 365:.1f} years)")
            
    mt5.shutdown()

if __name__ == "__main__":
    run_probe()
