"""
Benchmark script to measure complexity of full context data processing.
Measures:
1. Time to fetch full H4 history from MT5
2. Time to calculate indicators (EMA, bias, trend strength)
3. Memory usage of full dataset
"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import time
import tracemalloc
import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime

def run_benchmark():
    if not mt5.initialize():
        print(f"MT5 init failed: {mt5.last_error()}")
        return
    
    print("=" * 60)
    print("BENCHMARK: Full Context Data Processing")
    print("=" * 60)
    
    symbol = "AUS200Cash"
    
    # 1. FETCH TIME
    print("\n[1] FETCH TIME (Full H4 History)")
    start_fetch = time.time()
    
    # Request maximum available (50k works, 100k may fail)
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, 50_000)
    
    fetch_time = time.time() - start_fetch
    
    if rates is None:
        print("Failed to fetch data")
        mt5.shutdown()
        return
    
    df = pd.DataFrame(rates)
    bar_count = len(df)
    
    print(f"  Bars fetched: {bar_count}")
    print(f"  Fetch time: {fetch_time:.2f} seconds")
    print(f"  Date range: {datetime.fromtimestamp(df['time'].iloc[0])} -> {datetime.fromtimestamp(df['time'].iloc[-1])}")
    
    # 2. MEMORY USAGE
    print("\n[2] MEMORY USAGE")
    tracemalloc.start()
    
    df_copy = df.copy()
    df_copy['time'] = pd.to_datetime(df_copy['time'], unit='s')
    
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    
    print(f"  DataFrame memory: {df.memory_usage(deep=True).sum() / 1024:.1f} KB")
    print(f"  Peak allocation: {peak / 1024:.1f} KB")
    
    # 3. INDICATOR CALCULATION TIME
    print("\n[3] INDICATOR CALCULATION TIME")
    
    from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
    
    strategy = SMCLiquidityRaidsStrategy()
    
    # Prepare df
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    start_calc = time.time()
    df_with_indicators = strategy.calculate_context_indicators(df)
    calc_time = time.time() - start_calc
    
    print(f"  Calculation time: {calc_time:.2f} seconds")
    print(f"  Indicators added: {[col for col in df_with_indicators.columns if col not in df.columns]}")
    
    # 4. SUMMARY
    total_time = fetch_time + calc_time
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"  Total processing time: {total_time:.2f} seconds")
    print(f"  Memory footprint: ~{df.memory_usage(deep=True).sum() / 1024:.0f} KB")
    
    if total_time < 3:
        print("\n  RECOMMENDATION: Calculate on-demand (fast enough)")
    elif total_time < 10:
        print("\n  RECOMMENDATION: Consider caching for better UX")
    else:
        print("\n  RECOMMENDATION: Pre-cache strongly recommended")
    
    mt5.shutdown()

if __name__ == "__main__":
    run_benchmark()
