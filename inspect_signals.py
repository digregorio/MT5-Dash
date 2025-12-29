
import json
from datetime import datetime
import os

FILE_PATH = "data/smart_money_signals.json"

def inspect_signals():
    if not os.path.exists(FILE_PATH):
        print(f"File not found: {FILE_PATH}")
        return

    try:
        with open(FILE_PATH, 'r') as f:
            signals = json.load(f)
            
        print(f"Total signals: {len(signals)}")
        
        # Sort by timestamp descending
        signals.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        
        print("\n--- Stock Signals (Targeted) ---")
        targets = ['APPLE', 'TESLA', 'AAPL', 'TSLA']
        count = 0
        for s in signals:
            sym = s.get('symbol', '').upper()
            if any(t in sym for t in targets):
                ts = s.get('timestamp')
                status = s.get('status')
                print(f"[{ts}] {sym} - {status}")
                count += 1
                if count >= 10: break
        
        if count == 0:
            print("No signals found for target stocks.")
            
    except Exception as e:
        print(f"Error reading signals: {e}")

if __name__ == "__main__":
    inspect_signals()
