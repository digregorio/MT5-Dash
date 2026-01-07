import json
import os
from pathlib import Path

DATA_DIR = Path(r"d:\Downloads\MetaTrader Dash\data")
FILES_TO_CHECK = [
    "smart_money_signals.json",
    "price_alerts.json",
    "alert_history.json"
]

found_symbols = set()

for filename in FILES_TO_CHECK:
    path = DATA_DIR / filename
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                
                # Handle list of dicts
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            sym = item.get("symbol")
                            if sym:
                                found_symbols.add(sym)
                                
                # Handle dict of lists (like alerts_config potential structure, though rare for symbol lists)
                elif isinstance(data, dict):
                     # naive check for any value that looks like a symbol
                     pass
                     
        except Exception as e:
            print(f"Error reading {filename}: {e}")

sorted_symbols = sorted(list(found_symbols))
print(f"Found {len(sorted_symbols)} unique symbols:")
print(json.dumps(sorted_symbols))

# Attempt to write to watchlist if it's empty
watchlist_path = DATA_DIR / "watchlist.json"
if watchlist_path.exists() and watchlist_path.stat().st_size <= 5: # Empty list is roughly 2-5 bytes
    with open(watchlist_path, "w", encoding="utf-8") as f:
        json.dump(sorted_symbols, f, indent=2)
    print("Automatically restored watchlist.")
else:
    print("Watchlist not empty, skipping auto-restore.")
