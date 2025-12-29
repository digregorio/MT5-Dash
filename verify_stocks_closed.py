
import unittest.mock
from unittest.mock import MagicMock
import sys
from datetime import datetime, timezone, timedelta

# Mock MT5 to calculate Server Time (Monday 04:xx)
mock_mt5 = MagicMock()
sys.modules['MetaTrader5'] = mock_mt5

from services.asset_service import AssetService

def verify_stocks_closed():
    print("Verifying Stock Market Status (Expected: CLOSED)...")
    
    # Setup Service
    service = AssetService(mt5_service=MagicMock())
    
    # Mock Symbol Info for TESLA
    mock_info = MagicMock()
    mock_info.trade_mode = 4
    # Simulate valid "session exists" but we rely on fallback since we mock sessions as empty or check fallback
    mock_info.session_trade = False # Force fallback logic
    
    # Mock Server Time (Tick)
    # Current Local: ~Sun 23:59 (UTC-3)
    # UTC: Mon 02:59
    # Server (UTC+2): Mon 04:59
    
    now_utc = datetime.now(timezone.utc)
    server_offset = timedelta(hours=2) # Assume UTC+2
    server_time = now_utc + server_offset
    
    # Tick time must be timestamp
    mock_tick = MagicMock()
    mock_tick.time = server_time.timestamp()
    mock_mt5.symbol_info_tick.return_value = mock_tick
    mock_mt5.symbol_info.return_value = mock_info
    
    try:
        is_open = service.is_market_open("TESLA")
        print(f"Time (Server): {server_time}")
        print(f"TESLA Open? {is_open}")
        
        if is_open is False:
            print("SUCCESS: TESLA is CLOSED.")
        else:
            print("FAILURE: TESLA is OPEN (Should be Closed).")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    verify_stocks_closed()
