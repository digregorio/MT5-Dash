
import MetaTrader5 as mt5
from datetime import datetime, timedelta
import pandas as pd
from config import MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, MT5_PATH

def test_calendar():
    # Initialize connection using config values
    init_params = {}
    if MT5_PATH: init_params['path'] = MT5_PATH
    if MT5_LOGIN: init_params['login'] = MT5_LOGIN
    if MT5_PASSWORD: init_params['password'] = MT5_PASSWORD
    if MT5_SERVER: init_params['server'] = MT5_SERVER
    
    if not mt5.initialize(**init_params):
        print(f"initialize() failed, error code = {mt5.last_error()}")
        return

    print(f"Connected to {mt5.account_info().server}")

    # Get calendar events for this week
    # Note: explicit time range from now
    now = datetime.now()
    start = now - timedelta(days=1)
    end = now + timedelta(days=7)

    print(f"Fetching calendar from {start} to {end}...")

    try:
        # Note: function names might vary slightly by version, using standard ones
        events = mt5.calendar_value_history(start, end)
        
        if events is None:
             print(f"calendar_value_history returning None. Error: {mt5.last_error()}")
             # Try alternative: calendar_value_history_by_country or just checking if functions exist
        elif len(events) == 0:
             print("calendar_value_history returned empty list.")
        else:
             print(f"Found {len(events)} events.")
             # Convert to list of dicts for pretty print
             print(events[0])
             
             # Also check if we can get event details (importance is usually in the event metadata, not just value history)
             # value_history links to event_id. We need event_id to get importance.
             
             # Let's try getting all *event names/metadata* to see importance
             # calendar_events() returns the static descriptions
             meta_events = mt5.calendar_events()
             if meta_events:
                 print(f"Found {len(meta_events)} event protocols (metadata).")
                 # Check first one
                 print(f"First metadata: {meta_events[0]}")
             else:
                 print("Could not fetch calendar_events() (metadata)")

    except Exception as e:
        print(f"Exception during calendar access: {e}")
        # Check if attribute exists
        if not hasattr(mt5, 'calendar_value_history'):
            print("MetaTrader5 package does not have calendar_value_history attribute.")

    mt5.shutdown()

if __name__ == "__main__":
    test_calendar()
