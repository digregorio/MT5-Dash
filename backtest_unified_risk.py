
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

def run_backtest():
    logging.basicConfig(level=logging.ERROR) # Less noise
    logger = logging.getLogger("Backtest")
    logger.setLevel(logging.INFO)

    print("Initializing Services...")
    # 1. Initialize Services
    mt5_service = MetaTraderService()
    if not mt5_service.initialize()[0]: # initialize returns tuple (success, msg)
        print("Failed to initialize MT5. Ensure terminal is running.")
        return

    asset_service = AssetService(mt5_service=mt5_service)
    sm_service = SmartMoneyService(asset_service=asset_service)
    
    risk_calculator = RiskCalculator(sm_service)

    # 2. Load Signals
    try:
        with open('data/smart_money_signals.json', 'r') as f:
            signals = json.load(f)
    except Exception as e:
        print(f"Error loading signals: {e}")
        return

    # Filter for completed
    completed_signals = [s for s in signals if s.get('status') == 'completed']
    print(f"Found {len(completed_signals)} completed signals to backtest.")
    
    # Process last 28 if available, or all
    if len(completed_signals) > 28:
        completed_signals = completed_signals[:28] # Take first 28 found (usually most recent if list is ordered, or check sort)
        # Assuming list is not sorted? sort by saved ID or timestamp
    
    # Sort by timestamp descending to get most recent
    completed_signals.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    target_count = min(len(completed_signals), 28)
    completed_signals = completed_signals[:target_count]

    results = []
    
    print(f"Processing {len(completed_signals)} recent signals (Full Run)...")

    for i, sig in enumerate(completed_signals):
        symbol = sig['symbol']
        timestamp_str = sig['timestamp']
        # Handle timezone
        try:
            timestamp = pd.to_datetime(timestamp_str)
            if timestamp.tzinfo is not None:
                timestamp = timestamp.tz_convert(None) # Remove TZ for matching with MT5 data (usually naive)
        except:
            print(f"Invalid TS: {timestamp_str}")
            continue
            
        entry_price = sig['entry_price']
        original_sl = sig.get('stop_loss')
        original_tp = sig.get('take_profit')
        strategy_name = sig.get('strategy_name')
        
        print(f"[{i+1}/{len(completed_signals)}] {symbol} ({strategy_name}) @ {timestamp}")
        
        # 3. Fetch Data
        tf = sig.get('timeframe', 16388) # Default H1
        if tf == 15: tf = 15 # Handle M15
        
        # Fetch 2500 candles for robust SMC structure
        data_resp = sm_service.get_all_data(symbol, tf, count=2500)
        if not data_resp or 'data' not in data_resp:
            print(f"  -> No data for {symbol}")
            continue
            
        df = data_resp['data']
        df['time'] = pd.to_datetime(df['time'])
        
        # Find signal candle index
        # Closest candle on or before timestamp
        mask = df['time'] <= timestamp
        if not mask.any():
            print(f"  -> Signal time {timestamp} predates data range start {df['time'].iloc[0]}")
            continue
            
        signal_idx = df.index[mask][-1]
        
        # Validation: Verify Close price matches (approx) to ensure we have the right candle
        # signal_close = df.iloc[signal_idx]['close']
        # print(f"  -> Matched Candle: {df.iloc[signal_idx]['time']} Close: {signal_close} vs Entry: {entry_price}")
        
        # Context DF for Risk Calc (up to signal time)
        df_entry = df.iloc[:signal_idx+1].copy()
        
        # Calculate ATR
        df_entry['atr'] = calculate_atr(df_entry)
        atr = df_entry['atr'].iloc[-1]
        if pd.isna(atr): atr = entry_price * 0.001 # Fallback
        
        # Run Unified Calculator
        try:
             res = risk_calculator.calculate_optimal_sl_tp(
                 symbol=symbol,
                 action=sig['action'],
                 close_price=entry_price, # Use signal entry price
                 df=df_entry,
                 atr=atr,
                 include_pivots=True,
                 apply_slippage=True
             )
             
             new_sl = res['stop_loss']
             new_tp = res['take_profit']
             new_entry = res['entry_price'] # Slippage adjusted
             
             # Outcome Simulation
             # Look at candles AFTER signal_idx
             df_future = df.iloc[signal_idx+1:]
             
             outcome = "OPEN"
             pnl_cash = 0.0
             
             for _, row in df_future.iterrows():
                 high = row['high']
                 low = row['low']
                 
                 if sig['action'] == "BUY":
                     if low <= new_sl: # Hit SL
                         outcome = "SL"
                         pnl_cash = new_sl - new_entry
                         break
                     if new_tp and high >= new_tp: # Hit TP
                         outcome = "TP"
                         pnl_cash = new_tp - new_entry
                         break
                 else: # SELL
                     if high >= new_sl: # Hit SL
                         outcome = "SL"
                         pnl_cash = new_entry - new_sl
                         break
                     if new_tp and low <= new_tp: # Hit TP
                         outcome = "TP"
                         pnl_cash = new_entry - new_tp
                         break
            
             # Old PnL (Tick based roughly)
             old_pnl_str = "N/A"
             if sig.get('exit_price'):
                 if sig['action'] == 'BUY':
                     old_diff = sig['exit_price'] - sig['entry_price']
                 else:
                     old_diff = sig['entry_price'] - sig['exit_price']
                 old_pnl_str = f"{old_diff:.2f}"
             
             print(f"   -> {symbol} done. Old={sig.get('outcome')}({old_pnl_str}) vs New={outcome}({pnl_cash:.2f})")
             
             results.append({
                 "Symbol": symbol,
                 "Strategy": strategy_name.replace("Strategy", ""),
                 "Action": sig['action'],
                 "Old Outcome": sig.get('outcome', 'N/A'),
                 "New Outcome": outcome,
                 "Old PnL": old_pnl_str,
                 "New PnL": f"{pnl_cash:.2f}",
                 "New SL": f"{new_sl:.2f}",
                 "New TP": f"{new_tp:.2f}" if new_tp else "None"
             })
             
        except Exception as e:
            print(f"  -> Error calcing: {e}")

    # Print Report
    print("\n" + "="*80)
    print(f"BACKTEST RESULTS ({len(results)} signals processed)")
    print("="*80)
    
    report_path = "backtest_report_final.md"
    
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("# 🛡️ Unified Risk Calculator: Historical Backtest Report\n\n")
        f.write(f"**Date:** {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f.write(f"**Signals Analyzed:** {len(results)}\n\n")
        
        if results:
            res_df = pd.DataFrame(results)
            
            # --- Analytics ---
            total = len(res_df)
            
            # New Stats
            new_wins = len(res_df[res_df["New Outcome"] == "TP"])
            new_losses = len(res_df[res_df["New Outcome"] == "SL"])
            new_open = len(res_df[res_df["New Outcome"] == "OPEN"])
            
            # Old Stats (assuming data available)
            # Many signals might not have valid Old Outcome in json if manually saved or partial.
            # We trust 'Old Outcome' field.
            old_sl_count = 0
            old_tp_count = 0
            for r in results:
                if str(r['Old Outcome']).lower() == 'sl': old_sl_count += 1
                if str(r['Old Outcome']).lower() == 'tp': old_tp_count += 1
                
            saved_trades = 0
            for r in results:
                if str(r['Old Outcome']).lower() == 'sl' and r['New Outcome'] == 'OPEN':
                    saved_trades += 1
                if str(r['Old Outcome']).lower() == 'sl' and r['New Outcome'] == 'TP':
                    saved_trades += 1

            survival_rate = (saved_trades / old_sl_count * 100) if old_sl_count > 0 else 0
            
            f.write("## 📊 Executive Summary\n\n")
            f.write(f"- **Total Signals**: {total}\n")
            f.write(f"- **Previously Failed (SL)**: {old_sl_count}\n")
            f.write(f"- **Trades SAVED (Now Open/TP)**: {saved_trades} (**{survival_rate:.1f}%** recovery rate)\n")
            f.write(f"- **New Outcome Distribution**: {new_wins} TP, {new_losses} SL, {new_open} OPEN\n\n")
            
            f.write("## 📝 Detailed Signal Log\n\n")
            f.write("| Symbol | Strategy | Action | Old Outcome | New Outcome | PnL Impact |\n")
            f.write("| :--- | :--- | :--- | :--- | :--- | :--- |\n")
            
            for r in results:
                icon = "⚪"
                if r['New Outcome'] == 'TP': icon = "🟢"
                elif r['New Outcome'] == 'SL': icon = "🔴"
                elif r['New Outcome'] == 'OPEN': icon = "🔵"
                
                old = r['Old Outcome']
                new = r['New Outcome']
                
                # Highlight improvement
                improvement = ""
                if str(old).lower() == 'sl' and new in ['OPEN', 'TP']:
                    improvement = "⚡ **SAVED**"
                
                f.write(f"| **{r['Symbol']}** | {r['Strategy']} | {r['Action']} | {old} | {icon} **{new}** {improvement} | {r['New PnL']} |\n")
                
            print(f"Report generated at: {os.path.abspath(report_path)}")
            
            # Console Summary
            print(f"\nAnalysis Complete. {saved_trades} trades saved from stop-loss.")
        
        else:
            f.write("No results generated.\n")
            print("No results.")

if __name__ == "__main__":
    run_backtest()
