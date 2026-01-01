
import json
try:
    with open('data/smart_money_signals.json') as f:
        data = json.load(f)
        print(f"Total: {len(data)}")
        if data:
            print(f"Strategy Name [0]: {data[0].get('strategy_name', 'MISSING')}")
            res = [s for s in data if "VolatilityBreakout" in s.get('strategy_name', '')]
            print(f"VB Signals Count: {len(res)}")
        else:
            print("Data empty")
except Exception as e:
    print(e)
