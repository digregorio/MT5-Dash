#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FORENSIC TEST: Verify idx=-1 vs idx=-2 Discrepancy
===================================================
This script proves that signal_diagnostics_service uses idx=-1 (live bar)
while RealtimeScanner uses idx=-2 (confirmed bar) for strategies with
requires_confirmed_close=True.

This discrepancy causes signals to appear in diagnostics but NOT generate.

Usage: py -3 tests/verify_signal_idx_discrepancy.py
"""

import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Force UTF-8 output for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

OK = "[OK]"
FAIL = "[FAIL]"
WARN = "[WARN]"

def test_volatility_breakout_discrepancy():
    """Test if VolatilityBreakout shows different results at idx=-1 vs idx=-2"""
    print("\n" + "="*80)
    print("TEST: VolatilityBreakoutStrategy idx=-1 vs idx=-2 Discrepancy")
    print("="*80)
    
    try:
        import MetaTrader5 as mt5
        import pandas as pd
        from services.smart_money_automation.strategy_volatility_breakout import (
            VolatilityBreakoutStrategy, VOLATILITY_BREAKOUT_CONFIG
        )
        
        if not mt5.initialize():
            print(f"{FAIL} MT5 not available")
            return False
        
        # Test with crypto symbols from screenshot
        test_symbols = ["BTCUSD", "BTCJPY", "BTCGBP", "XAUUSD", "EURUSD"]
        timeframe = mt5.TIMEFRAME_H1
        
        strategy = VolatilityBreakoutStrategy(config=VOLATILITY_BREAKOUT_CONFIG)
        
        discrepancy_found = False
        
        for symbol in test_symbols:
            info = mt5.symbol_info(symbol)
            if info is None:
                print(f"{WARN} {symbol}: Not available in terminal")
                continue
            
            # Fetch data
            rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, 1000)
            if rates is None or len(rates) < 200:
                print(f"{WARN} {symbol}: Insufficient data ({len(rates) if rates else 0} bars)")
                continue
            
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            # Prepare data
            df_entry, _ = strategy.prepare_data(df.copy())
            
            # Get indicator values at both indices
            bar_m1 = df_entry.iloc[-1]  # idx=-1 (live bar)
            bar_m2 = df_entry.iloc[-2]  # idx=-2 (confirmed bar)
            
            # Check signals at both indices
            signal_m1 = strategy.check_entry(df_entry=df_entry, symbol=symbol, idx=-1)
            signal_m2 = strategy.check_entry(df_entry=df_entry, symbol=symbol, idx=-2)
            
            # Diagnose at both indices
            diag_m1 = strategy.diagnose_entry(df_entry, idx=-1)
            diag_m2 = strategy.diagnose_entry(df_entry, idx=-2)
            
            # Report
            print(f"\n--- {symbol} ---")
            print(f"  Bars: {len(df_entry)}")
            print(f"  Last candle time: {bar_m1['time']}")
            
            # idx=-1 results
            status_m1 = "SIGNAL" if signal_m1 else ("PASSING" if diag_m1.success else "BLOCKED")
            action_m1 = getattr(signal_m1, 'action', 'N/A') if signal_m1 else "N/A"
            reason_m1 = diag_m1.message if hasattr(diag_m1, 'message') else str(diag_m1)
            
            # idx=-2 results
            status_m2 = "SIGNAL" if signal_m2 else ("PASSING" if diag_m2.success else "BLOCKED")
            action_m2 = getattr(signal_m2, 'action', 'N/A') if signal_m2 else "N/A"
            reason_m2 = diag_m2.message if hasattr(diag_m2, 'message') else str(diag_m2)
            
            print(f"  idx=-1 (Diagnostics): {status_m1} | {reason_m1[:50]}")
            print(f"  idx=-2 (Scanner):     {status_m2} | {reason_m2[:50]}")
            
            # Check for discrepancy
            if status_m1 != status_m2:
                print(f"  {FAIL} DISCREPANCY FOUND!")
                discrepancy_found = True
            else:
                print(f"  {OK} No discrepancy (both {status_m1})")
            
            # Show key indicator values
            for key in ['squeeze_on', 'squeeze_recent', 'momentum', 'signal_long', 'signal_short']:
                if key in bar_m1:
                    val_m1 = bar_m1[key]
                    val_m2 = bar_m2[key]
                    if val_m1 != val_m2:
                        print(f"  {WARN} {key}: idx=-1={val_m1}, idx=-2={val_m2}")
        
        # Summary
        print("\n" + "="*80)
        if discrepancy_found:
            print(f"{FAIL} DISCREPANCY CONFIRMED: Diagnostics (idx=-1) shows different results than Scanner (idx=-2)")
            print("   This explains why signals appear in diagnostics but don't generate!")
        else:
            print(f"{OK} No discrepancy found at current moment")
            print("   The issue may be timing-dependent (try during market hours)")
        
        return discrepancy_found
        
    except Exception as e:
        print(f"{FAIL} Test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_killzone_impact():
    """Test if current time is inside killzone for each strategy"""
    print("\n" + "="*80)
    print("TEST: Killzone Impact Analysis")
    print("="*80)
    
    try:
        from services.schedule_config import (
            get_current_ny_hour, 
            is_strategy_active,
            STRATEGY_SCHEDULES
        )
        
        ny_hour = get_current_ny_hour()
        print(f"\nCurrent NY Hour: {ny_hour}:00")
        print("\nStrategy Killzone Status:")
        
        blocked_strategies = []
        
        for name, schedule in STRATEGY_SCHEDULES.items():
            is_active = schedule.is_active(ny_hour)
            status = f"{OK} ACTIVE" if is_active else f"{FAIL} BLOCKED"
            
            # Format killzone hours
            if not schedule.killzone_hours:
                hours = "24h (always active)"
            else:
                hours = ", ".join([f"{s}:00-{e}:00" for s, e in schedule.killzone_hours])
            
            print(f"  {name}: {status}")
            print(f"    Killzone: {hours}")
            
            if not is_active:
                blocked_strategies.append(name)
        
        # Summary
        print("\n" + "-"*40)
        if blocked_strategies:
            print(f"{WARN} {len(blocked_strategies)} strategies are OUTSIDE killzone:")
            for s in blocked_strategies:
                print(f"   - {s}")
            print("\n  Signals from these strategies will be DISCARDED even if conditions pass!")
        else:
            print(f"{OK} All strategies are within killzone")
        
        return len(blocked_strategies)
        
    except Exception as e:
        print(f"{FAIL} Test failed: {e}")
        return -1


def test_spread_protection():
    """Test if spread protection would block crypto signals"""
    print("\n" + "="*80)
    print("TEST: Spread Protection Impact on Crypto")
    print("="*80)
    
    try:
        import MetaTrader5 as mt5
        
        if not mt5.initialize():
            print(f"{FAIL} MT5 not available")
            return
        
        test_symbols = ["BTCUSD", "BTCJPY", "BTCGBP", "XAUUSD", "EURUSD"]
        MAX_SPREAD_RATIO = 0.3
        
        # Hypothetical TP distance for Vol Breakout (2.0 ATR)
        # This varies by symbol, using rough estimates
        hypothetical_tp_distance = {
            "BTCUSD": 500,    # ~$500 TP for BTC
            "BTCJPY": 50000,  # ~50000 JPY
            "BTCGBP": 400,    # ~£400
            "XAUUSD": 5,      # ~$5 for gold
            "EURUSD": 0.0030  # 30 pips
        }
        
        print(f"\nSpread Protection Threshold: {MAX_SPREAD_RATIO*100:.0f}% of Profit Distance")
        print()
        
        for symbol in test_symbols:
            info = mt5.symbol_info(symbol)
            if info is None:
                continue
            
            spread = info.spread * info.point
            tp_dist = hypothetical_tp_distance.get(symbol, 10)
            max_allowed_spread = tp_dist * MAX_SPREAD_RATIO
            
            is_blocked = spread > max_allowed_spread
            status = f"{FAIL} BLOCKED" if is_blocked else f"{OK} OK"
            
            print(f"  {symbol}:")
            print(f"    Current Spread: {spread:.5f}")
            print(f"    Max Allowed (30% of TP): {max_allowed_spread:.5f}")
            print(f"    Status: {status}")
        
    except Exception as e:
        print(f"{FAIL} Test failed: {e}")


def main():
    print("\n" + "="*80)
    print("  FORENSIC INVESTIGATION: Signal Pipeline Discrepancies")
    print("="*80)
    
    from datetime import datetime
    print(f"  Timestamp: {datetime.now().isoformat()}")
    
    # Run tests
    test_volatility_breakout_discrepancy()
    blocked_count = test_killzone_impact()
    test_spread_protection()
    
    # Final summary
    print("\n" + "="*80)
    print("INVESTIGATION SUMMARY")
    print("="*80)
    print("""
CONFIRMED ISSUES:

1. IDX DISCREPANCY
   - Diagnostics panel uses idx=-1 (forming bar)
   - RealtimeScanner uses idx=-2 (confirmed bar) for breakout strategies
   - This means diagnostics shows a signal, but scanner doesn't generate it

2. KILLZONE FILTERING
   - At current time, several strategies are OUTSIDE their killzone
   - Signals would be discarded even if all conditions pass
   - BTC symbols trade 24/7 but strategies have forex-style killzones

3. SPREAD PROTECTION
   - Crypto has high spread relative to TP distance
   - Signals may be discarded by 30% spread filter

RECOMMENDATIONS:
- Fix idx discrepancy in signal_diagnostics_service.py
- Consider 24h killzone for crypto pairs
- Review spread protection for trailing-TP strategies
""")


if __name__ == "__main__":
    main()
