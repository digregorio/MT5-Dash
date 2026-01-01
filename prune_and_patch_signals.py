"""
Signal Pruning & Retroactive Patching Script
=============================================
This script:
1. Removes duplicate signals (same symbol + timestamp + strategy)
2. Validates VolatilityBreakout signals against NEW filters (ADX, Volume, Trend)
3. Prunes signals that would NOT have been generated under new logic
4. Saves the cleaned signal database

Run from MetaTrader Dash root directory.
"""

import sys
import os
import json
import pandas as pd
import numpy as np
from datetime import datetime
from collections import defaultdict
import shutil

# Add root to path
sys.path.append(os.getcwd())

try:
    from services.mt5_service import MT5Service as MetaTraderService
    from services.asset_service import AssetService
    from services.smart_money_service import SmartMoneyService
    from services.smart_money_automation.strategy_volatility_breakout import (
        VolatilityBreakoutStrategy, 
        ADX_THRESHOLD_DEFAULT, 
        ADX_THRESHOLD_AGGRESSIVE, 
        VOL_SPIKE_MULT,
        EMA_TREND_LENGTH
    )
except ImportError as e:
    print(f"Could not import Services. Details: {e}")
    sys.exit(1)

SIGNALS_PATH = 'data/smart_money_signals.json'
BACKUP_PATH = 'data/smart_money_signals_pre_pruning.json'

def get_min_adx_threshold(symbol: str) -> float:
    """Dynamic ADX threshold based on asset class."""
    s = symbol.upper()
    if any(x in s for x in ["US100", "NAS", "US30", "GER30", "SPX", "BTC", "ETH"]):
        return ADX_THRESHOLD_AGGRESSIVE
    return ADX_THRESHOLD_DEFAULT

def run_pruning():
    print("=" * 60)
    print("SIGNAL PRUNING & RETROACTIVE PATCHING")
    print("=" * 60)
    
    # Load signals
    with open(SIGNALS_PATH, 'r') as f:
        signals = json.load(f)
    
    print(f"\n[1/4] Loaded {len(signals)} signals total.")
    
    # ========================================================================
    # STEP 1: REMOVE DUPLICATES
    # ========================================================================
    seen = set()
    unique_signals = []
    duplicates_removed = 0
    
    for sig in signals:
        key = (sig.get('symbol'), sig.get('timestamp'), sig.get('strategy_name'))
        if key not in seen:
            seen.add(key)
            unique_signals.append(sig)
        else:
            duplicates_removed += 1
    
    print(f"[2/4] Removed {duplicates_removed} duplicate signals. Remaining: {len(unique_signals)}")
    
    # ========================================================================
    # STEP 2: VALIDATE VOLATILITY BREAKOUT SIGNALS AGAINST NEW FILTERS
    # ========================================================================
    print("\n[3/4] Validating VolatilityBreakout signals against new filters...")
    
    # Initialize services for data fetching
    mt5_service = MetaTraderService()
    if not mt5_service.initialize()[0]:
        print("  XX Failed to initialize MT5. Skipping validation.")
        # Just save deduplicated signals
        with open(SIGNALS_PATH, 'w') as f:
            json.dump(unique_signals, f, indent=2, default=str)
        print(f"\nSaved {len(unique_signals)} signals (duplicates removed only).")
        return
    
    asset_service = AssetService(mt5_service=mt5_service)
    sm_service = SmartMoneyService(asset_service=asset_service)
    strategy = VolatilityBreakoutStrategy()
    
    valid_signals = []
    pruned_signals = []
    
    for i, sig in enumerate(unique_signals):
        strategy_name = sig.get('strategy_name', '')
        
        # Only validate VolatilityBreakout signals
        if "VolatilityBreakout" not in strategy_name:
            valid_signals.append(sig)
            continue
        
        symbol = sig['symbol']
        action = sig['action']
        timestamp_str = sig['timestamp']
        
        print(f"  [{i+1}/{len(unique_signals)}] Checking {symbol} ({action})...", end=" ")
        
        try:
            signal_ts = pd.to_datetime(timestamp_str)
            if signal_ts.tzinfo is not None:
                signal_ts = signal_ts.tz_convert(None)
            
            # Fetch data (need 200 bars for EMA + warmup)
            tf = sig.get('timeframe', 15)
            data_resp = sm_service.get_all_data(symbol, tf, count=500)
            
            if not data_resp or 'data' not in data_resp:
                print("XX No Data - KEEP (benefit of doubt)")
                valid_signals.append(sig)
                continue
            
            df = data_resp['data']
            df['time'] = pd.to_datetime(df['time'])
            
            # Find bar matching signal time
            mask = df['time'] <= signal_ts
            if not mask.any():
                print("XX Date OOR - KEEP")
                valid_signals.append(sig)
                continue
            
            idx = df.index[mask][-1]
            df_slice = df.iloc[:idx+1].copy()
            
            # Prepare data with indicators
            df_processed, _ = strategy.prepare_data(df_slice)
            bar = df_processed.iloc[-1]
            
            # Get indicator values
            close = bar['close']
            ema_200 = bar.get('ema_200', 0)
            adx = bar.get('adx', 0)
            vol_ratio = bar.get('vol_ratio', 0)
            
            # Apply new filter logic
            min_adx = get_min_adx_threshold(symbol)
            adx_ok = adx > min_adx
            vol_ok = vol_ratio > VOL_SPIKE_MULT
            strength_ok = adx_ok or vol_ok
            
            if action == "BUY":
                trend_ok = close > ema_200
            else:  # SELL
                trend_ok = close < ema_200
            
            # Decision
            if strength_ok and trend_ok:
                print(f"✅ VALID (ADX={adx:.1f}, Vol={vol_ratio:.1f})")
                valid_signals.append(sig)
            else:
                reasons = []
                if not strength_ok:
                    reasons.append(f"Weak ADX/Vol")
                if not trend_ok:
                    reasons.append("Counter-Trend")
                print(f"🚫 PRUNED ({', '.join(reasons)})")
                pruned_signals.append(sig)
                
        except Exception as e:
            print(f"XX Error ({e}) - KEEP")
            valid_signals.append(sig)
    
    # ========================================================================
    # STEP 3: SUMMARY & SAVE
    # ========================================================================
    print("\n" + "=" * 60)
    print("[4/4] SUMMARY")
    print("=" * 60)
    
    print(f"  Original signals: {len(signals)}")
    print(f"  Duplicates removed: {duplicates_removed}")
    print(f"  VB signals pruned: {len(pruned_signals)}")
    print(f"  Final valid signals: {len(valid_signals)}")
    
    # Distribution
    counts = defaultdict(int)
    for sig in valid_signals:
        counts[sig.get('strategy_name', 'Unknown')] += 1
    
    print("\n  Final distribution:")
    for k, v in counts.items():
        print(f"    {k}: {v}")
    
    # Backup original
    shutil.copy(SIGNALS_PATH, BACKUP_PATH)
    print(f"\n  Backup saved to: {BACKUP_PATH}")
    
    # Save cleaned signals
    with open(SIGNALS_PATH, 'w') as f:
        json.dump(valid_signals, f, indent=2, default=str)
    
    print(f"  Cleaned signals saved to: {SIGNALS_PATH}")
    
    # Report pruned signals
    if pruned_signals:
        print("\n  Pruned signals:")
        for sig in pruned_signals:
            print(f"    - {sig['symbol']} {sig['action']} @ {sig['timestamp'][:19]} ({sig.get('outcome', 'open')})")

if __name__ == "__main__":
    run_pruning()
