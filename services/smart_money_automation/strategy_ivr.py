"""Institutional Value Reversal (IVR) Strategy - Multi-Timeframe (MTF)

A high-probability trading strategy combining H4 Market Structure Context with
M15 Entry Triggers using RSI and EMA filters.

Protocol:
1. Context (H4):
   - Determine Swing Trend (Bullish/Bearish) using Swing Length 20.
   - Determine Value Zone (Premium/Discount) relative to 50% of H4 range.
   - Long Bias: H4 Bullish + Discount Zone.
   - Short Bias: H4 Bearish + Premium Zone.

2. Entry (M15):
   - RSI (14) crosses 30 (Buy) or 70 (Sell).
   - Price relates to EMA 50 (Close > EMA for Buy).
   - Structure Shift / Reversal Pattern.
"""
import pandas as pd
import numpy as np
import logging
from dataclasses import dataclass
from typing import Optional, Dict
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class IVRSignal:
    """IVR trading signal"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_price: float
    stop_loss: float
    take_profit: float
    timeframe: str  # Entry timeframe (e.g., "M15")
    timestamp: datetime
    
    # Confluence info
    h4_trend: str  # "BULLISH" or "BEARISH"
    h4_zone: str  # "PREMIUM" or "DISCOUNT"
    m15_rsi: float
    m15_ema: float
    trigger_type: str  # "STRUCTURE_BREAK" or "PATTERN"
    
    # Additional fields for compatibility
    confluences: list = None
    confluence_score: int = 85
    reasoning: str = ""
    volume: float = 0.01
    alerted: bool = False
    
    def __post_init__(self):
        if self.confluences is None:
            self.confluences = [
                f"H4 {self.h4_trend}",
                f"H4 {self.h4_zone}",
                f"M15 RSI: {self.m15_rsi:.1f}",
                f"M15 {self.trigger_type}"
            ]
        self.reasoning = f"IVR {self.action}: H4 {self.h4_trend}/{self.h4_zone} + M15 Trigger"


class IVRStrategy:
    """Institutional Value Reversal Strategy (MTF Edition)"""
    
    def __init__(self,
                 swing_length: int = 20,
                 rsi_length: int = 14,
                 rsi_overbought: int = 70,
                 rsi_oversold: int = 30,
                 ema_length: int = 50,
                 rsi_lookback: int = 15,
                 warmup_bars: int = 500,
                 risk_reward_ratio: float = 3.0,
                 sl_tp_mode: str = "ATR-based",
                 atr_sl_mult: float = 1.5,
                 atr_tp_mult: float = 3.0,
                 atr_period: int = 14):
        """Initialize IVR Strategy
        
        Args:
            swing_length: H4 Swing detection length (default 20)
            rsi_length: M15 RSI Period (default 14)
            rsi_overbought: M15 Overbought threshold (default 70)
            rsi_oversold: M15 Oversold threshold (default 30)
            ema_length: M15 EMA Period (default 50)
            rsi_lookback: RSI Memory lookback window (default 15)
            warmup_bars: Minimum bars before trading (default 500 for EMA/RSI/H4 stabilization)
            risk_reward_ratio: Target R:R for Fixed R:R mode (default 3.0)
            sl_tp_mode: "Fixed R:R" or "ATR-based" (default "Fixed R:R")
            atr_sl_mult: ATR multiplier for Stop Loss in ATR mode (default 1.5)
            atr_tp_mult: ATR multiplier for Take Profit in ATR mode (default 3.0)
            atr_period: ATR calculation period (default 14)
        """
        self.swing_length = swing_length
        self.rsi_length = rsi_length
        self.rsi_overbought = rsi_overbought
        self.rsi_oversold = rsi_oversold
        self.ema_length = ema_length
        self.rsi_lookback = rsi_lookback
        self.warmup_bars = warmup_bars
        self.risk_reward_ratio = risk_reward_ratio
        
        # SL/TP Mode Configuration
        self.sl_tp_mode = sl_tp_mode
        self.atr_sl_mult = atr_sl_mult
        self.atr_tp_mult = atr_tp_mult
        self.atr_period = atr_period
        
        # State tracking for H4 Context
        self._h4_swing_high: float = 0.0
        self._h4_swing_low: float = float('inf')
        self._h4_trend: int = 0  # 1 = Bullish, -1 = Bearish
        
    def calculate_h4_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate Context Indicators on H4 Data"""
        df = df.copy()
        
        # Swing High/Low Detection (Past-only, no lookahead)
        df['swing_high'] = df['high'].rolling(window=self.swing_length, min_periods=self.swing_length).max()
        df['swing_low'] = df['low'].rolling(window=self.swing_length, min_periods=self.swing_length).min()
        
        # We need to detect trend Statefully based on closed candles
        # Vectorized approximation for trend:
        # If High > Prev Swing High -> Bullish
        # If Low < Prev Swing Low -> Bearish
        
        # Initialize columns
        df['trend'] = 0
        df['struct_high'] = df['swing_high'] # Placeholder
        df['struct_low'] = df['swing_low']   # Placeholder
        
        # Iterative approach is safer for correct Structure State
        # Optimization: We can do it once on the full DF
        
        # FIX: Initialize from first valid swing points instead of 0.0/inf
        # This prevents equilibrium from becoming inf or invalid
        first_valid_idx = df['swing_high'].first_valid_index()
        if first_valid_idx is not None:
            curr_struct_high = df.loc[first_valid_idx, 'swing_high']
            curr_struct_low = df.loc[first_valid_idx, 'swing_low']
        else:
            # Fallback to first bar's high/low if no swing points yet
            curr_struct_high = df['high'].iloc[0]
            curr_struct_low = df['low'].iloc[0]
        
        curr_trend = 0
        
        trends = []
        struct_highs = []
        struct_lows = []
        
        for i in range(len(df)):
            high = df.iloc[i]['high']
            low = df.iloc[i]['low']
            # Look at previous bar's swing points to determine break
            if i > 0:
                prev_swing_high = df.iloc[i-1]['swing_high']
                prev_swing_low = df.iloc[i-1]['swing_low']
                
                # Update Structure State
                if not pd.isna(prev_swing_high):
                    # BOS Logic
                    if high > curr_struct_high:
                        curr_trend = 1
                        curr_struct_high = high # New high is established by the break
                        
                    if low < curr_struct_low:
                        curr_trend = -1
                        curr_struct_low = low
                    
                    # Update trailing extremums for zone calc
                    if high > curr_struct_high: curr_struct_high = high
                    if low < curr_struct_low: curr_struct_low = low
            
            trends.append(curr_trend)
            struct_highs.append(curr_struct_high)
            struct_lows.append(curr_struct_low)
            
        df['trend'] = trends
        df['struct_high'] = struct_highs
        df['struct_low'] = struct_lows
        
        # FIX: Use ROLLING WINDOW for equilibrium instead of trailing extremes
        # This keeps equilibrium relevant to current price action rather than
        # trailing from weeks ago in a strong trend
        equilibrium_lookback = 50  # ~200 hours / ~8 trading days for H4
        df['rolling_high'] = df['high'].rolling(window=equilibrium_lookback, min_periods=1).max()
        df['rolling_low'] = df['low'].rolling(window=equilibrium_lookback, min_periods=1).min()
        df['equilibrium'] = (df['rolling_high'] + df['rolling_low']) / 2
        
        return df

    def calculate_m15_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate Entry Indicators on M15 Data"""
        df = df.copy()
        
        # RSI
        delta = df['close'].diff()
        gain = delta.where(delta > 0, 0.0)
        loss = -delta.where(delta < 0, 0.0)
        avg_gain = gain.ewm(alpha=1/self.rsi_length, min_periods=self.rsi_length, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/self.rsi_length, min_periods=self.rsi_length, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.inf)
        df['rsi'] = 100 - (100 / (1 + rs))
        
        # EMA
        df['ema'] = df['close'].ewm(span=self.ema_length, adjust=False).mean()
        
        # ATR (Average True Range) for volatility-based SL/TP
        high_low = df['high'] - df['low']
        high_close = (df['high'] - df['close'].shift()).abs()
        low_close = (df['low'] - df['close'].shift()).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr'] = true_range.rolling(window=self.atr_period, min_periods=self.atr_period).mean()
        
        # Structure Shifts (M15)
        # Using a shorter swing for agile detection
        short_swing = 5
        df['local_high'] = df['high'].rolling(window=short_swing, min_periods=short_swing).max()
        df['local_low'] = df['low'].rolling(window=short_swing, min_periods=short_swing).min()
        
        return df

    def check_entry(self, 
                    df_m15: pd.DataFrame, 
                    df_h4: pd.DataFrame,
                    symbol: str = "",
                    idx: int = -1) -> Optional[IVRSignal]:
        """Check for MTF Entry Signal
        
        Args:
            df_m15: M15 Data with indicators
            df_h4: H4 Data with indicators
            idx: Index in df_m15 to check
        """
        if idx == -1: idx = len(df_m15) - 1
        
        # WARMUP BUFFER: Enforce minimum bars for indicator stabilization
        # EMA/RSI need ~200 bars, H4 structure needs 320-500 M15 bars
        if idx < self.warmup_bars:
            return None  # Still in warmup period
        
        bar_m15 = df_m15.iloc[idx]
        ts_m15 = pd.to_datetime(bar_m15['time'])
        
        # --- 1. GET H4 CONTEXT ---
        h4_candidates = df_h4[df_h4['time'] < ts_m15]
        if h4_candidates.empty:
            # logger.debug(f"Reject {ts_m15}: No H4 data found prior to this time")
            return None
            
        bar_h4 = h4_candidates.iloc[-1]
        
        # Determine Context
        h4_trend = bar_h4['trend'] # 1 or -1
        h4_equil = bar_h4['equilibrium']
        
        # Filter: Price vs H4 Zones
        # Current M15 price vs H4 Equilibrium
        current_price = bar_m15['close']
        
        is_discount = current_price < h4_equil
        is_premium = current_price > h4_equil
        
        # --- 2. CHECK BIAS ---
        long_bias = (h4_trend == 1) and is_discount
        short_bias = (h4_trend == -1) and is_premium
        
        if not long_bias and not short_bias:
            # logger.debug(f"Reject {ts_m15}: Bias mismatch (Trend={h4_trend}, Disc={is_discount}, Prem={is_premium}, Price={current_price:.2f}, Equil={h4_equil:.2f})")
            return None
            
        # --- 3. M15 ENTRY TRIGGERS (Sequential Logic) ---
        # The Trigger: Structure Break MUST happen on current candle
        # The Conditions: RSI Memory + EMA State
        
        rsi = bar_m15['rsi']
        ema = bar_m15['ema']
        
        trigger_type = None
        action = None
        stop_loss = 0.0
        take_profit = 0.0
        
        # --- LONG SETUP (Sequential Logic) ---
        if long_bias:
            # === TRIGGER: Structure Break MUST happen NOW ===
            prev_local_high = df_m15.iloc[idx-1]['local_high']
            struct_break_now = current_price > prev_local_high
            
            if struct_break_now:
                # === CONDITION 1: EMA State (current bar) ===
                ema_aligned = current_price > ema
                
                # === CONDITION 2: RSI Memory (was oversold in lookback window?) ===
                lookback_start = max(0, idx - self.rsi_lookback)
                rsi_window = df_m15['rsi'].iloc[lookback_start:idx+1]
                was_oversold = (rsi_window < self.rsi_oversold).any()
                
                if ema_aligned and was_oversold:
                    action = "BUY"
                    trigger_type = "STRUCT_BREAK+RSI_MEM"
                    
                    # SL/TP Calculation based on Mode
                    if self.sl_tp_mode == "ATR-based":
                        # PineScript-inspired: Use Low as anchor for BUY stop loss
                        # This places SL below recent low, reducing wick stop-outs
                        raw_atr = bar_m15.get('atr', 0)
                        candle_low = bar_m15['low']
                        
                        if pd.isna(raw_atr) or raw_atr <= 0:
                            atr_pct = 0.003  # Fallback: 0.3% of price
                        else:
                            atr_pct = raw_atr / current_price  # Normalize as % of price
                        
                        # Enforce minimum SL distance (0.15% = ~10 points on US500)
                        MIN_ATR_PCT = 0.0015
                        atr_pct = max(atr_pct, MIN_ATR_PCT)
                        
                        # SL: Below the Low (PineScript: Low - ATR × mult)
                        sl_distance = candle_low * atr_pct * self.atr_sl_mult
                        stop_loss = candle_low - sl_distance
                        
                        # TP: Above entry by same risk ratio
                        risk = current_price - stop_loss
                        take_profit = current_price + (risk * (self.atr_tp_mult / self.atr_sl_mult))
                        
                        trigger_type += f" [ATR%:{atr_pct:.4%}, SL:{stop_loss:.2f}]"
                    else:
                        # Fixed R:R: Use structure-based SL
                        stop_loss = df_m15.iloc[idx-1]['local_low']  # Recent low
                        if stop_loss >= current_price: 
                            stop_loss = current_price * 0.999
                        sl_dist = current_price - stop_loss
                        take_profit = current_price + (sl_dist * self.risk_reward_ratio)

        # --- SHORT SETUP (Sequential Logic) ---
        elif short_bias:
            # === TRIGGER: Structure Break MUST happen NOW ===
            prev_local_low = df_m15.iloc[idx-1]['local_low']
            struct_break_now = current_price < prev_local_low
            
            if struct_break_now:
                # === CONDITION 1: EMA State (current bar) ===
                ema_aligned = current_price < ema
                
                # === CONDITION 2: RSI Memory (was overbought in lookback window?) ===
                lookback_start = max(0, idx - self.rsi_lookback)
                rsi_window = df_m15['rsi'].iloc[lookback_start:idx+1]
                was_overbought = (rsi_window > self.rsi_overbought).any()
                
                if ema_aligned and was_overbought:
                    action = "SELL"
                    trigger_type = "STRUCT_BREAK+RSI_MEM"
                    
                    # SL/TP Calculation based on Mode
                    if self.sl_tp_mode == "ATR-based":
                        # PineScript-inspired: Use High as anchor for SELL stop loss
                        # This places SL above recent high, reducing wick stop-outs
                        raw_atr = bar_m15.get('atr', 0)
                        candle_high = bar_m15['high']
                        
                        if pd.isna(raw_atr) or raw_atr <= 0:
                            atr_pct = 0.003  # Fallback: 0.3% of price
                        else:
                            atr_pct = raw_atr / current_price  # Normalize as % of price
                        
                        # Enforce minimum SL distance (0.15% = ~10 points on US500)
                        MIN_ATR_PCT = 0.0015
                        atr_pct = max(atr_pct, MIN_ATR_PCT)
                        
                        # SL: Above the High (PineScript: High + ATR × mult)
                        sl_distance = candle_high * atr_pct * self.atr_sl_mult
                        stop_loss = candle_high + sl_distance
                        
                        # TP: Below entry by same risk ratio
                        risk = stop_loss - current_price
                        take_profit = current_price - (risk * (self.atr_tp_mult / self.atr_sl_mult))
                        
                        trigger_type += f" [ATR%:{atr_pct:.4%}, SL:{stop_loss:.2f}]"
                    else:
                        # Fixed R:R: Use structure-based SL
                        stop_loss = df_m15.iloc[idx-1]['local_high']
                        if stop_loss <= current_price: 
                            stop_loss = current_price * 1.001
                        sl_dist = stop_loss - current_price
                        take_profit = current_price - (sl_dist * self.risk_reward_ratio)
                
        if action:
            return IVRSignal(
                symbol=symbol,
                action=action,
                entry_price=current_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                timeframe="M15",
                timestamp=ts_m15,
                h4_trend="BULLISH" if h4_trend == 1 else "BEARISH",
                h4_zone="DISCOUNT" if is_discount else "PREMIUM",
                m15_rsi=rsi,
                m15_ema=ema,
                trigger_type=trigger_type
            )
            
        return None
        
    def reset(self):
        """Reset state"""
        self._h4_swing_high = 0.0
        self._h4_swing_low = float('inf')


class IVRLiveAdapter:
    """Live Adapter for MTF IVR Strategy
    
    Includes position tracking to prevent duplicate signals while a trade is open.
    """
    
    def __init__(self, smart_money_service=None, **strategy_kwargs):
        self.strategy_kwargs = strategy_kwargs
        self.sm_service = smart_money_service
        self.strategies = {}
        # H4 Data Cache to avoid excessive fetching
        # Key: symbol, Value: (timestamp, df_h4)
        self.h4_cache = {}
        
        # CRITICAL FIX: Position tracking to prevent duplicate signals
        # Key: symbol, Value: dict with position info
        self.open_positions: Dict[str, dict] = {}
        
    def get_or_create_strategy(self, symbol: str, timeframe: int) -> IVRStrategy:
        """Get or create strategy for symbol/timeframe"""
        key = f"{symbol}_{timeframe}"
        if key not in self.strategies:
            self.strategies[key] = IVRStrategy(**self.strategy_kwargs)
            logger.info(f"Created IVR strategy for {key}")
        return self.strategies[key]

    def has_open_position(self, symbol: str) -> bool:
        """Check if we have an open position for this symbol"""
        return symbol in self.open_positions
    
    def register_position(self, symbol: str, action: str, entry_price: float, ticket: int = None):
        """Register an open position (call after trade execution)"""
        self.open_positions[symbol] = {
            'action': action,
            'entry_price': entry_price,
            'ticket': ticket,
            'timestamp': datetime.now()
        }
        logger.info(f"IVR: Registered position {action} {symbol} @ {entry_price}")
    
    def clear_position(self, symbol: str):
        """Clear position tracking (call when trade closes)"""
        if symbol in self.open_positions:
            pos = self.open_positions.pop(symbol)
            logger.info(f"IVR: Cleared position for {symbol}")
            return pos
        return None

    def _get_h4_data(self, symbol: str) -> pd.DataFrame:
        """Fetch H4 data for Context"""
        if not self.sm_service:
            logger.error("SmartMoneyService missing in IVRLiveAdapter")
            return None
            
        try:
            # Check cache (update every 15 mins is enough for H4 context)
            now = datetime.now()
            if symbol in self.h4_cache:
                last_update, cached_df = self.h4_cache[symbol]
                if (now - last_update).total_seconds() < 900: # 15 mins
                    return cached_df

            # Fetch new data - Use 240 for H4
            data_dict = self.sm_service.get_all_data(symbol, 240, count=100)
            if data_dict and 'data' in data_dict:
                df = data_dict['data']
                self.h4_cache[symbol] = (now, df)
                return df
                
        except Exception as e:
            logger.error(f"Error fetching H4 data: {e}")
            
        return None

    def process_live_candle(self, symbol: str, timeframe: int,
                           df_m15: pd.DataFrame) -> Optional[IVRSignal]:
        """Process Live Candle (M15 entry)
        
        Returns signal only if no open position exists for this symbol.
        """
        # CRITICAL FIX: Don't signal if we already have an open position
        if self.has_open_position(symbol):
            return None  # Already in a trade, don't generate duplicate signals
        
        # 1. Validation
        if df_m15 is None or len(df_m15) < 50: 
            return None
        
        # 2. Get Strategy
        strategy = self.get_or_create_strategy(symbol, timeframe)
        
        # 3. Calculate M15 Indicators
        df_m15 = strategy.calculate_m15_indicators(df_m15)
        
        # 4. Fetch and Calculate H4 Context
        df_h4 = self._get_h4_data(symbol)
        if df_h4 is None or len(df_h4) < 20:
            logger.warning(f"Insufficient H4 data for {symbol} IVR context")
            return None
            
        df_h4 = strategy.calculate_h4_indicators(df_h4)
        
        # 5. Check Signal
        signal = strategy.check_entry(
            df_m15=df_m15,
            df_h4=df_h4,
            symbol=symbol,
            idx=-1
        )
        
        if signal:
            logger.info(f"IVR LIVE SIGNAL: {signal.action} {symbol} @ {signal.entry_price}")
            
        return signal        
        
    def reset_state(self, symbol: str, timeframe: int):
        """Reset strategy state"""
        key = f"{symbol}_{timeframe}"
        if key in self.strategies:
            self.strategies[key].reset()
            del self.strategies[key]
        # Also clear any position tracking
        self.clear_position(symbol)
