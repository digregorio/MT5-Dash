import MetaTrader5 as mt5
import inspect

if not mt5.initialize():
    print("Failed to initialize MT5")
    exit()

print("MT5 Version:", mt5.version()) # Use version() function if __version__ is not accurate
attributes = dir(mt5)
for attr in sorted(attributes):
    if not attr.startswith('_'):
        print(attr)

mt5.shutdown()
