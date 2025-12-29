"""
Forensic Diagnostic Script - Test Indicator Calculations with Real MT5 Data

This script tests all strategy indicator calculations to identify bugs
where EMA, slope, and other values are returning 0 or wrong values.
"""

import sys
import os
# Get the project root (MetaTrader Dash folder)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime

# Initialize MT5
if not mt5.initialize():
    print(f"❌ MT5 initialization failed: {mt5.last_error()}")
    sys.exit(1)

print("✅ MT5 initialized")

# Test symbols
TEST_SYMBOLS = ["EURUSD", "BTCUSD", "AAPL", "AUDNZD"]

def fetch_mt5_data(symbol: str, timeframe: int, count: int = 500) -> pd.DataFrame:
    """Fetch real data from MT5"""
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
    if rates is None or len(rates) == 0:
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    return df

def test_ivr_strategy(symbol: str):
    """Test IVR strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing IVR Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    from core.modes import STANDARD_IVR_MODE
    
    # Fetch M15 data (entry)
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 500)
    if df_m15 is None:
        print(f"  ❌ Failed to fetch M15 data for {symbol}")
        return
    print(f"  ✅ Fetched {len(df_m15)} M15 bars")
    
    # Fetch H4 data (context) 
    df_h4 = fetch_mt5_data(symbol, mt5.TIMEFRAME_H4, 200)
    if df_h4 is None:
        print(f"  ❌ Failed to fetch H4 data for {symbol}")
        return
    print(f"  ✅ Fetched {len(df_h4)} H4 bars")
    
    # Create strategy
    strategy = IVRStrategy(config=STANDARD_IVR_MODE)
    
    # Calculate context indicators
    df_ctx = strategy.calculate_context_indicators(df_h4.copy())
    
    # Check context columns
    print(f"\n  📊 Context Indicator Check:")
    
    # EMA
    if 'ema' in df_ctx.columns:
        ema_val = df_ctx['ema'].iloc[-1]
        print(f"    EMA: {ema_val:.5f}")
        if ema_val == 0:
            print(f"    ❌ EMA is 0!")
        elif pd.isna(ema_val):
            print(f"    ❌ EMA is NaN!")
        else:
            print(f"    ✅ EMA valid")
    else:
        print(f"    ❌ 'ema' column missing!")
        print(f"    Available: {[c for c in df_ctx.columns if 'ema' in c.lower()]}")
    
    # EMA Slope
    if 'ema_slope_pct' in df_ctx.columns:
        slope = df_ctx['ema_slope_pct'].iloc[-1]
        print(f"    EMA Slope: {slope:.4f}%")
        if slope == 0:
            print(f"    ⚠️ EMA Slope is 0 (may be flat market)")
        elif pd.isna(slope):
            print(f"    ❌ EMA Slope is NaN!")
    else:
        print(f"    ❌ 'ema_slope_pct' column missing!")
        print(f"    Available: {[c for c in df_ctx.columns if 'slope' in c.lower()]}")
    
    # Trend
    if 'trend' in df_ctx.columns:
        trend = df_ctx['trend'].iloc[-1]
        trend_str = "BULL" if trend == 1 else ("BEAR" if trend == -1 else "NEUTRAL")
        print(f"    Trend: {trend} ({trend_str})")
    else:
        print(f"    ❌ 'trend' column missing!")
    
    # Equilibrium
    if 'equilibrium' in df_ctx.columns:
        equil = df_ctx['equilibrium'].iloc[-1]
        print(f"    Equilibrium: {equil:.5f}")
    else:
        print(f"    ❌ 'equilibrium' column missing!")
    
    # Calculate entry indicators
    df_entry = strategy.calculate_entry_indicators(df_m15.copy())
    
    print(f"\n  📈 Entry Indicator Check:")
    
    # RSI
    if 'rsi' in df_entry.columns:
        rsi = df_entry['rsi'].iloc[-1]
        print(f"    RSI: {rsi:.2f}")
    else:
        print(f"    ❌ 'rsi' column missing!")
    
    # EMA (entry)
    if 'ema' in df_entry.columns:
        ema = df_entry['ema'].iloc[-1]
        print(f"    Entry EMA: {ema:.5f}")
    else:
        print(f"    ❌ 'ema' column missing in entry!")
    
    # ATR
    if 'atr' in df_entry.columns:
        atr = df_entry['atr'].iloc[-1]
        print(f"    ATR: {atr:.5f}")
    else:
        print(f"    ❌ 'atr' column missing!")
    
    # Run diagnose_entry
    print(f"\n  🔬 Diagnostic Result:")
    try:
        diag = strategy.diagnose_entry(
            df_entry=df_entry,
            df_context=df_ctx,
            symbol=symbol,
            idx=-1
        )
        print(f"    Success: {diag.success}")
        print(f"    Stage: {diag.stage}")
        print(f"    Message: {diag.message}")
        if diag.passed_conditions:
            print(f"    Passed Conditions:")
            for cond in diag.passed_conditions:
                print(f"      {cond}")
    except Exception as e:
        print(f"    ❌ Error: {e}")

def test_smc_strategy(symbol: str):
    """Test SMC Liquidity strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing SMC Liquidity Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy, SMC_LIQUIDITY_CONFIG
    
    # Fetch M15 data (entry)
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 500)
    if df_m15 is None:
        print(f"  ❌ Failed to fetch M15 data for {symbol}")
        return
    print(f"  ✅ Fetched {len(df_m15)} M15 bars")
    
    # Fetch H4 data (context) 
    df_h4 = fetch_mt5_data(symbol, mt5.TIMEFRAME_H4, 200)
    if df_h4 is None:
        print(f"  ❌ Failed to fetch H4 data for {symbol}")
        return
    print(f"  ✅ Fetched {len(df_h4)} H4 bars")
    
    # Create strategy
    strategy = SMCLiquidityRaidsStrategy(config=SMC_LIQUIDITY_CONFIG)
    
    # Run prepare_data (this merges context to entry)
    df_entry, df_ctx = strategy.prepare_data(df_m15.copy(), df_h4.copy())
    
    print(f"\n  📊 Context Merged to Entry Check:")
    
    # Check merged columns
    ctx_cols = [c for c in df_entry.columns if c.startswith('ctx_')]
    print(f"    Context columns merged: {ctx_cols}")
    
    # ctx_ema
    if 'ctx_ema' in df_entry.columns:
        ema = df_entry['ctx_ema'].iloc[-1]
        print(f"    ctx_ema: {ema:.5f}")
        if ema == 0:
            print(f"    ❌ ctx_ema is 0!")
    else:
        print(f"    ❌ 'ctx_ema' column missing!")
    
    # ctx_ema_slope_pct
    if 'ctx_ema_slope_pct' in df_entry.columns:
        slope = df_entry['ctx_ema_slope_pct'].iloc[-1]
        print(f"    ctx_ema_slope_pct: {slope:.4f}%")
    else:
        print(f"    ❌ 'ctx_ema_slope_pct' column missing!")
    
    # ctx_bias
    if 'ctx_bias' in df_entry.columns:
        bias = df_entry['ctx_bias'].iloc[-1]
        bias_str = "BULL" if bias == 1 else ("BEAR" if bias == -1 else "NEUTRAL")
        print(f"    ctx_bias: {bias} ({bias_str})")
    else:
        print(f"    ❌ 'ctx_bias' column missing!")
    
    # ctx_equilibrium  
    if 'ctx_equilibrium' in df_entry.columns:
        equil = df_entry['ctx_equilibrium'].iloc[-1]
        print(f"    ctx_equilibrium: {equil:.5f}")
    else:
        print(f"    ❌ 'ctx_equilibrium' column missing!")
    
    # Run diagnose_entry
    print(f"\n  🔬 Diagnostic Result:")
    try:
        diag = strategy.diagnose_entry(df_entry, idx=-1)
        print(f"    Success: {diag.success}")
        print(f"    Stage: {diag.stage}")
        print(f"    Message: {diag.message}")
        if diag.passed_conditions:
            print(f"    Passed Conditions:")
            for cond in diag.passed_conditions:
                print(f"      {cond}")
    except Exception as e:
        print(f"    ❌ Error: {e}")

    except Exception as e:
        print(f"    ❌ Error: {e}")

def test_mean_reversion_strategy(symbol: str):
    """Test Mean Reversion strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing Mean Reversion Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy
    from core.modes import MEAN_REVERSION_MODE
    
    # Fetch M5 data (Mean Reversion usually runs on lower frames)
    df_m5 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M5, 500)
    if df_m5 is None:
        print(f"  ❌ Failed to fetch M5 data for {symbol}")
        return
    print(f"  ✅ Fetched {len(df_m5)} M5 bars")
    
    strategy = MeanReversionStrategy(config=MEAN_REVERSION_MODE)
    # Use prepare_data (returns tuple, we need first element)
    df_entry, _ = strategy.prepare_data(df_m5.copy())
    
    print(f"\n  📈 Indicator Check:")
    
    # ADX
    if 'adx' in df_entry.columns:
        adx = df_entry['adx'].iloc[-1]
        print(f"    ADX: {adx:.2f}")
        if adx == 0: print("    ⚠️ ADX is 0")
        elif pd.isna(adx): print("    ❌ ADX is NaN")
    else:
        print("    ❌ 'adx' column missing")

    # RSI 2
    if 'rsi_2' in df_entry.columns:
        rsi = df_entry['rsi_2'].iloc[-1]
        print(f"    RSI(2): {rsi:.2f}")
    else:
        print("    ❌ 'rsi_2' column missing")

    # Bollinger Bands
    bb_cols = ['bb_upper', 'bb_lower', 'bb_mid']
    if all(c in df_entry.columns for c in bb_cols):
        upper = df_entry['bb_upper'].iloc[-1]
        lower = df_entry['bb_lower'].iloc[-1]
        mid = df_entry['bb_mid'].iloc[-1]
        print(f"    BB: U={upper:.5f} M={mid:.5f} L={lower:.5f}")
        if upper == lower: print("    ❌ BB Upper == Lower (Collapsed)")
    else:
        print(f"    ❌ BB columns missing: {[c for c in bb_cols if c not in df_entry.columns]}")

def test_volatility_breakout_strategy(symbol: str):
    """Test Volatility Breakout strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing Volatility Breakout Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
    from core.modes import VOLATILITY_BREAKOUT_MODE
    
    # Fetch M15 data
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 500)
    if df_m15 is None: return
    
    strategy = VolatilityBreakoutStrategy(config=VOLATILITY_BREAKOUT_MODE)
    # Use prepare_data (returns tuple)
    df_entry, _ = strategy.prepare_data(df_m15.copy())
    
    print(f"\n  📈 Indicator Check:")
    
    # Keltner Channels
    kc_cols = ['kc_upper', 'kc_lower']
    if all(c in df_entry.columns for c in kc_cols):
        kc_u = df_entry['kc_upper'].iloc[-1]
        kc_l = df_entry['kc_lower'].iloc[-1]
        print(f"    KC: U={kc_u:.5f} L={kc_l:.5f}")
    else:
        print("    ❌ KC columns missing")
        
    # Bollinger Bands (for Squeeze)
    if 'bb_upper' in df_entry.columns:
        bb_u = df_entry['bb_upper'].iloc[-1]
        print(f"    BB Upper: {bb_u:.5f}")
    else:
        print("    ❌ BB columns missing")
        
    # Momentum
    if 'momentum' in df_entry.columns:
        mom = df_entry['momentum'].iloc[-1]
        print(f"    Momentum: {mom:.5f}")
        if mom == 0: print("    ⚠️ Momentum is 0")
    else:
        print("    ❌ 'momentum' column missing")
        
    # Momentum
    if 'momentum' in df_entry.columns:
        mom = df_entry['momentum'].iloc[-1]
        print(f"    Momentum: {mom:.5f}")
        if mom == 0: print("    ⚠️ Momentum is 0")
    else:
        print("    ❌ 'momentum' column missing")
        
    # TTM Squeeze
    if 'squeeze_on' in df_entry.columns:
        sqz = df_entry['squeeze_on'].iloc[-1]
        print(f"    Squeeze On: {sqz}")
    else:
        print("    ❌ 'squeeze_on' column missing")

def test_btc_strategy(symbol: str):
    """Test BTC Liquidation Raid strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing BTC Liquidation Raid Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_btc_liquidation_raid import BTCLiquidationRaidStrategy
    
    # Fetch M15 data
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 2000) # BTC needs more history for 4H EMA
    if df_m15 is None: return
    print(f"  ✅ Fetched {len(df_m15)} M15 bars")
    
    strategy = BTCLiquidationRaidStrategy()
    # BTC calc ignores context inputs, does internal resampling
    df_signals, _ = strategy.prepare_data(df_m15.copy())
    
    print(f"\n  📈 Indicator Check:")
    
    # 4H EMA
    if 'ema_200_4h' in df_signals.columns:
        ema = df_signals['ema_200_4h'].iloc[-1]
        print(f"    4H EMA 200: {ema:.2f}")
        if ema == 0: print("    ❌ EMA is 0!")
        elif pd.isna(ema): print("    ❌ EMA is NaN (Need more history?)")
    else:
        print("    ❌ 'ema_200_4h' column missing")
        
    # PDH/PDL
    if 'pdh' in df_signals.columns and 'pdl' in df_signals.columns:
        pdh = df_signals['pdh'].iloc[-1]
        pdl = df_signals['pdl'].iloc[-1]
        print(f"    PDH: {pdh:.2f} | PDL: {pdl:.2f}")
        if pdh == 0 or pdl == 0: print("    ❌ PDH/PDL is 0!")
    else:
        print("    ❌ PDH/PDL columns missing")
        
    # Daily ATR
    if 'daily_atr' in df_signals.columns:
        atr = df_signals['daily_atr'].iloc[-1]
        print(f"    Daily ATR: {atr:.2f}")
    else:
        print("    ⚠️ 'daily_atr' column missing (maybe Fixed mode?)")

def test_lmv_strategy(symbol: str):
    """Test LMV Protocol strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing LMV Protocol Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_lmv_protocol import LMVProtocolStrategy
    from core.modes import LMV_PROTOCOL_MODE
    
    # Fetch M15 data
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 2000)
    if df_m15 is None: return
    print(f"  ✅ Fetched {len(df_m15)} M15 bars")
    
    strategy = LMVProtocolStrategy(config=LMV_PROTOCOL_MODE)
    df_signals, _ = strategy.prepare_data(df_m15.copy())
    
    print(f"\n  📈 Indicator Check:")
    
    # Macro Bias (EMA 200)
    if 'ema_200_4h' in df_signals.columns:
        ema = df_signals['ema_200_4h'].iloc[-1]
        bias = df_signals['macro_bias'].iloc[-1]
        print(f"    4H EMA: {ema:.2f} | Bias: {bias}")
    else:
        print("    ❌ 'ema_200_4h' column missing")
        
    # RSI
    if 'rsi' in df_signals.columns:
        rsi = df_signals['rsi'].iloc[-1]
        print(f"    RSI: {rsi:.2f}")
    else:
        print("    ❌ 'rsi' column missing")
        
    # Valid Raids
    if 'valid_long_raid' in df_signals.columns:
        raids = df_signals['valid_long_raid'].sum()
        print(f"    Valid Long Raids found in history: {raids}")
    else:
        print("    ❌ 'valid_long_raid' column missing")

def test_orb_strategy(symbol: str):
    """Test ORB Institutional strategy indicator calculations"""
    print(f"\n{'='*60}")
    print(f"🔍 Testing ORB Institutional Strategy for {symbol}")
    print(f"{'='*60}")
    
    from services.smart_money_automation.strategy_orb_institutional import ORBInstitutionalStrategy
    
    # Fetch data (ORB uses H4 context + M15 entry)
    df_m15 = fetch_mt5_data(symbol, mt5.TIMEFRAME_M15, 500)
    df_h4 = fetch_mt5_data(symbol, mt5.TIMEFRAME_H4, 200)
    
    if df_m15 is None or df_h4 is None: return
    
    strategy = ORBInstitutionalStrategy()
    df_entry, _ = strategy.prepare_data(df_m15.copy(), df_h4.copy())
    
    print(f"\n  📈 Indicator Check:")
    
    # Inherited SMC indicators
    if 'ctx_ema' in df_entry.columns:
        ema = df_entry['ctx_ema'].iloc[-1]
        print(f"    Context EMA (Inherited): {ema:.5f}")
    else:
        print("    ❌ 'ctx_ema' column missing (Inheritance fail?)")
        
    # ORB Specifics
    # Note: ORB columns (orb_high, orb_low) are calculated in diagnose_entry or calculate_entry_indicators
    # Let's check logic in calculate_entry_indicators
    
    if 'orb_high' in df_entry.columns:
        orb_h = df_entry['orb_high'].iloc[-1]
        print(f"    ORB High: {orb_h}")
    else:
        # ORB logic might be session dependent and often NaN if not in session, check columns existence
        print("    ⚠️ 'orb_high' column missing (ORB logic valid?)")
        
    # RVOL
    if 'rvol_tod' in df_entry.columns:
        rvol = df_entry['rvol_tod'].iloc[-1]
        print(f"    RVOL: {rvol:.2f}")
    else:
        print("    ❌ 'rvol_tod' column missing")

def main():
    print("\n" + "="*80)
    print("   FORENSIC INDICATOR DIAGNOSTIC TEST (FULL SUITE)")
    print("   Testing real MT5 data for indicator calculation bugs")
    print("="*80)
    
    for symbol in TEST_SYMBOLS:
        # Check if symbol exists
        info = mt5.symbol_info(symbol)
        if info is None:
            print(f"\n⚠️ Symbol {symbol} not found, skipping...")
            continue
        
        if not info.visible:
            mt5.symbol_select(symbol, True)
        
        test_ivr_strategy(symbol)
        test_smc_strategy(symbol)
        test_mean_reversion_strategy(symbol)
        test_volatility_breakout_strategy(symbol)
        test_btc_strategy(symbol)
        test_lmv_strategy(symbol)
        test_orb_strategy(symbol)
    
    print("\n" + "="*80)
    print("   TEST COMPLETE")
    print("="*80)
    
    mt5.shutdown()

if __name__ == "__main__":
    main()
