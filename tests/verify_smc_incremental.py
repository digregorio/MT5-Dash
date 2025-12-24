import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.smart_money_automation.engine import SMCEngine
from services.smart_money_automation.state import SMCState
from services.smart_money_automation.models_smc import Bias

def create_synthetic_data(length=300):
    """Create synthetic OHLCV data with clear trends"""
    dates = [datetime(2023, 1, 1) + timedelta(minutes=15*i) for i in range(length)]
    
    # Create a ZigZag pattern to force swing highs/lows
    # Up 20 bars, Down 20 bars, repeat
    
    close = []
    price = 1000.0
    direction = 1
    
    for i in range(length):
        if i % 30 == 0:
            direction *= -1
            
        noise = np.random.normal(0, 0.2)
        price += (direction * 2.0) + noise
        close.append(price)
        
    df = pd.DataFrame({
        'time': dates,
        'open': close, 
        'high': [c + 1 for c in close], 
        'low': [c - 1 for c in close],
        'close': close,
        'volume': 100
    })
    return df

def run_test():
    print("Running SMC Engine Incremental Verification...")
    
    df = create_synthetic_data(300)
    engine = SMCEngine(swing_size=10, internal_size=5) # Small sizes for faster signals
    state = SMCState()
    
    # Step 1: Process initial window [0..150]
    print("\n--- Step 1: Initial Window [0..150] ---")
    window1 = df.iloc[0:151]
    engine.process_dataframe(state, window1)
    
    struct_count_1 = len(state.swing_structures)
    print(f"Swing Structures found: {struct_count_1}")
    print(f"Last processed bar: {state.last_bar_time}")
    
    if struct_count_1 == 0:
        print("WARNING: No structures found in initial window. Tweaking test params might be needed.")
    
    # Step 2: Process overlapping window [50..152] (Shifted entirely but overlaps)
    # The engine should receive a window that includes old data + new data
    # Standard implementation: process_dataframe receives [idx-size : idx]
    
    print("\n--- Step 2: Overlapping Window [0..152] ---")
    # We send the WHOLE history up to 152 to simulate "expanding" history or just next step
    # Real use case: backtester sends [0..152], [0..153] etc... OR [52..152]
    # Let's test the overlap: [0..152]
    window2 = df.iloc[0:153]
    engine.process_dataframe(state, window2)
    
    struct_count_2 = len(state.swing_structures)
    print(f"Swing Structures found: {struct_count_2}")
    
    # Verify no duplication was added from the first 150 bars
    # If logic is broken, we might see double the structures
    # If logic is correct, we should see maybe 0 or 1 new structure if 151-152 triggered one.
    
    diff = struct_count_2 - struct_count_1
    print(f"New structures added: {diff}")
    
    # Check for duplicates in list
    if struct_count_2 > 0:
        times = [s.time for s in state.swing_structures]
        if len(times) != len(set(times)):
            print("FAILURE: Duplicate structures detected based on timestamp!")
            # Print duplicates
            seen = set()
            dupes = []
            for x in times:
                if x in seen:
                    dupes.append(x)
                seen.add(x)
            print(f"Duplicate timestamps: {dupes}")
            sys.exit(1)
        else:
            print("SUCCESS: No duplicate timestamps found.")
            
    # Step 3: FVG Verification
    fvg_count = len(state.fair_value_gaps)
    print(f"\nFVGs found: {fvg_count}")
    if fvg_count > 0:
        times = [f.time for f in state.fair_value_gaps]
        if len(times) != len(set(times)):
             print("FAILURE: Duplicate FVGs detected!")
             sys.exit(1)
        else:
             print("SUCCESS: No duplicate FVGs found.")

    print("\nTest passed!")

if __name__ == "__main__":
    run_test()
