"""
Step 3 & 4: Data & Pipeline Verification
Verifies if utils/fake_data.py *actually* produces tradeable setups.
"""
import sys
import os
import pandas as pd
import logging
from datetime import datetime

# Path Setup
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("PipelineVerify")

from utils.fake_data import generate_fake_market_data
from services.smart_money_automation.strategy_ivr import IVRStrategy

def run_pipeline_check():
    logger.info("--- START PIPELINE VERIFICATION ---")
    
    # 1. Generate Data (Using ACTUAL generator)
    logger.info("Generating 10,000 bars of M15 data...")
    df_m15_raw = generate_fake_market_data("TEST_PIPE", 15, 10000)
    
    # 2. Resample to H4 (Mimic Engine Logic)
    logger.info("Resampling to H4...")
    df_h4_raw = df_m15_raw.resample('240min', on='time').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last',
        'tick_volume': 'sum'
    }).dropna().reset_index()
    
    # 3. Calculate Indicators
    logger.info("Calculating Indicators...")
    strategy = IVRStrategy()
    df_m15 = strategy.calculate_m15_indicators(df_m15_raw)
    df_h4 = strategy.calculate_h4_indicators(df_h4_raw)
    
    # 4. Scan for Confluence (The "Golden" Setup)
    # Search for: H4 Trend = 1 AND Price < Equilibrium AND M15 RSI < 30
    
    logger.info("Scanning for valid setups in generated data...")
    setup_count = 0
    
    # Granular Stats
    count_h4_avail = 0
    count_h4_bull = 0
    count_discount = 0
    count_rsi_os = 0
    
    for i in range(50, len(df_m15)):
        bar_m15 = df_m15.iloc[i]
        ts_m15 = bar_m15['time']
        
        # Get H4 Context
        h4_candidates = df_h4[df_h4['time'] < ts_m15]
        if h4_candidates.empty: continue
        count_h4_avail += 1
        
        bar_h4 = h4_candidates.iloc[-1]
        
        # Check Conditions
        h4_trend_bullish = bar_h4['trend'] == 1
        is_discount = bar_m15['close'] < bar_h4['equilibrium']
        rsi_oversold = bar_m15['rsi'] < 30
        
        if h4_trend_bullish: count_h4_bull += 1
        if is_discount: count_discount += 1
        if rsi_oversold: count_rsi_os += 1
        
        if i % 1000 == 0:
             logger.info(f"Bar {i}: Trend={bar_h4['trend']}, Equil={bar_h4['equilibrium']:.1f}, Close={bar_m15['close']:.1f}, RSI={bar_m15['rsi']:.1f}")

        if h4_trend_bullish and is_discount and rsi_oversold:
            setup_count += 1
            logger.info(f"FOUND SETUP @ {ts_m15}: RSI={bar_m15['rsi']:.1f}, Close={bar_m15['close']:.1f}, H4Equil={bar_h4['equilibrium']:.1f}")
            
            # Check Full Entry Trigger
            # Does it eventually trigger? (Next few bars)
            # Look ahead 5 bars for Rally > EMA
            triggered = False
            for j in range(1, 6):
                if i+j >= len(df_m15): break
                future_bar = df_m15.iloc[i+j]
                
                ema_cross = future_bar['close'] > future_bar['ema']
                struct_break = future_bar['close'] > df_m15.iloc[i+j-1]['local_high']
                
                if ema_cross and struct_break:
                    logger.info(f"  -> TRIGGERED BUY @ {future_bar['time']} (Price {future_bar['close']:.1f} > EMA {future_bar['ema']:.1f})")
                    triggered = True
                    break
            
            if not triggered:
                logger.warning(f"  -> Setup Failed to Trigger (No EMA Cross/BOS)")
    
    logger.info(f"Total Sets Found: {setup_count} / {len(df_m15)} bars")
    logger.info(f"STATS: H4_Avail={count_h4_avail}, H4_Bull={count_h4_bull}, Discount={count_discount}, RSI<30={count_rsi_os}")
    
    if setup_count == 0:
        logger.error("CONCLUSION: Generator produced ZERO valid setups. Parameters need tuning.")
    else:
        logger.info("CONCLUSION: Generator IS producing setups. Issue is in Engine/Execution.")

if __name__ == "__main__":
    run_pipeline_check()
