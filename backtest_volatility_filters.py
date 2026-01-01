
import sys
import os
import json
import pandas as pd
import numpy as np
from datetime import datetime

# Add root to path
sys.path.append(os.getcwd())

try:
    from services.mt5_service import MT5Service as MetaTraderService
    from services.asset_service import AssetService
    from services.smart_money_service import SmartMoneyService
    from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
    # Import constants for accurate replication
    from services.smart_money_automation.strategy_volatility_breakout import ADX_THRESHOLD_DEFAULT, ADX_THRESHOLD_AGGRESSIVE, VOL_SPIKE_MULT
    
except ImportError as e:
    print(f"Could not import Services. Details: {e}")
    sys.exit(1)

def run_filter_backtest():
    print("Initializing Services...")
    mt5_service = MetaTraderService()
    if not mt5_service.initialize()[0]:
        print("Failed to initialize MT5.")
        return

    asset_service = AssetService(mt5_service=mt5_service)
    sm_service = SmartMoneyService(asset_service=asset_service)
    
    # Instantiate Strategy with default config
    strategy = VolatilityBreakoutStrategy()

    # Load Signals
    try:
        with open('data/smart_money_signals.json', 'r') as f:
            signals = json.load(f)
    except Exception as e:
        print(f"Error loading signals: {e}")
        return

    # Filter for VolatilityBreakout
    vb_signals = [s for s in signals if "VolatilityBreakout" in s.get('strategy_name', '')]
    vb_signals.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    
    print(f"Found {len(vb_signals)} VolatilityBreakout signals to check.")
    
    results = []

    for i, sig in enumerate(vb_signals):
        symbol = sig['symbol']
        timestamp_str = sig['timestamp']
        action = sig['action']
        old_outcome = sig.get('outcome', 'open') # sl, tp, open
        if old_outcome is None: old_outcome = 'open'
        
        print(f"[{i+1}/{len(vb_signals)}] Checking {symbol} ({action}) @ {timestamp_str}")
        
        try:
            # Parse TS
            signal_ts = pd.to_datetime(timestamp_str)
            if signal_ts.tzinfo is not None:
                signal_ts = signal_ts.tz_convert(None)

            # Fetch Data (Need enough for 200 EMA + Warmup) -> 400 bars
            tf = sig.get('timeframe', 16388)
            if tf == 15: tf = 15
            
            data_resp = sm_service.get_all_data(symbol, tf, count=500)
            if not data_resp or 'data' not in data_resp:
                print(f"  XX No Data")
                continue

            df = data_resp['data']
            df['time'] = pd.to_datetime(df['time'])

            # Find row index matching signal time
            # Signal TS usually matches the OPEN or CLOSE of the bar where signal occurred.
            # Usually we check entry on CLOSE of bar i.
            # Does signal timestamp represent the Time of the bar (Open time)? Or generation time?
            # MT5 data 'time' is usually Open Time.
            # Strategy checks at close.
            # If signal_ts is 10:00 (M15), it means the bar 10:00 closed? Or bar 09:45 closed at 10:00?
            # Let's try to match exactly or verify closest.
            
            mask = df['time'] <= signal_ts
            if not mask.any():
                print("  XX Date out of range")
                continue
            
            idx = df.index[mask][-1]
            
            # Slice DF up to that point
            df_slice = df.iloc[:idx+1].copy()
            
            # Prepare Data (Calculates indicators: EMA200, ADX included now)
            df_processed, _ = strategy.prepare_data(df_slice)
            
            # Check Entry Logic manually to see component values
            bar = df_processed.iloc[-1]
            
            # Indicators
            close = bar['close']
            ema200 = bar.get('ema_200', 0)
            adx = bar.get('adx', 0)
            vol_ratio = bar.get('vol_ratio', 0)
            momentum = bar.get('momentum', 0)
            
            # Re-evaluate manually mostly for reporting details
            
            # 1. Dynamic ADX Threshold
            min_adx = ADX_THRESHOLD_DEFAULT
            if any(x in symbol.upper() for x in ["US100", "NAS", "US30", "GER30", "SPX", "BTC", "ETH"]):
                min_adx = ADX_THRESHOLD_AGGRESSIVE
                
            # 2. Strength Check (ADX or Volume)
            adx_ok = adx > min_adx
            vol_ok = vol_ratio > VOL_SPIKE_MULT
            strength_ok = adx_ok or vol_ok
            
            # 3. Trend Check
            trend_ok = False
            
            if action == "BUY":
                trend_ok = close > ema200
            elif action == "SELL":
                trend_ok = close < ema200
                
            # Decision
            would_enter = False
            
            if strength_ok and trend_ok:
                would_enter = True
                status = "✅ VALID"
            else:
                would_enter = False
                reasons = []
                if not strength_ok: 
                    reasons.append(f"Weak Str (ADX {adx:.1f}<{min_adx} & Vol {vol_ratio:.2f}<{VOL_SPIKE_MULT})")
                if not trend_ok: 
                    reasons.append(f"Counter-Trend")
                status = f"🚫 VETOED ({', '.join(reasons)})"
            
            # Impact Analysis
            impact = "Neutral"
            old_res = str(old_outcome).upper()
            
            if not would_enter:
                # We vetoed it.
                if old_res == "SL":
                    impact = "🛡️ SAVED (Loss Avoided)"
                elif old_res == "TP":
                    impact = "⚠️ MISSED WIN"
                elif old_res == "OPEN":
                    impact = "🛑 PREVENTED ENTRY"
            else:
                # Valid
                impact = f"None (Kept)"

            # Special highlight for "Recovered" opportunities (would have been vetoed by old logic but passed by volume)
            # Old logic was strict ADX > 25.
            # If (ADX < 25) AND (Vol > 1.5) -> We SAVED a Missed Win?
            # Or if result was TP and ADX < 25, old logic vetoed it. New logic keeps it.
            if old_res == "TP" and adx < 25 and vol_ratio > 1.5 and would_enter:
                impact = "🔥 RECOVERED WIN (Vol Saved It)"

            print(f"  -> {status} | Impact: {impact}")
            
            results.append({
                "Symbol": symbol,
                "Action": action,
                "Old Outcome": old_res,
                "ADX": round(adx, 1),
                "VolRatio": round(vol_ratio, 2),
                "Trend": "OK" if trend_ok else "X",
                "Can Enter?": "YES" if would_enter else "NO",
                "Reason": status if not would_enter else "",
                "Impact": impact
            })

        except Exception as e:
            print(f"  XX Error: {e}")

    # Summary
    print("\n" + "="*80)
    print("VOLATILITY BREAKOUT FILTER ANALYSIS")
    print("="*80)
    
    if results:
        df_res = pd.DataFrame(results)
        vetoed = df_res[df_res["Can Enter?"] == "NO"]
        valid = df_res[df_res["Can Enter?"] == "YES"]
        
        saved_loss = len(vetoed[vetoed["Old Outcome"] == "SL"])
        missed_win = len(vetoed[vetoed["Old Outcome"] == "TP"])
        
        print(f"Total Signals Checked: {len(df_res)}")
        print(f"Vetoed by New Filters: {len(vetoed)} ({len(vetoed)/len(df_res)*100:.1f}%)")
        print(f"  - 🛡️ Avoided Losses: {saved_loss}")
        print(f"  - ⚠️ Missed Wins:   {missed_win}")
        print(f"Valid Signls Kept:     {len(valid)}")
        
        print("\n--- Details (Vetoed Only) ---")
        if not vetoed.empty:
            print(vetoed[["Symbol", "Old Outcome", "Reason", "Impact"]].to_string(index=False))
            
    else:
        print("No VolatilityBreakout signals found.")

if __name__ == "__main__":
    run_filter_backtest()
