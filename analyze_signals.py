
import json
import collections

try:
    with open('data/smart_money_signals.json', 'r') as f:
        signals = json.load(f)
        
    print(f"Total signals loaded: {len(signals)}")
    
    # 1. Check for Duplicates
    # Unique key: Symbol + Timestamp + Strategy
    seen = set()
    duplicates = []
    unique_signals = []
    
    for sig in signals:
        # Normalize timestamp format if needed or just use string
        key = (sig.get('symbol'), sig.get('timestamp'), sig.get('strategy_name'))
        if key in seen:
            duplicates.append(key)
        else:
            seen.add(key)
            unique_signals.append(sig)
            
    print(f"Duplicates found: {len(duplicates)}")
    if duplicates:
        print(f"Sample duplicate: {duplicates[0]}")
        
    print(f"Unique signals remaining: {unique_signals}")
    
    # 2. Strategy Distribution
    counts = collections.defaultdict(int)
    for sig in unique_signals:
        counts[sig.get('strategy_name', 'Unknown')] += 1
        
    print("\nDistribution:")
    for k, v in counts.items():
        print(f"  {k}: {v}")

except Exception as e:
    print(f"Error: {e}")
