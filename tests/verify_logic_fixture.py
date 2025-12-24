"""
Forensic Verification: The 'Must Trade' Fixture Test
Bypasses Fake Data Generator. Uses Hardcoded Data to prove Strategy Logic.
"""
import sys
import os
import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta

# Path Setup
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Mock Logger
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger("ForensicTest")

from services.smart_money_automation.strategy_ivr import IVRStrategy

def create_perfect_h4_context():
    """Create H4 data that GUARANTEES:
    1. Bullish Trend (Trend=1)
    2. Discount Zone (Price < Equilibrium)
    """
    # 5 H4 candles.
    # We want a trend.
    # Close price determines trend in our logic? 
    # Logic: "If High > Prev Swing High -> Bullish"
    # REQUIREMENT: We need > 20 bars for rolling window to start (min_periods=20)
    
    num_bars = 40
    dates = [datetime(2025, 12, 23, 8) + timedelta(hours=4*i) for i in range(num_bars)]
    
    # Prices: 
    # Bars 0-30: Ranging around 1900
    # Bars 30-40: Rising swing highs to establish Uptrend
    
    closes = [1900.0] * num_bars
    highs = [1950.0] * num_bars
    lows = [1850.0] * num_bars
    
    for i in range(30, num_bars):
         highs[i] = 2000.0 + (i-30)*10 # Rising highs
         closes[i] = 1950.0 + (i-30)*10
    
    df = pd.DataFrame({
        'time': dates,
        'open': [1900.0] * num_bars,
        'high': highs,
        'low': lows,
        'close': closes,
        'tick_volume': [1000] * num_bars
    })
    
    # Manual Logic Injection (Mocking the indicator calculation result)
    # The Strategy class normally calculates this.
    # Let's run the actual calculation to be safe, OR mock the columns.
    # Better to run the actual calc to verify IT works.
    return df

def create_perfect_m15_trigger(base_time):
    """Create M15 data that GUARANTEES:
    1. RSI Cross Up 30 (25 -> 35)
    2. Close > EMA
    3. Structure Break
    """
    # We need enough bars for RSI (14) and EMA (50) warmup?
    # Strategy warns if idx < 50. So we need 60 bars.
    
    dates = [base_time + timedelta(minutes=15*i) for i in range(60)]
    
    prices = [2000.0] * 60 # Flat base
    
    # ENGINEERED DIP (Bars 45-55)
    # Drop price significantly to tank RSI
    for i in range(45, 55):
        prices[i] = 1900.0 - (i-45)*10 # Drop to 1800
        
    # CRITICAL: Ensure pre-rally highs are LOW so 1950 breaks them
    # Bars 50-55 are now 1850 -> 1800
    # Rolling Max (window=5) at idx 56 (looking at 52-56) will be ~1850
    
    # ENGINEERED RALLY (Bars 55-59)
    # Sharp recovery to triggers Buy
    # CONSTRAINT 1: Close > EMA (EMA is approx 1940)
    # CONSTRAINT 2: Close < Equilibrium (1970)
    # TARGET: 1950 - 1960
    
    prices[55] = 1750.0 # Bottom (Force RSI < 30. Prev 1800 gave 30.8)
    prices[56] = 1800.0 
    prices[57] = 1950.0 # Breakout! (1950 > 1850 PrevHigh)
    prices[58] = 1960.0
    prices[59] = 1965.0
    
    df = pd.DataFrame({
        'time': dates,
        'open': prices,
        'high': [p + 5 for p in prices],
        'low': [p - 5 for p in prices],
        'close': prices,
        'tick_volume': [1000] * 60
    })
    
    return df

def run_test():
    logger.info("--- START FORENSIC FIXTURE TEST ---")
    
    # 1. Initialize Strategy
    strategy = IVRStrategy(
        swing_length=20,
        rsi_length=14,
        ema_length=50
    )
    
    # 2. Prepare Data
    logger.info("Creating Fixture Data...")
    df_h4_raw = create_perfect_h4_context()
    base_time = df_h4_raw.iloc[-1]['time'] # Align M15 after H4
    df_m15_raw = create_perfect_m15_trigger(base_time)
    
    # 3. Calculate Indicators (Using ACTUAL strategy logic)
    # This verifies Step 3 (Indicator Pipeline)
    logger.info("Calculating Indicators...")
    df_h4_calc = strategy.calculate_h4_indicators(df_h4_raw)
    df_m15_calc = strategy.calculate_m15_indicators(df_m15_raw)
    
    # Inspect H4 Context
    last_h4 = df_h4_calc.iloc[-1]
    logger.info(f"H4 Trend Last Bar: {last_h4['trend']}")
    logger.info(f"H4 Struct High: {last_h4['struct_high']}")
    logger.info(f"H4 Equilibrium: {last_h4['equilibrium']}")
    
    # Inspect M15 Triggers (at the rally point)
    idx_trigger = 57
    bar_m15 = df_m15_calc.iloc[idx_trigger]
    prev_m15 = df_m15_calc.iloc[idx_trigger-1]
    
    logger.info(f"M15 Bar {idx_trigger}: Close={bar_m15['close']}, EMA={bar_m15['ema']:.2f}")
    logger.info(f"M15 RSI: {prev_m15['rsi']:.2f} -> {bar_m15['rsi']:.2f}")
    logger.info(f"M15 Struct: Close={bar_m15['close']} > PrevHigh={df_m15_calc.iloc[idx_trigger-1]['local_high']}?")
    
    # 4. Check Entry (Using ACTUAL strategy logic)
    logger.info("Checking Entry...")
    
    # Manually check the trigger bar
    signal = strategy.check_entry(
        df_m15=df_m15_calc,
        df_h4=df_h4_calc,
        symbol="TEST_FIX",
        idx=idx_trigger
    )
    
    if signal:
        logger.info(f"SUCCESS: Signal Generated! {signal.action} @ {signal.entry_price}")
        return True
    else:
        logger.error("FAILURE: No Signal Generated on Perfect Data.")
        
        # DEBUG: Trace why
        # Re-plicate check_entry logic manually here to see what failed
        row = df_m15_calc.iloc[idx_trigger]
        # Check H4 candidates
        ts = row['time']
        h4_cands = df_h4_calc[df_h4_calc['time'] < ts]
        if h4_cands.empty: logger.error("  -> Logic Fail: No H4 candidates found")
        else:
            h4 = h4_cands.iloc[-1]
            logger.info(f"  -> Match H4: {h4['time']} Trend={h4['trend']}")
            
            # Check Bias
            is_disc = row['close'] < h4['equilibrium']
            logger.info(f"  -> Discount Check: Close {row['close']} < Equil {h4['equilibrium']}? {is_disc}")
            
        return False

if __name__ == "__main__":
    run_test()
