"""Deep diagnostic to trace exactly why Nov-Dec trades are blocked"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import logging
# Reduce noise
logging.getLogger('services.backtest.engine').setLevel(logging.WARNING)
logging.getLogger('utils.symbol_validator').setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)

from datetime import datetime, timedelta
import MetaTrader5 as mt5
import pandas as pd

def run_diagnostic():
    print("=" * 60)
    print("DEEP TRACE: WHY NOV-DEC TRADES BLOCKED IN YEAR BACKTEST")
    print("=" * 60)
    
    from services.backtest.engine import BacktestEngine, calculate_warmup_days
    from services.strategy_factory import StrategyFactory
    from services.backtest.strategy_registry import get_strategy_config
    
    class MockService:
        pass
    
    engine = BacktestEngine(MockService(), MockService())
    
    # Set up 1-year scenario
    jan_start = datetime(2025, 1, 1)
    dec_end = datetime(2025, 12, 25)
    nov_start = datetime(2025, 11, 25)
    
    symbol = "AUS200Cash"
    timeframe = mt5.TIMEFRAME_M15
    
    # Create strategy
    strategy = StrategyFactory.create_strategy(
        "SMCLiquidityRaidsStrategy",
        mode_name="SMC Liquidity Raids (4H/M15)"
    )
    strategy.reset()  # Ensure clean state
    
    # Fetch data exactly as engine does
    warmup_bars = strategy.warmup_bars
    warmup_days = calculate_warmup_days(timeframe, warmup_bars)
    warmup_start = jan_start - timedelta(days=warmup_days)
    
    print(f"\nData Setup:")
    print(f"  User Period: {jan_start} - {dec_end}")
    print(f"  Warmup Start: {warmup_start}")
    print(f"  Warmup Bars: {warmup_bars}")
    
    # Get entry data
    df_entry = engine._get_historical_data(symbol, timeframe, warmup_start, dec_end, None)
    print(f"  Entry bars: {len(df_entry)}")
    
    # Get context data (4H)
    strategy_config = get_strategy_config(strategy)
    context_tf = strategy.config.context_timeframe
    context_start = jan_start - strategy_config.context_lookback
    df_context = engine._get_historical_data(symbol, context_tf, context_start, dec_end, None)
    print(f"  Context bars: {len(df_context)}")
    
    # Calculate indicators
    df_entry = strategy.calculate_entry_indicators(df_entry)
    df_context = strategy.calculate_context_indicators(df_context)
    
    # Find Nov 25 bar index
    df_entry['time'] = pd.to_datetime(df_entry['time'])
    nov_idx = df_entry[df_entry['time'] >= nov_start].index.min()
    nov_pos = df_entry.index.get_loc(nov_idx)
    
    print(f"\nNov 25 Analysis:")
    print(f"  First Nov 25 bar at index position: {nov_pos}")
    print(f"  Warmup bars required: {warmup_bars}")
    print(f"  Nov bar passes warmup check: {nov_pos >= warmup_bars}")
    
    # Sample a few bars around Nov 25 to analyze
    print(f"\n--- Checking bars around Nov 25 ---")
    
    # Check 5 bars starting from Nov 25
    for offset in range(0, 200, 40):  # Check every 40 bars (~10 hours)
        idx = nov_pos + offset
        if idx >= len(df_entry):
            break
            
        bar = df_entry.iloc[idx]
        ts = pd.to_datetime(bar['time'])
        
        # Find context bar
        ctx_before = df_context[df_context['time'] < ts]
        if ctx_before.empty:
            print(f"  [{idx}] {ts}: No context bar")
            continue
        
        ctx_bar = ctx_before.iloc[-1]
        
        # Show key state
        macro_bias = ctx_bar['bias']
        trend_strength = ctx_bar.get('trend_strength', 1)
        choch_signal = ctx_bar.get('choch_signal', 0)
        choch_time = ctx_bar.get('choch_time', None)
        
        asia_high = bar.get('asia_high')
        asia_low = bar.get('asia_low')
        in_killzone = bar.get('in_killzone', False)
        is_asia = bar.get('is_asia', False)
        
        print(f"\n  [{idx}] {ts}")
        print(f"       Context: bias={macro_bias}, trend_strength={trend_strength}, choch_signal={choch_signal}")
        print(f"       Session: in_killzone={in_killzone}, is_asia={is_asia}")
        asia_h = f"{asia_high:.2f}" if pd.notna(asia_high) else "NaN"
        asia_l = f"{asia_low:.2f}" if pd.notna(asia_low) else "NaN"
        print(f"       Asia: H={asia_h}, L={asia_l}")
        
        # Check sweep conditions
        sweep_long = (macro_bias == 1) and (not is_asia) and (bar['low'] < asia_low if pd.notna(asia_low) else False)
        sweep_short = (macro_bias == -1) and (not is_asia) and (bar['high'] > asia_high if pd.notna(asia_high) else False)
        print(f"       Sweep: long={sweep_long}, short={sweep_short}")
        
        # Try check_entry
        signal = strategy.check_entry(df_entry=df_entry, df_context=df_context, symbol=symbol, idx=idx)
        if signal:
            print(f"       ✅ SIGNAL: {signal.action} @ {signal.entry_price:.2f}")
        else:
            print(f"       ❌ No signal")
            
            # Diagnose why
            if trend_strength == 0:
                print(f"       BLOCKED BY: Trend strength filter")
            if not in_killzone:
                print(f"       BLOCKED BY: Not in killzone")

if __name__ == "__main__":
    if not mt5.initialize():
        print(f"MT5 init failed: {mt5.last_error()}")
        sys.exit(1)
    try:
        run_diagnostic()
    finally:
        mt5.shutdown()
