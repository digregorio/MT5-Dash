#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FORENSIC INVESTIGATION: Signal Generation Pipeline
===================================================
This script performs a comprehensive diagnostic of the entire signal pipeline
from data fetching through strategy execution to alert delivery.

Run this script to identify where signals are being blocked.

Usage: py tests/forensic_signal_pipeline.py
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

# Configure detailed logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(levelname)s | %(name)s | %(message)s'
)
logger = logging.getLogger("ForensicAnalysis")

# Use ASCII-safe markers
OK = "[OK]"
FAIL = "[FAIL]"
WARN = "[WARN]"
SIGNAL = "[SIGNAL]"
BLOCK = "[BLOCKED]"

# ============================================================================
# PHASE 1: Environment & Configuration Check
# ============================================================================

def check_environment():
    """Check if all required components are available."""
    print("\n" + "="*80)
    print("PHASE 1: ENVIRONMENT CHECK")
    print("="*80)
    
    issues = []
    
    # Check data directory
    data_dir = Path("data")
    if not data_dir.exists():
        issues.append(f"{FAIL} Data directory does not exist")
        data_dir.mkdir(exist_ok=True)
        print("   Created data directory")
    else:
        print(f"{OK} Data directory exists")
    
    # Check smart_money_signals.json
    signals_file = data_dir / "smart_money_signals.json"
    if signals_file.exists():
        try:
            with open(signals_file, 'r', encoding='utf-8') as f:
                signals = json.load(f)
            print(f"{OK} Signals file exists with {len(signals)} signals")
            
            # Check last signal timestamp
            if signals:
                signals.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
                last_ts = signals[0].get('timestamp', 'N/A')
                last_strategy = signals[0].get('strategy_name', 'N/A')
                last_symbol = signals[0].get('symbol', 'N/A')
                print(f"   Last signal: {last_ts}")
                print(f"   Last symbol: {last_symbol}")
                print(f"   Last strategy: {last_strategy}")
                
                # Check if signals are stale (more than 24h old)
                try:
                    last_dt = datetime.fromisoformat(last_ts)
                    age = datetime.now() - last_dt
                    if age > timedelta(hours=24):
                        issues.append(f"{WARN} Last signal is {age.days} days, {age.seconds//3600} hours old")
                    else:
                        print(f"   Age: {age.seconds//3600}h {(age.seconds%3600)//60}m ago")
                except:
                    pass
        except json.JSONDecodeError:
            issues.append(f"{FAIL} Signals file is corrupted")
    else:
        print(f"{WARN} Signals file does not exist (will be created on first signal)")
    
    # Check smart_money_config.json
    config_file = data_dir / "smart_money_config.json"
    if config_file.exists():
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                config = json.load(f)
            print(f"{OK} Smart Money config exists")
            print(f"   signal_alerts_enabled: {config.get('signal_alerts_enabled', 'NOT SET')}")
            print(f"   default_timeframe: {config.get('default_timeframe', 'NOT SET')}")
            print(f"   default_candles_count: {config.get('default_candles_count', 'NOT SET')}")
            print(f"   watchlist_scan_interval_s: {config.get('watchlist_scan_interval_s', 60)}")
            
            if not config.get('signal_alerts_enabled', True):
                issues.append(f"{FAIL} signal_alerts_enabled is FALSE - signals are disabled!")
        except json.JSONDecodeError:
            issues.append(f"{FAIL} Smart Money config file is corrupted")
    else:
        issues.append(f"{WARN} Smart Money config file does not exist")
    
    # Check watchlist
    watchlist_file = data_dir / "watchlist.json"
    if watchlist_file.exists():
        try:
            with open(watchlist_file, 'r', encoding='utf-8') as f:
                watchlist = json.load(f)
            print(f"{OK} Watchlist exists with {len(watchlist)} symbols")
            if not watchlist:
                issues.append(f"{FAIL} Watchlist is EMPTY - no symbols to scan!")
        except:
            issues.append(f"{FAIL} Watchlist file is corrupted")
    else:
        issues.append(f"{FAIL} Watchlist file does not exist")
    
    return issues


# ============================================================================
# PHASE 2: MT5 Connection & Data Check
# ============================================================================

def check_mt5_connection():
    """Check if MT5 is connected and data is available."""
    print("\n" + "="*80)
    print("PHASE 2: MT5 CONNECTION & DATA CHECK")
    print("="*80)
    
    issues = []
    
    try:
        import MetaTrader5 as mt5
        
        if not mt5.initialize():
            issues.append(f"{FAIL} MT5 failed to initialize - is terminal running?")
            print(f"{FAIL} MT5 initialization failed")
            return issues
        
        print(f"{OK} MT5 initialized successfully")
        
        # Get account info
        account = mt5.account_info()
        if account:
            print(f"   Account: {account.login}")
            print(f"   Server: {account.server}")
            print(f"   Balance: {account.balance}")
        
        # Test data fetch
        test_symbol = "EURUSD"
        rates = mt5.copy_rates_from_pos(test_symbol, mt5.TIMEFRAME_M15, 0, 10)
        if rates is not None:
            print(f"{OK} Data fetch working (got {len(rates)} bars for {test_symbol})")
        else:
            issues.append(f"{FAIL} Failed to fetch data for {test_symbol}")
        
        # Check if market is open
        tick = mt5.symbol_info_tick(test_symbol)
        if tick:
            tick_time = datetime.fromtimestamp(tick.time)
            print(f"   Last tick: {tick_time}")
            
            age = datetime.now() - tick_time
            if age > timedelta(minutes=5):
                issues.append(f"{WARN} Last tick is {age.seconds//60} minutes old - market might be closed")
        
    except ImportError:
        issues.append(f"{FAIL} MetaTrader5 package not installed")
    except Exception as e:
        issues.append(f"{FAIL} MT5 error: {e}")
    
    return issues


# ============================================================================
# PHASE 3: Strategy Factory Check
# ============================================================================

def check_strategy_factory():
    """Check if strategies are properly registered and instantiable."""
    print("\n" + "="*80)
    print("PHASE 3: STRATEGY FACTORY CHECK")
    print("="*80)
    
    issues = []
    
    try:
        from services.strategy_factory import StrategyFactory
        
        # Get available strategies
        strategies = StrategyFactory.get_available_strategies()
        print(f"{OK} {len(strategies)} strategies registered:")
        for name, display in strategies.items():
            print(f"   - {name}: {display}")
        
        # Try to instantiate each strategy
        print("\n   Testing strategy instantiation:")
        for strategy_name in strategies.keys():
            try:
                strategy = StrategyFactory.create_strategy(strategy_name)
                if strategy is None:
                    issues.append(f"{FAIL} {strategy_name}: create_strategy returned None")
                    print(f"   {FAIL} {strategy_name}: returned None")
                else:
                    # Check required methods
                    has_check_entry = hasattr(strategy, 'check_entry')
                    has_prepare_data = hasattr(strategy, 'prepare_data')
                    status = OK if has_check_entry else FAIL
                    print(f"   {status} {strategy_name}: check_entry={has_check_entry}, prepare_data={has_prepare_data}")
                    
                    if not has_check_entry:
                        issues.append(f"{FAIL} {strategy_name} missing check_entry method!")
            except Exception as e:
                issues.append(f"{FAIL} {strategy_name}: instantiation failed - {e}")
                print(f"   {FAIL} {strategy_name}: {e}")
                
    except Exception as e:
        issues.append(f"{FAIL} Failed to import StrategyFactory: {e}")
        import traceback
        traceback.print_exc()
    
    return issues


# ============================================================================
# PHASE 4: Signal Generation Test
# ============================================================================

def test_signal_generation():
    """Test if strategies can generate signals with real data."""
    print("\n" + "="*80)
    print("PHASE 4: SIGNAL GENERATION TEST")
    print("="*80)
    
    issues = []
    
    try:
        import MetaTrader5 as mt5
        import pandas as pd
        from services.strategy_factory import StrategyFactory
        
        if not mt5.initialize():
            issues.append(f"{FAIL} MT5 not available for signal test")
            return issues
        
        # Test with common symbols
        test_symbols = ["EURUSD", "XAUUSD", "BTCUSD"]
        timeframe = mt5.TIMEFRAME_M15
        
        strategies = StrategyFactory.get_available_strategies()
        
        for symbol in test_symbols:
            # Check if symbol exists
            info = mt5.symbol_info(symbol)
            if info is None:
                print(f"{WARN} {symbol}: Symbol not available in terminal")
                continue
            
            # Fetch data
            rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, 1000)
            if rates is None or len(rates) < 100:
                print(f"{WARN} {symbol}: Insufficient data")
                continue
            
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            print(f"\n   Testing {symbol} ({len(df)} bars):")
            
            signals_found = 0
            
            for strategy_name in strategies.keys():
                try:
                    strategy = StrategyFactory.create_strategy(strategy_name)
                    if strategy is None:
                        continue
                    
                    # Prepare data
                    df_copy = df.copy()
                    if hasattr(strategy, 'prepare_data'):
                        result = strategy.prepare_data(df_copy)
                        if isinstance(result, tuple):
                            df_prepared = result[0]
                        else:
                            df_prepared = result
                    else:
                        df_prepared = df_copy
                    
                    if df_prepared is None or df_prepared.empty:
                        print(f"      {WARN} {strategy_name}: prepare_data returned empty")
                        continue
                    
                    # Check entry at last bar
                    signal = None
                    try:
                        signal = strategy.check_entry(
                            df_entry=df_prepared,
                            symbol=symbol,
                            idx=-1
                        )
                    except TypeError:
                        # Some strategies have different signatures
                        try:
                            signal = strategy.check_entry(df_prepared, symbol=symbol)
                        except:
                            pass
                    
                    if signal:
                        signals_found += 1
                        action = getattr(signal, 'action', '?')
                        entry = getattr(signal, 'entry_price', 0)
                        print(f"      {SIGNAL} {strategy_name}: {action} @ {entry:.5f}")
                    else:
                        # Try diagnose_entry if available
                        if hasattr(strategy, 'diagnose_entry'):
                            try:
                                diag = strategy.diagnose_entry(df_entry=df_prepared, idx=-1)
                                if diag and hasattr(diag, 'filters'):
                                    failed_filters = [f.name for f in diag.filters if not f.passed]
                                    if failed_filters:
                                        print(f"      {BLOCK} {strategy_name}: {failed_filters[:2]}")
                                    else:
                                        print(f"      {BLOCK} {strategy_name}: All filters passed, no signal")
                                else:
                                    print(f"      {BLOCK} {strategy_name}: No entry (no diagnostics)")
                            except Exception as e:
                                print(f"      {BLOCK} {strategy_name}: (diagnose error)")
                        else:
                            print(f"      {BLOCK} {strategy_name}: No entry")
                            
                except Exception as e:
                    print(f"      {FAIL} {strategy_name}: Error - {str(e)[:50]}")
            
            print(f"   --> {signals_found}/{len(strategies)} strategies generated signals")
            
            if signals_found == 0:
                issues.append(f"{WARN} {symbol}: No signals from any strategy")
                
    except Exception as e:
        issues.append(f"{FAIL} Signal generation test failed: {e}")
        import traceback
        traceback.print_exc()
    
    return issues


# ============================================================================
# PHASE 5: RealtimeScanner Simulation
# ============================================================================

def simulate_realtime_scan():
    """Simulate what RealtimeScanner does."""
    print("\n" + "="*80)
    print("PHASE 5: REALTIME SCANNER SIMULATION")
    print("="*80)
    
    issues = []
    
    try:
        from pathlib import Path
        
        # Load watchlist
        watchlist_file = Path("data/watchlist.json")
        if not watchlist_file.exists():
            issues.append(f"{FAIL} No watchlist file")
            return issues
        
        with open(watchlist_file, 'r', encoding='utf-8') as f:
            watchlist = json.load(f)
        
        if not watchlist:
            issues.append(f"{FAIL} Watchlist is empty")
            return issues
        
        print(f"   Watchlist: {watchlist[:5]}{'...' if len(watchlist) > 5 else ''}")
        
        # Load config
        config_file = Path("data/smart_money_config.json")
        if config_file.exists():
            with open(config_file, 'r', encoding='utf-8') as f:
                sm_config = json.load(f)
        else:
            sm_config = {"default_timeframe": "H1", "default_candles_count": 1000}
        
        # Check signal_alerts_enabled
        if not sm_config.get("signal_alerts_enabled", True):
            issues.append(f"{FAIL} CRITICAL: signal_alerts_enabled is FALSE!")
            print(f"{FAIL} CRITICAL: signal_alerts_enabled is FALSE - no signals will be generated!")
            return issues
        
        # Simulate market open check
        from services.asset_service import AssetService
        from services.mt5_service import MT5Service
        from services.data_storage import DataStorage
        
        mt5_service = MT5Service()
        mt5_service.initialize()
        
        data_storage = DataStorage()
        asset_service = AssetService(mt5_service, data_storage)
        
        # Test market open for each symbol
        print("\n   Market Status:")
        closed_count = 0
        for symbol in watchlist[:10]:  # Test first 10
            is_open = asset_service.is_market_open(symbol)
            status = "OPEN" if is_open else "CLOSED"
            print(f"      {symbol}: {status}")
            if not is_open:
                closed_count += 1
        
        if closed_count == len(watchlist[:10]):
            issues.append(f"{WARN} ALL symbols have market closed - signals won't be generated")
        
        # Test killzone check
        from services.schedule_config import get_current_ny_hour, is_strategy_active
        
        ny_hour = get_current_ny_hour()
        print(f"\n   Current NY Hour: {ny_hour}")
        
        from services.strategy_factory import StrategyFactory
        strategies = StrategyFactory.get_available_strategies()
        
        print("   Strategy Killzone Status:")
        inactive_count = 0
        for strategy_name in strategies.keys():
            is_active = is_strategy_active(strategy_name, ny_hour)
            status = "ACTIVE" if is_active else "INACTIVE"
            print(f"      {strategy_name}: {status}")
            if not is_active:
                inactive_count += 1
        
        if inactive_count == len(strategies):
            issues.append(f"{WARN} ALL strategies are outside killzone - signals will be discarded")
        
    except Exception as e:
        issues.append(f"{FAIL} Realtime simulation failed: {e}")
        import traceback
        traceback.print_exc()
    
    return issues


# ============================================================================
# PHASE 6: Alert Service Check
# ============================================================================

def check_alert_service():
    """Check if AlertService is properly configured."""
    print("\n" + "="*80)
    print("PHASE 6: ALERT SERVICE CHECK")
    print("="*80)
    
    issues = []
    
    try:
        from services.alert_service import AlertService
        from services.data_storage import DataStorage
        
        data_storage = DataStorage()
        alert_service = AlertService(data_storage)
        
        print(f"{OK} AlertService instantiated")
        
        # Check ntfy configuration
        try:
            from config import NTFY_TOPIC
            if NTFY_TOPIC:
                print(f"{OK} NTFY configured: topic={NTFY_TOPIC}")
            else:
                print(f"{WARN} NTFY not configured - mobile notifications disabled")
        except ImportError:
            print(f"{WARN} NTFY_TOPIC not in config")
        
    except Exception as e:
        issues.append(f"{FAIL} AlertService check failed: {e}")
    
    return issues


# ============================================================================
# PHASE 7: Deep Strategy Diagnosis
# ============================================================================

def deep_strategy_diagnosis():
    """Deep dive into why strategies might not be generating signals."""
    print("\n" + "="*80)
    print("PHASE 7: DEEP STRATEGY DIAGNOSIS")
    print("="*80)
    
    issues = []
    
    try:
        import MetaTrader5 as mt5
        import pandas as pd
        from services.strategy_factory import StrategyFactory
        
        if not mt5.initialize():
            return issues
        
        # Pick a symbol that should have data
        symbol = "EURUSD"
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 0, 1000)
        if rates is None:
            return issues
        
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        
        print(f"\n   Deep diagnosis for {symbol}:")
        print(f"   Data range: {df['time'].iloc[0]} to {df['time'].iloc[-1]}")
        print(f"   Last close: {df['close'].iloc[-1]}")
        
        strategies = StrategyFactory.get_available_strategies()
        
        for strategy_name in ['IVRStrategy', 'MeanReversionStrategy', 'VolatilityBreakoutStrategy']:
            if strategy_name not in strategies:
                continue
                
            print(f"\n   --- {strategy_name} ---")
            
            try:
                strategy = StrategyFactory.create_strategy(strategy_name)
                if strategy is None:
                    print(f"   {FAIL} Could not create strategy")
                    continue
                
                df_copy = df.copy()
                if hasattr(strategy, 'prepare_data'):
                    result = strategy.prepare_data(df_copy)
                    if isinstance(result, tuple):
                        df_prepared = result[0]
                    else:
                        df_prepared = result
                else:
                    df_prepared = df_copy
                
                # Check diagnose_entry
                if hasattr(strategy, 'diagnose_entry'):
                    diag = strategy.diagnose_entry(df_entry=df_prepared, idx=-1)
                    if diag and hasattr(diag, 'filters'):
                        print(f"   Filters:")
                        for f in diag.filters:
                            status = "PASS" if f.passed else "FAIL"
                            detail = f.detail[:60] if hasattr(f, 'detail') and f.detail else ""
                            print(f"      [{status}] {f.name}: {detail}")
                else:
                    print(f"   No diagnose_entry method")
                    
            except Exception as e:
                print(f"   {FAIL} Error: {e}")
                
    except Exception as e:
        issues.append(f"{FAIL} Deep diagnosis failed: {e}")
        import traceback
        traceback.print_exc()
    
    return issues


# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main():
    print("\n" + "="*80)
    print("  FORENSIC INVESTIGATION: SIGNAL GENERATION PIPELINE")
    print("  Timestamp:", datetime.now().isoformat())
    print("="*80)
    
    all_issues = []
    
    # Run all phases
    all_issues.extend(check_environment())
    all_issues.extend(check_mt5_connection())
    all_issues.extend(check_strategy_factory())
    all_issues.extend(test_signal_generation())
    all_issues.extend(simulate_realtime_scan())
    all_issues.extend(check_alert_service())
    all_issues.extend(deep_strategy_diagnosis())
    
    # Summary
    print("\n" + "="*80)
    print("INVESTIGATION SUMMARY")
    print("="*80)
    
    if not all_issues:
        print(f"\n{OK} NO CRITICAL ISSUES FOUND")
        print("   The pipeline appears to be working correctly.")
        print("   Signals may be blocked by legitimate filter conditions.")
    else:
        print(f"\n{WARN} {len(all_issues)} ISSUE(S) FOUND:\n")
        for i, issue in enumerate(all_issues, 1):
            print(f"   {i}. {issue}")
    
    print("\n" + "="*80)
    print("RECOMMENDATIONS")
    print("="*80)
    print("""
1. If signal_alerts_enabled is FALSE:
   -> Go to Smart Money tab and enable "Enable Signal Alerts"

2. If all markets are CLOSED:
   -> Wait for market hours (Forex: Sunday 22:00 - Friday 22:00 UTC)

3. If all strategies are INACTIVE (outside killzone):
   -> Wait for active trading sessions (e.g., London: 07:00-17:00 UTC)

4. If no strategy generates signals:
   -> Check diagnose_entry output for filter conditions blocking signals
   -> Review individual strategy parameters in the backtest UI

5. If MT5 is not connected:
   -> Ensure MetaTrader 5 terminal is running and logged in
   -> Enable "Allow algorithmic trading" in MT5 settings
""")


if __name__ == "__main__":
    main()
