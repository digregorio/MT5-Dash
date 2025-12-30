import MetaTrader5 as mt5
import inspect

print("MT5 Version:", mt5.__version__)
attributes = dir(mt5)
calendar_attrs = [a for a in attributes if 'calendar' in a.lower()]
print("Calendar related attributes:", calendar_attrs)

# Also list all non-private attributes to see if we missed anything
all_attrs = [a for a in attributes if not a.startswith('_')]
print("All public attributes:", all_attrs)
