"""Smart Money Service - Calculate Smart Money Concepts indicators"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import IntEnum

logger = logging.getLogger(__name__)


class Bias(IntEnum):
    """Market bias enumeration"""
    BEARISH = -1
    NEUTRAL = 0
    BULLISH = 1


@dataclass
class Pivot:
    """Represents a pivot point (swing high/low)"""
    price: float = 0.0
    last_price: float = 0.0
    time: Optional[datetime] = None
    bar_index: int = 0
    crossed: bool = False
    
    def __post_init__(self):
        if self.time is None:
            self.time = datetime.now()


@dataclass
class OrderBlock:
    """Represents an order block"""
    high: float = 0.0
    low: float = 0.0
    time: Optional[datetime] = None
    bias: Bias = Bias.NEUTRAL
    mitigated: bool = False
    is_internal: bool = False
    
    def __post_init__(self):
        if self.time is None:
            self.time = datetime.now()


@dataclass
class FairValueGap:
    """Represents a Fair Value Gap"""
    top: float = 0.0
    bottom: float = 0.0
    time: Optional[datetime] = None
    bias: Bias = Bias.NEUTRAL
    mitigated: bool = False
    
    def __post_init__(self):
        if self.time is None:
            self.time = datetime.now()


@dataclass
class Structure:
    """Represents a market structure break (BOS or CHoCH)"""
    type: str = ""  # "BOS" or "CHoCH"
    pivot: Optional[Pivot] = None
    time: Optional[datetime] = None
    is_internal: bool = False
    bias: Bias = Bias.NEUTRAL
    
    def __post_init__(self):
        if self.pivot is None:
            self.pivot = Pivot()
        if self.time is None:
            self.time = datetime.now()


class SmartMoneyService:
    """Service for calculating Smart Money Concepts indicators"""
    
    def __init__(self, asset_service):
        """Initialize SmartMoneyService
        
        Args:
            asset_service: AssetService instance for getting OHLCV data
        """
        self.asset_service = asset_service
        
        # Swing structure pivots
        self.swing_high = Pivot()
        self.swing_low = Pivot()
        
        # Internal structure pivots
        self.internal_high = Pivot()
        self.internal_low = Pivot()
        
        # Trend bias
        self.swing_trend = Bias.NEUTRAL
        self.internal_trend = Bias.NEUTRAL
        
        # Order blocks storage
        self.swing_order_blocks: List[OrderBlock] = []
        self.internal_order_blocks: List[OrderBlock] = []
        self.max_order_blocks = 100
        
        # Fair Value Gaps storage
        self.fair_value_gaps: List[FairValueGap] = []
        
        # Structures storage
        self.swing_structures: List[Structure] = []
        self.internal_structures: List[Structure] = []
        
        # Liquidity (Equal Highs/Lows)
        self.equal_highs: List[float] = []
        self.equal_lows: List[float] = []
        
        # Premium/Discount zones
        self.trailing_top: float = 0.0
        self.trailing_bottom: float = 0.0
        self.trailing_time: Optional[datetime] = None
        
        # Cache for current calculations
        self._current_data: Optional[Dict] = None
        self._last_bar_time: Optional[datetime] = None
        
    def calculate_structure(self, df: pd.DataFrame, size: int = 50, 
                           internal: bool = False) -> Dict:
        """Calculate market structure (swing or internal)
        
        Args:
            df: DataFrame with OHLCV data
            size: Number of bars for structure calculation (default 50 for swing, 5 for internal)
            internal: If True, calculate internal structure
            
        Returns:
            Dict with structure information including pivots and breaks
        """
        if df.empty or len(df) < size + 10:
            return {}
        
        # Use appropriate pivots
        if internal:
            pivot_high = self.internal_high
            pivot_low = self.internal_low
            trend = self.internal_trend
        else:
            pivot_high = self.swing_high
            pivot_low = self.swing_low
            trend = self.swing_trend
        
        structures = []
        new_structure = None
        
        # Calculate leg direction
        # A leg is bullish if we have a new high, bearish if new low
        highs_window = df['high'].rolling(window=size, min_periods=size).max()
        lows_window = df['low'].rolling(window=size, min_periods=size).min()
        
        # Calculate approximate ATR for threshold (simple high-low mean)
        # In a real scenario, passing ATR would be better, but we estimate here
        avg_range = (df['high'] - df['low']).mean()
        threshold = avg_range * 0.1 if avg_range > 0 else df['close'].iloc[0] * 0.0005

        # Find pivot points
        for i in range(size, len(df)):
            current_high = df.iloc[i]['high']
            current_low = df.iloc[i]['low']
            current_close = df.iloc[i]['close']
            current_time = df.iloc[i]['time']
            
            # Check for new pivot high (bearish leg start)
            if current_high > highs_window.iloc[i-1]:
                # Check for Equal Highs before updating
                if pivot_high.price > 0 and abs(current_high - pivot_high.price) < threshold:
                    if not internal: # Only track swing liquidity
                        self.equal_highs.append(current_high)

                # New bearish leg
                if pivot_high.price > 0 and pivot_high.price != current_high:
                    pivot_high.last_price = pivot_high.price
                pivot_high.price = current_high
                pivot_high.time = current_time
                pivot_high.bar_index = i
                pivot_high.crossed = False
                
                # Update trailing extremes for premium/discount
                if not internal:
                    if self.trailing_top == 0:
                        self.trailing_top = current_high
                    else:
                        self.trailing_top = max(self.trailing_top, current_high)
                    self.trailing_time = current_time
            
            # Check for new pivot low (bullish leg start)
            elif current_low < lows_window.iloc[i-1]:
                # Check for Equal Lows before updating
                if pivot_low.price > 0 and abs(current_low - pivot_low.price) < threshold:
                    if not internal:
                        self.equal_lows.append(current_low)

                # New bullish leg
                if pivot_low.price > 0 and pivot_low.price != current_low:
                    pivot_low.last_price = pivot_low.price
                pivot_low.price = current_low
                pivot_low.time = current_time
                pivot_low.bar_index = i
                pivot_low.crossed = False
                
                # Update trailing extremes
                if not internal:
                    if self.trailing_bottom == 0:
                        self.trailing_bottom = current_low
                    else:
                        self.trailing_bottom = min(self.trailing_bottom, current_low)
            
            # Check for structure breaks (BOS/CHoCH)
            # Bullish break: price crosses above pivot high
            if pivot_high.price > 0 and current_close > pivot_high.price and not pivot_high.crossed:
                pivot_high.crossed = True
                structure_type = "CHoCH" if trend == Bias.BEARISH else "BOS"
                trend = Bias.BULLISH
                
                new_structure = Structure(
                    type=structure_type,
                    pivot=pivot_high,
                    time=current_time,
                    is_internal=internal,
                    bias=Bias.BULLISH
                )
                
                if internal:
                    self.internal_trend = trend
                    self.internal_structures.append(new_structure)
                else:
                    self.swing_trend = trend
                    self.swing_structures.append(new_structure)
                
                structures.append(new_structure)
            
            # Bearish break: price crosses below pivot low
            elif pivot_low.price > 0 and current_close < pivot_low.price and not pivot_low.crossed:
                pivot_low.crossed = True
                structure_type = "CHoCH" if trend == Bias.BULLISH else "BOS"
                trend = Bias.BEARISH
                
                new_structure = Structure(
                    type=structure_type,
                    pivot=pivot_low,
                    time=current_time,
                    is_internal=internal,
                    bias=Bias.BEARISH
                )
                
                if internal:
                    self.internal_trend = trend
                    self.internal_structures.append(new_structure)
                else:
                    self.swing_trend = trend
                    self.swing_structures.append(new_structure)
                
                structures.append(new_structure)
        
        # Update pivot references
        if internal:
            self.internal_high = pivot_high
            self.internal_low = pivot_low
        else:
            self.swing_high = pivot_high
            self.swing_low = pivot_low
        
        return {
            'pivot_high': {
                'price': pivot_high.price,
                'time': pivot_high.time,
                'bar_index': pivot_high.bar_index,
                'crossed': pivot_high.crossed
            },
            'pivot_low': {
                'price': pivot_low.price,
                'time': pivot_low.time,
                'bar_index': pivot_low.bar_index,
                'crossed': pivot_low.crossed
            },
            'trend': trend.name if hasattr(trend, 'name') else str(trend),
            'structures': [
                {
                    'type': s.type,
                    'price': s.pivot.price,
                    'time': s.time,
                    'bias': s.bias.name if hasattr(s.bias, 'name') else str(s.bias)
                }
                for s in structures[-10:]  # Last 10 structures
            ],
            'new_structure': {
                'type': new_structure.type,
                'price': new_structure.pivot.price,
                'time': new_structure.time,
                'bias': new_structure.bias.name
            } if new_structure else None
        }
    
    def detect_order_blocks(self, df: pd.DataFrame, pivot: Pivot, 
                           bias: Bias, internal: bool = False) -> Optional[OrderBlock]:
        """Detect order blocks based on pivot points
        
        Args:
            df: DataFrame with OHLCV data
            pivot: Pivot point that triggered structure break
            bias: Bias of the structure (BULLISH or BEARISH)
            internal: If True, detect internal order blocks
            
        Returns:
            OrderBlock if detected, None otherwise
        """
        if df.empty or pivot.bar_index >= len(df):
            return None
        
        # For bearish order block: find highest high in the leg
        # For bullish order block: find lowest low in the leg
        start_idx = max(0, pivot.bar_index - 50)  # Look back up to 50 bars
        end_idx = pivot.bar_index
        
        if bias == Bias.BEARISH:
            # Bearish order block: highest high and its corresponding low
            segment = df.iloc[start_idx:end_idx+1]
            if segment.empty:
                return None
            
            max_high_idx = segment['high'].idxmax()
            order_block_high = segment.loc[max_high_idx, 'high']
            order_block_low = segment.loc[max_high_idx, 'low']
            order_block_time = segment.loc[max_high_idx, 'time']
            
            # Check for high volatility (filter out noise)
            atr = df['close'].rolling(window=200).std().iloc[-1] if len(df) >= 200 else df['close'].std()
            bar_range = order_block_high - order_block_low
            
            # Skip if too volatile (likely noise)
            if bar_range > 2 * atr:
                return None
            
        else:  # BULLISH
            # Bullish order block: lowest low and its corresponding high
            segment = df.iloc[start_idx:end_idx+1]
            if segment.empty:
                return None
            
            min_low_idx = segment['low'].idxmin()
            order_block_low = segment.loc[min_low_idx, 'low']
            order_block_high = segment.loc[min_low_idx, 'high']
            order_block_time = segment.loc[min_low_idx, 'time']
            
            # Check for high volatility
            atr = df['close'].rolling(window=200).std().iloc[-1] if len(df) >= 200 else df['close'].std()
            bar_range = order_block_high - order_block_low
            
            if bar_range > 2 * atr:
                return None
        
        order_block = OrderBlock(
            high=order_block_high,
            low=order_block_low,
            time=order_block_time,
            bias=bias,
            is_internal=internal
        )
        
        # Store order block
        target_list = self.internal_order_blocks if internal else self.swing_order_blocks
        target_list.insert(0, order_block)  # Add to front
        
        # Limit size
        if len(target_list) > self.max_order_blocks:
            target_list.pop()
        
        return order_block
    
    def update_order_block_mitigation(self, df: pd.DataFrame):
        """Check and update order block mitigation status
        
        Args:
            df: Current DataFrame with latest price data
        """
        if df.empty:
            return
        
        current_close = df.iloc[-1]['close']
        current_high = df.iloc[-1]['high']
        current_low = df.iloc[-1]['low']
        
        # Check swing order blocks
        for ob in self.swing_order_blocks[:]:
            if not ob.mitigated:
                if ob.bias == Bias.BEARISH and current_close > ob.high:
                    ob.mitigated = True
                elif ob.bias == Bias.BULLISH and current_close < ob.low:
                    ob.mitigated = True
        
        # Check internal order blocks
        for ob in self.internal_order_blocks[:]:
            if not ob.mitigated:
                if ob.bias == Bias.BEARISH and current_close > ob.high:
                    ob.mitigated = True
                elif ob.bias == Bias.BULLISH and current_close < ob.low:
                    ob.mitigated = True
    
    def detect_fair_value_gaps(self, df: pd.DataFrame) -> List[FairValueGap]:
        """Detect Fair Value Gaps in the data
        
        Args:
            df: DataFrame with OHLCV data
            
        Returns:
            List of detected Fair Value Gaps
        """
        if len(df) < 3:
            return []
        
        new_fvgs = []
        
        # Check last few bars for FVGs
        check_bars = min(10, len(df) - 2)
        
        for i in range(len(df) - check_bars, len(df) - 2):
            if i < 2:
                continue
            
            candle_2_high = df.iloc[i-2]['high']
            candle_2_low = df.iloc[i-2]['low']
            candle_1_close = df.iloc[i-1]['close']
            candle_1_open = df.iloc[i-1]['open']
            candle_0_high = df.iloc[i]['high']
            candle_0_low = df.iloc[i]['low']
            candle_0_close = df.iloc[i]['close']
            candle_0_time = df.iloc[i]['time']
            
            # Bullish FVG: gap between candle[2] high and candle[0] low
            if candle_0_low > candle_2_high and candle_0_close > candle_2_high:
                fvg = FairValueGap(
                    top=candle_0_low,
                    bottom=candle_2_high,
                    time=candle_0_time,
                    bias=Bias.BULLISH
                )
                new_fvgs.append(fvg)
                self.fair_value_gaps.insert(0, fvg)
            
            # Bearish FVG: gap between candle[2] low and candle[0] high
            elif candle_0_high < candle_2_low and candle_0_close < candle_2_low:
                fvg = FairValueGap(
                    top=candle_2_low,
                    bottom=candle_0_high,
                    time=candle_0_time,
                    bias=Bias.BEARISH
                )
                new_fvgs.append(fvg)
                self.fair_value_gaps.insert(0, fvg)
        
        # Limit FVG storage
        if len(self.fair_value_gaps) > 100:
            self.fair_value_gaps = self.fair_value_gaps[:100]
        
        return new_fvgs
    
    def update_fvg_mitigation(self, df: pd.DataFrame):
        """Check and update FVG mitigation status
        
        Args:
            df: Current DataFrame with latest price data
        """
        if df.empty:
            return
        
        current_low = df.iloc[-1]['low']
        current_high = df.iloc[-1]['high']
        
        for fvg in self.fair_value_gaps[:]:
            if not fvg.mitigated:
                if fvg.bias == Bias.BULLISH and current_low < fvg.bottom:
                    fvg.mitigated = True
                elif fvg.bias == Bias.BEARISH and current_high > fvg.top:
                    fvg.mitigated = True
    
    def calculate_atr(self, df: pd.DataFrame, period: int = 14) -> float:
        """Calculate Average True Range (ATR) for volatility-based calculations
        
        Args:
            df: DataFrame with OHLCV data
            period: ATR period (default 14)
            
        Returns:
            Current ATR value, or 0.0 if insufficient data
        """
        if df.empty or len(df) < period + 1:
            return 0.0
        
        # Calculate True Range (TR)
        # TR = max of:
        #   - High - Low
        #   - abs(High - Previous Close)
        #   - abs(Low - Previous Close)
        df = df.copy()
        df['prev_close'] = df['close'].shift(1)
        
        df['tr1'] = df['high'] - df['low']
        df['tr2'] = abs(df['high'] - df['prev_close'])
        df['tr3'] = abs(df['low'] - df['prev_close'])
        df['true_range'] = df[['tr1', 'tr2', 'tr3']].max(axis=1)
        
        # Calculate ATR as rolling average of True Range
        atr = df['true_range'].rolling(window=period, min_periods=period).mean()
        
        # Return current ATR (last value)
        current_atr = atr.iloc[-1] if not pd.isna(atr.iloc[-1]) else 0.0
        
        return float(current_atr)
    
    def calculate_premium_discount_zones(self) -> Dict:
        """Calculate Premium/Discount zones based on trailing extremes
        
        Returns:
            Dict with premium, discount, and equilibrium zones
        """
        if self.trailing_top == 0 or self.trailing_bottom == 0:
            return {}
        
        range_size = self.trailing_top - self.trailing_bottom
        if range_size == 0:
            return {}
        
        # Premium zone: top 5% of range
        premium_top = self.trailing_top
        premium_bottom = 0.95 * self.trailing_top + 0.05 * self.trailing_bottom
        
        # Discount zone: bottom 5% of range
        discount_bottom = self.trailing_bottom
        discount_top = 0.95 * self.trailing_bottom + 0.05 * self.trailing_top
        
        # Equilibrium zone: middle region
        equilibrium_top = 0.525 * self.trailing_top + 0.475 * self.trailing_bottom
        equilibrium_bottom = 0.525 * self.trailing_bottom + 0.475 * self.trailing_top
        
        return {
            'premium': {
                'top': premium_top,
                'bottom': premium_bottom
            },
            'discount': {
                'top': discount_top,
                'bottom': discount_bottom
            },
            'equilibrium': {
                'top': equilibrium_top,
                'bottom': equilibrium_bottom
            },
            'trailing_top': self.trailing_top,
            'trailing_bottom': self.trailing_bottom,
            'trailing_time': self.trailing_time
        }
    
    def get_all_data(self, symbol: str, timeframe: int, count: int = 1000) -> Dict:
        """Get all Smart Money data for a symbol and timeframe
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            count: Number of bars to retrieve
            
        Returns:
            Dict with all Smart Money data, or empty dict if no data
        """
        # Get OHLCV data
        df = self.asset_service.get_historical_rates(symbol, timeframe, count)
        if df is None or (hasattr(df, 'empty') and df.empty):
            return {}
        
        # Calculate swing structure (size 50)
        swing_structure = self.calculate_structure(df, size=50, internal=False)
        
        # Calculate internal structure (size 5)
        internal_structure = self.calculate_structure(df, size=5, internal=True)
        
        # Detect order blocks from new structures
        if swing_structure.get('new_structure'):
            struct = swing_structure['new_structure']
            pivot = self.swing_high if struct['bias'] == 'BULLISH' else self.swing_low
            bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
            self.detect_order_blocks(df, pivot, bias, internal=False)
        
        if internal_structure.get('new_structure'):
            struct = internal_structure['new_structure']
            pivot = self.internal_high if struct['bias'] == 'BULLISH' else self.internal_low
            bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
            self.detect_order_blocks(df, pivot, bias, internal=True)
        
        # Update order block mitigation
        self.update_order_block_mitigation(df)
        
        # Detect Fair Value Gaps
        self.detect_fair_value_gaps(df)
        self.update_fvg_mitigation(df)
        
        # Calculate Premium/Discount zones
        zones = self.calculate_premium_discount_zones()
        
        # Prepare order blocks data
        swing_obs = [
            {
                'high': ob.high,
                'low': ob.low,
                'time': ob.time,
                'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                'mitigated': ob.mitigated
            }
            for ob in self.swing_order_blocks[:20]  # Last 20
        ]
        
        internal_obs = [
            {
                'high': ob.high,
                'low': ob.low,
                'time': ob.time,
                'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                'mitigated': ob.mitigated
            }
            for ob in self.internal_order_blocks[:20]  # Last 20
        ]
        
        # Prepare FVG data
        fvgs = [
            {
                'top': fvg.top,
                'bottom': fvg.bottom,
                'time': fvg.time,
                'bias': fvg.bias.name if hasattr(fvg.bias, 'name') else str(fvg.bias),
                'mitigated': fvg.mitigated
            }
            for fvg in self.fair_value_gaps[:50]  # Last 50
        ]
        
        return {
            'symbol': symbol,
            'timeframe': timeframe,
            'data': df,
            'swing_structure': swing_structure,
            'internal_structure': internal_structure,
            'swing_order_blocks': swing_obs,
            'internal_order_blocks': internal_obs,
            'fair_value_gaps': fvgs,
            'premium_discount_zones': zones,
            'equal_highs': self.equal_highs[-10:], # Last 10
            'equal_lows': self.equal_lows[-10:],
            'current_price': df.iloc[-1]['close'] if (hasattr(df, 'empty') and not df.empty) else None,
            'timestamp': datetime.now()
        }
    
    def update_on_new_bar(self, symbol: str, timeframe: int) -> bool:
        """Check if there's a new bar and update calculations
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            
        Returns:
            True if new bar detected, False otherwise
        """
        df = self.asset_service.get_historical_rates(symbol, timeframe, count=2)
        if df.empty or len(df) < 2:
            return False
        
        latest_bar_time = df.iloc[-1]['time']
        
        if self._last_bar_time is None:
            self._last_bar_time = latest_bar_time
            return False
        
        if latest_bar_time > self._last_bar_time:
            self._last_bar_time = latest_bar_time
            return True
        
        return False

