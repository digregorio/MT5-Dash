#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FORENSIC DEEP DIVE: Strategy Diagnostics
=========================================
This script performs detailed diagnostics on each strategy to understand
exactly why signals are not being generated.

Usage: py tests/forensic_strategy_diagnostics.py
"""

import os
import sys
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Force UTF-8 output for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# Configure logging
logging.basicConfig(
    level=logging.WARNING,
    format='%(levelname)s | %(name)s | %(message)s'
)
logger = logging.getLogger("StrategyDiagnostics")

# ============================================================================
# MAIN ANALYSIS
# ============================================================================

def analyze_strategy_diagnostics():
    """Detailed diagnostics for each strategy."""
    
    import MetaTrader5 as mt5
    import pandas as pd
    from services.strategy_factory import StrategyFactory
    
    if not mt5.initialize():
        print("[FAIL] MT5 not initialized")
        return
    
    print("\n" + "="*80)
    print("  FORENSIC STRATEGY DIAGNOSTICS")
    print("  Timestamp:", datetime.now().isoformat())
    print("="*80)
    
    # Test with EURUSD
    symbol = "EURUSD"
    timeframe = mt5.TIMEFRAME_M15
    
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, 2000)
    if rates is None:
        print(f"[FAIL] Could not fetch data for {symbol}")
        return
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    print(f"\n   Symbol: {symbol}")
    print(f"   Data Range: {df['time'].iloc[0]} to {df['time'].iloc[-1]}")
    print(f"   Total Bars: {len(df)}")
    print(f"   Last Close: {df['close'].iloc[-1]}")
    
    strategies = StrategyFactory.get_available_strategies()
    
    for strategy_name in strategies.keys():
        print(f"\n{'='*80}")
        print(f"  STRATEGY: {strategy_name}")
        print(f"{'='*80}")
        
        try:
            strategy = StrategyFactory.create_strategy(strategy_name)
            if strategy is None:
                print(f"  [FAIL] Could not create strategy instance")
                continue
            
            # Get config info
            if hasattr(strategy, 'config'):
                config = strategy.config
                print(f"  Config:")
                print(f"    - warmup_bars: {getattr(config, 'warmup_bars', 'N/A')}")
                print(f"    - entry_tf_label: {getattr(config, 'entry_tf_label', 'N/A')}")
                print(f"    - requires_confirmed_close: {getattr(config, 'requires_confirmed_close', 'N/A')}")
            
            # Prepare data
            df_copy = df.copy()
            df_prepared = None
            
            if hasattr(strategy, 'prepare_data'):
                try:
                    result = strategy.prepare_data(df_copy)
                    if isinstance(result, tuple):
                        df_prepared = result[0]
                    else:
                        df_prepared = result
                    print(f"  prepare_data: OK (returned {len(df_prepared)} bars)")
                except Exception as e:
                    print(f"  prepare_data: FAILED - {e}")
                    continue
            else:
                df_prepared = df_copy
                print(f"  prepare_data: Not defined")
            
            if df_prepared is None or df_prepared.empty:
                print(f"  [FAIL] No prepared data")
                continue
            
            # Check indicators
            print(f"\n  Indicators Available:")
            indicator_cols = [c for c in df_prepared.columns if c not in ['time', 'open', 'high', 'low', 'close', 'volume', 'tick_volume', 'spread', 'timestamp']]
            for col in indicator_cols[:15]:  # Show first 15
                val = df_prepared[col].iloc[-1]
                if pd.notna(val):
                    if isinstance(val, (float, int)):
                        print(f"    - {col}: {val:.5f}" if isinstance(val, float) else f"    - {col}: {val}")
                    else:
                        print(f"    - {col}: {val}")
            if len(indicator_cols) > 15:
                print(f"    ... and {len(indicator_cols) - 15} more")
            
            # Check entry at last bar
            signal = None
            try:
                signal = strategy.check_entry(
                    df_entry=df_prepared,
                    symbol=symbol,
                    idx=-1
                )
            except TypeError:
                try:
                    signal = strategy.check_entry(df_prepared, symbol=symbol)
                except Exception as e:
                    print(f"  check_entry: TypeError - {e}")
            except Exception as e:
                print(f"  check_entry: FAILED - {e}")
            
            if signal:
                print(f"\n  [SIGNAL] {getattr(signal, 'action', 'UNKNOWN')} @ {getattr(signal, 'entry_price', 0):.5f}")
                print(f"    SL: {getattr(signal, 'stop_loss', 0):.5f}")
                print(f"    TP: {getattr(signal, 'take_profit', 0):.5f}")
                if hasattr(signal, 'reasoning') and signal.reasoning:
                    print(f"    Reasoning: {signal.reasoning[:100]}")
            else:
                print(f"\n  No signal generated at last bar")
                
                # Run diagnose_entry if available
                if hasattr(strategy, 'diagnose_entry'):
                    print(f"\n  Running diagnose_entry:")
                    try:
                        diag = strategy.diagnose_entry(df_entry=df_prepared, idx=-1)
                        
                        if diag is None:
                            print(f"    diagnose_entry returned None")
                        elif hasattr(diag, 'is_pass'):
                            # DiagnosticResult format
                            print(f"    Result: {'PASS' if diag.is_pass else 'FAIL'}")
                            print(f"    Filter: {diag.filter_name}")
                            print(f"    Reason: {diag.reason}")
                            if hasattr(diag, 'details') and diag.details:
                                print(f"    Details: {json.dumps(diag.details, default=str)[:500]}")
                        elif hasattr(diag, 'filters'):
                            # DiagnosticResult with filters list
                            print(f"    Filters ({len(diag.filters)}):")
                            for f in diag.filters:
                                status = "[PASS]" if f.passed else "[FAIL]"
                                detail = f": {f.detail[:60]}" if hasattr(f, 'detail') and f.detail else ""
                                print(f"      {status} {f.name}{detail}")
                        else:
                            print(f"    Unknown format: {type(diag)}")
                            print(f"    Value: {diag}")
                    except Exception as e:
                        print(f"    diagnose_entry failed: {e}")
                        import traceback
                        traceback.print_exc()
                else:
                    print(f"\n  diagnose_entry: Not implemented")
                
                # Scan historical bars for any signal
                print(f"\n  Scanning last 100 bars for any signal...")
                found_signals = 0
                for i in range(-100, 0):
                    try:
                        sig = strategy.check_entry(df_entry=df_prepared, symbol=symbol, idx=i)
                        if sig:
                            found_signals += 1
                            if found_signals <= 3:
                                bar_time = df_prepared['time'].iloc[i] if 'time' in df_prepared.columns else df_prepared['timestamp'].iloc[i] if 'timestamp' in df_prepared.columns else 'N/A'
                                print(f"    Signal at idx={i}: {getattr(sig, 'action', '?')} @ {bar_time}")
                    except:
                        pass
                
                if found_signals > 0:
                    print(f"    Found {found_signals} signals in last 100 bars")
                else:
                    print(f"    No signals found in last 100 bars")
                    
        except Exception as e:
            print(f"  [ERROR] {e}")
            import traceback
            traceback.print_exc()
    
    mt5.shutdown()
    print("\n" + "="*80)
    print("  DIAGNOSIS COMPLETE")
    print("="*80)


def check_signal_config():
    """Check smart money config that controls signal generation."""
    print("\n" + "="*80)
    print("  SIGNAL CONFIGURATION CHECK")
    print("="*80)
    
    config_file = Path("data/smart_money_config.json")
    if not config_file.exists():
        print("  [WARN] Config file does not exist")
        print("  Creating default config...")
        
        default_config = {
            "signal_alerts_enabled": True,
            "default_timeframe": "M15",
            "default_candles_count": 1000,
            "watchlist_scan_interval_s": 60,
            "auto_trade_enabled": False
        }
        
        config_file.parent.mkdir(parents=True, exist_ok=True)
        with open(config_file, 'w', encoding='utf-8') as f:
            json.dump(default_config, f, indent=2)
        
        print(f"  Created config with signal_alerts_enabled=True")
        return
    
    with open(config_file, 'r', encoding='utf-8') as f:
        config = json.load(f)
    
    print(f"  Current config:")
    for key, value in config.items():
        print(f"    {key}: {value}")
    
    # Check critical settings
    if not config.get('signal_alerts_enabled', True):
        print(f"\n  [CRITICAL] signal_alerts_enabled is FALSE!")
        print(f"  This prevents ALL signal generation.")
        print(f"\n  Fixing: Setting signal_alerts_enabled to True...")
        
        config['signal_alerts_enabled'] = True
        with open(config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2)
        print(f"  [FIXED] signal_alerts_enabled is now True")


def check_killzone_status():
    """Check current killzone status for all strategies."""
    print("\n" + "="*80)
    print("  KILLZONE STATUS CHECK")
    print("="*80)
    
    try:
        from services.schedule_config import get_current_ny_hour, is_strategy_active, STRATEGY_SCHEDULES
        from services.strategy_factory import StrategyFactory
        
        ny_hour = get_current_ny_hour()
        print(f"\n  Current NY Hour: {ny_hour}")
        print(f"  UTC Time: {datetime.utcnow().strftime('%H:%M')}")
        print(f"  Local Time: {datetime.now().strftime('%H:%M')}")
        
        print(f"\n  Strategy Killzone Status:")
        strategies = StrategyFactory.get_available_strategies()
        
        active_count = 0
        for strategy_name in strategies.keys():
            is_active = is_strategy_active(strategy_name, ny_hour)
            status = "ACTIVE" if is_active else "INACTIVE"
            
            # Get schedule for this strategy
            schedule = STRATEGY_SCHEDULES.get(strategy_name, {})
            hours = schedule.get('hours', [])
            
            hours_str = ""
            if hours:
                hours_str = f" (Hours: {hours[0]}-{hours[-1]} NY)"
            
            if is_active:
                active_count += 1
                print(f"    [ACTIVE]   {strategy_name}{hours_str}")
            else:
                print(f"    [INACTIVE] {strategy_name}{hours_str}")
        
        if active_count == 0:
            print(f"\n  [WARN] NO strategies are currently active in killzone!")
            print(f"  Signals will be generated but DISCARDED until killzone becomes active.")
        else:
            print(f"\n  [OK] {active_count}/{len(strategies)} strategies are active")
            
    except Exception as e:
        print(f"  [ERROR] {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    check_signal_config()
    check_killzone_status()
    analyze_strategy_diagnostics()
