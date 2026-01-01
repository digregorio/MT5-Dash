"""Divergence Indicator - Detects price/oscillator divergences

This indicator detects divergences between price action and oscillators using
zigzag pivot analysis. Adapted from TrendScope's PineScript divergence screener.

Divergence Types:
- Bullish Divergence: Price makes lower low, oscillator makes higher low
- Bearish Divergence: Price makes higher high, oscillator makes lower high
- Bullish Hidden: Price makes higher low, oscillator makes lower low (trend continuation)
- Bearish Hidden: Price makes lower high, oscillator makes higher high (trend continuation)

Supported Oscillators:
- RSI (Relative Strength Index)
- CCI (Commodity Channel Index)
- CMO (Chande Momentum Oscillator)
- MFI (Money Flow Index)
- ROC (Rate of Change)
- Stochastic
- Williams %R
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import MetaTrader5 as mt5

from core.protocols import Indicator, IndicatorAlert
from .indicator_registry import register_indicator, IndicatorConfig

logger = logging.getLogger(__name__)


class DivergenceType(Enum):
    """Types of divergence patterns"""
    BULLISH = "Bullish Divergence"
    BEARISH = "Bearish Divergence"
    BULLISH_HIDDEN = "Bullish Hidden Divergence"
    BEARISH_HIDDEN = "Bearish Hidden Divergence"
    NONE = "None"


class PivotDirection(Enum):
    """Pivot point direction classifications"""
    HH = "Higher High"
    LH = "Lower High"
    HL = "Higher Low"
    LL = "Lower Low"


@dataclass
class ZigzagPivot:
    """Represents a zigzag pivot point"""
    index: int                 # Bar index
    time: datetime             # Bar time
    price: float               # Price at pivot
    oscillator: float          # Oscillator value at pivot
    direction: int             # 1 = high pivot, -1 = low pivot
    price_ratio: float = 1.0   # Ratio vs previous pivot (for HH/HL/LH/LL)
    osc_ratio: float = 1.0     # Oscillator ratio vs previous pivot


@dataclass
class DivergenceConfig:
    """Configuration for Divergence Indicator"""
    # Oscillator settings
    oscillator: str = "rsi"          # rsi, cci, cmo, mfi, roc, stoch, wpr
    oscillator_length: int = 14
    
    # Timeframe settings
    timeframe: int = None            # MT5 timeframe constant (e.g., mt5.TIMEFRAME_H1)
    timeframe_label: str = "H1"      # Human-readable label for the timeframe
    
    # Zigzag settings
    zigzag_length: int = 13          # Pivot detection lookback
    
    # Trend detection
    trend_method: str = "zigzag"     # zigzag, ma_difference
    ma_length: int = 200
    
    # Alert filters
    bullish_enabled: bool = True
    bearish_enabled: bool = True
    bullish_hidden_enabled: bool = True
    bearish_hidden_enabled: bool = True
    
    # Validation
    validate_no_break: bool = True   # Validate price doesn't break divergence line
    
    # Sensitivity (Thresholds for divergence detection)
    # Default: 0.0% (just strict inequality) but can be increased to filter noise
    min_price_diff: float = 0.0      # Min % difference between pivots (0.0 = any diff)
    min_osc_diff: float = 0.0        # Min % difference between oscillator values
    
    def __post_init__(self):
        """Set default timeframe if not provided."""
        if self.timeframe is None:
            self.timeframe = mt5.TIMEFRAME_H1


class DivergenceIndicator:
    """
    Divergence Indicator - Detects divergences between price and oscillator.
    
    Uses zigzag pivot analysis to identify divergences, following the logic
    from TrendScope's PineScript divergence screener.
    """
    
    def __init__(self, config: DivergenceConfig = None):
        """
        Initialize DivergenceIndicator.
        
        Args:
            config: DivergenceConfig with oscillator and detection settings
        """
        self.config = config or DivergenceConfig()
        
        # State
        self._pivots: List[ZigzagPivot] = []
        self._last_divergence: Optional[DivergenceType] = None
        self._last_divergence_bar: int = -1
        
    @property
    def name(self) -> str:
        return f"Divergence {self.config.timeframe_label} ({self.config.oscillator.upper()})"
    
    @property
    def description(self) -> str:
        return (f"Detects bullish and bearish divergences using {self.config.oscillator.upper()} "
                f"and zigzag pivots (length={self.config.zigzag_length})")
    
    @property
    def warmup_bars(self) -> int:
        return max(
            self.config.oscillator_length,
            self.config.zigzag_length * 3,
            self.config.ma_length
        ) + 50
    
    def prepare_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Pre-calculate oscillator and zigzag pivots.
        
        Args:
            df: DataFrame with OHLCV data (columns: time, open, high, low, close, volume)
            
        Returns:
            DataFrame with oscillator and pivot columns added
        """
        df = df.copy()
        
        # Ensure we have required columns
        required = ['open', 'high', 'low', 'close']
        for col in required:
            if col not in df.columns:
                raise ValueError(f"Missing required column: {col}")
        
        # Calculate oscillator
        df['oscillator'] = self._calculate_oscillator(df)
        
        # Calculate MA for trend detection
        df['trend_ma'] = df['close'].rolling(window=self.config.ma_length, min_periods=1).mean()
        
        # Detect pivot highs and lows
        df = self._detect_pivots(df)
        
        return df
    
    def check_condition(
        self, 
        df: pd.DataFrame, 
        idx: int = -1,
        symbol: str = ""
    ) -> Optional[IndicatorAlert]:
        """
        Check for divergence at specified bar.
        
        Args:
            df: Processed DataFrame with oscillator and pivot columns
            idx: Index to check (-1 for latest)
            symbol: Trading symbol
            
        Returns:
            IndicatorAlert if divergence detected, None otherwise
        """
        if len(df) < self.warmup_bars:
            return None
        
        # Normalize index
        if idx < 0:
            idx = len(df) + idx
        
        # Check for new divergence
        divergence = self._check_divergence(df, idx)
        
        if divergence == DivergenceType.NONE:
            return None
        
        # Check if this alert type is enabled
        if not self._is_enabled(divergence):
            return None
        
        # Get timeframe string from df if available
        timeframe = self._get_timeframe_str(df)
        
        # Get bar data for alert
        bar = df.iloc[idx]
        osc_value = bar.get('oscillator', 0.0)
        
        # Create alert
        return IndicatorAlert(
            symbol=symbol,
            timeframe=timeframe,
            alert_type=divergence.value,
            indicator_name=self.name,
            timestamp=bar['time'] if 'time' in df.columns else datetime.now(),
            message=f"{divergence.value} detected on {symbol}",
            severity="WARNING" if "Hidden" not in divergence.value else "INFO",
            metadata={
                'oscillator': self.config.oscillator,
                'oscillator_value': float(osc_value) if pd.notna(osc_value) else 0.0,
                'price': float(bar['close']),
                'zigzag_length': self.config.zigzag_length,
            }
        )
    
    def reset(self) -> None:
        """Reset internal state."""
        self._pivots.clear()
        self._last_divergence = None
        self._last_divergence_bar = -1
    
    # =========================================================================
    # Oscillator Calculations
    # =========================================================================
    
    def _calculate_oscillator(self, df: pd.DataFrame) -> pd.Series:
        """
        Calculate the configured oscillator.
        
        Args:
            df: DataFrame with OHLCV data
            
        Returns:
            Series with oscillator values
        """
        length = self.config.oscillator_length
        osc_type = self.config.oscillator.lower()
        
        if osc_type == 'rsi':
            return self._calculate_rsi(df['close'], length)
        elif osc_type == 'cci':
            return self._calculate_cci(df, length)
        elif osc_type == 'cmo':
            return self._calculate_cmo(df['close'], length)
        elif osc_type == 'mfi':
            return self._calculate_mfi(df, length)
        elif osc_type == 'roc':
            return self._calculate_roc(df['close'], length)
        elif osc_type == 'stoch':
            return self._calculate_stochastic(df, length)
        elif osc_type == 'wpr':
            return self._calculate_williams_r(df, length)
        else:
            # Default to RSI
            return self._calculate_rsi(df['close'], length)
    
    def _calculate_rsi(self, close: pd.Series, length: int) -> pd.Series:
        """Calculate Relative Strength Index."""
        delta = close.diff()
        gain = delta.where(delta > 0, 0.0)
        loss = (-delta).where(delta < 0, 0.0)
        
        avg_gain = gain.ewm(alpha=1/length, min_periods=length, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/length, min_periods=length, adjust=False).mean()
        
        rs = avg_gain / avg_loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))
        return rsi.fillna(50)
    
    def _calculate_cci(self, df: pd.DataFrame, length: int) -> pd.Series:
        """Calculate Commodity Channel Index."""
        typical_price = (df['high'] + df['low'] + df['close']) / 3
        sma = typical_price.rolling(window=length).mean()
        mean_deviation = typical_price.rolling(window=length).apply(
            lambda x: np.abs(x - x.mean()).mean(), raw=True
        )
        cci = (typical_price - sma) / (0.015 * mean_deviation)
        return cci.fillna(0)
    
    def _calculate_cmo(self, close: pd.Series, length: int) -> pd.Series:
        """Calculate Chande Momentum Oscillator."""
        delta = close.diff()
        sum_up = delta.where(delta > 0, 0.0).rolling(window=length).sum()
        sum_down = (-delta).where(delta < 0, 0.0).rolling(window=length).sum()
        
        cmo = 100 * (sum_up - sum_down) / (sum_up + sum_down)
        return cmo.fillna(0)
    
    def _calculate_mfi(self, df: pd.DataFrame, length: int) -> pd.Series:
        """Calculate Money Flow Index."""
        typical_price = (df['high'] + df['low'] + df['close']) / 3
        raw_money_flow = typical_price * df.get('tick_volume', df.get('volume', pd.Series(1, index=df.index)))
        
        delta = typical_price.diff()
        positive_flow = raw_money_flow.where(delta > 0, 0.0)
        negative_flow = raw_money_flow.where(delta < 0, 0.0)
        
        positive_mf = positive_flow.rolling(window=length).sum()
        negative_mf = negative_flow.rolling(window=length).sum()
        
        mfi = 100 - (100 / (1 + positive_mf / negative_mf.replace(0, np.nan)))
        return mfi.fillna(50)
    
    def _calculate_roc(self, close: pd.Series, length: int) -> pd.Series:
        """Calculate Rate of Change."""
        roc = 100 * (close - close.shift(length)) / close.shift(length)
        return roc.fillna(0)
    
    def _calculate_stochastic(self, df: pd.DataFrame, length: int) -> pd.Series:
        """Calculate Stochastic Oscillator (%K)."""
        lowest_low = df['low'].rolling(window=length).min()
        highest_high = df['high'].rolling(window=length).max()
        
        stoch = 100 * (df['close'] - lowest_low) / (highest_high - lowest_low)
        return stoch.fillna(50)
    
    def _calculate_williams_r(self, df: pd.DataFrame, length: int) -> pd.Series:
        """Calculate Williams %R."""
        highest_high = df['high'].rolling(window=length).max()
        lowest_low = df['low'].rolling(window=length).min()
        
        wpr = -100 * (highest_high - df['close']) / (highest_high - lowest_low)
        return wpr.fillna(-50)
    
    # =========================================================================
    # Pivot Detection (Zigzag)
    # =========================================================================
    
    def _detect_pivots(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Detect pivot highs and lows using zigzag logic.
        
        Args:
            df: DataFrame with OHLCV and oscillator columns
            
        Returns:
            DataFrame with pivot markers added
        """
        length = self.config.zigzag_length
        n = len(df)
        
        # Initialize pivot columns
        df['pivot_high'] = np.nan
        df['pivot_low'] = np.nan
        df['pivot_high_osc'] = np.nan
        df['pivot_low_osc'] = np.nan
        
        # Detect pivot highs (local maxima in oscillator)
        for i in range(length, n - length):
            # Check if this is a pivot high
            is_pivot_high = True
            for j in range(1, length + 1):
                if df.iloc[i]['oscillator'] <= df.iloc[i - j]['oscillator'] or \
                   df.iloc[i]['oscillator'] <= df.iloc[i + j]['oscillator']:
                    is_pivot_high = False
                    break
            
            if is_pivot_high:
                df.iloc[i, df.columns.get_loc('pivot_high')] = df.iloc[i]['high']
                df.iloc[i, df.columns.get_loc('pivot_high_osc')] = df.iloc[i]['oscillator']
            
            # Check if this is a pivot low
            is_pivot_low = True
            for j in range(1, length + 1):
                if df.iloc[i]['oscillator'] >= df.iloc[i - j]['oscillator'] or \
                   df.iloc[i]['oscillator'] >= df.iloc[i + j]['oscillator']:
                    is_pivot_low = False
                    break
            
            if is_pivot_low:
                df.iloc[i, df.columns.get_loc('pivot_low')] = df.iloc[i]['low']
                df.iloc[i, df.columns.get_loc('pivot_low_osc')] = df.iloc[i]['oscillator']
        
        return df
    
    # =========================================================================
    # Divergence Detection
    # =========================================================================
    
    def _check_divergence(self, df: pd.DataFrame, idx: int) -> DivergenceType:
        """
        Check for divergence at the specified bar.
        
        This implements the core divergence detection logic from the PineScript:
        - Compare the last two pivots of the same type (both lows or both highs)
        - Check if price and oscillator are diverging
        
        Args:
            df: Processed DataFrame
            idx: Bar index to check
            
        Returns:
            DivergenceType if divergence found, DivergenceType.NONE otherwise
        """
        # Get recent pivot lows for bullish divergence check
        bullish_div = self._check_bullish_divergence(df, idx)
        if bullish_div != DivergenceType.NONE:
            return bullish_div
        
        # Get recent pivot highs for bearish divergence check
        bearish_div = self._check_bearish_divergence(df, idx)
        if bearish_div != DivergenceType.NONE:
            return bearish_div
        
        return DivergenceType.NONE
    
    def _check_bullish_divergence(self, df: pd.DataFrame, idx: int) -> DivergenceType:
        """
        Check for bullish divergence (regular and hidden).
        
        Regular Bullish: Price makes LL, oscillator makes HL
        Hidden Bullish: Price makes HL, oscillator makes LL
        """
        # Find last two pivot lows before current bar
        pivot_lows = []
        for i in range(idx - 1, max(0, idx - 100), -1):
            if pd.notna(df.iloc[i]['pivot_low']):
                pivot_lows.append({
                    'index': i,
                    'price': df.iloc[i]['low'],
                    'oscillator': df.iloc[i]['pivot_low_osc'],
                    'time': df.iloc[i].get('time', i)
                })
                if len(pivot_lows) >= 2:
                    break
        
        if len(pivot_lows) < 2:
            return DivergenceType.NONE
        
        # pivot_lows[0] is the more recent, pivot_lows[1] is older
        recent = pivot_lows[0]
        older = pivot_lows[1]
        
        # Calculate ratios
        price_ratio = recent['price'] / older['price'] if older['price'] != 0 else 1.0
        osc_ratio = recent['oscillator'] / older['oscillator'] if older['oscillator'] != 0 else 1.0
        
        # Get thresholds
        p_thresh = self.config.min_price_diff
        o_thresh = self.config.min_osc_diff
        
        # Regular Bullish: Price LL, Oscillator HL
        # Price < Older * (1 - thresh)
        # Osc > Older * (1 + thresh)
        if price_ratio < (1.0 - p_thresh) and osc_ratio > (1.0 + o_thresh):
            # Validate no break between pivots
            if self._validate_divergence_line(df, older, recent, direction=-1):
                return DivergenceType.BULLISH
        
        # Hidden Bullish: Price HL, Oscillator LL
        # Price > Older * (1 + thresh)
        # Osc < Older * (1 - thresh)
        if price_ratio > (1.0 + p_thresh) and osc_ratio < (1.0 - o_thresh):
            if self._validate_divergence_line(df, older, recent, direction=-1):
                return DivergenceType.BULLISH_HIDDEN
        
        return DivergenceType.NONE
    
    def _check_bearish_divergence(self, df: pd.DataFrame, idx: int) -> DivergenceType:
        """
        Check for bearish divergence (regular and hidden).
        
        Regular Bearish: Price makes HH, oscillator makes LH
        Hidden Bearish: Price makes LH, oscillator makes HH
        """
        # Find last two pivot highs before current bar
        pivot_highs = []
        for i in range(idx - 1, max(0, idx - 100), -1):
            if pd.notna(df.iloc[i]['pivot_high']):
                pivot_highs.append({
                    'index': i,
                    'price': df.iloc[i]['high'],
                    'oscillator': df.iloc[i]['pivot_high_osc'],
                    'time': df.iloc[i].get('time', i)
                })
                if len(pivot_highs) >= 2:
                    break
        
        if len(pivot_highs) < 2:
            return DivergenceType.NONE
        
        # pivot_highs[0] is the more recent, pivot_highs[1] is older
        recent = pivot_highs[0]
        older = pivot_highs[1]
        
        # Calculate ratios
        price_ratio = recent['price'] / older['price'] if older['price'] != 0 else 1.0
        osc_ratio = recent['oscillator'] / older['oscillator'] if older['oscillator'] != 0 else 1.0
        
        # Get thresholds
        p_thresh = self.config.min_price_diff
        o_thresh = self.config.min_osc_diff
        
        # Regular Bearish: Price HH, Oscillator LH
        # Price > Older * (1 + thresh)
        # Osc < Older * (1 - thresh)
        if price_ratio > (1.0 + p_thresh) and osc_ratio < (1.0 - o_thresh):
            if self._validate_divergence_line(df, older, recent, direction=1):
                return DivergenceType.BEARISH
        
        # Hidden Bearish: Price LH, Oscillator HH
        # Price < Older * (1 - thresh)
        # Osc > Older * (1 + thresh)
        if price_ratio < (1.0 - p_thresh) and osc_ratio > (1.0 + o_thresh):
            if self._validate_divergence_line(df, older, recent, direction=1):
                return DivergenceType.BEARISH_HIDDEN
        
        return DivergenceType.NONE
    
    def _validate_divergence_line(
        self, 
        df: pd.DataFrame, 
        older: Dict, 
        recent: Dict, 
        direction: int
    ) -> bool:
        """
        Validate that price doesn't break the divergence line between pivots.
        
        This prevents false divergences where price invalidated the pattern.
        
        Args:
            df: DataFrame
            older: Older pivot point
            recent: Recent pivot point
            direction: 1 for highs (bearish), -1 for lows (bullish)
            
        Returns:
            True if divergence is valid, False if invalidated
        """
        if not self.config.validate_no_break:
            return True
        
        start_idx = older['index']
        end_idx = recent['index']
        
        if end_idx - start_idx < 2:
            return True
        
        # Calculate line equation: price at each bar between pivots
        price_start = older['price']
        price_end = recent['price']
        
        for i in range(start_idx + 1, end_idx):
            # Interpolate expected price on the line
            progress = (i - start_idx) / (end_idx - start_idx)
            expected_price = price_start + progress * (price_end - price_start)
            
            # Check if price broke through the line
            if direction > 0:  # Checking highs (bearish)
                actual_price = df.iloc[i]['high']
                if actual_price > expected_price * 1.001:  # Small tolerance
                    return False
            else:  # Checking lows (bullish)
                actual_price = df.iloc[i]['low']
                if actual_price < expected_price * 0.999:
                    return False
        
        return True
    
    # =========================================================================
    # Utility Methods
    # =========================================================================
    
    def _is_enabled(self, divergence: DivergenceType) -> bool:
        """Check if this divergence type is enabled in config."""
        if divergence == DivergenceType.BULLISH:
            return self.config.bullish_enabled
        elif divergence == DivergenceType.BEARISH:
            return self.config.bearish_enabled
        elif divergence == DivergenceType.BULLISH_HIDDEN:
            return self.config.bullish_hidden_enabled
        elif divergence == DivergenceType.BEARISH_HIDDEN:
            return self.config.bearish_hidden_enabled
        return False
    
    def _get_timeframe_str(self, df: pd.DataFrame) -> str:
        """Infer timeframe string from DataFrame."""
        if 'time' not in df.columns or len(df) < 2:
            return "Unknown"
        
        try:
            time_diff = df.iloc[1]['time'] - df.iloc[0]['time']
            minutes = time_diff.total_seconds() / 60
            
            if minutes <= 1:
                return "M1"
            elif minutes <= 5:
                return "M5"
            elif minutes <= 15:
                return "M15"
            elif minutes <= 30:
                return "M30"
            elif minutes <= 60:
                return "H1"
            elif minutes <= 240:
                return "H4"
            elif minutes <= 1440:
                return "D1"
            else:
                return "W1"
        except Exception:
            return "Unknown"


# =============================================================================
# Register with Indicator Registry
# =============================================================================

# Register default divergence indicator configuration
register_indicator(
    'DivergenceIndicator',
    IndicatorConfig(
        indicator_type='divergence',
        default_timeframe=mt5.TIMEFRAME_H1,
        lookback=timedelta(days=30),
        scan_interval_s=60.0,  # Scan every 60 seconds
        enabled_by_default=True,
        description='Detects price/oscillator divergences using zigzag pivots',
        alert_types=[
            DivergenceType.BULLISH.value,
            DivergenceType.BEARISH.value,
            DivergenceType.BULLISH_HIDDEN.value,
            DivergenceType.BEARISH_HIDDEN.value,
        ]
    )
)
