import MetaTrader5 as mt5
import time
from datetime import datetime, timedelta
import pytz

def check_timezone():
    if not mt5.initialize():
        print("MT5 initialization failed")
        return

    print("=== Timezone Diagnostics ===")
    
    # 1. System Time
    sys_time_local = datetime.now()
    sys_time_utc = datetime.utcnow()
    print(f"System Local Time: {sys_time_local}")
    print(f"System UTC Time:   {sys_time_utc}")
    
    # 2. MT5 Server Time
    # Try to get a tick from a liquid symbol
    symbol = "EURUSD"
    tick = mt5.symbol_info_tick(symbol)
    
    if tick:
        tick_time = datetime.fromtimestamp(tick.time, tz=pytz.UTC)
        print(f"Tick Time (UTC):   {tick_time}")
        print(f"Tick Time (raw):   {tick.time}")
        print(f"Tick Time MSC:     {tick.time_msc}")
    else:
        print("Could not get tick for EURUSD")

    # 3. Session Info
    current_weekday = sys_time_local.weekday()
    print(f"Current Weekday (Local): {current_weekday} (0=Mon, 6=Sun)")
    
    sessions = mt5.symbol_info_sessiontrade(symbol, current_weekday)
    print(f"Sessions for {symbol} on weekday {current_weekday}: {sessions}")
    
    # Check next day if today is empty
    next_weekday = (current_weekday + 1) % 7
    sessions_next = mt5.symbol_info_sessiontrade(symbol, next_weekday)
    print(f"Sessions for {symbol} on weekday {next_weekday}: {sessions_next}")

    mt5.shutdown()

if __name__ == "__main__":
    check_timezone()
