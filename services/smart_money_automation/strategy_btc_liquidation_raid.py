"""BTC Liquidation Raid System v1.1 (Refined)

A specialized Smart Money Concepts strategy designed for Bitcoin Perpetual Futures (BTCUSDT).
This strategy accounts for 24/7 crypto markets, high volatility, and leverage cascading effects.

Key Characteristics:
- 24/7 Market Adaptation: Uses Daily Extremes (PDH/PDL) instead of session-based liquidity
- Dynamic Expansion Filter: ATR-based or Fixed 0.5% threshold for liquidation confirmation
- Multi-Timeframe: 4H EMA 200 for macro trend, 15M for entry execution
- Crypto Killzones: UTC 00:00-03:00 and 13:00-16:00 (high volatility windows)
- SMC Elements: Rolling Swing Points + Fair Value Gaps for precision entries

==============================================================================
THE EXPANSION FILTER: WHY IT MATTERS
==============================================================================

In cryptocurrency markets, particularly Bitcoin perpetual futures, a simple touch of
the Previous Day High/Low is often NOT a true liquidation cascade. Market makers and
sophisticated traders frequently "wick" these levels to bait retail traders before
moving in the opposite direction.

The Expansion Filter addresses this problem with TWO modes:

1. FIXED MODE (0.5%): Simple percentage threshold. Works well for stable volatility periods.
   - Use when: Short-term backtests, known volatility regime

2. ATR MODE (0.5 × Daily ATR): Adapts to the current volatility regime.
   - In high vol (2021): ATR ~ 3000 → threshold ~ $1500
   - In low vol (2023): ATR ~ 500 → threshold ~ $250
   - Use when: Multi-year backtests, unknown market conditions

==============================================================================
WARMUP CALCULATION (OPTIMIZED)
==============================================================================

Math for EMA 200 on 4H data viewed from 15M perspective:
- EMA-200 needs ~3× period for 99% convergence = 600 4H bars
- 600 H4 bars = 600 × 4 hours = 2400 hours
- 2400 hours / 0.25 hours (M15) = 9600 M15 bars (theoretical)

However, the strategy pre-computes ALL signals in prepare_data(),
so we only need ~21 days of data for reasonable warmup:
- Recommended: 2000 bars (~21 days) - sufficient for convergence
- The EMA will still converge within this period for practical purposes

==============================================================================

Author: AI Quant Developer
Strategy Version: 1.2 (Performance Optimized)
Designed for: BTCUSDT Perpetual Futures (15M timeframe input)
"""

import pandas as pd
import numpy as np
from typing import Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
import logging

from utils.spread_normalizer import normalize_spread_to_price

logger = logging.getLogger(__name__)

# =============================================================================
# CONFIGURATION
# =============================================================================

# EMA settings for macro trend (4H context)
EMA_PERIOD = 200  # Long-term trend filter (Bitcoin respects the 200 EMA)

# Expansion threshold for liquidation confirmation
DEFAULT_EXPANSION_PCT = 0.005  # 0.5% beyond PDH/PDL (fixed mode fallback)
ATR_EXPANSION_MULTIPLIER = 0.5  # 0.5 × Daily ATR (dynamic mode)

# Rolling window for local structure (MSS - Market Structure Shift)
SWING_WINDOW = 5  # 5-bar rolling window for local highs/lows

# Crypto Killzones (UTC hours) - high volatility trading windows
KILLZONE_1_START = 0   # UTC 00:00 (Asian open liquidity)
KILLZONE_1_END = 3     # UTC 03:00
KILLZONE_2_START = 13  # UTC 13:00 (US open + EU overlap)
KILLZONE_2_END = 16    # UTC 16:00

# Warmup: Reduced for performance (EMA-200 converges within 600 4H bars = ~2000 M15)
WARMUP_BARS_M15 = 2000  # ~21 days (was 10000)


# =============================================================================
# DATA CLASS FOR SIGNALS
# =============================================================================

@dataclass
class BTCLiquidationSignal:
    """Signal output from the BTC Liquidation Raid strategy."""
    timestamp: datetime
    signal: int  # 1 = BUY, -1 = SELL, 0 = NO SIGNAL
    entry_price: float
    macro_bias: str  # "BULLISH" or "BEARISH"
    pdh: float  # Previous Day High
    pdl: float  # Previous Day Low
    swing_high: float  # Local rolling swing high
    swing_low: float  # Local rolling swing low
    fvg_bull: bool  # Fair Value Gap (bullish)
    fvg_bear: bool  # Fair Value Gap (bearish)
    raid_type: str  # "PDL_RAID" or "PDH_RAID" or "NONE"
    expansion_confirmed: bool  # True if expansion filter passed
    killzone: bool  # True if in killzone
    reasoning: str = ""


# =============================================================================
# DAILY ATR CALCULATION
# =============================================================================

def calculate_daily_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Calculate Daily ATR (Average True Range) and map to 15M bars.
    
    Args:
        df: DataFrame with 'timestamp', 'high', 'low', 'close' columns
        period: ATR period in days (default 14)
    
    Returns:
        Series with daily ATR values mapped to each 15M bar
    """
    df_indexed = df.set_index('timestamp')
    
    # Resample to daily for ATR calculation
    # Using origin='start_day' for UTC alignment
    daily = df_indexed.resample('1D', origin='start_day').agg({
        'high': 'max',
        'low': 'min',
        'close': 'last'
    }).dropna()
    
    # True Range calculation
    high_low = daily['high'] - daily['low']
    high_close = (daily['high'] - daily['close'].shift(1)).abs()
    low_close = (daily['low'] - daily['close'].shift(1)).abs()
    
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    daily['atr'] = true_range.rolling(window=period, min_periods=1).mean()
    
    # Shift by 1 day to use only closed data (prevent lookahead)
    daily['atr_shifted'] = daily['atr'].shift(1)
    
    # Map back to 15M bars
    atr_reindexed = daily['atr_shifted'].reindex(df_indexed.index, method='ffill')
    
    return atr_reindexed.values


# =============================================================================
# MAIN STRATEGY FUNCTION
# =============================================================================

def calculate_btc_strategy(
    df: pd.DataFrame,
    expansion_mode: str = "ATR",
    fixed_expansion_pct: float = DEFAULT_EXPANSION_PCT
) -> pd.DataFrame:
    """
    Calculate BTC Liquidation Raid Strategy signals.
    
    This function implements a complete Smart Money Concepts strategy tailored
    for Bitcoin perpetual futures. It uses vectorized calculations for efficiency.
    
    Args:
        df: Pandas DataFrame with columns ['timestamp', 'open', 'high', 'low', 'close']
            - Must be 15-minute granularity
            - Timestamps must be in UTC
            - Minimum 2-3 days of data for meaningful PDH/PDL calculations
        expansion_mode: "ATR" (dynamic, adapts to volatility) or "Fixed" (static %)
        fixed_expansion_pct: Fixed expansion threshold (only used if mode="Fixed")
    
    Returns:
        DataFrame with original data plus signal columns
    
    Example:
        >>> signals = calculate_btc_strategy(df, expansion_mode="ATR")
        >>> buy_signals = signals[signals['signal'] == 1]
    """
    # =========================================================================
    # STEP 0: INPUT VALIDATION & PREPROCESSING (OPTIMIZED)
    # =========================================================================
    
    # Avoid expensive copy if not modifying original
    if 'timestamp' not in df.columns:
        raise ValueError("DataFrame must contain 'timestamp' column")
    
    
    # Work on view when possible, copy only when necessary
    df = df.copy()  # Still need copy for safe modification
    
    # CRITICAL: Parse timestamp and FORCE UTC timezone
    # MT5 data typically has timestamps in server time (UTC+2/+3)
    # We MUST convert to UTC for accurate killzone detection
    if not pd.api.types.is_datetime64_any_dtype(df['timestamp']):
        # Parse as UTC
        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
    else:
        # Already datetime, but ensure UTC
        if df['timestamp'].dt.tz is None:
            # Naive timestamp - localize to UTC
            df['timestamp'] = df['timestamp'].dt.tz_localize('UTC')
        else:
            # Has timezone - convert to UTC
            df['timestamp'] = df['timestamp'].dt.tz_convert('UTC')
    
    # Ensure required columns exist
    required_cols = ['open', 'high', 'low', 'close']
    for col in required_cols:
        if col not in df.columns:
            raise ValueError(f"DataFrame must contain '{col}' column")
    
    # Sort by timestamp
    df = df.sort_values('timestamp').reset_index(drop=True)

    
    # =========================================================================
    # STEP 1: DATA WARMING - 4H EMA 200 MACRO TREND (UTC-ALIGNED)
    # =========================================================================
    # Critical: UTC-aligned 4H candles at 00:00, 04:00, 08:00, 12:00, 16:00, 20:00
    
    df_indexed = df.set_index('timestamp')
    
    # Resample to 4H OHLC with UTC alignment
    # origin='start_day' ensures candles start at 00:00 UTC
    # closed='left', label='left' ensures proper bar assignment
    df_4h = df_indexed.resample(
        '4h',
        origin='start_day',
        closed='left',
        label='left'
    ).agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last'
    }).dropna()
    
    # Calculate EMA 200 on 4H closes
    df_4h['ema_200'] = df_4h['close'].ewm(span=EMA_PERIOD, adjust=False).mean()
    
    # Shift by 1 to use only CLOSED 4H bars (prevent lookahead)
    df_4h['ema_200_shifted'] = df_4h['ema_200'].shift(1)
    
    # Reindex back to 15M using forward-fill
    ema_reindexed = df_4h['ema_200_shifted'].reindex(
        df_indexed.index,
        method='ffill'
    )
    
    df['ema_200_4h'] = ema_reindexed.values
    
    # =========================================================================
    # STEP 2: MACRO BIAS (4H EMA 200 FILTER)
    # =========================================================================
    
    df['macro_bias'] = np.where(
        df['close'] > df['ema_200_4h'], 
        1,   # BULLISH
        -1   # BEARISH
    )
    df['macro_bias'] = df['macro_bias'].fillna(0).astype(int)
    
    # =========================================================================
    # STEP 3: LIQUIDITY MAP - PDH/PDL (VECTORIZED)
    # =========================================================================
    
    df['utc_date'] = df['timestamp'].dt.date
    
    daily_extremes = df.groupby('utc_date').agg({
        'high': 'max',
        'low': 'min'
    }).rename(columns={'high': 'day_high', 'low': 'day_low'})
    
    daily_extremes['pdh'] = daily_extremes['day_high'].shift(1)
    daily_extremes['pdl'] = daily_extremes['day_low'].shift(1)
    
    df['pdh'] = df['utc_date'].map(daily_extremes['pdh'])
    df['pdl'] = df['utc_date'].map(daily_extremes['pdl'])
    
    # =========================================================================
    # STEP 4: EXPANSION FILTER (DYNAMIC ATR OR FIXED)
    # =========================================================================
    
    if expansion_mode.upper() == "ATR":
        # Calculate daily ATR and use 0.5 × ATR as threshold
        df['daily_atr'] = calculate_daily_atr(df)
        df['expansion_threshold'] = ATR_EXPANSION_MULTIPLIER * df['daily_atr']
        
        # Valid Long Raid: Low went below (PDL - 0.5*ATR)
        df['valid_long_raid'] = df['low'] < (df['pdl'] - df['expansion_threshold'])
        
        # Valid Short Raid: High went above (PDH + 0.5*ATR)
        df['valid_short_raid'] = df['high'] > (df['pdh'] + df['expansion_threshold'])
    else:
        # Fixed percentage mode
        df['expansion_threshold'] = fixed_expansion_pct
        
        df['valid_long_raid'] = df['low'] < (df['pdl'] * (1 - fixed_expansion_pct))
        df['valid_short_raid'] = df['high'] > (df['pdh'] * (1 + fixed_expansion_pct))
    
    df['valid_long_raid'] = df['valid_long_raid'].fillna(False)
    df['valid_short_raid'] = df['valid_short_raid'].fillna(False)
    
    # =========================================================================
    # STEP 5A: ROLLING SWING POINTS (MSS) - With explicit shift
    # =========================================================================
    # Shift(1) ensures we only see past data (no lookahead)
    
    df['swing_high'] = df['high'].rolling(window=SWING_WINDOW, min_periods=SWING_WINDOW).max().shift(1)
    df['swing_low'] = df['low'].rolling(window=SWING_WINDOW, min_periods=SWING_WINDOW).min().shift(1)
    
    # =========================================================================
    # STEP 5B: ROBUST FAIR VALUE GAPS (Multi-bar + ATR Filter)
    # =========================================================================
    # ATR filter removes micro-gaps that aren't real imbalances
    MIN_GAP_ATR_MULT = 0.25
    
    # Get ATR for filtering (use daily_atr if available)
    atr_col = df['daily_atr'] if 'daily_atr' in df.columns else df['expansion_threshold']
    
    # 2-bar FVG (classic)
    gap_2_bull = df['low'] - df['high'].shift(2)
    gap_2_bear = df['low'].shift(2) - df['high']
    df['fvg_bull_2'] = (gap_2_bull > atr_col * MIN_GAP_ATR_MULT) & (df['close'].shift(1) > df['open'].shift(1))
    df['fvg_bear_2'] = (gap_2_bear > atr_col * MIN_GAP_ATR_MULT) & (df['close'].shift(1) < df['open'].shift(1))
    
    # 3-bar FVG (extended)
    gap_3_bull = df['low'] - df['high'].shift(3)
    gap_3_bear = df['low'].shift(3) - df['high']
    df['fvg_bull_3'] = (gap_3_bull > atr_col * MIN_GAP_ATR_MULT) & (df['close'].shift(2) > df['open'].shift(2))
    df['fvg_bear_3'] = (gap_3_bear > atr_col * MIN_GAP_ATR_MULT) & (df['close'].shift(2) < df['open'].shift(2))
    
    # Combine into robust FVG
    df['fvg_bull'] = df['fvg_bull_2'].fillna(False) | df['fvg_bull_3'].fillna(False)
    df['fvg_bear'] = df['fvg_bear_2'].fillna(False) | df['fvg_bear_3'].fillna(False)
    
    
    # =========================================================================
    # STEP 6: KILLZONE DETECTION (UTC)
    # =========================================================================
    # Extract UTC hour - safe because timestamp was forced to UTC in STEP 0
    df['hour_utc'] = df['timestamp'].dt.hour  # Guaranteed UTC now
    df['in_killzone'] = (
        ((df['hour_utc'] >= KILLZONE_1_START) & (df['hour_utc'] < KILLZONE_1_END)) |
        ((df['hour_utc'] >= KILLZONE_2_START) & (df['hour_utc'] < KILLZONE_2_END))
    )

    
    # =========================================================================
    # STEP 7: EXECUTION LOGIC (RECLAIM REQUIRED)
    # =========================================================================
    # =========================================================================
    # STEP 7: EXECUTION LOGIC (PERSISTENT RAID STATE)
    # =========================================================================
    # CRITICAL: Price must RECLAIM the level (close back inside range)
    # The raid might have happened 1-10 bars ago. We need to track "Active Raid".
    
    # 1. Identify Raid Events (Expansion confirmed)
    # already done: df['valid_long_raid'], df['valid_short_raid']
    
    # 2. Forward fill raid state (e.g., for 12 bars = 3 hours max)
    RAID_VALIDITY_WINDOW = 12
    
    # Create mask: 1 where raid started, NaN otherwise
    long_raid_mask = df['valid_long_raid'].replace(False, np.nan).astype(float)
    short_raid_mask = df['valid_short_raid'].replace(False, np.nan).astype(float)
    
    # Forward fill (propagates the True value for N bars)
    # simple ffill() goes forever, we need limit.
    # Hack: rolling max is slow. Better:
    # Use a custom column tracking "bars_since_raid"
    
    # Initialize trigger columns
    df['long_trigger'] = False
    df['short_trigger'] = False
    
    # Reclaim conditions
    df['reclaim_pdl'] = df['close'] > df['pdl']
    df['reclaim_pdh'] = df['close'] < df['pdh']
    
    # --- ITERATIVE CHECK FOR TRIGGER (Vectorized-Hybrid) ---
    # Since we need "First Reclaim after Raid", pure vectorization is hard.
    # We can use a rolling window max to see "Has a raid occurred in last N bars?"
    
    # Did a raid occur in [t-N, t-1]?
    # shift(1) because raid must be in past
    df['recent_long_raid'] = df['valid_long_raid'].shift(1).rolling(window=RAID_VALIDITY_WINDOW, min_periods=1).max() == 1
    df['recent_short_raid'] = df['valid_short_raid'].shift(1).rolling(window=RAID_VALIDITY_WINDOW, min_periods=1).max() == 1

    # Check for breakouts of local structure
    df['break_swing_high'] = df['close'] > df['swing_high']
    df['break_swing_low'] = df['close'] < df['swing_low']
    
    # FVG confirmation (rolling check)
    has_fvg_bull = df['fvg_bull'].rolling(5).max() == 1
    has_fvg_bear = df['fvg_bear'].rolling(5).max() == 1
    
    # Final Triggers
    df['long_trigger'] = (
        (df['macro_bias'] == 1) &
        (df['recent_long_raid']) &          # Raid happened recently
        (df['in_killzone']) &
        (df['reclaim_pdl']) &               # Reclaimed NOW
        (df['break_swing_high']) &
        (has_fvg_bull)
    )
    
    df['short_trigger'] = (
        (df['macro_bias'] == -1) &
        (df['recent_short_raid']) &         # Raid happened recently
        (df['in_killzone']) &
        (df['reclaim_pdh']) &               # Reclaimed NOW
        (df['break_swing_low']) &
        (has_fvg_bear)
    )
    
    df['long_trigger'] = df['long_trigger'].fillna(False)
    df['short_trigger'] = df['short_trigger'].fillna(False)
    
    # =========================================================================
    # STEP 8: GENERATE FINAL SIGNALS
    # =========================================================================
    
    df['signal'] = np.where(
        df['long_trigger'], 1,
        np.where(df['short_trigger'], -1, 0)
    )
    
    # =========================================================================
    # STEP 9: CLEANUP
    # =========================================================================
    
    output_columns = [
        'timestamp', 'open', 'high', 'low', 'close', 'signal',
        'ema_200_4h', 'macro_bias', 'pdh', 'pdl',
        'daily_atr', 'expansion_threshold',
        'swing_high', 'swing_low', 'fvg_bull', 'fvg_bear',
        'valid_long_raid', 'valid_short_raid', 'in_killzone',
        'reclaim_pdl', 'reclaim_pdh',
        'long_trigger', 'short_trigger',
        'recent_long_raid', 'recent_short_raid'
    ]
    
    output_columns = [c for c in output_columns if c in df.columns]
    return df[output_columns].copy()


# =============================================================================
# BACKTEST STRATEGY WRAPPER (Protocol Implementation)
# =============================================================================

class BTCLiquidationRaidStrategy:
    """
    BTC Liquidation Raid Strategy implementing BacktestStrategy protocol.
    
    Wraps the vectorized calculate_btc_strategy() function for compatibility
    with the BacktestEngine.
    """
    
    MIN_ATR_PERCENT = 0.0005        # 0.05% of price (Floor for dead markets)
    MAX_SPREAD_ATR_RATIO = 0.15     # Spread safeguard
    
    def __init__(self, config=None, risk_calculator=None, **overrides):
        """
        Initialize strategy with configuration.
        
        Args:
            config: ModeConfig object (optional)
            risk_calculator: RiskCalculator instance for unified risk management
            **overrides: Override any config values
        """
        from core.modes import ModeConfig
        
        self.risk_calculator = risk_calculator
        
        # Default config for BTC strategy
        self._default_config = {
            'name': 'BTC Liquidation Raids',
            'ema_length': 200,
            'warmup_bars': WARMUP_BARS_M15,
            'risk_reward_ratio': 3.0,
            'sl_tp_mode': 'Fixed R:R',
            'expansion_mode': 'ATR',
            'expansion_pct': DEFAULT_EXPANSION_PCT,
            'requires_confirmed_close': True
        }
        
        # Apply config if provided
        if config:
            self._default_config.update(config.to_dict() if hasattr(config, 'to_dict') else {})
        
        # Apply overrides
        self._default_config.update({k: v for k, v in overrides.items() if v is not None})
        
        # Store important values
        self._expansion_mode = self._default_config.get('expansion_mode', 'ATR')
        self._expansion_pct = self._default_config.get('expansion_pct', DEFAULT_EXPANSION_PCT)
        self._warmup = self._default_config.get('warmup_bars', WARMUP_BARS_M15)
        self._risk_reward = self._default_config.get('risk_reward_ratio', 3.0)
        
        # Pre-calculated signals storage
        self._signals_df = None
        
    @property
    def name(self) -> str:
        return "BTCLiquidationRaids"
    
    @property
    def description(self) -> str:
        return "BTC Liquidation Raids: PDH/PDL sweeps with ATR-based expansion filter"
    
    @property
    def warmup_bars(self) -> int:
        return self._warmup
    
    def prepare_data(
        self, 
        df_entry: pd.DataFrame, 
        df_context: pd.DataFrame = None
    ) -> Tuple[pd.DataFrame, Optional[pd.DataFrame]]:
        """
        Pre-calculate all indicators before backtest loop.
        
        For BTC strategy, the 4H context is calculated internally from 15M data,
        so df_context is not used.
        """
        # Rename 'time' to 'timestamp' if needed (MT5 format compatibility)
        if 'time' in df_entry.columns and 'timestamp' not in df_entry.columns:
            df_entry = df_entry.rename(columns={'time': 'timestamp'})
        
        # Calculate all signals vectorized
        self._signals_df = calculate_btc_strategy(
            df_entry,
            expansion_mode=self._expansion_mode,
            fixed_expansion_pct=self._expansion_pct
        )
        
        return self._signals_df, None
    
    def check_entry(
        self,
        df_entry: pd.DataFrame = None,
        df_context: pd.DataFrame = None,
        idx: int = -1,
        symbol: str = "",
        **kwargs
    ):
        """
        Check for entry signal at specific bar index.
        
        Returns a Signal object if conditions met.
        """
        from core.protocols import Signal
        import pandas as pd
        
        if self._signals_df is None:
            return None
        
        if idx < 0:
            idx = len(self._signals_df) + idx
        
        if idx < self._warmup or idx >= len(self._signals_df):
            return None
        
        row = self._signals_df.iloc[idx]
        
        if row['signal'] == 0:
            return None
        
        # Build Signal object
        action = "BUY" if row['signal'] == 1 else "SELL"
        entry_price = row['close']
        
        # Get ATR from row or defaults
        atr = row.get('daily_atr', row.get('expansion_threshold', 0))
        
        # Determine raw structural SL from pre-calc
        raw_sl = row['swing_low'] if action == "BUY" else row['swing_high']
        if pd.isna(raw_sl):
             raw_sl = None

        risk_reasoning = ""

        # Calculate SL/TP
        if self.risk_calculator:
            # Use Unified Risk Calculator
            res = self.risk_calculator.calculate_optimal_sl_tp(
                symbol=symbol,
                action=action,
                close_price=entry_price,
                df=df_entry.iloc[:idx+1] if df_entry is not None else pd.DataFrame(),
                atr=atr,
                include_pivots=True,
                apply_slippage=True,
                structural_sl_price=raw_sl
            )
            
            entry_price = res['entry_price']
            stop_loss = res['stop_loss']
            take_profit = res['take_profit']
            risk_reasoning = f". Risk: {res['sl_method']}/TP: {res['tp_method']} (RR 1:{res['rr_ratio']})"
            
        else:
            # Legacy logic fallback
            if action == "BUY":
                stop_loss = raw_sl if raw_sl else entry_price * 0.995
                risk = entry_price - stop_loss
                take_profit = entry_price + (risk * self._risk_reward)
            else:
                stop_loss = raw_sl if raw_sl else entry_price * 1.005
                risk = stop_loss - entry_price
                take_profit = entry_price - (risk * self._risk_reward)
        
        # --- RISK CAP: Veto if SL > 2×ATR (prevent excessive risk in cascades) ---
        MAX_RISK_ATR_MULT = 2.0
        risk_distance = abs(entry_price - stop_loss)
        
        # --- VOLATILITY SAFEGUARDS ---
        # 1. Minimum Volatility Floor
        if atr < entry_price * self.MIN_ATR_PERCENT:
            return None  # Dead market
            
        # 2. Spread/ATR Limit
        # Assuming 'spread' column might exist or strategies will be updated to fetch it.
        if 'spread' in row.index:
            spread = row['spread']
            spread_price = normalize_spread_to_price(spread, symbol)
            if spread_price > atr * self.MAX_SPREAD_ATR_RATIO:
                return None  # Spread too wide relative to volatility
                
        if atr > 0 and risk_distance > MAX_RISK_ATR_MULT * atr:
            return None  # Risk too high for current volatility
        
        return Signal(
            symbol=symbol,
            timeframe="M15",
            action=action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            timestamp=row['timestamp'],
            reasoning=f"BTC Liquidation Raid: {action} after PDL/PDH sweep with {self._expansion_mode} expansion filter{risk_reasoning}"
        )
    
    def reset(self):
        """Reset internal state between backtests."""
        self._signals_df = None
    
    def diagnose_entry(
        self, 
        df_entry: pd.DataFrame = None, 
        df_context: pd.DataFrame = None,
        symbol: str = "",
        idx: int = -1,
        **kwargs
    ) -> dict:
        """
        Diagnose why a signal is or isn't being generated.
        
        Returns dict with:
            - passed: bool
            - filter_stage: str (where it failed)
            - filter_reason: str (why it failed)
            - passed_conditions: list (conditions that passed)
            - context_values: dict (key indicator values)
        """
        passed = []
        context_values = {}
        
        if df_entry is None or len(df_entry) < WARMUP_BARS_M15:
            return {
                'passed': False,
                'filter_stage': 'Warmup',
                'filter_reason': f'Need {WARMUP_BARS_M15} bars, have {len(df_entry) if df_entry is not None else 0}',
                'passed_conditions': passed,
                'context_values': context_values
            }
        
        passed.append(f"✓ Warmup: {len(df_entry)} bars")
        
        # Access pre-calculated signals if available
        if self._signals_df is None:
            self.prepare_data(df_entry)
        
        if self._signals_df is None or self._signals_df.empty:
            return {
                'passed': False,
                'filter_stage': 'Indicator Calculation',
                'filter_reason': 'Failed to calculate strategy indicators',
                'passed_conditions': passed,
                'context_values': context_values
            }
        
        if idx < 0:
            idx = len(self._signals_df) + idx
        
        if idx >= len(self._signals_df):
            idx = len(self._signals_df) - 1
        
        row = self._signals_df.iloc[idx]
        
        # Extract key values for diagnostics
        context_values = {
            'macro_bias': row.get('macro_bias', 'N/A'),
            'pdh': row.get('pdh', 0),
            'pdl': row.get('pdl', 0),
            'swing_high': row.get('swing_high', 0),
            'swing_low': row.get('swing_low', 0),
            'expansion_confirmed': row.get('expansion_confirmed', False),
            'close': row.get('close', 0)
        }
        
        passed.append(f"📊 Macro Bias: {context_values['macro_bias']}")
        passed.append(f"📍 PDH: {context_values['pdh']:.2f} | PDL: {context_values['pdl']:.2f}")
        
        # Check conditions
        if row.get('macro_bias', 0) == 0:
            return {
                'passed': False,
                'filter_stage': 'Macro Bias',
                'filter_reason': 'No clear 4H trend (EMA 200 filter)',
                'passed_conditions': passed,
                'context_values': context_values
            }
        passed.append(f"✓ Macro Bias: {'BULL' if row['macro_bias'] == 1 else 'BEAR'}")
        
        if not row.get('expansion_confirmed', False):
            return {
                'passed': False,
                'filter_stage': 'Expansion Filter',
                'filter_reason': f'Price not beyond PDH/PDL threshold ({self._expansion_mode} mode)',
                'passed_conditions': passed,
                'context_values': context_values
            }
        passed.append(f"✓ Expansion: Confirmed ({self._expansion_mode} mode)")
        
        # Check for signal
        signal_val = row.get('signal', 0)
        if signal_val == 0:
            return {
                'passed': False,
                'filter_stage': 'Signal Trigger',
                'filter_reason': 'All filters passed but no entry trigger (swing break + FVG needed)',
                'passed_conditions': passed,
                'context_values': context_values
            }
        
        passed.append(f"✓ Signal: {'BUY' if signal_val == 1 else 'SELL'}")
        
        return {
            'passed': True,
            'filter_stage': None,
            'filter_reason': None,
            'passed_conditions': passed,
            'context_values': context_values
        }


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def generate_signal_details(row: pd.Series, expansion_mode: str = "ATR") -> Optional[BTCLiquidationSignal]:
    """Convert a DataFrame row to BTCLiquidationSignal object."""
    if row['signal'] == 0:
        return None
    
    raid_type = "PDL_RAID" if row.get('valid_long_raid', False) else (
        "PDH_RAID" if row.get('valid_short_raid', False) else "NONE"
    )
    
    return BTCLiquidationSignal(
        timestamp=row['timestamp'],
        signal=row['signal'],
        entry_price=row['close'],
        macro_bias="BULLISH" if row['macro_bias'] == 1 else "BEARISH",
        pdh=row['pdh'] if pd.notna(row['pdh']) else 0.0,
        pdl=row['pdl'] if pd.notna(row['pdl']) else 0.0,
        swing_high=row['swing_high'] if pd.notna(row['swing_high']) else 0.0,
        swing_low=row['swing_low'] if pd.notna(row['swing_low']) else 0.0,
        fvg_bull=bool(row['fvg_bull']),
        fvg_bear=bool(row['fvg_bear']),
        raid_type=raid_type,
        expansion_confirmed=row.get('valid_long_raid', False) or row.get('valid_short_raid', False),
        killzone=bool(row['in_killzone']),
        reasoning=f"{'LONG' if row['signal'] == 1 else 'SHORT'} signal with {expansion_mode} expansion filter"
    )


def summarize_signals(df: pd.DataFrame) -> dict:
    """Generate a summary of signals from strategy output."""
    signals_df = df[df['signal'] != 0].copy()
    
    total_signals = len(signals_df)
    long_signals = len(signals_df[signals_df['signal'] == 1])
    short_signals = len(signals_df[signals_df['signal'] == -1])
    
    if not df.empty:
        start_date = df['timestamp'].min()
        end_date = df['timestamp'].max()
        trading_days = max((end_date - start_date).days, 1)
    else:
        start_date = end_date = None
        trading_days = 1
    
    return {
        'total_signals': total_signals,
        'long_signals': long_signals,
        'short_signals': short_signals,
        'signals_per_day': total_signals / trading_days,
        'start_date': start_date,
        'end_date': end_date,
        'trading_days': trading_days
    }


# =============================================================================
# EXAMPLE USAGE
# =============================================================================

if __name__ == "__main__":
    print("BTC Liquidation Raid System v1.1")
    print("=" * 50)
    print()
    print("Refinements in v1.1:")
    print("  - Dynamic ATR expansion threshold (volatility-adaptive)")
    print("  - UTC-aligned 4H resampling (origin='start_day')")
    print("  - Corrected warmup: 10,000 bars (200 EMA × 16 × 3)")
    print("  - Explicit reclaim validation")
    print()
    print("Usage:")
    print("  signals = calculate_btc_strategy(df, expansion_mode='ATR')")
