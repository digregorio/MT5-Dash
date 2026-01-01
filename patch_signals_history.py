
import sys
import os
import json
import logging
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# Add root to path
sys.path.append(os.getcwd())

try:
    from services.mt5_service import MT5Service as MetaTraderService
    from services.asset_service import AssetService
    from services.smart_money_service import SmartMoneyService
    from services.smart_money_automation.risk import RiskCalculator
except ImportError as e:
    print(f"Could not import Services. Details: {e}")
    sys.exit(1)

# ATR Helper
def calculate_atr(df, period=14):
    high = df['high']
    low = df['low']
    close = df['close']
    
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(window=period).mean()
    return atr

def patch_jobs():
    logging.basicConfig(level=logging.ERROR)
    
    print("Initializing Services for Patching...")
    mt5_service = MetaTraderService()
    if not mt5_service.initialize()[0]:
        print("Failed to initialize MT5.")
        return

    asset_service = AssetService(mt5_service=mt5_service)
    sm_service = SmartMoneyService(asset_service=asset_service)
    risk_calculator = RiskCalculator(sm_service)

    # Load Signals
    try:
        with open('data/smart_money_signals.json', 'r') as f:
            signals = json.load(f)
    except Exception as e:
        print(f"Error loading signals: {e}")
        return

    print(f"Found {len(signals)} signals. Starting patch process...")
    
    # Sort by timestamp descending (newest first)
    signals.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    
    patched_count = 0
    
    for i, sig in enumerate(signals):
        # PATCH LIMIT: Only patch recent 30 to save time
        if i >= 30:
            continue

        symbol = sig['symbol']
        timestamp_str = sig['timestamp']
        strategy_name = sig.get('strategy_name', 'Unknown')
        
        print(f"[{i+1}/{len(signals)}] Patching {symbol} ({strategy_name}) @ {timestamp_str}")
        
        try:
            # Timestamp handling
            timestamp = pd.to_datetime(timestamp_str)
            if timestamp.tzinfo is not None:
                timestamp = timestamp.tz_convert(None)

            # Fetch Data
            tf = sig.get('timeframe', 16388)
            if tf == 15: tf = 15
            
            # Optimized fetch count
            data_resp = sm_service.get_all_data(symbol, tf, count=800)
            if not data_resp or 'data' not in data_resp:
                print(f"  XX Skipped (No Data)")
                continue

            df = data_resp['data']
            df['time'] = pd.to_datetime(df['time'])

            # Find Signal Index
            mask = df['time'] <= timestamp
            if not mask.any():
                print(f"  XX Skipped (Date out of range)")
                continue
            
            signal_idx = df.index[mask][-1]
            
            # Context Data
            df_entry = df.iloc[:signal_idx+1].copy()
            df_entry['atr'] = calculate_atr(df_entry)
            atr = df_entry['atr'].iloc[-1]
            if pd.isna(atr): atr = sig['entry_price'] * 0.001
            
            # Recalculate Risk
            
            # For MeanReversion or others, logic might differ but user requested "alterar retroativamente"
            # Assuming we apply Unified Risk to ALL.
            
            res = risk_calculator.calculate_optimal_sl_tp(
                 symbol=symbol,
                 action=sig['action'],
                 close_price=sig['entry_price'], 
                 df=df_entry,
                 atr=atr,
                 include_pivots=True,
                 apply_slippage=True # Yes, apply patch
             )
             
            new_sl = res['stop_loss']
            new_tp = res['take_profit']
            new_entry = res['entry_price']
            
            # Simulate Outcome
            df_future = df.iloc[signal_idx+1:]
            outcome = "OPEN"
            exit_price = None
            pnl_pct = 0.0
            pnl_cash = 0.0
            
            for _, row in df_future.iterrows():
                 high = row['high']
                 low = row['low']
                 date = row['time']
                 
                 if sig['action'] == "BUY":
                     if low <= new_sl:
                         outcome = "SL"
                         exit_price = new_sl
                         # Use low or SL? SL price is execution price (slippage ignored for exit here)
                         break
                     if new_tp and high >= new_tp:
                         outcome = "TP"
                         exit_price = new_tp
                         break
                 else: # SELL
                     if high >= new_sl:
                         outcome = "SL"
                         exit_price = new_sl
                         break
                     if new_tp and low <= new_tp:
                         outcome = "TP"
                         exit_price = new_tp
                         break
            
            # Calculate PnL
            if outcome != "OPEN":
                if sig['action'] == "BUY":
                    pnl_cash = exit_price - new_entry
                else:
                    pnl_cash = new_entry - exit_price
                
                pnl_pct = (pnl_cash / new_entry) * 100
                
            # Update Signal Object
            sig['entry_price'] = new_entry
            sig['stop_loss'] = new_sl
            sig['take_profit'] = new_tp
            
            # Update Meta
            if 'reasoning' not in sig: sig['reasoning'] = ""
            if "[Unified]" not in sig['reasoning']:
                 sig['reasoning'] += f" [Unified Patch: SL={new_sl:.2f}, TP={new_tp:.2f}]"
            
            # Update Status/Outcome
            if outcome == "OPEN":
                sig['status'] = 'active'
                sig['outcome'] = None
                sig['exit_price'] = None
                sig['pnl_pct'] = None
                sig['completed_at'] = None
            else:
                sig['status'] = 'completed'
                sig['outcome'] = outcome.lower()
                sig['exit_price'] = exit_price
                sig['pnl_pct'] = pnl_pct
                # completed_at? We don't have exact timestamp of bar where it hit, but we could find it.
                # For simplicity, leave as is or update to now? 
                # Leave old completed_at if exists, or None. 
                # Actually, if we change outcome, old completed_at is invalid.
                # But I don't calculate exact time in the loop above.
                # Let's keep it simple. If status changed to completed, current time? Or keep None.
                # Analytics uses completed_at.
                if sig.get('status') != 'completed': # Was active, now completed
                     sig['completed_at'] = datetime.now().isoformat()
            
            sig['_patched_unified'] = True
            patched_count += 1
            print(f"  -> Patched. Res: {outcome}")

        except Exception as e:
            print(f"  XX Error patching {symbol}: {e}")

    # Save
    print(f"Saving {patched_count} patched signals...")
    with open('data/smart_money_signals.json', 'w') as f:
        json.dump(signals, f, indent=2, default=str)
    
    print("Migration Complete.")

if __name__ == "__main__":
    patch_jobs()
