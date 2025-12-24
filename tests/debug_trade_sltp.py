"""Debug the IVR trade to understand SL/TP calculation"""
import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timedelta

mt5.initialize()

# Get data around the trade date - start much earlier
rates = mt5.copy_rates_range('GOLD', mt5.TIMEFRAME_M15, 
    datetime(2025, 12, 9, 0, 0), datetime(2025, 12, 9, 14, 0))
df = pd.DataFrame(rates)
df['time'] = pd.to_datetime(df['time'], unit='s')

# Calculate local_low (rolling 5 bars)
df['local_low'] = df['low'].rolling(window=5, min_periods=5).min()

print('Data around trade entry (09/Dec):')
print('='*100)
for idx in range(len(df)):
    row = df.iloc[idx]
    print(f"{row['time']}: O={row['open']:.2f} H={row['high']:.2f} L={row['low']:.2f} C={row['close']:.2f} | Local_Low={row['local_low']:.2f}" if not pd.isna(row['local_low']) else f"{row['time']}: O={row['open']:.2f} H={row['high']:.2f} L={row['low']:.2f} C={row['close']:.2f} | Local_Low=NaN")

# Find the entry bar
for i in range(len(df)):
    row = df.iloc[i]
    if pd.to_datetime(row['time']).strftime('%Y-%m-%d %H:%M') == '2025-12-09 10:30':
        if i > 0:
            prev_local_low = df.iloc[i-1]['local_low']
            entry_price = row['close']  # 4190.64
            sl_dist = entry_price - prev_local_low
            tp = entry_price + (sl_dist * 3.0)
            print(f'\n{"="*80}')
            print(f'TRADE CALCULATION')
            print(f'{"="*80}')
            print(f'Entry Price: {entry_price:.2f}')
            print(f'Previous Local Low (SL): {prev_local_low:.2f}')
            print(f'SL Distance: {sl_dist:.2f} points')
            print(f'Take Profit (3:1 R:R): {tp:.2f}')
            print(f'{"="*80}')

# Now check when TP should have been hit
print('\n\nChecking when TP should have been hit...')
rates_after = mt5.copy_rates_range('GOLD', mt5.TIMEFRAME_M15, 
    datetime(2025, 12, 9, 10, 30), datetime(2025, 12, 15, 0, 0))
df_after = pd.DataFrame(rates_after)
df_after['time'] = pd.to_datetime(df_after['time'], unit='s')

# Find first bar where high >= TP
tp_target = 4190.64 + 50  # Approximate - will calculate exact
for idx, row in df_after.head(50).iterrows():
    if row['high'] >= 4200:  # Approximate TP check
        print(f"High >= 4200 at: {row['time']} (High={row['high']:.2f})")
        break
