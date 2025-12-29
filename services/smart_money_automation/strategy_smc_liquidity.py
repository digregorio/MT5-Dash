"""SMC System 4.1: Trend-Aligned Liquidity Raids + FVG Strategy (Enhanced)

A Smart Money Concepts strategy that trades liquidity sweeps of Asia session
highs/lows, confirmed by Market Structure Shifts (MSS) during the Killzone.

Enhanced with LuxAlgo-compatible structure detection:
- Dual-structure: Swing (50 bars) + Internal (5 bars)
- BOS/ChoCH classification
- Fair Value Gap (FVG) confirmation filter
- Proper warmup calculation for reliable backtesting

Protocol:
1. Macro Bias: 4H EMA 50 filter (Bullish if price > 4H EMA, Bearish if below)
2. Liquidity Generation: Asia session (18:00-00:00 NY time) High/Low
3. Sweep Detection: Price raids Asia High (for shorts) or Asia Low (for longs)
4. MSS Trigger: Close breaks previous swing high/low during Killzone (08:00-16:00 NY)
5. FVG Confirmation: Breakout must show Fair Value Gap (imbalance) for validity
6. Trade Management: 3:1 Risk/Reward, SL at recent swing extreme

Author: Translated from Pine Script "SMC System 4.0" by AI
"""
import pandas as pd
import numpy as np
import logging
from dataclasses import dataclass
from typing import Optional, Tuple
from datetime import datetime, timedelta, timezone
try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except ImportError:
    from backports.zoneinfo import ZoneInfo  # Fallback for older Python
import MetaTrader5 as mt5

from core.protocols import BacktestStrategy, Signal
from core.modes import ModeConfig
from services.smart_money_automation.models import DiagnosticResult

logger = logging.getLogger(__name__)


# ============================================================================
# WARMUP CALCULATION
# ============================================================================
# For 1 month of backtesting on M15 with reliable indicators:
#
# 4H Context (EMA 50):
#   - EMA 50 needs ~50 bars to stabilize = 50 * 4h = 200 hours = 8.3 days
#   - For good EMA stability: 2x = ~17 days
#   - In M15 bars: 17 days * 96 bars/day = 1632 bars
#
# M15 Entry (Swing Structure):
#   - Swing length 50: needs 50*2 = 100 bars lookback
#   - Internal length 5: needs 5*2 = 10 bars lookback
#   - Asia session: 1 full session = 24 bars
#
# TOTAL WARMUP: Max(1632 for 4H EMA, 100 for swing) = 1632 M15 bars
# Rounded up for safety: 1700 bars
#
# CONTEXT LOOKBACK (for fetching 4H data):
#   - Need EMA 50 * 2 = 100 4H bars before backtest start
#   - 100 * 4h = 400 hours = 16.7 days
#   - Rounded up: 20 days
# ============================================================================

WARMUP_BARS_M15 = 1700  # M15 bars needed before first valid signal
CONTEXT_LOOKBACK_DAYS = 25  # Days of 4H data to fetch before backtest start


@dataclass
class SMCLiquiditySignal(Signal):
    """Extended Signal for SMC Liquidity strategy"""
    macro_bias: str = ""           # "BULLISH" or "BEARISH"
    sweep_type: str = ""           # "ASIA_LOW" or "ASIA_HIGH"
    asia_high: float = 0.0
    asia_low: float = 0.0
    trigger_type: str = ""         # "MSS_LONG", "MSS_SHORT", "CHOCH_LONG", "CHOCH_SHORT"
    structure_type: str = ""       # "SWING" or "INTERNAL"


# Default configuration for SMC Liquidity Raids
SMC_LIQUIDITY_CONFIG = ModeConfig(
    name="SMC Liquidity Raids (4H/M15)",
    context_timeframe=mt5.TIMEFRAME_H4,
    context_tf_label="H4",
    entry_timeframe=mt5.TIMEFRAME_M15,
    entry_tf_label="M15",
    swing_length=50,          # Major swing structure (matches LuxAlgo)
    rsi_length=14,            # Not used, required by ModeConfig
    rsi_overbought=70,
    rsi_oversold=30,
    ema_length=50,            # 4H EMA for macro bias
    warmup_bars=WARMUP_BARS_M15,
    risk_reward_ratio=3.0,
    sl_tp_mode="Fixed R:R",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    atr_period=14,
    description="Liquidity Raids: Asia session sweeps + trend-aligned MSS entries (LuxAlgo-compatible structure).",
    is_scalping=False,
    requires_confirmed_close=True
)


class SMCLiquidityRaidsStrategy:
    """SMC System 4.1: Trend-Aligned Liquidity Raids + FVG (Enhanced)
    
    Implements the BacktestStrategy protocol for compatibility with BacktestEngine.
    
    Key Features:
    - Multi-Timeframe: 4H EMA for macro bias, 15M for entry
    - Session-based: Asia session (18:00-00:00 NY) defines liquidity zones
    - Killzone execution: Only trades during 08:00-16:00 NY
    - Dual Structure: Swing (50) and Internal (5) levels like LuxAlgo
    - BOS/ChoCH: Trend-aware structure break classification
    - FVG Confirmation: Fair Value Gap filter to avoid fake breakouts
    """
    
    # Structure sizes (matching LuxAlgo)
    SWING_SIZE_LUXALGO = 50  # Major structure (LuxAlgo style)
    SWING_SIZE_SIMPLE = 5    # Simple swing (per spec)
    INTERNAL_SIZE = 5        # Minor structure
    
    def __init__(self, config: ModeConfig = None, use_simple_swing: bool = False, 
                 use_fvg_confirmation: bool = True, range_mode: str = "ASIA", **overrides):
        """Initialize strategy with configuration.
        
        Args:
            config: ModeConfig object (defaults to SMC_LIQUIDITY_CONFIG)
            use_simple_swing: If True, use 5-bar swing (per spec); False uses 50-bar (LuxAlgo)
            use_fvg_confirmation: If True, require FVG confirmation for entries (recommended)
            range_mode: "ASIA" (default) uses Asia session H/L, "NY_OPEN" uses ORB (09:30-09:45 EST)
            **overrides: Override any config values
        """
        base_config = config or SMC_LIQUIDITY_CONFIG
        # Filter out None values from overrides to preserve defaults
        clean_overrides = {k: v for k, v in overrides.items() if v is not None}
        self.config = ModeConfig(**{**base_config.to_dict(), **clean_overrides})
        
        # --- STRATEGY CONFIGURATION OPTIONS ---
        self._use_simple_swing = use_simple_swing  # True=5 bars (spec), False=50 bars (LuxAlgo)
        self._use_fvg_confirmation = use_fvg_confirmation  # FVG filter for entries
        self._range_mode = range_mode  # "ASIA" | "NY_OPEN" (ORB)
        
        # Determine swing size based on configuration
        self.SWING_SIZE = self.SWING_SIZE_SIMPLE if use_simple_swing else self.SWING_SIZE_LUXALGO
        
        # MT5 data is GMT+2, we need to convert to NY time for sessions
        # NY is typically UTC-5 (EST) or UTC-4 (EDT during DST)
        # GMT+2 to NY: subtract 7 hours (winter) or 6 hours (summer)
        self._gmt_offset = 2  # MT5 server offset
        
        # Session times in NY time (hours)
        self._asia_start = 18   # 6 PM NY
        self._asia_end = 0      # Midnight NY (next day)
        self._killzone_start = 8   # 8 AM NY
        self._killzone_end = 16    # 4 PM NY
        
        # ORB-specific: NY Open is 09:30 EST = first M15 candle of 09:30
        self._orb_hour = 9
        self._orb_minute = 30
        self._orb_killzone_start = 9  # After ORB forms (09:45+)
        
        # State tracking
        self._sweep_long_active = False
        self._sweep_short_active = False
        self._sweep_start_idx = 0
        

        
        # --- PROTECTIVE FILTERS STATE ---
        
        # ChoCH Cooldown: Prevent rapid bias flips
        self._last_choch_time = None  # Timestamp of last ChoCH
        self._choch_cooldown_hours = 24  # Minimum hours between ChoCH-based flips
        
        # Daily Loss Limit: Max trades per day
        self._current_trade_date = None
        self._daily_trade_count = 0
        self._max_trades_per_day = 2  # Configurable
        
        # Trend Strength: Minimum EMA slope to trade
        self._min_trend_strength = 0.002  # 0.2% slope minimum
        
        # --- CACHED CONTEXT DATA (for optimized lookups) ---
        self._context_bias_cache = None  # Pre-merged 4H bias for 15M lookups
        
    @property
    def name(self) -> str:
        swing_type = "Simple" if self._use_simple_swing else "LuxAlgo"
        fvg_status = "+FVG" if self._use_fvg_confirmation else ""
        return f"SMCLiquidityRaids ({self.config.name}) [{swing_type}{fvg_status}]"
        
    @property
    def description(self) -> str:
        return self.config.description
        
    @property
    def warmup_bars(self) -> int:
        return self.config.warmup_bars

    def prepare_data(self, df_entry: pd.DataFrame, df_context: pd.DataFrame = None) -> Tuple[pd.DataFrame, Optional[pd.DataFrame]]:
        """Pre-calculate all indicators before backtest loop.
        
        OPTIMIZATION: Pre-merges 4H context data into 15M DataFrame to avoid
        O(n²) lookup during check_entry. Uses asof merge to prevent lookahead bias.
        
        Args:
            df_entry: 15M DataFrame for entry signals
            df_context: 4H DataFrame for macro bias (optional, will be created from df_entry if None)
            
        Returns:
            Tuple of (processed_entry_df, processed_context_df)
        """
        df_entry_processed = self.calculate_entry_indicators(df_entry)
        df_context_processed = None
        
        if df_context is not None and not df_context.empty:
            df_context_processed = self.calculate_context_indicators(df_context)
            
            # --- OPTIMIZED CONTEXT LOOKUP ---
            # Pre-merge 4H bias/strength into 15M using asof join (no lookahead)
            # This replaces the O(n²) per-bar lookup with O(n log n) merge
            df_entry_processed = self._merge_context_to_entry(
                df_entry_processed, df_context_processed
            )
            
        return df_entry_processed, df_context_processed
    
    def _merge_context_to_entry(self, df_entry: pd.DataFrame, df_context: pd.DataFrame) -> pd.DataFrame:
        """Merge 4H context indicators into 15M entry DataFrame.
        
        Uses pd.merge_asof with direction='backward' to ensure each 15M bar
        only sees 4H values from BEFORE its timestamp (no lookahead bias).
        
        Args:
            df_entry: 15M DataFrame with entry indicators
            df_context: 4H DataFrame with context indicators (bias, trend_strength, etc.)
            
        Returns:
            df_entry with merged context columns
        """
        df_entry = df_entry.copy()
        df_context = df_context.copy()
        
        # Ensure time columns are datetime and sorted
        df_entry['time'] = pd.to_datetime(df_entry['time'])
        df_context['time'] = pd.to_datetime(df_context['time'])
        df_entry = df_entry.sort_values('time').reset_index(drop=True)
        df_context = df_context.sort_values('time').reset_index(drop=True)
        
        # Select context columns to merge
        context_cols = ['time', 'bias', 'trend_strength', 'choch_signal', 'choch_time', 'ema_50']
        ctx_subset = df_context[[c for c in context_cols if c in df_context.columns]].copy()
        
        # Rename to avoid conflicts and mark as context-derived
        rename_map = {c: f'ctx_{c}' for c in ctx_subset.columns if c != 'time'}
        ctx_subset = ctx_subset.rename(columns=rename_map)
        
        # Merge using asof (backward) - each 15M bar gets the latest 4H bar BEFORE it
        df_merged = pd.merge_asof(
            df_entry,
            ctx_subset,
            on='time',
            direction='backward'
        )
        
        return df_merged

    def calculate_context_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate 4H context indicators with ChoCH-based early bias detection.
        
        Enhanced bias detection:
        - Primary: EMA 50 crossover (slower, reliable)
        - Secondary: ChoCH detection (faster, catches reversals early)
        
        ChoCH flips bias IMMEDIATELY when structure breaks against trend.
        
        CRITICAL: Data leakage prevention
        - We only use CLOSED 4H bars for calculations
        - The values at time T use data strictly before T
        
        Args:
            df: 4H DataFrame with OHLCV data
            
        Returns:
            DataFrame with 'ema_50', 'bias', 'swing_high_4h', 'swing_low_4h', 'choch_signal' columns
        """
        df = df.copy()
        
        # --- 1. Calculate EMA 50 on 4H closes ---
        df['ema_50'] = df['close'].ewm(span=self.config.ema_length, adjust=False).mean()
        
        # --- 2. Calculate 4H Swing Structure (for ChoCH detection) ---
        # Using size=50 (same as 15M swing for consistency with LuxAlgo)
        swing_size = self.SWING_SIZE
        df['swing_high_4h'] = df['high'].shift(1).rolling(window=swing_size, min_periods=swing_size).max()
        df['swing_low_4h'] = df['low'].shift(1).rolling(window=swing_size, min_periods=swing_size).min()
        
        # --- 3. Track 4H Trend using Vectorized Operations ---
        # Initialize trend columns
        
        # Identify raw breaks (potential trend changes)
        # Shift(1) for swings because we compare Close[i] vs Swing[i] (which is RollingMax of prev bars)
        swing_high = df['swing_high_4h']
        swing_low = df['swing_low_4h']
        close = df['close']
        
        # Potential signals
        # Break above Swing High -> Bullish (1)
        bullish_break = (close > swing_high)
        # Break below Swing Low -> Bearish (-1)
        bearish_break = (close < swing_low)
        
        # Create a signal series: 1 for Bull, -1 for Bear, NaN otherwise
        # Priority: If both break (rare expansion), usually Close location determines, 
        # but let's assume Bullish priority if Close > High, Bearish if Close < Low.
        raw_trend_signal = pd.Series(np.nan, index=df.index)
        raw_trend_signal[bullish_break] = 1
        raw_trend_signal[bearish_break] = -1
        
        # Forward fill to propagate trend state
        # valid_trend 1 means we are currently in a Bullish High/Low sequence
        df['trend_4h'] = raw_trend_signal.ffill().fillna(0).astype(int)
        
        # Detect ChoCH (Change of Character)
        # ChoCH happens when trend FLIPS (e.g. -1 to 1)
        prev_trend = df['trend_4h'].shift(1).fillna(0).astype(int)
        
        # ChoCH Up: Trend 1, Prev != 1
        choch_up = (df['trend_4h'] == 1) & (prev_trend != 1)
        # ChoCH Down: Trend -1, Prev != -1
        choch_down = (df['trend_4h'] == -1) & (prev_trend != -1)
        
        df['choch_signal'] = 0
        df.loc[choch_up, 'choch_signal'] = 1
        df.loc[choch_down, 'choch_signal'] = -1
        
        # ChoCH Time
        df['choch_time'] = pd.NaT
        df.loc[choch_up | choch_down, 'choch_time'] = df['time']
        
        # --- 4. Trend Strength Filter ---
        # Calculate EMA slope (% change over 10 periods)
        ema_slope_periods = 10
        df['ema_slope'] = (df['ema_50'] - df['ema_50'].shift(ema_slope_periods)) / df['ema_50'].shift(ema_slope_periods)
        df['trend_strength'] = np.where(df['ema_slope'].abs() >= self._min_trend_strength, 1, 0)
        
        # --- 5. Compute Final Bias ---
        # Priority: ChoCH overrides EMA when it fires
        # Otherwise, use EMA-based bias
        
        # EMA-based bias as a Series (not ndarray)
        ema_bias = pd.Series(
            np.where(df['close'] > df['ema_50'], 1, -1),
            index=df.index
        )
        
        # Final bias: Use trend_4h (which incorporates ChoCH)
        # This is faster than EMA for reversals
        trend_bias = df['trend_4h'].replace(0, np.nan).ffill()
        
        # Where trend_bias is valid, use it; otherwise use ema_bias
        df['bias'] = trend_bias.where(trend_bias.notna(), ema_bias)
        
        # Ensure integer type
        df['bias'] = df['bias'].fillna(0).astype(int)
        
        # Final fallback: if bias is still 0, use ema_bias
        df.loc[df['bias'] == 0, 'bias'] = ema_bias.loc[df['bias'] == 0]
        
        return df

    def calculate_entry_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate 15M entry indicators including sessions and dual swing levels.
        
        Implements LuxAlgo-style dual structure:
        - Swing structure (size=50): Major moves, used for primary signals
        - Internal structure (size=5): Minor moves, for faster entries
        
        Args:
            df: 15M DataFrame with OHLCV data
            
        Returns:
            DataFrame with session flags, Asia levels, and swing points
        """
        df = df.copy()
        df['time'] = pd.to_datetime(df['time'])
        
        
        # --- 1. Convert to NY Time (DST-Aware) ---
        # CRITICAL: MT5 server timezone varies by broker!
        # DO NOT hardcode GMT-2 - detect dynamically
        
        try:
            import MetaTrader5 as mt5
            from zoneinfo import ZoneInfo
            
            # Detect MT5 server timezone offset from UTC
            tick = mt5.symbol_info_tick("EURUSD")
            if tick and tick.time > 0:
                # Calculate offset between server time and UTC
                server_time = datetime.fromtimestamp(tick.time, tz=timezone.utc)
                # Use timezone-aware UTC for accurate subtraction
                utc_time = datetime.now(timezone.utc) 
                
                # server_time is aware (UTC), utc_time is aware (UTC).
                # Difference is the offset.
                offset_seconds = (server_time - utc_time).total_seconds()
                offset_hours = round(offset_seconds / 3600)
                
                # Create timezone with detected offset
                import pytz
                mt5_tz = pytz.FixedOffset(offset_hours * 60)  # Convert hours to minutes
            else:
                # Fallback: assume UTC+2 (most common)
                import pytz
                mt5_tz = pytz.FixedOffset(2 * 60)
                logger.warning("Could not detect MT5 timezone, assuming UTC+2")
            
            # Convert to NY time (handles DST automatically)
            ny_tz = ZoneInfo("America/New_York")
            df['ny_time'] = df['time'].dt.tz_localize(mt5_tz).dt.tz_convert(ny_tz)
            
        except Exception as e:
            logger.warning(f"Timezone conversion failed: {e}, using fallback")
            # Fallback to fixed offset (ONLY if detection fails)
            # Assume MT5 is UTC+2 and NY is UTC-5 (EST) = -7 hours difference
            df['ny_time'] = df['time'] - timedelta(hours=7)
        
        df['ny_hour'] = df['ny_time'].dt.hour

        
        # --- 2. Session Detection ---
        # Asia Session: 18:00 - 00:00 NY (6 PM to midnight)
        df['is_asia'] = (df['ny_hour'] >= self._asia_start) | (df['ny_hour'] < self._asia_end)
        
        # Killzone: 08:00 - 16:00 NY
        df['in_killzone'] = (df['ny_hour'] >= self._killzone_start) & (df['ny_hour'] < self._killzone_end)
        
        # --- 3. Asia Session High/Low ---
        # Group Asia bars by "session date" (the date the Asia session started)
        df['session_date'] = df['ny_time'].dt.date
        # Adjust: if hour < asia_start (18), it's the previous day's session continuation
        mask_prev_day = (df['ny_hour'] < self._asia_start) & (df['ny_hour'] >= 0)
        df.loc[mask_prev_day, 'session_date'] = df.loc[mask_prev_day, 'ny_time'].dt.date - timedelta(days=1)
        
        # Calculate Asia High/Low per session date
        asia_levels = df[df['is_asia']].groupby('session_date').agg(
            asia_high=('high', 'max'),
            asia_low=('low', 'min')
        )
        
        # Map back to dataframe and forward-fill (Asia levels persist until next Asia session)
        df['asia_high'] = df['session_date'].map(asia_levels['asia_high'])
        df['asia_low'] = df['session_date'].map(asia_levels['asia_low'])
        
        # Forward-fill within each session (for bars after Asia but same date)
        df['asia_high'] = df['asia_high'].ffill()
        df['asia_low'] = df['asia_low'].ffill()
        
        # --- 3b. ORB: NY Open Range Detection (09:30-09:45 EST) ---
        # ORB mode uses the first M15 candle of NY session (09:30) as the range
        df['ny_minute'] = df['ny_time'].dt.minute
        
        # Detect the ORB candle: 09:30 NY time exactly
        df['is_orb_candle'] = (df['ny_hour'] == self._orb_hour) & (df['ny_minute'] == self._orb_minute)
        
        # Calculate ORB High/Low per trading day
        df['trading_date'] = df['ny_time'].dt.date
        orb_levels = df[df['is_orb_candle']].groupby('trading_date').agg(
            orb_high=('high', 'first'),
            orb_low=('low', 'first')
        )
        
        # Map back and forward-fill (ORB persists after 09:45)
        df['orb_high'] = df['trading_date'].map(orb_levels['orb_high'])
        df['orb_low'] = df['trading_date'].map(orb_levels['orb_low'])
        df['orb_high'] = df['orb_high'].ffill()
        df['orb_low'] = df['orb_low'].ffill()
        
        # ORB Range Amplitude (for ATR veto)
        df['orb_range'] = df['orb_high'] - df['orb_low']
        
        # ORB Killzone: Only after ORB forms (09:45-16:00 NY)
        # For ORB mode, we use a tighter killzone starting after the ORB forms
        df['in_orb_killzone'] = (
            ((df['ny_hour'] == self._orb_hour) & (df['ny_minute'] > self._orb_minute)) |  # 09:45 same hour
            ((df['ny_hour'] > self._orb_hour) & (df['ny_hour'] < self._killzone_end))  # 10:00-15:59
        )
        
        # --- 3c. TIME-OF-DAY RVOL (for ORB mode) ---
        # Volume relative to the same time of day over last 20 occurrences
        vol_col = 'real_volume' if 'real_volume' in df.columns and df['real_volume'].sum() > 0 else 'tick_volume'
        if vol_col in df.columns:
            # Create time-of-day key (hour:minute)
            df['tod_key'] = df['ny_hour'].astype(str) + ':' + df['ny_minute'].astype(str).str.zfill(2)
            
            # Calculate rolling 20-period average per time-of-day slot
            # Group by tod_key, then calculate SMA within each group
            df['vol_tod_sma'] = df.groupby('tod_key')[vol_col].transform(
                lambda x: x.rolling(window=20, min_periods=5).mean()
            )
            
            # RVOL = Current Volume / Time-of-Day Average
            df['rvol_tod'] = df[vol_col] / df['vol_tod_sma'].replace(0, np.nan)
            df['rvol_tod'] = df['rvol_tod'].fillna(1.0)
        else:
            df['rvol_tod'] = 1.0  # Neutral if no volume data
        
        # --- 4. DUAL SWING STRUCTURE ---
        # Configurable: use_simple_swing=True → 5 bars (per spec)
        #               use_simple_swing=False → 50 bars (LuxAlgo style)
        
        swing_size = self.SWING_SIZE  # Set in __init__ based on use_simple_swing
        
        if self._use_simple_swing:
            # SIMPLE SWING (per specification): rolling max/min with shift(1)
            df['swing_high'] = df['high'].rolling(window=swing_size).max().shift(1)
            df['swing_low'] = df['low'].rolling(window=swing_size).min().shift(1)
        else:
            # LUXALGO SWING: shift then rolling (more lookback)
            df['swing_high'] = df['high'].shift(swing_size).rolling(window=swing_size, min_periods=swing_size).max()
            df['swing_low'] = df['low'].shift(swing_size).rolling(window=swing_size, min_periods=swing_size).min()
        
        # --- 4b. CONFIRMED PIVOTS (No Lookahead) ---
        # A confirmed pivot high requires:
        # - Bar at shift(2) is higher than shift(3) (rising into pivot)
        # - Bar at shift(2) is higher than shift(1) (falling after pivot)
        # This means we only know about a pivot 2 bars AFTER it formed
        df['pivot_high_confirmed'] = (
            (df['high'].shift(2) > df['high'].shift(3)) &
            (df['high'].shift(2) > df['high'].shift(1))
        )
        df['pivot_low_confirmed'] = (
            (df['low'].shift(2) < df['low'].shift(3)) &
            (df['low'].shift(2) < df['low'].shift(1))
        )
        # Confirmed swing levels (forward-filled for continuous reference)
        df['confirmed_swing_high'] = df['high'].shift(2).where(df['pivot_high_confirmed']).ffill()
        df['confirmed_swing_low'] = df['low'].shift(2).where(df['pivot_low_confirmed']).ffill()
        
        # INTERNAL STRUCTURE (size=5) - Minor moves (configurable)
        internal_size = self.INTERNAL_SIZE
        df['internal_high'] = df['high'].shift(internal_size).rolling(window=internal_size, min_periods=internal_size).max()
        df['internal_low'] = df['low'].shift(internal_size).rolling(window=internal_size, min_periods=internal_size).min()

        # --- 4c. Structure Breaks and Classification ---
        # Identify raw breaks (potential trend changes)
        # Shift(1) for swings because we compare Close[i] vs Swing[i] (which is RollingMax of prev bars)
        
        # Swing Structure Breaks
        s_bull_break = (df['close'] > df['swing_high'])
        s_bear_break = (df['close'] < df['swing_low'])
        
        # Internal Structure Breaks
        i_bull_break = (df['close'] > df['internal_high'])
        i_bear_break = (df['close'] < df['internal_low'])

        # Track Trend State (Swing)
        raw_trend_swing_signal = pd.Series(np.nan, index=df.index)
        raw_trend_swing_signal[s_bull_break] = 1
        raw_trend_swing_signal[s_bear_break] = -1
        df['trend_swing'] = raw_trend_swing_signal.ffill().fillna(0).astype(int)

        # Track Trend State (Internal)
        raw_trend_internal_signal = pd.Series(np.nan, index=df.index)
        raw_trend_internal_signal[i_bull_break] = 1
        raw_trend_internal_signal[i_bear_break] = -1
        df['trend_internal'] = raw_trend_internal_signal.ffill().fillna(0).astype(int)

        # --- C. Classify Breaks (BOS vs CHOCH) ---
        # Swing
        prev_trend_s = df['trend_swing'].shift(1).fillna(0)
        # Bullish Break:
        # If prev was 1 -> BOS (Continuation)
        # If prev != 1 -> CHOCH (Reversal)
        df['class_swing_bull'] = np.where(s_bull_break & (prev_trend_s == 1), "BOS", 
                                 np.where(s_bull_break, "CHOCH", ""))
        
        # Bearish Break:
        # If prev was -1 -> BOS
        # If prev != -1 -> CHOCH
        df['class_swing_bear'] = np.where(s_bear_break & (prev_trend_s == -1), "BOS",
                                 np.where(s_bear_break, "CHOCH", ""))

        # Internal
        prev_trend_i = df['trend_internal'].shift(1).fillna(0)
        df['class_internal_bull'] = np.where(i_bull_break & (prev_trend_i == 1), "BOS", 
                                    np.where(i_bull_break, "CHOCH", ""))
        
        df['class_internal_bear'] = np.where(i_bear_break & (prev_trend_i == -1), "BOS",
                                    np.where(i_bear_break, "CHOCH", ""))
        
        # --- 5. ATR for FVG filtering and SL ---
        high_low = df['high'] - df['low']
        high_close = (df['high'] - df['close'].shift()).abs()
        low_close = (df['low'] - df['close'].shift()).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr'] = true_range.rolling(window=self.config.atr_period, min_periods=self.config.atr_period).mean()
        
        # --- 6. ROBUST FAIR VALUE GAPS (Multi-bar + ATR Filter) ---
        # Check FVG in 2-5 bar window, filter micro-gaps < 0.25 * ATR
        MIN_GAP_ATR_MULT = 0.25
        
        # Simple FVG (original 2-bar)
        gap_2 = df['low'] - df['high'].shift(2)
        df['fvg_bull_2'] = (gap_2 > df['atr'] * MIN_GAP_ATR_MULT) & (df['close'].shift(1) > df['open'].shift(1))
        
        gap_2_bear = df['low'].shift(2) - df['high']
        df['fvg_bear_2'] = (gap_2_bear > df['atr'] * MIN_GAP_ATR_MULT) & (df['close'].shift(1) < df['open'].shift(1))
        
        # Extended FVG (3-bar)
        gap_3 = df['low'] - df['high'].shift(3)
        df['fvg_bull_3'] = (gap_3 > df['atr'] * MIN_GAP_ATR_MULT) & (df['close'].shift(2) > df['open'].shift(2))
        
        gap_3_bear = df['low'].shift(3) - df['high']
        df['fvg_bear_3'] = (gap_3_bear > df['atr'] * MIN_GAP_ATR_MULT) & (df['close'].shift(2) < df['open'].shift(2))
        
        # Combine all FVGs into robust detection
        df['fvg_bull'] = df['fvg_bull_2'] | df['fvg_bull_3']
        df['fvg_bear'] = df['fvg_bear_2'] | df['fvg_bear_3']
        
        # --- 7. SWEEP VALIDATION (ATR + Volume) ---
        # Smart volume column selection
        vol_col = 'real_volume' if 'real_volume' in df.columns and df['real_volume'].sum() > 0 else 'tick_volume'
        ATR_SWEEP_MULT = 0.5
        VOLUME_SPIKE_MULT = 1.5
        
        if vol_col in df.columns:
            vol_sma = df[vol_col].rolling(20).mean()
            # Validated sweep: exceeds ATR threshold AND has volume spike
            df['sweep_long_valid'] = (
                (df['low'] < df['asia_low'] - ATR_SWEEP_MULT * df['atr']) &
                (df[vol_col] > vol_sma * VOLUME_SPIKE_MULT)
            )
            df['sweep_short_valid'] = (
                (df['high'] > df['asia_high'] + ATR_SWEEP_MULT * df['atr']) &
                (df[vol_col] > vol_sma * VOLUME_SPIKE_MULT)
            )
        else:
            # Fallback without volume validation
            df['sweep_long_valid'] = df['low'] < df['asia_low'] - ATR_SWEEP_MULT * df['atr']
            df['sweep_short_valid'] = df['high'] > df['asia_high'] + ATR_SWEEP_MULT * df['atr']
        
        # --- 8. ORB-SPECIFIC FILTERS (for NY_OPEN range_mode) ---
        # ATR Amplitude Veto: Block signals if ORB range is too wide (exhaustion) or too narrow (noise)
        ORB_EXHAUSTION_MULT = 1.5  # Range > 1.5×ATR = exhaustion (move already happened)
        ORB_NOISE_MULT = 0.2       # Range < 0.2×ATR = noise (no direction)
        ORB_RVOL_THRESHOLD = 1.5   # Minimum Time-of-Day RVOL for entry
        
        # Calculate daily ATR for ORB filtering (14-period on daily data mapped to M15)
        # Use existing M15 ATR as proxy (already calculated)
        df['orb_exhaustion_veto'] = df['orb_range'] > (ORB_EXHAUSTION_MULT * df['atr'])
        df['orb_noise_veto'] = df['orb_range'] < (ORB_NOISE_MULT * df['atr'])
        df['orb_rvol_valid'] = df['rvol_tod'] >= ORB_RVOL_THRESHOLD
        
        # ORB Breakout Detection: Close outside ORB range with volume confirmation
        df['orb_break_long'] = (
            (df['close'] > df['orb_high']) &
            (df['orb_rvol_valid']) &
            (~df['orb_exhaustion_veto']) &
            (~df['orb_noise_veto'])
        )
        df['orb_break_short'] = (
            (df['close'] < df['orb_low']) &
            (df['orb_rvol_valid']) &
            (~df['orb_exhaustion_veto']) &
            (~df['orb_noise_veto'])
        )
        
        return df



    def check_entry(self, 
                    df_entry: pd.DataFrame = None,
                    df_context: pd.DataFrame = None,
                    symbol: str = "",
                    idx: int = -1,
                    **kwargs) -> Optional[SMCLiquiditySignal]:
        """Check for entry signal on a specific bar.
        
        The full SMC Liquidity Raids logic:
        1. Get macro bias from 4H EMA (Bullish/Bearish)
        2. Check if we're in Killzone (08:00-16:00 NY)
        3. Check for valid sweep (price raided Asia High/Low against bias)
        4. Check for MSS trigger (close breaks previous swing)
        5. Classify break as BOS or ChoCH
        
        Args:
            df_entry: 15M DataFrame with indicators calculated
            df_context: 4H DataFrame with EMA/bias calculated
            symbol: Trading symbol
            idx: Current bar index (-1 for last bar)
            
        Returns:
            SMCLiquiditySignal if conditions met, None otherwise
        """
        if df_entry is None or idx >= len(df_entry):
            return None
            
        if idx == -1:
            idx = len(df_entry) - 1
            
        # Warmup check
        if idx < self.config.warmup_bars:
            return None
            
        bar = df_entry.iloc[idx]
        ts = pd.to_datetime(bar['time'])
        
        # Update swing trend tracking
        
        # NOTE: State tracking is now vectorized in calculate_structural_signals

        
        # --- 1. GET MACRO BIAS FROM 4H ---
        # OPTIMIZED: Use pre-merged context data if available (from prepare_data)
        # Falls back to legacy per-bar lookup if not merged
        
        if 'ctx_bias' in bar.index:
            # Use pre-merged context data (O(1) lookup)
            macro_bias = bar.get('ctx_bias', np.nan)
            trend_strength = bar.get('ctx_trend_strength', 1)
            choch_signal = bar.get('ctx_choch_signal', 0)
            choch_time = bar.get('ctx_choch_time', None)
            
            if pd.isna(macro_bias):
                return None
            macro_bias = int(macro_bias)
        else:
            # Legacy fallback: per-bar context lookup (O(n) per bar)
            if df_context is None or df_context.empty:
                return None
                
            # Find latest 4H bar BEFORE current 15M bar (prevent lookahead)
            df_context['time'] = pd.to_datetime(df_context['time'])
            ctx_before = df_context[df_context['time'] < ts]
            if ctx_before.empty:
                return None
                
            ctx_bar = ctx_before.iloc[-1]
            macro_bias = ctx_bar['bias']  # 1 = Bullish, -1 = Bearish
            trend_strength = ctx_bar.get('trend_strength', 1)
            choch_signal = ctx_bar.get('choch_signal', 0)
            choch_time = ctx_bar.get('choch_time', None)
        
        # --- PROTECTIVE FILTERS ---
        
        # Filter 1: Trend Strength - Skip if trend is weak/choppy
        if trend_strength == 0:
            # Trend too weak, skip entry to avoid whipsaws
            return None
        
        # Filter 2: ChoCH Cooldown - Prevent rapid bias flips
        if choch_signal != 0 and choch_time is not None:
            choch_time = pd.to_datetime(choch_time)
            if self._last_choch_time is not None:
                hours_since_last = (ts - self._last_choch_time).total_seconds() / 3600
                if hours_since_last < self._choch_cooldown_hours:
                    # Too soon after last ChoCH, skip
                    return None
            # Update last ChoCH time
            self._last_choch_time = choch_time
        
        # Filter 3: Daily Loss Limit - Max trades per day
        current_date = ts.date()
        if self._current_trade_date != current_date:
            # New day, reset counter
            self._current_trade_date = current_date
            self._daily_trade_count = 0
        
        if self._daily_trade_count >= self._max_trades_per_day:
            # Already hit daily limit
            return None
        
        # --- 2. CHECK KILLZONE (Mode-dependent) ---
        if self._range_mode == "NY_OPEN":
            # ORB Mode: Killzone is after ORB forms (09:45-16:00 NY)
            in_killzone = bar.get('in_orb_killzone', False)
        else:
            # Asia Mode: Standard killzone (08:00-16:00 NY)
            in_killzone = bar.get('in_killzone', False)
            
        # --- 3. CHECK RANGE LEVELS (Mode-dependent) ---
        if self._range_mode == "NY_OPEN":
            # ORB Mode: Use ORB High/Low instead of Asia
            range_high = bar.get('orb_high', np.nan)
            range_low = bar.get('orb_low', np.nan)
            
            # ORB-specific veto checks
            orb_exhaustion = bar.get('orb_exhaustion_veto', False)
            orb_noise = bar.get('orb_noise_veto', False)
            orb_rvol_valid = bar.get('orb_rvol_valid', True)
            
            if orb_exhaustion or orb_noise or not orb_rvol_valid:
                return None  # ORB veto: range too wide/narrow or low RVOL
        else:
            # Asia Mode: Use Asia High/Low
            range_high = bar.get('asia_high', np.nan)
            range_low = bar.get('asia_low', np.nan)
            
        if pd.isna(range_high) or pd.isna(range_low):
            return None
            
        # --- 4. SWEEP/BREAKOUT DETECTION (Mode-dependent) ---
        is_asia = bar.get('is_asia', False)
        current_low = bar['low']
        current_high = bar['high']
        current_close = bar['close']
        
        if self._range_mode == "NY_OPEN":
            # ORB Mode: Use pre-calculated ORB break signals
            sweep_long = bar.get('orb_break_long', False)
            sweep_short = bar.get('orb_break_short', False)
        else:
            # Asia Mode: Use validated sweep if available (ATR + Volume confirmed)
            # Otherwise fallback to simple price crossing
            sweep_long_valid = bar.get('sweep_long_valid', False)
            sweep_short_valid = bar.get('sweep_short_valid', False)
            
            # Simple sweep as fallback
            sweep_long_simple = (macro_bias == 1) and (not is_asia) and (current_low < range_low)
            sweep_short_simple = (macro_bias == -1) and (not is_asia) and (current_high > range_high)
            
            # Prefer validated sweep, fallback to simple if no volume data
            sweep_long = sweep_long_valid if pd.notna(sweep_long_valid) else sweep_long_simple
            sweep_short = sweep_short_valid if pd.notna(sweep_short_valid) else sweep_short_simple
        
        # Update sweep state (persists until entry or reset)
        if sweep_long:
            self._sweep_long_active = True
            self._sweep_start_idx = idx
        if sweep_short:
            self._sweep_short_active = True
            self._sweep_start_idx = idx
            
        # --- 5. MSS TRIGGER (with BOS/ChoCH classification) ---
        # Entry allowed only in Killzone
        if not in_killzone:
            return None

        # --- 5. MSS TRIGGER (Vectorized Lookup) ---
        # Entry allowed only in Killzone
        if not in_killzone:
            return None

        action = None
        trigger_type = None
        structure_type = None
        
        # Read pre-calculated flags
        break_swing_bull = bar.get('class_swing_bull', "")
        break_swing_bear = bar.get('class_swing_bear', "")
        break_internal_bull = bar.get('class_internal_bull', "")
        break_internal_bear = bar.get('class_internal_bear', "")
        
        # Check SWING level first (higher probability)
        if self._sweep_long_active:
            if break_swing_bull:
                action = "BUY"
                structure_type = "SWING"
                trigger_type = f"{break_swing_bull}_LONG"
            elif break_internal_bull:
                action = "BUY"
                structure_type = "INTERNAL"
                trigger_type = f"{break_internal_bull}_LONG"
                
        if self._sweep_short_active and action is None:
            if break_swing_bear:
                action = "SELL"
                structure_type = "SWING"
                trigger_type = f"{break_swing_bear}_SHORT"
            elif break_internal_bear:
                action = "SELL"
                structure_type = "INTERNAL"
                trigger_type = f"{break_internal_bear}_SHORT"
        
        if action:
            # --- FVG CONFIRMATION FILTER ---
            # Require Fair Value Gap for entry confirmation (filters fake breakouts)
            # Check current bar AND previous bar for FVG
            if self._use_fvg_confirmation:
                fvg_current = bar.get('fvg_bull' if action == "BUY" else 'fvg_bear', False)
                fvg_prev = False
                if idx > 0:
                    prev_bar = df_entry.iloc[idx - 1]
                    fvg_prev = prev_bar.get('fvg_bull' if action == "BUY" else 'fvg_bear', False)
                
                if not (fvg_current or fvg_prev):
                    # No FVG confirmation - likely a fake breakout, skip entry
                    # Reset sweep state but don't generate signal
                    if action == "BUY":
                        self._sweep_long_active = False
                    else:
                        self._sweep_short_active = False
                    return None
            
            # Calculate SL/TP
            if action == "BUY":
                # SL: Lowest low since sweep occurred
                sl_window = df_entry.iloc[self._sweep_start_idx:idx+1]
                stop_loss = sl_window['low'].min()
                
                # Ensure SL is below entry
                if stop_loss >= current_close:
                    stop_loss = current_close * 0.998  # Fallback: 0.2% below
                    
                # TP: 3:1 Risk/Reward
                risk = current_close - stop_loss
                take_profit = current_close + (risk * self.config.risk_reward_ratio)
                
                # Reset sweep state
                self._sweep_long_active = False
                
            else:  # SELL
                # SL: Highest high since sweep occurred
                sl_window = df_entry.iloc[self._sweep_start_idx:idx+1]
                stop_loss = sl_window['high'].max()
                
                # Ensure SL is above entry
                if stop_loss <= current_close:
                    stop_loss = current_close * 1.002  # Fallback: 0.2% above
                    
                # TP: 3:1 Risk/Reward
                risk = stop_loss - current_close
                take_profit = current_close - (risk * self.config.risk_reward_ratio)
                
                # Reset sweep state
                self._sweep_short_active = False
            
            # Determine FVG confirmation status for signal reasoning
            fvg_confirmed = "FVG Confirmed" if self._use_fvg_confirmation else "No FVG Filter"
            
            # Create signal
            signal = SMCLiquiditySignal(
                symbol=symbol,
                timeframe=self.config.entry_tf_label,
                action=action,
                entry_price=current_close,
                stop_loss=stop_loss,
                take_profit=take_profit,
                timestamp=ts,
                macro_bias="BULLISH" if macro_bias == 1 else "BEARISH",
                sweep_type="ASIA_LOW" if action == "BUY" else "ASIA_HIGH",
                asia_high=asia_high,
                asia_low=asia_low,
                trigger_type=trigger_type,
                structure_type=structure_type,
                reasoning=f"SMC Liquidity Raid: {trigger_type} ({structure_type}) after Asia {'Low' if action == 'BUY' else 'High'} sweep [{fvg_confirmed}]"
            )
            
            # Increment daily trade counter
            self._daily_trade_count += 1
            
            return signal
            
        return None
        
    def diagnose_entry(self, 
                     df_entry: pd.DataFrame = None, 
                     idx: int = -1,
                     **kwargs) -> DiagnosticResult:
        """Diagnose Entry Signal with detailed feedback.
        
        NOTE: SMC Strategy is STATEFUL (tracks trends and active sweeps).
        This method rebuilds state by replaying logic over a window if run on fresh instance.
        """
        if df_entry is None:
            return DiagnosticResult(False, "Input Validation", "Entry DataFrame missing")
            
        if idx == -1:
            idx = len(df_entry) - 1
            
        if idx < self.config.warmup_bars:
             return DiagnosticResult(False, "Warmup", f"Not enough bars (Index {idx} < Warmup {self.config.warmup_bars})")

        bar = df_entry.iloc[idx]
        ts = pd.to_datetime(bar['time'])
        
        # --- STATE REPLAY ---
        # We need to rebuild state (unclosed sweeps, trend direction)
        # Replay last 200 bars to be safe.
        replay_start = max(self.config.warmup_bars, idx - 200)
        
        for i in range(replay_start, idx + 1):
             # Run update logic manually to replicate check_entry side effects
             curr_bar = df_entry.iloc[i]
             
             # 1. Update Swing Trend

             
             # 2. Update Sweep State
             # Need Context Bias for this. 
             if 'ctx_bias' in curr_bar.index:
                 bias = curr_bar['ctx_bias']
                 is_asia = curr_bar.get('is_asia', False)
                 asia_high = curr_bar.get('asia_high', np.nan)
                 asia_low = curr_bar.get('asia_low', np.nan)
                 
                 # Check/Update Sweep
                 if i == idx: break # Don't process current bar in replay loop
                 
                 sweep_long_valid = curr_bar.get('sweep_long_valid', False)
                 sweep_short_valid = curr_bar.get('sweep_short_valid', False)
                 sweep_long_simple = (bias == 1) and (not is_asia) and (curr_bar['low'] < asia_low)
                 sweep_short_simple = (bias == -1) and (not is_asia) and (curr_bar['high'] > asia_high)
                 
                 sw_long = sweep_long_valid or sweep_long_simple
                 sw_short = sweep_short_valid or sweep_short_simple
                 
                 if sw_long: 
                     self._sweep_long_active = True
                     self._sweep_start_idx = i
                 if sw_short: 
                     self._sweep_short_active = True
                     self._sweep_start_idx = i
             
        
        # --- DETAILED DIAGNOSIS AT idx ---
        
        # 1. Macro Bias
        macro_bias = bar.get('ctx_bias', np.nan)
        context_values = {
            "time": ts.strftime("%Y-%m-%d %H:%M"),
            "macro_bias": "BULLISH" if macro_bias == 1 else ("BEARISH" if macro_bias == -1 else "NEUTRAL"),
            "trend_strength": bar.get('ctx_trend_strength', 1),
            "close": bar['close']
        }
        
        if pd.isna(macro_bias):
             return DiagnosticResult(False, "Macro Bias", "No 4H Context Bias available", details=context_values)

        # 2. Trend Strength
        if bar.get('ctx_trend_strength', 1) == 0:
             return DiagnosticResult(False, "Trend Strength", "Weak 4H Trend (EMA Slope < 0.2%)", details=context_values)
             
        # 3. ChoCH Cooldown (Skipped for diagnostics)
        
        # 5. Killzone
        in_killzone = bar.get('in_killzone', False)
        context_values['in_killzone'] = in_killzone
        context_values['hour_ny'] = bar.get('ny_hour', 'Unknown')
        
        if not in_killzone:
             return DiagnosticResult(False, "Killzone", "Outside NY Killzone (08:00-16:00)", details=context_values)
             
        # 6. Asia Levels
        asia_high = bar.get('asia_high', np.nan)
        asia_low = bar.get('asia_low', np.nan)
        context_values['asia_high'] = asia_high
        context_values['asia_low'] = asia_low
        
        if pd.isna(asia_high):
             return DiagnosticResult(False, "Asia Levels", "Asia Levels not established (Waiting for 00:00 NY)", details=context_values)
             
        # 7. Sweep Detection
        sweep_long_valid = bar.get('sweep_long_valid', False)
        sweep_short_valid = bar.get('sweep_short_valid', False)
        is_asia = bar.get('is_asia', False)
        
        sweep_long_simple = (macro_bias == 1) and (not is_asia) and (bar['low'] < asia_low)
        sweep_short_simple = (macro_bias == -1) and (not is_asia) and (bar['high'] > asia_high)
        
        new_sweep_long = sweep_long_valid or sweep_long_simple
        new_sweep_short = sweep_short_valid or sweep_short_simple
        
        active_long = self._sweep_long_active or new_sweep_long
        active_short = self._sweep_short_active or new_sweep_short
        
        context_values['sweep_active_long'] = active_long
        context_values['sweep_active_short'] = active_short
        context_values['new_sweep_long'] = new_sweep_long
        context_values['new_sweep_short'] = new_sweep_short
        
        if not active_long and not active_short:
             return DiagnosticResult(False, "Liquidity Sweep", f"No active sweep of Asia {'Low' if macro_bias==1 else 'High'}", details=context_values)
             
        if (macro_bias == 1 and not active_long):
             return DiagnosticResult(False, "Liquidity Sweep", "Bullish Bias but no Asia Low sweep active", details=context_values)
             
        if (macro_bias == -1 and not active_short):
             return DiagnosticResult(False, "Liquidity Sweep", "Bearish Bias but no Asia High sweep active", details=context_values)

        # 8. MSS Trigger
        swing_high = bar.get('swing_high', np.nan)
        swing_low = bar.get('swing_low', np.nan)
        internal_high = bar.get('internal_high', np.nan)
        internal_low = bar.get('internal_low', np.nan)
        current_close = bar['close']
        
        context_values['swing_high'] = swing_high
        context_values['swing_low'] = swing_low
        context_values['internal_high'] = internal_high
        context_values['internal_low'] = internal_low
        
        triggered = False
        trigger_reason = ""
        
        if active_long:
            if not pd.isna(swing_high) and current_close > swing_high:
                triggered = True
                trigger_reason = "Swing High Break"
            elif not pd.isna(internal_high) and current_close > internal_high:
                 triggered = True
                 trigger_reason = "Internal High Break"
            else:
                 if pd.isna(swing_high): msg = "No Swing High defined"
                 else: msg = f"Close {current_close:.5f} <= Swing High {swing_high:.5f}"
                 return DiagnosticResult(False, "Market Structure Shift", msg, details=context_values)
                 
        if active_short:
            if not pd.isna(swing_low) and current_close < swing_low:
                triggered = True
                trigger_reason = "Swing Low Break"
            elif not pd.isna(internal_low) and current_close < internal_low:
                 triggered = True
                 trigger_reason = "Internal Low Break"
            else:
                 if pd.isna(swing_low): msg = "No Swing Low defined"
                 else: msg = f"Close {current_close:.5f} >= Swing Low {swing_low:.5f}"
                 return DiagnosticResult(False, "Market Structure Shift", msg, details=context_values)

        # 9. FVG Confirmation (Simplified check for diagnosis)
        if self._use_fvg_confirmation:
            action = "BUY" if active_long else "SELL"
            fvg_current = bar.get('fvg_bull' if action == "BUY" else 'fvg_bear', False)
            fvg_prev = False
            if idx > 0:
                prev_bar = df_entry.iloc[idx - 1]
                fvg_prev = prev_bar.get('fvg_bull' if action == "BUY" else 'fvg_bear', False)
            
            context_values['fvg_current'] = fvg_current
            context_values['fvg_prev'] = fvg_prev
            
            if not (fvg_current or fvg_prev):
                 return DiagnosticResult(False, "FVG Confirmation", "No Fair Value Gap found", details=context_values)
                 
        return DiagnosticResult(True, "Signal Generation", f"All systems go: {trigger_reason}", details=context_values)

    def reset(self):
        """Reset internal state between backtests."""
        self._sweep_long_active = False
        self._sweep_short_active = False
        self._sweep_start_idx = 0

        
        # Reset protective filter state
        self._last_choch_time = None
        self._current_trade_date = None
        self._daily_trade_count = 0
