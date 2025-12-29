
import MetaTrader5 as mt5
import sys
import os
from datetime import datetime, timezone, timedelta
import pandas as pd

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from services.asset_service import AssetService

def safe_print(msg):
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode('utf-8', errors='ignore').decode('utf-8'))

def test_market_status():
    print("="*80)
    print("MARKET STATUS DIAGNOSTIC TOOL")
    print(f"Time: {datetime.now()}")
    print("="*80)

    if not mt5.initialize():
        print("❌ MT5 Initialization failed")
        return

    # Check connection
    print(f"MT5 Version: {mt5.version()}")
    print(f"Account: {mt5.account_info().login}")
    
    # Check mt5 attributes
    print(f"\nMT5 Methods/Attributes containing 'session':")
    print([x for x in dir(mt5) if 'session' in x])

    # 1. Calibrate Server Time
    utc_now = datetime.now(timezone.utc)
    ref_tick = mt5.symbol_info_tick("EURUSD")
    server_offset = 0
    if ref_tick:
        raw_offset = ref_tick.time - utc_now.timestamp()
        if 0 <= raw_offset <= 14 * 3600:
            server_offset = raw_offset
    
    print(f"Estimated Server Offset: {server_offset/3600:.2f} hours")
    server_time = utc_now + timedelta(seconds=int(server_offset))
    print(f"Estimated Server Time: {server_time}")
    print(f"Weekday: {server_time.weekday()} (0=Mon, 6=Sun)")

    # Get all visible symbols
    visible_symbols_objs = mt5.symbols_get(group="*")
    # Map name -> obj
    visible_symbols = {s.name: s for s in visible_symbols_objs}
    print(f"\nVisible Symbols Count: {len(visible_symbols)}")

    asset_service = AssetService() 
    # Mock mt5 service connection for asset_service
    class MockMT5:
        connected = True
    asset_service.mt5_service = MockMT5()

    print("\n" + "-"*100)
    print(f"{'SYMBOL':<15} | {'MODE':<10} | {'SESSIONS (TRADE)':<30} | {'IS_OPEN?':<10} | {'REASON/NOTES'}")
    print("-"*100)
    
    # Augmented target list with search terms
    search_terms = ["PLTR", "PALANTIR", "STX", "SEAGATE", "TSLA", "TESLA", "AAPL", "EURUSD", "BTCUSD"]
    
    processed_symbols = set()

    for term in search_terms:
        # Find match
        found_symbol = None
        
        # 1. Exact match in visible keys
        if term in visible_symbols:
            found_symbol = term
            
        # 2. Case insensitive match (name)
        if not found_symbol:
            for name in visible_symbols:
                if name.upper() == term.upper():
                    found_symbol = name
                    break
        
        # 3. Description match (contains)
        if not found_symbol:
            for name, s in visible_symbols.items():
                if term.upper() in s.description.upper() or term.upper() in s.path.upper():
                    found_symbol = name
                    break
                    
        if not found_symbol:
            print(f"{term:<15} | {'NOT FOUND':<10} | {'-':<30} | {'-':<10} | ❌ Not in Market Watch?")
            continue
            
        if found_symbol in processed_symbols:
            continue
        processed_symbols.add(found_symbol)
        
        info = mt5.symbol_info(found_symbol)
        trade_mode = info.trade_mode
        trade_mode_str = {0:'DISABLED', 1:'LONGONLY', 2:'SHORTONLY', 3:'CLOSEONLY', 4:'FULL'}.get(trade_mode, str(trade_mode))
        
        # Try to get sessions using whatever method exists
        sessions_trade = None
        if hasattr(mt5, 'symbol_info_sessiontrade'):
            sessions_trade = mt5.symbol_info_sessiontrade(found_symbol, server_time.weekday())
        elif hasattr(mt5, 'symbol_info_session_trade'):
            sessions_trade = mt5.symbol_info_session_trade(found_symbol, server_time.weekday())
        
        sessions_str = ""
        if sessions_trade:
             for i, session in enumerate(sessions_trade):
                # Check if it's tuple or object
                if hasattr(session, 'session_start'):
                    start = session.session_start
                    end = session.session_end
                else:
                    # tuple (start, end)
                    start, end = session
                
                start_h = start // 3600
                start_m = (start % 3600) // 60
                end_h = end // 3600
                end_m = (end % 3600) // 60
                sessions_str += f"{start_h:02}:{start_m:02}-{end_h:02}:{end_m:02} "
        else:
             sessions_str = "None"
             
        # Run AssetLogic
        is_open = asset_service.is_market_open(found_symbol)
        
        is_stock = (len(found_symbol) <= 6 and '/' not in found_symbol and not any(c.isdigit() for c in found_symbol))
        
        notes = f"Matched '{term}' -> '{found_symbol}' | PATH:{'Session' if sessions_trade else 'Heuristic'} | Stock? {is_stock}"

        safe_print(f"{found_symbol:<15} | {trade_mode_str:<10} | {sessions_str[:30]:<30} | {str(is_open):<10} | {notes}")

    print("-"*100)
    
    mt5.shutdown()

if __name__ == "__main__":
    test_market_status()
