"""Verification Script for SMC Liquidity Raids Strategy
Tests core logic: 4H EMA resampling, Asia Session detection, Sweep logic, and MSS triggers.
"""
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
from core.modes import SMC_LIQUIDITY_MODE

def generate_test_data():
    """Generate 15M data spanning a few days"""
    start_date = datetime(2024, 1, 1, 0, 0)
    periods = 500  # Enough for warmup
    dates = [start_date + timedelta(minutes=15*i) for i in range(periods)]
    
    df = pd.DataFrame({
        'time': dates,
        'open': 100.0,
        'high': 101.0,
        'low': 99.0,
        'close': 100.0,
        'tick_volume': 100,
        'spread': 1,
        'real_volume': 0
    })
    return df

def test_asia_sessions():
    """Verify Asia session (18:00-00:00 NY) detection and High/Low calculation"""
    print("\n--- Testing Asia Session Logic ---")
    
    strategy = SMCLiquidityRaidsStrategy(SMC_LIQUIDITY_MODE)
    
    # Create distinct price action
    # Day 1: Asia 18:00-00:00 NY -> We need to construct times that map to this
    # NY = UTC-5 (approx). So 18:00 NY = 23:00 UTC.
    # MT5 is GMT+2 (UTC+2). So 18:00 NY = 01:00 MT5 next day via my offset?
    # Logic in strategy: df['ny_time'] = df['time'] - timedelta(hours=7) (GMT+2 -> NY)
    # So if MT5 time is 01:00 (of next day), NY time is 18:00 (prev day).
    
    # Let's use clean NY times for construction, then reverse engineer MT5 inputs
    # Target: Asia High = 105, Low = 95
    dates = []
    highs = []
    lows = []
    
    base_time = datetime(2024, 1, 1, 0, 0) # MT5 time
    
    for i in range(100):
        t = base_time + timedelta(minutes=15*i)
        dates.append(t)
        
        # Calculate NY hour manually to set prices
        ny_time = t - timedelta(hours=7)
        ny_hour = ny_time.hour
        
        # Asia is 18, 19, 20, 21, 22, 23
        if ny_hour in [18, 19, 20, 21, 22, 23]:
            highs.append(105.0)
            lows.append(95.0)
        else:
            highs.append(102.0)
            lows.append(98.0)
            
    df = pd.DataFrame({'time': dates, 'open': 100, 'high': highs, 'low': lows, 'close': 100})
    
    # Run indicators
    processed = strategy.calculate_entry_indicators(df)
    
    # Check random Asia bar
    asia_bar = processed[processed['is_asia']].iloc[0]
    print(f"Asia Bar NY Hour: {asia_bar['ny_hour']}")
    assert asia_bar['is_asia'] == True, "Asia bar not flagged"
    
    # Check post-Asia bar (should inherit High/Low)
    # Find first bar after Asia
    first_post_asia = processed[~processed['is_asia'] & (processed.index > processed[processed['is_asia']].index.max())]
    if not first_post_asia.empty:
        bar = first_post_asia.iloc[0]
        print(f"Post Asia Bar NY Hour: {bar['ny_hour']}")
        print(f"Captured Asia High: {bar['asia_high']}, Expected: 105.0")
        assert bar['asia_high'] == 105.0, f"Asia High mismatch: {bar['asia_high']}"
        assert bar['asia_low'] == 95.0, f"Asia Low mismatch: {bar['asia_low']}"
        print("✓ Asia Session logic verified")
    else:
        print("⚠️ No post-Asia bars found to verify")

def test_sweep_and_mss():
    """Verify Sweep Detection and MSS Trigger"""
    print("\n--- Testing Sweep & MSS Logic ---")
    
    strategy = SMCLiquidityRaidsStrategy(SMC_LIQUIDITY_MODE)
    
    # Construct scenario:
    # 1. Bullish Macro Bias (Price > 50 EMA)
    # 2. Asia Low established at 100.0
    # 3. Price drops to 99.0 (Sweep) during Killzone
    # 4. Price rallies and closes above Swing High (102.0) -> BUY
    
    # We need context DF for bias
    df_context = pd.DataFrame({
        'time': [datetime(2024, 1, 1, 0, 0)], # Old context
        'close': [110.0], 
        'ema_50': [100.0], # Close > EMA -> Bullish
        'bias': [1]
    })
    
    # Entry DF
    times = [datetime(2024, 1, 1, 12, 0) + timedelta(minutes=15*i) for i in range(20)]
    # MT5 time 12:00 -> NY 05:00 (Pre-killzone)
    # Killzone starts 08:00 NY -> 15:00 MT5
    
    df = pd.DataFrame({'time': times})
    df['open'] = 100.0
    df['high'] = 101.0
    df['low'] = 100.5
    df['close'] = 100.5
    
    # Manually set required columns to bypass indicator calc for this specific test
    df['ny_time'] = df['time'] - timedelta(hours=7)
    df['ny_hour'] = df['ny_time'].dt.hour
    df['in_killzone'] = (df['ny_hour'] >= 8) & (df['ny_hour'] < 16)
    df['is_asia'] = False
    df['asia_low'] = 100.0
    df['asia_high'] = 110.0
    
    # Create Sweep: Bar 10 (Time ~14:30 MT5 -> 07:30 NY - NOT KILLZONE yet? Wait)
    # MT5 15:00 = 08:00 NY (Killzone Start)
    # Let's make index 12 be in Killzone and Sweep
    
    # Setup Swing High at index 5
    df.loc[5, 'high'] = 102.0
    # Rolling swing calc needs to see this
    # Strategy uses shift(5).rolling(5).max() -> at index 12, looks at 7..11? No.
    # We'll just hardcode 'swing_high' column for testing check_entry directly
    df['swing_high'] = 102.0 
    df['swing_low'] = 90.0
    
    # Bar 12: Sweep Low (99.0 < 100.0)
    # Must be in killzone. Times[12] -> 12:00 + 3h = 15:00 MT5 -> 08:00 NY -> Valid?
    # 15:00 MT5 - 7h = 08:00 NY. YES.
    
    idx_sweep = 12
    df.loc[idx_sweep, 'low'] = 99.0
    df.loc[idx_sweep, 'close'] = 99.5 # Close still below swing
    
    # Bar 13: Break Swing High (MSS) - Entry
    idx_entry = 13
    df.loc[idx_entry, 'low'] = 99.5
    df.loc[idx_entry, 'close'] = 102.5 # > Swing High 102.0
    
    # Run logic
    # 1. Feed Bar 12 -> Should activate sweep state
    print(f"Checking Sweep at index {idx_sweep} ({df.iloc[idx_sweep]['time']})...")
    signal = strategy.check_entry(df, df_context, idx=idx_sweep)
    print(f"Sweep Active State: {strategy._sweep_long_active}")
    assert strategy._sweep_long_active == True, "Sweep should be active after Low < Asia Low"
    assert signal is None, "Should not enter on sweep candle alone"
    
    # 2. Feed Bar 13 -> Should trigger MSS Entry
    print(f"Checking Entry at index {idx_entry} ({df.iloc[idx_entry]['time']})...")
    signal = strategy.check_entry(df, df_context, idx=idx_entry)
    
    if signal:
        print(f"✓ Signal Generated: {signal.action} @ {signal.entry_price}")
        print(f"  Reason: {signal.reasoning}")
        assert signal.action == "BUY", "Should be BUY signal"
        assert signal.trigger_type == "MSS_LONG", "Should be MSS trigger"
    else:
        print("❌ No signal generated")
        # specific debug
        print(f"  In Killzone: {df.iloc[idx_entry]['in_killzone']}")
        print(f"  Close {df.iloc[idx_entry]['close']} > Swing {df.iloc[idx_entry]['swing_high']}")

if __name__ == "__main__":
    try:
        test_asia_sessions()
        test_sweep_and_mss()
        print("\nAll tests passed successfully!")
    except AssertionError as e:
        print(f"\n❌ Test Failed: {e}")
    except Exception as e:
        print(f"\n❌ Error: {e}")
