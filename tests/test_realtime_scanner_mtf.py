#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FORENSIC TEST: RealtimeScanner MTF Data Flow
=============================================
Tests that the RealtimeScanner correctly fetches and passes MTF context data
to strategies that need it.

Usage: py tests/test_realtime_scanner_mtf.py
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def test_mtf_data_flow():
    """Test that MTF strategies get proper context data."""
    
    import MetaTrader5 as mt5
    import pandas as pd
    from services.strategy_factory import StrategyFactory
    
    if not mt5.initialize():
        print("[FAIL] MT5 not initialized")
        return
    
    print("="*80)
    print("  TESTING MTF DATA FLOW")
    print("="*80)
    
    symbol = "EURUSD"
    entry_timeframe = mt5.TIMEFRAME_M15
    context_timeframe = mt5.TIMEFRAME_H4
    
    # Fetch entry data (M15)
    print(f"\n  Fetching entry data (M15)...")
    rates_entry = mt5.copy_rates_from_pos(symbol, entry_timeframe, 0, 1000)
    df_entry = pd.DataFrame(rates_entry)
    df_entry['time'] = pd.to_datetime(df_entry['time'], unit='s')
    print(f"  Got {len(df_entry)} M15 bars")
    
    # Fetch context data (H4)
    print(f"\n  Fetching context data (H4)...")
    rates_context = mt5.copy_rates_from_pos(symbol, context_timeframe, 0, 200)
    df_context = pd.DataFrame(rates_context)
    df_context['time'] = pd.to_datetime(df_context['time'], unit='s')
    print(f"  Got {len(df_context)} H4 bars")
    
    # Test IVRStrategy with both data sources
    print(f"\n{'='*80}")
    print("  TESTING: IVRStrategy with MTF data")
    print(f"{'='*80}")
    
    strategy = StrategyFactory.create_strategy("IVRStrategy")
    if strategy is None:
        print("[FAIL] Could not create IVRStrategy")
        return
    
    print(f"\n  1. Testing prepare_data with df_context...")
    try:
        result = strategy.prepare_data(df_entry.copy(), df_context.copy())
        if isinstance(result, tuple) and len(result) >= 2:
            df_prepared_entry, df_prepared_context = result
            print(f"     Entry DataFrame: {len(df_prepared_entry)} bars")
            print(f"     Context DataFrame: {len(df_prepared_context) if df_prepared_context is not None else 'None'} bars")
            
            if df_prepared_context is not None:
                print(f"\n  2. Testing check_entry with both DataFrames...")
                signal = strategy.check_entry(
                    df_entry=df_prepared_entry,
                    df_context=df_prepared_context,
                    symbol=symbol,
                    idx=-2  # Use closed bar
                )
                
                if signal:
                    print(f"\n  [SIGNAL GENERATED!]")
                    print(f"     Action: {getattr(signal, 'action', 'N/A')}")
                    print(f"     Entry: {getattr(signal, 'entry_price', 0):.5f}")
                    print(f"     SL: {getattr(signal, 'stop_loss', 0):.5f}")
                    print(f"     TP: {getattr(signal, 'take_profit', 0):.5f}")
                else:
                    print(f"\n  No signal at current bar (this is normal)")
                    
                    # Check diagnose_entry for details
                    if hasattr(strategy, 'diagnose_entry'):
                        diag = strategy.diagnose_entry(
                            df_entry=df_prepared_entry,
                            df_context=df_prepared_context,
                            idx=-2
                        )
                        if diag:
                            print(f"\n  Diagnosis:")
                            print(f"     Stage: {getattr(diag, 'stage', 'N/A')}")
                            print(f"     Message: {getattr(diag, 'message', 'N/A')}")
                            
                # Scan historical bars
                print(f"\n  3. Scanning for signals in last 50 bars...")
                found = 0
                for i in range(-50, -1):
                    try:
                        sig = strategy.check_entry(
                            df_entry=df_prepared_entry,
                            df_context=df_prepared_context,
                            symbol=symbol,
                            idx=i
                        )
                        if sig:
                            found += 1
                            if found <= 3:
                                bar_time = df_prepared_entry['time'].iloc[i]
                                print(f"     Signal at idx={i}: {getattr(sig, 'action', '?')} @ {bar_time}")
                    except:
                        pass
                
                print(f"\n  Found {found} signals in last 50 bars")
            else:
                print(f"  [WARN] prepare_data returned None for context")
        else:
            print(f"  [WARN] prepare_data did not return tuple of 2")
            
    except Exception as e:
        print(f"  [ERROR] {e}")
        import traceback
        traceback.print_exc()
    
    print("\n" + "="*80)
    print("  TEST COMPLETE")
    print("="*80)
    
    mt5.shutdown()


if __name__ == "__main__":
    test_mtf_data_flow()
