"""Institutional Value Reversal (IVR) Strategy - Multi-Timeframe (MTF)

A high-probability trading strategy combining Context Timeframe Market Structure 
with Entry Timeframe Triggers using RSI and EMA filters.

Protocol:
1. Context (e.g., H4 or M15):
   - Determine Swing Trend (Bullish/Bearish).
   - Determine Value Zone (Premium/Discount).
   - Long Bias: Bullish + Discount Zone.
   - Short Bias: Bearish + Premium Zone.

2. Entry (e.g., M15 or M1):
   - RSI crosses 30 (Buy) or 70 (Sell).
   - Price relates to EMA (Close > EMA for Buy).
   - Structure Shift / Reversal Pattern.
"""
import pandas as pd
import numpy as np
import logging
from dataclasses import dataclass
from typing import Optional, Dict, Tuple
from datetime import datetime
import MetaTrader5 as mt5

from core.modes import ModeConfig, STANDARD_IVR_MODE, SCALPING_IVR_MODE
from core.protocols import BacktestStrategy, Signal
from core.time_service import TimeService
from services.smart_money_automation.models import DiagnosticResult

logger = logging.getLogger(__name__)


@dataclass
class IVRSignal(Signal):
    """Extended Signal for IVR with strategy-specific fields"""
    h4_trend: str = "" # Kept for backward compat name, actually context trend
    h4_zone: str = ""  # Kept for backward compat name
    m15_rsi: float = 0.0 # Entry RSI
    m15_ema: float = 0.0 # Entry EMA
    trigger_type: str = ""


class IVRStrategy:
    """Institutional Value Reversal Strategy (Unified MTF Edition)"""
    
    def __init__(self, config: ModeConfig = STANDARD_IVR_MODE, risk_calculator=None, **overrides):
        """
        Initialize IVR Strategy with ModeConfig.
        
        Args:
            config: ModeConfig object defining timeframe and parameters
            **overrides: Optional overrides for config values
        """
        # Apply overrides to a copy of config
        # Default IVR to confirmed close to avoid structure break fakeouts
        overrides.setdefault('requires_confirmed_close', True)
        self.config = ModeConfig(**{**config.to_dict(), **overrides})
        self.risk_calculator = risk_calculator
        
        # State tracking for Context
        self._context_swing_high: float = 0.0
        self._context_swing_low: float = float('inf')
        self._context_trend: int = 0  # 1 = Bullish, -1 = Bearish
        
    @property
    def name(self) -> str:
        return f"IVRStrategy ({self.config.name})"
        
    @property
    def description(self) -> str:
        return self.config.description
        
    @property
    def warmup_bars(self) -> int:
        return self.config.warmup_bars

    def prepare_data(self, df_entry: pd.DataFrame, df_context: pd.DataFrame = None) -> Tuple[pd.DataFrame, Optional[pd.DataFrame]]:
        """Pre-calculate indicators for both timeframes"""
        df_entry_processed = self.calculate_entry_indicators(df_entry)
        df_context_processed = None
        
        if df_context is not None and not df_context.empty:
            df_context_processed = self.calculate_context_indicators(df_context)
            
        return df_entry_processed, df_context_processed

    def calculate_context_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate Context Indicators (Swing Structure)"""
        df = df.copy()
        swing_length = self.config.swing_length
        
        # Swing High/Low Detection
        df['swing_high'] = df['high'].rolling(window=swing_length, min_periods=swing_length).max()
        df['swing_low'] = df['low'].rolling(window=swing_length, min_periods=swing_length).min()
        
        # Initialize structure columns
        df['trend'] = 0
        
        # Find first valid index
        first_valid_idx = df['swing_high'].first_valid_index()
        if first_valid_idx is not None:
            curr_struct_high = df.loc[first_valid_idx, 'swing_high']
            curr_struct_low = df.loc[first_valid_idx, 'swing_low']
        else:
            curr_struct_high = df['high'].iloc[0]
            curr_struct_low = df['low'].iloc[0]
        
        curr_trend = 0
        trends = []
        
        # Iterative trend calculation
        for i in range(len(df)):
            # Fallback for first bar
            if i == 0:
                trends.append(0)
                continue
                
            high = df.iloc[i]['high']
            low = df.iloc[i]['low']
            
            # Use previously established structure
            # BOS Logic
            if high > curr_struct_high:
                curr_trend = 1
                curr_struct_high = high
                
            if low < curr_struct_low:
                curr_trend = -1
                curr_struct_low = low
            
            # Update extremes
            if high > curr_struct_high: curr_struct_high = high
            if low < curr_struct_low: curr_struct_low = low
            
            trends.append(curr_trend)
            
        # Fix length mismatch (first bar was skipped or appended? appended 0)
        # Verify length
        if len(trends) < len(df):
             # Should not happen with current logic, but defensive
             trends = [0] * (len(df) - len(trends)) + trends
        elif len(trends) > len(df):
             trends = trends[:len(df)]
             
        df['trend'] = trends
        
        # --- EMA for Trend Strength ---
        df['ema_ctx'] = df['close'].ewm(span=self.config.ema_length, adjust=False).mean()
        df['ema'] = df['ema_ctx']  # Alias for diagnostic compatibility
        
        # Trend Strength: EMA slope over 10 periods (min 0.2% slope to confirm trend)
        ema_slope = (df['ema_ctx'] - df['ema_ctx'].shift(10)) / df['ema_ctx'].shift(10)
        df['ema_slope'] = ema_slope
        df['ema_slope_pct'] = ema_slope * 100  # Percentage for diagnostics
        df['trend_strength'] = np.where(ema_slope.abs() >= 0.002, 1, 0)
        
        # --- Equilibrium (Premium/Discount) ---
        # Using PERCENTILE-based calculation to reduce outlier sensitivity
        # P75/P25 removes extreme wicks that would distort max/min
        equilibrium_lookback = 50 
        df['rolling_p75'] = df['high'].rolling(window=equilibrium_lookback, min_periods=1).quantile(0.75)
        df['rolling_p25'] = df['low'].rolling(window=equilibrium_lookback, min_periods=1).quantile(0.25)
        df['equilibrium'] = (df['rolling_p75'] + df['rolling_p25']) / 2
        
        # Keep legacy columns for compatibility
        df['rolling_high'] = df['rolling_p75']
        df['rolling_low'] = df['rolling_p25']
        
        return df
        
    def calculate_entry_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate Entry Indicators (RSI, EMA, Structure, Volume, Volatility)"""
        df = df.copy()
        
        # RSI
        delta = df['close'].diff()
        gain = delta.where(delta > 0, 0.0)
        loss = -delta.where(delta < 0, 0.0)
        avg_gain = gain.ewm(alpha=1/self.config.rsi_length, min_periods=self.config.rsi_length, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/self.config.rsi_length, min_periods=self.config.rsi_length, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.inf)
        df['rsi'] = 100 - (100 / (1 + rs))
        
        # EMA
        df['ema'] = df['close'].ewm(span=self.config.ema_length, adjust=False).mean()
        
        # --- NEW: EMA Slope Direction Filter ---
        df['ema_slope'] = df['ema'].diff()
        df['ema_slope_bullish'] = df['ema_slope'] > 0  # EMA pointing up
        df['ema_slope_bearish'] = df['ema_slope'] < 0  # EMA pointing down
        
        # ATR
        high_low = df['high'] - df['low']
        high_close = (df['high'] - df['close'].shift()).abs()
        low_close = (df['low'] - df['close'].shift()).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr'] = true_range.rolling(window=self.config.atr_period, min_periods=self.config.atr_period).mean()
        
        # --- NEW: Volatility Minimum Filter ---
        # Reject lateral markets with ATR < min_volatility_pct of price
        df['atr_pct'] = df['atr'] / df['close']
        MIN_VOLATILITY = getattr(self.config, 'min_volatility_pct', 0.0015)
        df['sufficient_volatility'] = df['atr_pct'] >= MIN_VOLATILITY
        
        # Local Structure (for entry triggers)
        short_swing = 5
        df['local_high'] = df['high'].rolling(window=short_swing, min_periods=short_swing).max()
        df['local_low'] = df['low'].rolling(window=short_swing, min_periods=short_swing).min()
        
        # --- NEW: On-Balance Volume (OBV) ---
        # Smart volume selection: prefer real_volume if available, else tick_volume
        vol_col = 'real_volume' if 'real_volume' in df.columns and df['real_volume'].sum() > 0 else 'tick_volume'
        if vol_col in df.columns:
            df['obv'] = (np.sign(df['close'].diff()) * df[vol_col]).fillna(0).cumsum()
            df['obv_ema'] = df['obv'].ewm(span=20, adjust=False).mean()
            df['obv_bullish'] = df['obv'] > df['obv_ema']  # Volume supports uptrend
            df['obv_bearish'] = df['obv'] < df['obv_ema']  # Volume supports downtrend
            
            # --- NEW: Volume Confirmation Filter ---
            df['volume_sma'] = df[vol_col].rolling(window=20).mean()
            df['volume_confirmed'] = df[vol_col] > df['volume_sma']
        else:
            # Fallback if no volume data
            df['obv_bullish'] = True
            df['obv_bearish'] = True
            df['volume_confirmed'] = True
        
        return df

    # --- Backward Compatibility Aliases ---
    def calculate_h4_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        return self.calculate_context_indicators(df)
        
    def calculate_m15_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        return self.calculate_entry_indicators(df)

    def calculate_m15_context_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        return self.calculate_context_indicators(df)
        
    def calculate_m1_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        return self.calculate_entry_indicators(df)

    def check_entry(self, 
                    df_m15: pd.DataFrame = None, # Alias for entry df
                    df_h4: pd.DataFrame = None,  # Alias for context df
                    symbol: str = "",
                    idx: int = -1,
                    # Support new keyword args
                    df_entry: pd.DataFrame = None, 
                    df_context: pd.DataFrame = None,
                    # Support Scalping arg names loaded from registry/engine
                    df_m1: pd.DataFrame = None) -> Optional[IVRSignal]:
        """Check for Entry Signal"""
        
        # Normalize inputs
        entry_df = df_entry if df_entry is not None else (df_m1 if df_m1 is not None else df_m15)
        context_df = df_context if df_context is not None else (df_m15 if df_m1 is not None else df_h4)
        
        if entry_df is None or idx >= len(entry_df):
            return None
            
        if idx < 0: idx = len(entry_df) + idx
        
        # Warmup check
        if idx < self.config.warmup_bars:
            return None
            
        bar_entry = entry_df.iloc[idx]
        ts_entry = pd.to_datetime(bar_entry['time'])
        
        # --- 1. GET CONTEXT ---
        if context_df is None or context_df.empty:
            return None
            
        # Find latest context bar before entry time
        ctx_candidates = context_df[context_df['time'] < ts_entry]
        if ctx_candidates.empty:
            return None
            
        bar_ctx = ctx_candidates.iloc[-1]
        
        ctx_trend = bar_ctx['trend']
        ctx_equil = bar_ctx['equilibrium']
        ctx_trend_strength = bar_ctx.get('trend_strength', 1)
        
        current_price = bar_entry['close']
        
        # --- NEW: Trend Strength Filter (reject weak/choppy trends) ---
        if ctx_trend_strength == 0:
            return None
        
        # --- NEW: Volatility Minimum Filter ---
        if not bar_entry.get('sufficient_volatility', True):
            return None
        
        # --- NEW: Volume Confirmation Filter ---
        if not bar_entry.get('volume_confirmed', True):
            return None
        
        is_discount = current_price < ctx_equil
        is_premium = current_price > ctx_equil
        
        # --- 2. CHECK BIAS ---
        long_bias = (ctx_trend == 1) and is_discount
        short_bias = (ctx_trend == -1) and is_premium
        
        if not long_bias and not short_bias:
            return None
        
        # --- 2.5 MARKET REGIME VALIDATION (Waterfall/EMA Slope) ---
        atr = bar_entry.get('atr', 0)
        pending_action = "BUY" if long_bias else "SELL"
        regime_ok, regime_reason = self._validate_market_regime(entry_df, pending_action, atr, idx, symbol)
        if not regime_ok:
            return None  # Blocked by regime filter
            
        # --- 3. ENTRY TRIGGERS ---
        rsi = bar_entry['rsi']
        ema = bar_entry['ema']
        
        action = None
        trigger_type = None
        stop_loss = 0.0
        take_profit = 0.0
        
        rsi_lookback = 15 # Hardcoded lookback window
        
        if long_bias:
            prev_local_high = entry_df.iloc[idx-1]['local_high']
            struct_break_now = current_price > prev_local_high
            
            if struct_break_now:
                ema_aligned = current_price > ema
                ema_slope_ok = bar_entry.get('ema_slope_bullish', True)  # NEW: EMA must point up
                obv_ok = bar_entry.get('obv_bullish', True)  # NEW: OBV must support direction
                lookback_start = max(0, idx - rsi_lookback)
                rsi_window = entry_df['rsi'].iloc[lookback_start:idx+1]
                was_oversold = (rsi_window < self.config.rsi_oversold).any()
                
                if ema_aligned and was_oversold and ema_slope_ok and obv_ok:
                    action = "BUY"
                    trigger_type = "STRUCT_BREAK+RSI_MEM+VOL"
                    stop_loss, take_profit = self._calculate_sl_tp(
                        entry_df, idx, current_price, "BUY", bar_entry['low'], bar_entry.get('atr', 0), symbol
                    )

        elif short_bias:
            prev_local_low = entry_df.iloc[idx-1]['local_low']
            struct_break_now = current_price < prev_local_low
            
            if struct_break_now:
                ema_aligned = current_price < ema
                ema_slope_ok = bar_entry.get('ema_slope_bearish', True)  # NEW: EMA must point down
                obv_ok = bar_entry.get('obv_bearish', True)  # NEW: OBV must support direction
                lookback_start = max(0, idx - rsi_lookback)
                rsi_window = entry_df['rsi'].iloc[lookback_start:idx+1]
                was_overbought = (rsi_window > self.config.rsi_overbought).any()
                
                if ema_aligned and was_overbought and ema_slope_ok and obv_ok:
                    action = "SELL"
                    trigger_type = "STRUCT_BREAK+RSI_MEM+VOL"
                    stop_loss, take_profit = self._calculate_sl_tp(
                        entry_df, idx, current_price, "SELL", bar_entry['high'], bar_entry.get('atr', 0), symbol
                    )
                    
        if action:
            return IVRSignal(
                symbol=symbol,
                timeframe=self.config.entry_tf_label,
                action=action,
                entry_price=current_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                timestamp=ts_entry,
                h4_trend="BULLISH" if ctx_trend == 1 else "BEARISH",
                h4_zone="DISCOUNT" if is_discount else "PREMIUM",
                m15_rsi=rsi,
                m15_ema=ema,
                trigger_type=trigger_type,
                reasoning=f"IVR {action}: {self.config.context_tf_label} Trend/Zone + {self.config.entry_tf_label} Trigger"
            )
            
        return None

    def _get_slope_multiplier(self, symbol: str) -> float:
        """Get asset-class specific slope multiplier for regime filter.
        
        Different asset classes have different volatility characteristics:
        - Crypto: Very volatile, 0.1 ATR slope is noise
        - Forex: Mean-reverting, noisy consolidations
        - Indices: Trend-following, steeper pullbacks are normal
        - Metals: Hybrid behavior
        """
        from utils.asset_classification import classify_symbol
        asset_type = classify_symbol(symbol).key
        
        SLOPE_MULTIPLIERS = {
            'forex': 0.20,   # Mean-reverting, need permissive threshold
            'crypto': 0.45,  # Fat tails, fast crashes - 0.1 is noise
            'metals': 0.25,  # Hybrid behavior - balanced
            'indices': 0.35, # Trend-following - normal pullbacks are steeper
            'stocks': 0.30,  # Similar to indices
            'other': 0.20,   # Default conservative
        }
        return SLOPE_MULTIPLIERS.get(asset_type, 0.20)

    def _validate_market_regime(self, df: pd.DataFrame, action: str, atr: float, idx: int = -1, symbol: str = "") -> Tuple[bool, str]:
        """
        Validates market regime is safe for reversal entry.
        Prevents entries during waterfalls (falling knife) or against strong EMA slope.
        
        Returns:
            Tuple[bool, str]: (is_valid, rejection_reason_or_ok_message)
        """
        if idx < 0: 
            idx = len(df) + idx
        if idx < 4: 
            return True, "Warmup"  # Need at least 4 bars for lookback
        
        # 1. WATERFALL BLOCK - 3 consecutive candles against direction with strong bodies
        # Uses bars [idx-3, idx-2, idx-1] (the 3 bars before current decision point)
        last_3 = df.iloc[idx-3:idx]
        
        if action == "BUY":
            bearish_seq = all(row['close'] < row['open'] for _, row in last_3.iterrows())
            if bearish_seq:
                avg_body = last_3.apply(lambda x: abs(x['close'] - x['open']), axis=1).mean()
                if avg_body > (atr * 1.0):
                    return False, f"Waterfall: 3 Red + Body {avg_body:.5f} > ATR {atr:.5f}"
        else:  # SELL
            bullish_seq = all(row['close'] > row['open'] for _, row in last_3.iterrows())
            if bullish_seq:
                avg_body = last_3.apply(lambda x: abs(x['close'] - x['open']), axis=1).mean()
                if avg_body > (atr * 1.0):
                    return False, f"Waterfall: 3 Green + Body {avg_body:.5f} > ATR {atr:.5f}"
        
        # 2. EMA SLOPE CHECK - Reject if EMA pointing aggressively against trade direction
        # Compare EMA now vs 3 bars ago
        # Defensive: check column exists (should be created by calculate_entry_indicators)
        if 'ema' not in df.columns:
            return True, "Regime OK (EMA column not found, skipping slope check)"
        
        ema_now = df['ema'].iloc[idx]
        ema_prev = df['ema'].iloc[idx-3]
        
        # Handle NaN values
        if pd.isna(ema_now) or pd.isna(ema_prev):
            return True, "Regime OK (EMA not yet computed)"
        
        slope = ema_now - ema_prev
        
        # Threshold: Use asset-class specific multiplier
        # Different markets have different normal volatility ranges
        slope_mult = self._get_slope_multiplier(symbol)
        min_slope = -(atr * slope_mult)
        
        if action == "BUY" and slope < min_slope:
            return False, f"EMA Falling: Slope {slope:.5f} < Min {min_slope:.5f} ({slope_mult}x ATR)"
        if action == "SELL" and slope > -min_slope:  # For SELL, reject if EMA rising strongly
            return False, f"EMA Rising: Slope {slope:.5f} > Max {-min_slope:.5f} ({slope_mult}x ATR)"
        
        return True, "Regime OK"

    def diagnose_entry(self, 
                     df_m15: pd.DataFrame = None, 
                     df_h4: pd.DataFrame = None, 
                     symbol: str = "",
                     idx: int = -1,
                     df_entry: pd.DataFrame = None, 
                     df_context: pd.DataFrame = None,
                     df_m1: pd.DataFrame = None) -> DiagnosticResult:
        """Diagnose Entry Signal with detailed technical analysis values"""
        
        # Track passed conditions for complete diagnostics - ONLY technical values
        passed = []
        
        # Normalize inputs
        entry_df = df_entry if df_entry is not None else (df_m1 if df_m1 is not None else df_m15)
        context_df = df_context if df_context is not None else (df_m15 if df_m1 is not None else df_h4)
        
        if entry_df is None or idx >= len(entry_df):
            return DiagnosticResult(False, "Input Validation", "Entry DataFrame missing or index out of bounds", passed_conditions=passed)
            
        if idx < 0: idx = len(entry_df) + idx
        
        # Warmup check - silent, no need to show this
        if idx < self.config.warmup_bars:
            return DiagnosticResult(False, "Warmup", f"Not enough bars (Index {idx} < Warmup {self.config.warmup_bars})", passed_conditions=passed)
            
        bar_entry = entry_df.iloc[idx]
        ts_entry = pd.to_datetime(bar_entry['time'])
        
        # --- 1. GET CONTEXT ---
        if context_df is None or context_df.empty:
            return DiagnosticResult(False, "Context Data", "Context DataFrame missing or empty", passed_conditions=passed)
            
        # Find latest context bar before entry time
        ctx_candidates = context_df[context_df['time'] < ts_entry]
        if ctx_candidates.empty:
            return DiagnosticResult(False, "Context Sync", f"No context data found prior to {ts_entry}", passed_conditions=passed)
            
        bar_ctx = ctx_candidates.iloc[-1]
        
        ctx_trend = bar_ctx['trend']
        ctx_equil = bar_ctx['equilibrium']
        ctx_trend_strength = bar_ctx.get('trend_strength', 1)
        ctx_ema = bar_ctx.get('ema', 0)
        ctx_ema_slope = bar_ctx.get('ema_slope_pct', 0)
        
        current_price = bar_entry['close']
        
        # --- Show key context values ---
        trend_str = "BULL ↑" if ctx_trend == 1 else ("BEAR ↓" if ctx_trend == -1 else "NEUTRAL")
        passed.append(f"📊 Context: {trend_str} | EMA: {ctx_ema:.5f} | Slope: {ctx_ema_slope:.3f}%")
        passed.append(f"💹 Price: {current_price:.5f} | Equilibrium: {ctx_equil:.5f}")
        
        # --- Trend Strength Filter ---
        if ctx_trend_strength == 0:
            return DiagnosticResult(False, "Trend Strength", f"EMA Slope {ctx_ema_slope:.3f}% < 0.2% (weak trend)", passed_conditions=passed)
        passed.append(f"✓ Trend Strength: Slope {ctx_ema_slope:.3f}% ≥ 0.2%")
        
        # --- Volatility Filter ---
        MIN_VOLATILITY = getattr(self.config, 'min_volatility_pct', 0.0015)
        atr_pct = bar_entry.get('atr_pct', 0)
        atr_value = bar_entry.get('atr', 0)
        if not bar_entry.get('sufficient_volatility', True):
            return DiagnosticResult(
                False, "Volatility", 
                f"ATR%: {atr_pct:.4f} < Min: {MIN_VOLATILITY:.4f} | ATR: {atr_value:.5f}",
                passed_conditions=passed
            )
        passed.append(f"✓ Volatility: ATR {atr_value:.5f} ({atr_pct:.4f}%)")
        
        # --- Volume Confirmation ---
        vol_col = 'real_volume' if 'real_volume' in bar_entry.index and bar_entry.get('real_volume', 0) > 0 else 'tick_volume'
        current_vol = bar_entry.get(vol_col, 0)
        vol_sma = bar_entry.get('volume_sma', current_vol)
        vol_ratio = current_vol / vol_sma if vol_sma > 0 else 0
        
        if not bar_entry.get('volume_confirmed', True):
            return DiagnosticResult(False, "Volume", f"Vol: {current_vol:,.0f} < Avg: {vol_sma:,.0f} (Ratio: {vol_ratio:.2f}x)", passed_conditions=passed)
        passed.append(f"✓ Volume: {current_vol:,.0f} vs Avg: {vol_sma:,.0f} ({vol_ratio:.2f}x)")
        
        is_discount = current_price < ctx_equil
        is_premium = current_price > ctx_equil
        
        # --- 2. CHECK BIAS ---
        long_bias = (ctx_trend == 1) and is_discount
        short_bias = (ctx_trend == -1) and is_premium
        
        zone_str = "DISCOUNT" if is_discount else ("PREMIUM" if is_premium else "EQUILIBRIUM")
        dist_from_equil = abs(current_price - ctx_equil) / ctx_equil * 100
        passed.append(f"📍 Zone: {zone_str} ({dist_from_equil:.2f}% from equilibrium)")
        
        bias_details = {
            'context_trend': 'BULLISH' if ctx_trend == 1 else 'BEARISH',
            'zone': zone_str,
            'price': current_price,
            'equilibrium': ctx_equil,
            'ema': ctx_ema,
            'ema_slope_pct': ctx_ema_slope
        }
        
        if not long_bias and not short_bias:
            reason = ""
            if ctx_trend == 1 and not is_discount: reason = f"BULL trend but {zone_str} zone - wait for pullback"
            elif ctx_trend == -1 and not is_premium: reason = f"BEAR trend but {zone_str} zone - wait for pullback"
            elif ctx_trend == 0: reason = "Trend undetermined"
            else: reason = "No clear bias"
            
            return DiagnosticResult(False, "Bias / Context", reason, details=bias_details, passed_conditions=passed)
        
        # Bias confirmed
        bias_str = "LONG" if long_bias else "SHORT"
        passed.append(f"✓ Bias: {bias_str} ({bias_details['context_trend']} + {zone_str})")
        
        # --- 2.5 MARKET REGIME VALIDATION (Waterfall/EMA Slope) ---
        atr = bar_entry.get('atr', 0)
        pending_action = "BUY" if long_bias else "SELL"
        regime_ok, regime_reason = self._validate_market_regime(entry_df, pending_action, atr, idx, symbol)
        if not regime_ok:
            return DiagnosticResult(False, "Market Regime", regime_reason, details=bias_details, passed_conditions=passed)
        passed.append(f"✓ Market Regime: Safe for reversal")
            
        # --- 3. ENTRY TRIGGERS ---
        rsi = bar_entry['rsi']
        ema = bar_entry['ema']
        ema_slope = bar_entry.get('ema_slope_pct', 0)
        
        rsi_lookback = 15
        
        details = bias_details.copy()
        details.update({
            'rsi': rsi,
            'ema': ema,
            'ema_slope_pct': ema_slope
        })
        
        # Show entry timeframe indicators
        passed.append(f"📈 Entry EMA: {ema:.5f} | Slope: {ema_slope:.3f}% | RSI: {rsi:.1f}")

        if long_bias:
            prev_local_high = entry_df.iloc[idx-1]['local_high']
            struct_break_now = current_price > prev_local_high
            details['local_high'] = prev_local_high
            
            if not struct_break_now:
                diff = prev_local_high - current_price
                return DiagnosticResult(False, "Structure Break", f"Price {current_price:.5f} < High {prev_local_high:.5f} (need +{diff:.5f})", details=details, passed_conditions=passed)
            passed.append(f"✓ Structure: Price {current_price:.5f} > High {prev_local_high:.5f}")
            
            ema_aligned = current_price > ema
            ema_slope_ok = bar_entry.get('ema_slope_bullish', True)
            obv_ok = bar_entry.get('obv_bullish', True)
            obv_value = bar_entry.get('obv', 0)
            obv_sma = bar_entry.get('obv_sma', obv_value)
            
            if not ema_aligned:
                diff = ema - current_price
                return DiagnosticResult(False, "EMA Alignment", f"Price {current_price:.5f} < EMA {ema:.5f} (below by {diff:.5f})", details=details, passed_conditions=passed)
            passed.append(f"✓ EMA: Price > EMA {ema:.5f}")
            
            if not ema_slope_ok:
                return DiagnosticResult(False, "EMA Slope", f"Slope {ema_slope:.3f}% not bullish (need > 0)", details=details, passed_conditions=passed)
            passed.append(f"✓ EMA Slope: {ema_slope:.3f}% (bullish)")

            if not obv_ok:
                return DiagnosticResult(False, "OBV", f"OBV {obv_value:,.0f} vs SMA {obv_sma:,.0f} (bearish divergence)", details=details, passed_conditions=passed)
            passed.append(f"✓ OBV: {obv_value:,.0f} > SMA {obv_sma:,.0f}")

            lookback_start = max(0, idx - rsi_lookback)
            rsi_window = entry_df['rsi'].iloc[lookback_start:idx+1]
            was_oversold = (rsi_window < self.config.rsi_oversold).any()
            rsi_min = float(rsi_window.min())
            rsi_current = rsi
            
            if not was_oversold:
                return DiagnosticResult(False, "RSI", f"RSI min {rsi_min:.1f} > {self.config.rsi_oversold} in {rsi_lookback} bars (need oversold)", details=details, passed_conditions=passed)
            passed.append(f"✓ RSI: Min {rsi_min:.1f} < {self.config.rsi_oversold} | Current: {rsi_current:.1f}")
                
            return DiagnosticResult(True, "Entry Trigger", "✅ BUY Signal - All conditions met", details=details, passed_conditions=passed)

        elif short_bias:
            prev_local_low = entry_df.iloc[idx-1]['local_low']
            struct_break_now = current_price < prev_local_low
            details['local_low'] = prev_local_low
            
            if not struct_break_now:
                diff = current_price - prev_local_low
                return DiagnosticResult(False, "Structure Break", f"Price {current_price:.5f} > Low {prev_local_low:.5f} (need -{diff:.5f})", details=details, passed_conditions=passed)
            passed.append(f"✓ Structure: Price {current_price:.5f} < Low {prev_local_low:.5f}")

            ema_aligned = current_price < ema
            ema_slope_ok = bar_entry.get('ema_slope_bearish', True)
            obv_ok = bar_entry.get('obv_bearish', True)
            obv_value = bar_entry.get('obv', 0)
            obv_sma = bar_entry.get('obv_sma', obv_value)

            if not ema_aligned:
                diff = current_price - ema
                return DiagnosticResult(False, "EMA Alignment", f"Price {current_price:.5f} > EMA {ema:.5f} (above by {diff:.5f})", details=details, passed_conditions=passed)
            passed.append(f"✓ EMA: Price < EMA {ema:.5f}")
            
            if not ema_slope_ok:
                return DiagnosticResult(False, "EMA Slope", f"Slope {ema_slope:.3f}% not bearish (need < 0)", details=details, passed_conditions=passed)
            passed.append(f"✓ EMA Slope: {ema_slope:.3f}% (bearish)")

            if not obv_ok:
                return DiagnosticResult(False, "OBV", f"OBV {obv_value:,.0f} vs SMA {obv_sma:,.0f} (bullish divergence)", details=details, passed_conditions=passed)
            passed.append(f"✓ OBV: {obv_value:,.0f} < SMA {obv_sma:,.0f}")

            lookback_start = max(0, idx - rsi_lookback)
            rsi_window = entry_df['rsi'].iloc[lookback_start:idx+1]
            was_overbought = (rsi_window > self.config.rsi_overbought).any()
            rsi_max = float(rsi_window.max())
            rsi_current = rsi
            
            if not was_overbought:
                return DiagnosticResult(False, "RSI", f"RSI max {rsi_max:.1f} < {self.config.rsi_overbought} in {rsi_lookback} bars (need overbought)", details=details, passed_conditions=passed)
            passed.append(f"✓ RSI: Max {rsi_max:.1f} > {self.config.rsi_overbought} | Current: {rsi_current:.1f}")
                
            return DiagnosticResult(True, "Entry Trigger", "✅ SELL Signal - All conditions met", details=details, passed_conditions=passed)
            
        return DiagnosticResult(False, "Unknown", "Fallthrough error", passed_conditions=passed)

    def _calculate_sl_tp(self, df, idx, price, action, anchor_price, atr, symbol=""):
        """Calculate SL/TP based on configured mode or Unified Risk Calculator"""
        if self.risk_calculator:
             res = self.risk_calculator.calculate_optimal_sl_tp(
                symbol=symbol,
                action=action,
                close_price=price,
                df=df.iloc[:idx+1],
                atr=atr,
                include_pivots=True,
                apply_slippage=True,
                structural_sl_price=anchor_price
            )
             return res['stop_loss'], res['take_profit']

        sl = 0.0
        tp = 0.0
        
        if self.config.sl_tp_mode == "ATR-based":
            # ATR Logic
            if pd.isna(atr) or atr <= 0:
                atr_pct = 0.003
            else:
                atr_pct = atr / price
                
            # --- ATR CAPPING: Prevent gigantic SL in volatility spikes ---
            MIN_ATR_PCT = 0.0015  # 0.15% minimum
            MAX_ATR_PCT = 0.012   # 1.2% maximum (prevents huge SL on spikes)
            atr_pct = max(min(atr_pct, MAX_ATR_PCT), MIN_ATR_PCT)
            
            # Use provided anchor (high/low) + multiplier
            dist = anchor_price * atr_pct * self.config.atr_sl_mult
            
            if action == "BUY":
                sl = anchor_price - dist
                risk = price - sl
                tp = price + (risk * (self.config.atr_tp_mult / self.config.atr_sl_mult))
            else:
                sl = anchor_price + dist
                risk = sl - price
                tp = price - (risk * (self.config.atr_tp_mult / self.config.atr_sl_mult))
                
        else:
            # Fixed R:R Logic
            if action == "BUY":
                sl = df.iloc[idx-1]['local_low']
                if sl >= price: sl = price * 0.999
                dist = price - sl
                tp = price + (dist * self.config.risk_reward_ratio)
            else:
                sl = df.iloc[idx-1]['local_high']
                if sl <= price: sl = price * 1.001
                dist = sl - price
                tp = price - (dist * self.config.risk_reward_ratio)
                
        return sl, tp

    def reset(self):
        """Reset internal state between backtests."""
        self._context_swing_high = 0.0
        self._context_swing_low = float('inf')
        self._context_trend = 0  # 1 = Bullish, -1 = Bearish, 0 = Unknown


class IVRLiveAdapter:
    """Live Adapter for MTF IVR Strategy (Unified)"""
    
    def __init__(self, smart_money_service=None, **strategy_kwargs):
        self.strategy_kwargs = strategy_kwargs
        self.sm_service = smart_money_service
        self.strategies = {}
        self.context_cache = {}
        self.open_positions = {}
        
    def get_or_create_strategy(self, symbol: str, timeframe: int) -> IVRStrategy:
        # Determine mode based on timeframe
        # This is a heuristic - ideally should be explicit
        if timeframe == mt5.TIMEFRAME_M1:
            config = ModeConfig(**{**SCALPING_IVR_MODE.to_dict(), **self.strategy_kwargs})
        else:
            config = ModeConfig(**{**STANDARD_IVR_MODE.to_dict(), **self.strategy_kwargs})
            
        key = f"{symbol}_{timeframe}"
        if key not in self.strategies:
            self.strategies[key] = IVRStrategy(config)
        return self.strategies[key]

    def has_open_position(self, symbol: str) -> bool:
        return symbol in self.open_positions
    
    def register_position(self, symbol: str, action: str, entry_price: float, ticket: int = None):
        self.open_positions[symbol] = {
            'action': action, 'entry_price': entry_price, 'ticket': ticket, 'timestamp': TimeService.get_current_utc()
        }
    
    def clear_position(self, symbol: str):
        if symbol in self.open_positions:
            return self.open_positions.pop(symbol)
        return None

    def _get_context_data(self, symbol: str, config: ModeConfig) -> pd.DataFrame:
        if not self.sm_service: return None
        try:
            now = TimeService.get_current_utc()
            if symbol in self.context_cache:
                last_update, cached_df = self.context_cache[symbol]
                if (now - last_update).total_seconds() < 900:
                    return cached_df
            
            # Fetch context data
            tf = config.context_timeframe
            # Convert MT5 tf to minutes for get_all_data if needed, or assume it accepts MT5 constant
            # sm_service.get_all_data expects TIMEFRAME_ENUM usually
            data_dict = self.sm_service.get_all_data(symbol, tf, count=100)
            if data_dict and 'data' in data_dict:
                df = data_dict['data']
                self.context_cache[symbol] = (now, df)
                return df
        except Exception as e:
            logger.error(f"Error fetching context data: {e}")
        return None

    def process_live_candle(self, symbol: str, timeframe: int, df_entry: pd.DataFrame) -> Optional[IVRSignal]:
        if self.has_open_position(symbol): return None
        if df_entry is None or len(df_entry) < 50: return None
        
        strategy = self.get_or_create_strategy(symbol, timeframe)
        
        # Use persistent indicator cache for incremental updates (10-50x faster)
        try:
            from services.indicator_cache_service import get_indicator_cache
            cache = get_indicator_cache()
            cache_key = cache.get_cache_key(symbol, timeframe, "IVR", "entry")
            df_entry = cache.update_incremental(
                cache_key, df_entry, 
                strategy.calculate_entry_indicators,
                strategy
            )
        except ImportError:
            # Fallback to full calculation if cache not available
            df_entry = strategy.calculate_entry_indicators(df_entry)
        except Exception as e:
            logger.debug(f"Cache error, using full calc: {e}")
            df_entry = strategy.calculate_entry_indicators(df_entry)
        
        df_context = self._get_context_data(symbol, strategy.config)
        
        if df_context is None or len(df_context) < 20: return None
        
        # Context indicators are already cached via _get_context_data 900s TTL
        df_context = strategy.calculate_context_indicators(df_context)
        
        return strategy.check_entry(
            df_entry=df_entry,
            df_context=df_context,
            symbol=symbol,
            idx=-1
        )

    def reset_state(self, symbol: str, timeframe: int):
        key = f"{symbol}_{timeframe}"
        if key in self.strategies:
            self.strategies[key].reset()
        self.clear_position(symbol)
