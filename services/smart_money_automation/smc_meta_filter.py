"""SMC Meta-Filter - Market Structure Validation for Mean Reversion

This module provides market structure validation to prevent Mean Reversion 
entries during strong trending/momentum phases.

Filters:
1. Structure Break Detection (BOS): Tracks swing highs/lows and bearish/bullish breaks
2. Momentum Cascade: Detects consecutive directional candles (falling knife pattern)
3. Volatility Spike: Detects abnormal ATR expansion indicating institutional activity

Usage:
    filter = SMCMetaFilter()
    df = filter.prepare_data(df)  # Add filter columns
    is_valid, reason = filter.validate_long_entry(df, idx)
    if not is_valid:
        return None  # Block signal

Author: AI Quant Developer
Version: 1.0
"""

import numpy as np
import pandas as pd
from typing import Tuple, Optional
from dataclasses import dataclass


# ============================================================================
# CONFIGURATION
# ============================================================================

# Structure Detection
STRUCTURE_LOOKBACK = 20          # Bars for swing high/low detection
BOS_CONFIRMATION_BARS = 2        # Bars to confirm structure break

# Momentum Cascade  
MOMENTUM_THRESHOLD = 3           # Consecutive candles to block entry
MOMENTUM_BODY_RATIO = 0.5        # Min body/range ratio for "strong" candle

# Volatility Filter
VOLATILITY_ATR_PERIOD = 14       # ATR calculation period
VOLATILITY_AVG_PERIOD = 50       # Period for average ATR
VOLATILITY_SPIKE_MULT = 1.5      # Multiplier for spike detection


# ============================================================================
# FILTER RESULT
# ============================================================================

@dataclass
class FilterResult:
    """Result of SMC Meta-Filter validation"""
    is_valid: bool
    filter_name: str
    reason: str
    details: dict = None
    
    def __str__(self):
        return f"[{self.filter_name}] {self.reason}"


# ============================================================================
# SMC META-FILTER CLASS
# ============================================================================

class SMCMetaFilter:
    """Market Structure Validation Filter
    
    Validates Mean Reversion signals against SMC concepts:
    - Structure trend (is price making HH/HL or LH/LL?)
    - Momentum cascade (is this a falling knife?)
    - Volatility anomaly (is there unusual institutional activity?)
    """
    
    def __init__(self, 
                 structure_lookback: int = STRUCTURE_LOOKBACK,
                 momentum_threshold: int = MOMENTUM_THRESHOLD,
                 volatility_mult: float = VOLATILITY_SPIKE_MULT,
                 enabled: bool = True):
        """Initialize SMC Meta-Filter.
        
        Args:
            structure_lookback: Bars for swing detection
            momentum_threshold: Consecutive candles to trigger cascade
            volatility_mult: ATR multiplier for spike detection
            enabled: Master toggle for the filter
        """
        self.structure_lookback = structure_lookback
        self.momentum_threshold = momentum_threshold
        self.volatility_mult = volatility_mult
        self.enabled = enabled
    
    # ========================================================================
    # DATA PREPARATION
    # ========================================================================
    
    def prepare_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add SMC filter indicators to DataFrame.
        
        Calculates:
        - swing_high_smc / swing_low_smc: Rolling swing structure
        - bos_bearish / bos_bullish: Break of structure signals
        - structure_trend: Current structure direction (1=Bull, -1=Bear)
        - consecutive_reds / consecutive_greens: Momentum cascade count
        - volatility_spike: Boolean for abnormal volatility
        
        Args:
            df: DataFrame with OHLCV + ATR columns
            
        Returns:
            DataFrame with SMC filter columns added
        """
        df = df.copy()
        
        # --- 1. STRUCTURE DETECTION ---
        df = self._calculate_structure(df)
        
        # --- 2. MOMENTUM CASCADE ---
        df = self._calculate_momentum_cascade(df)
        
        # --- 3. VOLATILITY SPIKE ---
        df = self._calculate_volatility_spike(df)
        
        return df
    
    def _calculate_structure(self, df: pd.DataFrame) -> pd.DataFrame:
        """Swing structure and break-of-structure from the shared concepts module (#11).

        Levels are the last *confirmed* swing pivots (no lookahead: a pivot is
        adopted only after ``right`` closed bars), replacing the unconfirmed
        rolling extremes. ``structure_lookback`` maps to the pivot left window.
        Column contract (``swing_high_smc`` … ``bos_bars_ago``) is unchanged.
        """
        from services.smc_concepts import bars_from_df, swings

        lookback = max(4, int(self.structure_lookback))
        left, right = max(3, lookback // 4), 2
        bars = bars_from_df(df)
        pivots = swings(bars, left, right)

        n = len(df)
        close = df['close'].to_numpy()
        high_lv = np.full(n, np.nan)
        low_lv = np.full(n, np.nan)
        ptr = 0
        last_high, last_low = np.nan, np.nan
        for i in range(n):
            while ptr < len(pivots) and pivots[ptr]["confirmed_index"] <= i:
                if pivots[ptr]["kind"] == "high":
                    last_high = pivots[ptr]["price"]
                else:
                    last_low = pivots[ptr]["price"]
                ptr += 1
            high_lv[i] = last_high
            low_lv[i] = last_low

        df['swing_high_smc'] = high_lv
        df['swing_low_smc'] = low_lv

        # Break of Structure Detection
        # BOS Bearish: Close breaks below swing low (bearish structure break)
        df['bos_bearish'] = df['close'] < df['swing_low_smc']

        # BOS Bullish: Close breaks above swing high (bullish structure break)
        df['bos_bullish'] = df['close'] > df['swing_high_smc']
        
        # Create structure trend signal
        # Priority: Most recent BOS determines trend
        raw_signal = pd.Series(np.nan, index=df.index)
        raw_signal[df['bos_bullish']] = 1
        raw_signal[df['bos_bearish']] = -1
        
        # Forward fill to maintain trend state
        df['structure_trend'] = raw_signal.ffill().fillna(0).astype(int)
        
        # Track when structure broke (for recency check)
        df['bos_bars_ago'] = 0
        bos_occurred = df['bos_bullish'] | df['bos_bearish']
        
        # Count bars since last BOS (vectorized)
        bos_groups = (~bos_occurred).cumsum()
        df['bos_bars_ago'] = bos_occurred.groupby(bos_groups).cumcount()
        
        return df
    
    def _calculate_momentum_cascade(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate consecutive candle runs (momentum cascade)."""
        
        # Candle direction with body strength
        body = (df['close'] - df['open']).abs()
        range_ = df['high'] - df['low']
        body_ratio = body / range_.replace(0, np.nan)
        
        # Strong directional candles
        df['is_strong_red'] = (df['close'] < df['open']) & (body_ratio >= MOMENTUM_BODY_RATIO)
        df['is_strong_green'] = (df['close'] > df['open']) & (body_ratio >= MOMENTUM_BODY_RATIO)
        
        # Any directional candles
        df['is_red'] = df['close'] < df['open']
        df['is_green'] = df['close'] > df['open']
        
        # Count consecutive reds (vectorized using groupby)
        # When is_red is False, start a new group
        red_groups = (~df['is_red']).cumsum()
        df['consecutive_reds'] = df.groupby(red_groups).cumcount() + 1
        df.loc[~df['is_red'], 'consecutive_reds'] = 0
        
        # Count consecutive greens
        green_groups = (~df['is_green']).cumsum()
        df['consecutive_greens'] = df.groupby(green_groups).cumcount() + 1
        df.loc[~df['is_green'], 'consecutive_greens'] = 0
        
        # Momentum cascade flags
        df['cascade_bearish'] = df['consecutive_reds'] >= self.momentum_threshold
        df['cascade_bullish'] = df['consecutive_greens'] >= self.momentum_threshold
        
        return df
    
    def _calculate_volatility_spike(self, df: pd.DataFrame) -> pd.DataFrame:
        """Volatility spike on the canonical Wilder ATR (#11).

        Always (re)computed from the shared series so the filter shares one
        volatility basis with the ICT engine; a pre-existing SMA ``atr``
        column is replaced.
        """
        from services.smc_concepts import atr_series, bars_from_df

        bars = bars_from_df(df)
        series = atr_series(bars, VOLATILITY_ATR_PERIOD)
        vals = np.full(len(df), np.nan)
        valid = df['time'].notna().to_numpy() if 'time' in df.columns else np.ones(len(df), dtype=bool)
        vals[valid] = np.asarray(series, dtype=float)[: int(valid.sum())]
        df['atr'] = vals
        
        # Average ATR over longer period
        df['atr_avg'] = df['atr'].rolling(
            window=VOLATILITY_AVG_PERIOD, 
            min_periods=VOLATILITY_ATR_PERIOD
        ).mean()
        
        # Spike detection
        df['volatility_spike'] = df['atr'] > (self.volatility_mult * df['atr_avg'])
        
        # Volatility expansion ratio for reasoning
        df['volatility_ratio'] = df['atr'] / df['atr_avg'].replace(0, np.nan)
        
        return df
    
    # ========================================================================
    # ENTRY VALIDATION
    # ========================================================================
    
    def validate_long_entry(self, 
                            df: pd.DataFrame, 
                            idx: int = -1) -> FilterResult:
        """Validate a LONG entry against SMC filters.
        
        Blocks entry if:
        1. Structure trend is bearish (recent BOS down)
        2. Momentum cascade is bearish (3+ red candles)
        3. Volatility spike is active
        
        Args:
            df: DataFrame with SMC filter columns
            idx: Bar index to validate (-1 for last bar)
            
        Returns:
            FilterResult with validation status and reason
        """
        if not self.enabled:
            return FilterResult(True, "Disabled", "SMC filter disabled")
        
        if idx < 0:
            idx = len(df) + idx
            
        if idx >= len(df) or idx < 0:
            return FilterResult(True, "Data", "Invalid index")
        
        bar = df.iloc[idx]
        
        # Collect details for diagnostics
        details = {
            'structure_trend': int(bar.get('structure_trend', 0)),
            'consecutive_reds': int(bar.get('consecutive_reds', 0)),
            'volatility_spike': bool(bar.get('volatility_spike', False)),
            'volatility_ratio': round(bar.get('volatility_ratio', 1.0), 2),
            'bos_bars_ago': int(bar.get('bos_bars_ago', 999))
        }
        
        # --- 1. STRUCTURE FILTER ---
        structure_trend = bar.get('structure_trend', 0)
        bos_bars_ago = bar.get('bos_bars_ago', 999)
        
        # Block if bearish structure break occurred recently (within 10 bars)
        if structure_trend == -1 and bos_bars_ago <= 10:
            return FilterResult(
                is_valid=False,
                filter_name="Structure",
                reason=f"Bearish BOS {bos_bars_ago} bars ago - structure is breaking down",
                details=details
            )
        
        # --- 2. MOMENTUM CASCADE FILTER ---
        consecutive_reds = bar.get('consecutive_reds', 0)
        
        if consecutive_reds >= self.momentum_threshold:
            return FilterResult(
                is_valid=False,
                filter_name="Momentum",
                reason=f"Falling knife: {consecutive_reds} consecutive red candles",
                details=details
            )
        
        # --- 3. VOLATILITY SPIKE FILTER ---
        volatility_spike = bar.get('volatility_spike', False)
        volatility_ratio = bar.get('volatility_ratio', 1.0)
        
        if volatility_spike:
            return FilterResult(
                is_valid=False,
                filter_name="Volatility",
                reason=f"Volatility spike: ATR {volatility_ratio:.1f}x above average",
                details=details
            )
        
        # All filters passed
        return FilterResult(
            is_valid=True,
            filter_name="Passed",
            reason="All SMC filters passed",
            details=details
        )
    
    def validate_short_entry(self, 
                             df: pd.DataFrame, 
                             idx: int = -1) -> FilterResult:
        """Validate a SHORT entry against SMC filters.
        
        Blocks entry if:
        1. Structure trend is bullish (recent BOS up)
        2. Momentum cascade is bullish (3+ green candles)
        3. Volatility spike is active
        
        Args:
            df: DataFrame with SMC filter columns
            idx: Bar index to validate (-1 for last bar)
            
        Returns:
            FilterResult with validation status and reason
        """
        if not self.enabled:
            return FilterResult(True, "Disabled", "SMC filter disabled")
        
        if idx < 0:
            idx = len(df) + idx
            
        if idx >= len(df) or idx < 0:
            return FilterResult(True, "Data", "Invalid index")
        
        bar = df.iloc[idx]
        
        # Collect details for diagnostics
        details = {
            'structure_trend': int(bar.get('structure_trend', 0)),
            'consecutive_greens': int(bar.get('consecutive_greens', 0)),
            'volatility_spike': bool(bar.get('volatility_spike', False)),
            'volatility_ratio': round(bar.get('volatility_ratio', 1.0), 2),
            'bos_bars_ago': int(bar.get('bos_bars_ago', 999))
        }
        
        # --- 1. STRUCTURE FILTER ---
        structure_trend = bar.get('structure_trend', 0)
        bos_bars_ago = bar.get('bos_bars_ago', 999)
        
        # Block if bullish structure break occurred recently
        if structure_trend == 1 and bos_bars_ago <= 10:
            return FilterResult(
                is_valid=False,
                filter_name="Structure",
                reason=f"Bullish BOS {bos_bars_ago} bars ago - structure is breaking up",
                details=details
            )
        
        # --- 2. MOMENTUM CASCADE FILTER ---
        consecutive_greens = bar.get('consecutive_greens', 0)
        
        if consecutive_greens >= self.momentum_threshold:
            return FilterResult(
                is_valid=False,
                filter_name="Momentum",
                reason=f"Breakout rally: {consecutive_greens} consecutive green candles",
                details=details
            )
        
        # --- 3. VOLATILITY SPIKE FILTER ---
        volatility_spike = bar.get('volatility_spike', False)
        volatility_ratio = bar.get('volatility_ratio', 1.0)
        
        if volatility_spike:
            return FilterResult(
                is_valid=False,
                filter_name="Volatility",
                reason=f"Volatility spike: ATR {volatility_ratio:.1f}x above average",
                details=details
            )
        
        # All filters passed
        return FilterResult(
            is_valid=True,
            filter_name="Passed",
            reason="All SMC filters passed",
            details=details
        )
    
    # ========================================================================
    # DIAGNOSTICS
    # ========================================================================
    
    def get_filter_status(self, df: pd.DataFrame, idx: int = -1) -> dict:
        """Get current status of all filters for diagnostics.
        
        Args:
            df: DataFrame with SMC filter columns
            idx: Bar index to check
            
        Returns:
            Dictionary with all filter states
        """
        if idx < 0:
            idx = len(df) + idx
            
        bar = df.iloc[idx]
        
        return {
            'smc_filter_enabled': self.enabled,
            'structure': {
                'trend': int(bar.get('structure_trend', 0)),
                'swing_high': round(bar.get('swing_high_smc', 0), 5),
                'swing_low': round(bar.get('swing_low_smc', 0), 5),
                'bos_bars_ago': int(bar.get('bos_bars_ago', 0)),
                'recent_bos_bearish': bar.get('structure_trend', 0) == -1,
                'recent_bos_bullish': bar.get('structure_trend', 0) == 1
            },
            'momentum': {
                'consecutive_reds': int(bar.get('consecutive_reds', 0)),
                'consecutive_greens': int(bar.get('consecutive_greens', 0)),
                'cascade_bearish': bool(bar.get('cascade_bearish', False)),
                'cascade_bullish': bool(bar.get('cascade_bullish', False)),
                'threshold': self.momentum_threshold
            },
            'volatility': {
                'current_atr': round(bar.get('atr', 0), 5),
                'avg_atr': round(bar.get('atr_avg', 0), 5),
                'ratio': round(bar.get('volatility_ratio', 1.0), 2),
                'spike': bool(bar.get('volatility_spike', False)),
                'mult_threshold': self.volatility_mult
            }
        }
