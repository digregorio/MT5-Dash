"""Trace exactly what blocks Nov-Dec trades in 1-year backtest"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import logging
logging.getLogger('services.backtest.engine').setLevel(logging.WARNING)
logging.getLogger('utils').setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format='%(message)s')

from datetime import datetime, timedelta
import MetaTrader5 as mt5
import pandas as pd
import numpy as np

def run():
    if not mt5.initialize():
        print(f"MT5 init failed")
        return

    from services.backtest.engine import BacktestEngine, calculate_warmup_days
    from services.strategy_factory import StrategyFactory
    from services.backtest.strategy_registry import get_strategy_config

    class MockService: pass
    engine = BacktestEngine(MockService(), MockService())

    symbol = "AUS200Cash"
    timeframe = mt5.TIMEFRAME_M15
    jan_start = datetime(2025, 1, 1)
    dec_end = datetime(2025, 12, 25)
    nov_target = datetime(2025, 12, 12, 20, 15)  # First trade time from 1-month test

    strategy = StrategyFactory.create_strategy("SMCLiquidityRaidsStrategy", mode_name="SMC Liquidity Raids (4H/M15)")
    strategy.reset()

    # Fetch entry data
    warmup_bars = strategy.warmup_bars
    warmup_days = calculate_warmup_days(timeframe, warmup_bars)
    warmup_start = jan_start - timedelta(days=warmup_days)
    df_entry = engine._get_historical_data(symbol, timeframe, warmup_start, dec_end, None)
    
    # Fetch FULL context data (as engine now does)
    context_start = datetime(2010, 1, 1)
    df_context = engine._get_historical_data(symbol, mt5.TIMEFRAME_H4, context_start, dec_end, None)
    
    # Calculate indicators
    df_entry = strategy.calculate_entry_indicators(df_entry)
    df_context = strategy.calculate_context_indicators(df_context)
    
    print(f"Entry data: {len(df_entry)} bars")
    print(f"Context data: {len(df_context)} bars")
    
    # Find the target bar
    df_entry['time'] = pd.to_datetime(df_entry['time'])
    target_idx = df_entry[df_entry['time'] >= nov_target].index.min()
    target_pos = df_entry.index.get_loc(target_idx)
    
    print(f"\n=== CHECKING BAR AT {nov_target} (idx={target_pos}) ===")
    
    bar = df_entry.iloc[target_pos]
    ts = pd.to_datetime(bar['time'])
    
    # Get context bar
    ctx_before = df_context[df_context['time'] < ts]
    ctx_bar = ctx_before.iloc[-1]
    
    print(f"\n4H Context Bar ({ctx_bar['time']}):")
    print(f"  EMA-50: {ctx_bar['ema_50']:.2f}")
    print(f"  Close: {ctx_bar['close']:.2f}")
    print(f"  Bias: {ctx_bar['bias']}")
    print(f"  Trend Strength: {ctx_bar['trend_strength']}")
    print(f"  ChoCH Signal: {ctx_bar['choch_signal']}")
    
    print(f"\nM15 Entry Bar ({bar['time']}):")
    print(f"  Asia High: {bar.get('asia_high', 'N/A')}")
    print(f"  Asia Low: {bar.get('asia_low', 'N/A')}")
    print(f"  In Killzone: {bar.get('in_killzone', 'N/A')}")
    print(f"  Is Asia: {bar.get('is_asia', 'N/A')}")
    print(f"  Low: {bar['low']:.2f}")
    print(f"  High: {bar['high']:.2f}")
    
    # Check sweep conditions
    asia_low = bar.get('asia_low', np.nan)
    asia_high = bar.get('asia_high', np.nan)
    sweep_long = (ctx_bar['bias'] == 1) and (not bar.get('is_asia', True)) and (bar['low'] < asia_low)
    sweep_short = (ctx_bar['bias'] == -1) and (not bar.get('is_asia', True)) and (bar['high'] > asia_high)
    
    print(f"\nSweep Analysis:")
    print(f"  Bias for LONG (need 1): {ctx_bar['bias']}")
    asia_low_str = f"{asia_low:.2f}" if pd.notna(asia_low) else "NaN"
    print(f"  Low < Asia Low ({bar['low']:.2f} < {asia_low_str}): {bar['low'] < asia_low if pd.notna(asia_low) else 'N/A'}")
    print(f"  Sweep Long: {sweep_long}")
    print(f"  Sweep Short: {sweep_short}")
    
    # Run through bars to warm up strategy state (simulate 1-year backtest path)
    print(f"\n=== SIMULATING 1-YEAR STATE WARMUP ===")
    for i in range(warmup_bars, target_pos):
        # Call check_entry to update strategy state
        _ = strategy.check_entry(df_entry=df_entry, df_context=df_context, symbol=symbol, idx=i)
    
    print(f"Strategy state after warmup to {nov_target}:")
    print(f"  _swing_trend: {strategy._swing_trend}")
    print(f"  _daily_trade_count: {strategy._daily_trade_count}")
    print(f"  _last_choch_time: {strategy._last_choch_time}")
    print(f"  _sweep_long_active: {strategy._sweep_long_active}")
    print(f"  _sweep_short_active: {strategy._sweep_short_active}")
    
    # Now try check_entry at target
    signal = strategy.check_entry(df_entry=df_entry, df_context=df_context, symbol=symbol, idx=target_pos)
    print(f"\nSignal at target: {signal}")
    
    mt5.shutdown()

if __name__ == "__main__":
    run()
