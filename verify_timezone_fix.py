"""
Deep Timezone Verification Script - Fixed Unicode
"""

import MetaTrader5 as mt5
from datetime import datetime, timezone
import pytz

def verify_timezone_fix():
    print("=" * 60)
    print("TIMEZONE VERIFICATION")
    print("=" * 60)
    
    if not mt5.initialize():
        print("X MT5 initialization failed")
        return
    
    # 1. System times
    berlin_now = datetime.now()
    utc_now = datetime.now(timezone.utc)
    
    print(f"\n1. SYSTEM TIMES:")
    print(f"   Berlin (local):     {berlin_now.strftime('%H:%M:%S')} (should be ~12:4X)")
    print(f"   UTC:                {utc_now.strftime('%H:%M:%S')} (should be ~11:4X)")
    
    # 2. MT5 tick time (raw)
    tick = mt5.symbol_info_tick("EURUSD")
    if tick:
        # Raw conversion (what MT5 gives us)
        naive_time = datetime.fromtimestamp(tick.time)
        print(f"\n2. MT5 TICK TIME (raw):")
        print(f"   tick.time (Unix):   {tick.time}")
        print(f"   fromtimestamp():    {naive_time.strftime('%H:%M:%S')}")
        
        # Calculate actual offset
        offset_hours = (naive_time.replace(tzinfo=None) - utc_now.replace(tzinfo=None)).total_seconds() / 3600
        print(f"   Calculated offset:  UTC+{offset_hours:.1f}")
        
        if 1.5 <= offset_hours <= 2.5:
            print(f"   [OK] Server is UTC+2 (EET winter)")
        elif 2.5 < offset_hours <= 3.5:
            print(f"   [OK] Server is UTC+3 (EEST summer or broker setting)")
        else:
            print(f"   [?] Unusual offset: {offset_hours:.1f}h")
    else:
        print("X Could not get tick")
    
    # 3. TimeService results
    try:
        from core.time_service import TimeService, MT5_TZ, NY_TZ, UTC_TZ
        
        mt5_time = TimeService.get_mt5_server_time()
        ny_time = TimeService.get_ny_time_from_mt5()
        utc_from_service = TimeService.get_current_utc()
        
        print(f"\n3. TIMESERVICE RESULTS:")
        print(f"   get_mt5_server_time():   {mt5_time.strftime('%H:%M:%S %Z')}")
        print(f"   get_ny_time_from_mt5():  {ny_time.strftime('%H:%M:%S %Z')}")
        print(f"   get_current_utc():       {utc_from_service.strftime('%H:%M:%S %Z')}")
        
        # Check if NY time is reasonable (should be 5-6 hours behind UTC in winter)
        ny_offset = (ny_time.replace(tzinfo=None) - utc_from_service.replace(tzinfo=None)).total_seconds() / 3600
        print(f"   NY offset from UTC:      {ny_offset:.1f}h (should be -5)")
        
        if -6 <= ny_offset <= -4:
            print(f"   [OK] NY time looks correct!")
        else:
            print(f"   [X] NY time offset is wrong!")
            
    except Exception as e:
        print(f"X Error with TimeService: {e}")
        import traceback
        traceback.print_exc()
    
    # 4. Session Service check
    try:
        from services.session_service import SessionService
        
        status = SessionService.get_session_status()
        mt5_display = status['current_mt5_time']
        
        print(f"\n4. SESSION SERVICE:")
        print(f"   current_mt5_time:  {mt5_display}")
        
        # Compare with raw tick time
        if tick:
            raw_hour = naive_time.hour
            display_hour = int(mt5_display.split(':')[0])
            if raw_hour == display_hour:
                print(f"   [OK] Matches raw tick time!")
            else:
                print(f"   [X] MISMATCH! Raw={raw_hour}:XX, Display={display_hour}:XX")
            
    except Exception as e:
        print(f"X Error with SessionService: {e}")
    
    # 5. Summary
    print(f"\n" + "=" * 60)
    print("EXPECTED RELATIONSHIPS (January = Winter Time)")
    print("=" * 60)
    print("""
- Berlin (CET):  UTC + 1 hour
- MT5 (EET):     UTC + 2 hours (or UTC+3 if broker uses summer setting)
- NY (EST):      UTC - 5 hours

MT5 to NY difference: 7 hours (winter) or 8 hours (summer)
""")
    
    mt5.shutdown()

if __name__ == "__main__":
    verify_timezone_fix()
