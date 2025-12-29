
import pandas as pd
import numpy as np
from datetime import datetime
from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy

def create_mock_data(last_close, last_high, last_low, bb_upper, bb_lower):
    # Create 100 bars of "flat" data to establish baseline
    dates = pd.date_range(end=datetime.now(), periods=101, freq='1h')
    df = pd.DataFrame({
        'time': dates,
        'open': 100.0,
        'high': 100.5,
        'low': 99.5,
        'close': 100.0,
        'tick_volume': 1000,
        'spread': 1,
        'real_volume': 1000
    })
    
    # Modify last bar to match our "event"
    idx = len(df) - 1
    df.loc[idx, 'close'] = last_close
    df.loc[idx, 'high'] = last_high
    df.loc[idx, 'low'] = last_low
    
    return df

def run_forensic_simulation():
    print("=== FORENSIC ANALYSIS: LIVE BAR EXECUTION ===\n")
    
    # Scenario: Price spikes UP above BB Upper (102.0) then retraces to 101.0
    # BB Upper is roughly 101.0 (mean 100 + 2*std 0.5) - simplified for demo
    
    print("--- Volatility Breakout Strategy ---")
    vb_strategy = VolatilityBreakoutStrategy()
    
    # 1. LIVE BAR SIMULATION (23:45)
    # Price is 103.0 (strong breakout above BB)
    # The bar is NOT closed yet, but RealtimeScanner sends it as the last row
    print("\n[Time: 23:45] Market creates a wick. Current Price: 103.0 (Above BB)")
    df_live = create_mock_data(last_close=103.0, last_high=103.0, last_low=99.5, bb_upper=102.0, bb_lower=98.0)
    
    # We cheat slightly to force BB values for clarity, as strategy recalcs them
    # But since we have 100 bars of 100.0, BB will be tight around 100.0
    # So 103.0 will definitely break it.
    
    df_live, _ = vb_strategy.prepare_data(df_live)
    signal_live = vb_strategy.check_entry(df_live, idx=-1)
    
    if signal_live:
        print(">>> ALERT TRIGGERED: Volatility Breakout BUY @ 103.0")
        print(f"    Reason: {signal_live.reasoning}")
    else:
        print(">>> No Signal")

    # 2. CLOSED BAR SIMULATION (00:00)
    # Price reversed and closed at 100.5 (Inside BB)
    # The "Breakout" was a fake-out (wick)
    print("\n[Time: 00:00] Candle Closes. Closing Price: 100.5 (Inside BB)")
    df_closed = create_mock_data(last_close=100.5, last_high=103.0, last_low=99.5, bb_upper=102.0, bb_lower=98.0)
    
    df_closed, _ = vb_strategy.prepare_data(df_closed)
    signal_closed = vb_strategy.check_entry(df_closed, idx=-1)
    
    if signal_closed:
        print(">>> SIGNAL CONFIRMED on Close")
    else:
        print(">>> NO SIGNAL on Close (Signal Repainted/Disappeared)")
        print("    Result: User is stuck in a trade at 103.0, price is now 100.5.")
    
    
    print("\n\n--- Mean Reversion Strategy ---")
    mr_strategy = MeanReversionStrategy()
    
    # Scenario: Price spikes DOWN below BB Lower (98.0) to 97.0
    
    # 1. LIVE BAR SIMULATION (23:45)
    # Price is 97.0 (Panic sell)
    print("\n[Time: 23:45] Market crashes. Current Price: 97.0 (Below BB)")
    df_live_mr = create_mock_data(last_close=97.0, last_high=100.5, last_low=97.0, bb_upper=102.0, bb_lower=98.0)
    
    # Force ADX low (regime filter) by creating chop in previous bars (already done by flat 100.0)
    # Flat data -> ADX 0. Perfect for Mean Reversion.
    
    df_live_mr, _ = mr_strategy.prepare_data(df_live_mr)
    # Force ADX < 25 if calculation is weird on mock data
    df_live_mr['adx'] = 10.0 
    
    signal_live_mr = mr_strategy.check_entry(df_live_mr, idx=-1)
    
    if signal_live_mr:
        print(">>> ALERT TRIGGERED: Mean Reversion BUY @ 97.0")
        print(f"    Reason: {signal_live_mr.reasoning}")
    else:
        print(">>> No Signal")

    # 2. CLOSED BAR SIMULATION (00:00)
    # Price reversed (mean reverted) and closed at 99.0
    print("\n[Time: 00:00] Candle Closes (Reversion happened). Closing Price: 99.0")
    df_closed_mr = create_mock_data(last_close=99.0, last_high=100.5, last_low=97.0, bb_upper=102.0, bb_lower=98.0)
    df_closed_mr['adx'] = 10.0
    
    df_closed_mr, _ = mr_strategy.prepare_data(df_closed_mr)
    signal_closed_mr = mr_strategy.check_entry(df_closed_mr, idx=-1)
    
    if signal_closed_mr:
        print(">>> SIGNAL CONFIRMED on Close (Buying at 99.0)")
    else:
        # Note: Mean Reversion entry condition is close < lower.
        # At 99.0, it might be inside bands now.
        # But we ALREADY entered at 97.0 on the live bar.
        print(">>> NO SIGNAL on Close (Price already reverted)")
        print("    Result: User bought at 97.0 (wick). Price is now 99.0.")
        print("    Profit: +2.0 points.")

if __name__ == "__main__":
    run_forensic_simulation()
