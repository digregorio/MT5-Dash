"""Smart Money Concepts - Pure Logic Engine"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, Optional, List, Tuple
from datetime import datetime

from .state import SMCState
from .models_smc import Bias, Pivot, OrderBlock, FairValueGap, Structure, EqualHighLow

logger = logging.getLogger(__name__)


class SMCEngine:
    """Pure logic engine for processing Smart Money Concepts indicators
    
    This class contains no mutable state - it operates on SMCState objects
    passed to it, making it suitable for backtesting and multi-symbol analysis.
    """
    
    def __init__(self, swing_size: int = 50, internal_size: int = 5):
        """Initialize SMCEngine
        
        Args:
            swing_size: Number of bars for swing structure calculation
            internal_size: Number of bars for internal structure calculation
        """
        self.swing_size = swing_size
        self.internal_size = internal_size
    
    def process_dataframe(self, state: SMCState, df: pd.DataFrame) -> Dict:
        """Process a full DataFrame and update state
        
        Args:
            state: SMCState to update
            df: DataFrame with OHLCV data (must have 'time', 'open', 'high', 'low', 'close')
            
        Returns:
            Dict with all Smart Money data
        """
        if df.empty or len(df) < max(self.swing_size, self.internal_size) + 10:
            return {}
        
        # Ensure time column exists
        if 'time' not in df.columns:
            logger.warning("DataFrame missing 'time' column")
            return {}
        
        # Process swing structure
        swing_structure = self._calculate_structure(
            state, df, size=self.swing_size, internal=False
        )
        
        # Process internal structure
        internal_structure = self._calculate_structure(
            state, df, size=self.internal_size, internal=True
        )
        
        # Detect order blocks from new structures
        if swing_structure.get('new_structure'):
            struct = swing_structure['new_structure']
            pivot = state.swing_high if struct['bias'] == 'BULLISH' else state.swing_low
            bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
            self._detect_order_block(state, df, pivot, bias, internal=False)
        
        if internal_structure.get('new_structure'):
            struct = internal_structure['new_structure']
            pivot = state.internal_high if struct['bias'] == 'BULLISH' else state.internal_low
            bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
            self._detect_order_block(state, df, pivot, bias, internal=True)
        
        # Update order block mitigation
        self._update_order_block_mitigation(state, df)
        
        # Detect Fair Value Gaps
        self._detect_fair_value_gaps(state, df)
        self._update_fvg_mitigation(state, df)
        
        # Detect Equal Highs/Lows (liquidity)
        atr = self._calculate_atr(df, period=200)
        self._detect_equal_highs_lows(state, df, atr)
        self._update_liquidity_sweep(state, df)
        
        # Calculate Premium/Discount zones
        zones = self._calculate_premium_discount_zones(state)
        
        # Prepare return data
        return self._prepare_output_data(state, df, swing_structure, internal_structure, zones)
    
    def _calculate_structure(self, state: SMCState, df: pd.DataFrame, 
                            size: int, internal: bool = False) -> Dict:
        """Calculate market structure (swing or internal)
        
        Args:
            state: SMCState to update
            df: DataFrame with OHLCV data
            size: Number of bars for structure calculation
            internal: If True, calculate internal structure
            
        Returns:
            Dict with structure information
        """
        if df.empty or len(df) < size + 10:
            return {}
        
        # Use appropriate pivots
        if internal:
            pivot_high = state.internal_high
            pivot_low = state.internal_low
            trend = state.internal_trend
            structures_list = state.internal_structures
        else:
            pivot_high = state.swing_high
            pivot_low = state.swing_low
            trend = state.swing_trend
            structures_list = state.swing_structures
        
        structures = []
        new_structure = None
        
        # Calculate leg direction using rolling windows
        highs_window = df['high'].rolling(window=size, min_periods=size).max()
        lows_window = df['low'].rolling(window=size, min_periods=size).min()
        
        # Find pivot points and structure breaks
        for i in range(size, len(df)):
            current_high = df.iloc[i]['high']
            current_low = df.iloc[i]['low']
            current_close = df.iloc[i]['close']
            current_time = df.iloc[i]['time']
            
            # Check for new pivot high (bearish leg start)
            if i > 0 and current_high > highs_window.iloc[i-1]:
                if pivot_high.price > 0 and pivot_high.price != current_high:
                    pivot_high.last_price = pivot_high.price
                pivot_high.price = current_high
                pivot_high.time = current_time
                pivot_high.bar_index = i
                pivot_high.crossed = False
                
                # Update trailing extremes for premium/discount
                if not internal:
                    if state.trailing_top == 0:
                        state.trailing_top = current_high
                    else:
                        state.trailing_top = max(state.trailing_top, current_high)
                    state.trailing_time = current_time
            
            # Check for new pivot low (bullish leg start)
            elif i > 0 and current_low < lows_window.iloc[i-1]:
                if pivot_low.price > 0 and pivot_low.price != current_low:
                    pivot_low.last_price = pivot_low.price
                pivot_low.price = current_low
                pivot_low.time = current_time
                pivot_low.bar_index = i
                pivot_low.crossed = False
                
                # Update trailing extremes
                if not internal:
                    if state.trailing_bottom == 0:
                        state.trailing_bottom = current_low
                    else:
                        state.trailing_bottom = min(state.trailing_bottom, current_low)
            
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
                
                structures_list.append(new_structure)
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
                
                structures_list.append(new_structure)
                structures.append(new_structure)
        
        # Update state references
        if internal:
            state.internal_high = pivot_high
            state.internal_low = pivot_low
            state.internal_trend = trend
        else:
            state.swing_high = pivot_high
            state.swing_low = pivot_low
            state.swing_trend = trend
        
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
    
    def _detect_order_block(self, state: SMCState, df: pd.DataFrame, pivot: Pivot,
                           bias: Bias, internal: bool = False) -> Optional[OrderBlock]:
        """Detect order blocks based on pivot points
        
        Args:
            state: SMCState to update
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
            atr = self._calculate_atr(df, period=200)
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
            atr = self._calculate_atr(df, period=200)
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
        target_list = state.internal_order_blocks if internal else state.swing_order_blocks
        target_list.insert(0, order_block)  # Add to front
        
        # Limit size
        if len(target_list) > state.max_order_blocks:
            target_list.pop()
        
        return order_block
    
    def _update_order_block_mitigation(self, state: SMCState, df: pd.DataFrame):
        """Check and update order block mitigation status"""
        if df.empty:
            return
        
        current_close = df.iloc[-1]['close']
        
        # Check swing order blocks
        for ob in state.swing_order_blocks[:]:
            if not ob.mitigated:
                if ob.bias == Bias.BEARISH and current_close > ob.high:
                    ob.mitigated = True
                elif ob.bias == Bias.BULLISH and current_close < ob.low:
                    ob.mitigated = True
        
        # Check internal order blocks
        for ob in state.internal_order_blocks[:]:
            if not ob.mitigated:
                if ob.bias == Bias.BEARISH and current_close > ob.high:
                    ob.mitigated = True
                elif ob.bias == Bias.BULLISH and current_close < ob.low:
                    ob.mitigated = True
    
    def _detect_fair_value_gaps(self, state: SMCState, df: pd.DataFrame) -> List[FairValueGap]:
        """Detect Fair Value Gaps in the data"""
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
                state.fair_value_gaps.insert(0, fvg)
            
            # Bearish FVG: gap between candle[2] low and candle[0] high
            elif candle_0_high < candle_2_low and candle_0_close < candle_2_low:
                fvg = FairValueGap(
                    top=candle_2_low,
                    bottom=candle_0_high,
                    time=candle_0_time,
                    bias=Bias.BEARISH
                )
                new_fvgs.append(fvg)
                state.fair_value_gaps.insert(0, fvg)
        
        # Limit FVG storage
        if len(state.fair_value_gaps) > state.max_fvgs:
            state.fair_value_gaps = state.fair_value_gaps[:state.max_fvgs]
        
        return new_fvgs
    
    def _update_fvg_mitigation(self, state: SMCState, df: pd.DataFrame):
        """Check and update FVG mitigation status"""
        if df.empty:
            return
        
        current_low = df.iloc[-1]['low']
        current_high = df.iloc[-1]['high']
        
        for fvg in state.fair_value_gaps[:]:
            if not fvg.mitigated:
                if fvg.bias == Bias.BULLISH and current_low < fvg.bottom:
                    fvg.mitigated = True
                elif fvg.bias == Bias.BEARISH and current_high > fvg.top:
                    fvg.mitigated = True
    
    def _detect_equal_highs_lows(self, state: SMCState, df: pd.DataFrame, atr: float):
        """Detect Equal Highs and Equal Lows (liquidity pools)
        
        Equal highs/lows occur when two or more swing points are at nearly
        the same price level, indicating clustered stop losses.
        """
        if df.empty or len(df) < 20 or atr == 0:
            return
        
        threshold = state.eqhl_threshold * atr
        
        # Get recent swing highs from structures
        swing_highs = []
        swing_lows = []
        
        for struct in state.swing_structures[-20:]:
            if struct.bias == Bias.BEARISH:  # Bearish structure marks highs
                swing_highs.append((struct.pivot.price, struct.time))
            else:  # Bullish structure marks lows
                swing_lows.append((struct.pivot.price, struct.time))
        
        # Also use current swing pivots
        if state.swing_high.price > 0:
            swing_highs.append((state.swing_high.price, state.swing_high.time))
        if state.swing_low.price > 0:
            swing_lows.append((state.swing_low.price, state.swing_low.time))
        
        # Detect Equal Highs
        for i, (price1, time1) in enumerate(swing_highs):
            for price2, time2 in swing_highs[i+1:]:
                if abs(price1 - price2) < threshold:
                    # Check if this EQH already exists
                    avg_price = (price1 + price2) / 2
                    already_exists = any(
                        abs(eqh.price - avg_price) < threshold 
                        for eqh in state.equal_highs
                    )
                    if not already_exists:
                        eqh = EqualHighLow(
                            price=avg_price,
                            pivot1_time=time1,
                            pivot2_time=time2,
                            is_high=True,
                            swept=False
                        )
                        state.equal_highs.insert(0, eqh)
        
        # Detect Equal Lows
        for i, (price1, time1) in enumerate(swing_lows):
            for price2, time2 in swing_lows[i+1:]:
                if abs(price1 - price2) < threshold:
                    avg_price = (price1 + price2) / 2
                    already_exists = any(
                        abs(eql.price - avg_price) < threshold 
                        for eql in state.equal_lows
                    )
                    if not already_exists:
                        eql = EqualHighLow(
                            price=avg_price,
                            pivot1_time=time1,
                            pivot2_time=time2,
                            is_high=False,
                            swept=False
                        )
                        state.equal_lows.insert(0, eql)
        
        # Limit storage
        state.equal_highs = state.equal_highs[:50]
        state.equal_lows = state.equal_lows[:50]
    
    def _update_liquidity_sweep(self, state: SMCState, df: pd.DataFrame):
        """Check for liquidity sweeps (price taking out EQH/EQL levels)"""
        if df.empty:
            return
        
        current_high = df.iloc[-1]['high']
        current_low = df.iloc[-1]['low']
        
        # Check EQH sweeps (price goes above EQH)
        for eqh in state.equal_highs:
            if not eqh.swept and current_high > eqh.price:
                eqh.swept = True
        
        # Check EQL sweeps (price goes below EQL)
        for eql in state.equal_lows:
            if not eql.swept and current_low < eql.price:
                eql.swept = True
    
    def _calculate_atr(self, df: pd.DataFrame, period: int = 14) -> float:
        """Calculate Average True Range (ATR)"""
        if df.empty or len(df) < period + 1:
            return 0.0
        
        df = df.copy()
        df['prev_close'] = df['close'].shift(1)
        
        df['tr1'] = df['high'] - df['low']
        df['tr2'] = abs(df['high'] - df['prev_close'])
        df['tr3'] = abs(df['low'] - df['prev_close'])
        df['true_range'] = df[['tr1', 'tr2', 'tr3']].max(axis=1)
        
        atr = df['true_range'].rolling(window=period, min_periods=period).mean()
        current_atr = atr.iloc[-1] if not pd.isna(atr.iloc[-1]) else 0.0
        
        return float(current_atr)
    
    def _calculate_premium_discount_zones(self, state: SMCState) -> Dict:
        """Calculate Premium/Discount zones based on trailing extremes"""
        if state.trailing_top == 0 or state.trailing_bottom == 0:
            return {}
        
        range_size = state.trailing_top - state.trailing_bottom
        if range_size == 0:
            return {}
        
        # Premium zone: top 5% of range
        premium_top = state.trailing_top
        premium_bottom = 0.95 * state.trailing_top + 0.05 * state.trailing_bottom
        
        # Discount zone: bottom 5% of range
        discount_bottom = state.trailing_bottom
        discount_top = 0.95 * state.trailing_bottom + 0.05 * state.trailing_top
        
        # Equilibrium zone: middle region
        equilibrium_top = 0.525 * state.trailing_top + 0.475 * state.trailing_bottom
        equilibrium_bottom = 0.525 * state.trailing_bottom + 0.475 * state.trailing_top
        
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
            'trailing_top': state.trailing_top,
            'trailing_bottom': state.trailing_bottom,
            'trailing_time': state.trailing_time
        }
    
    def _prepare_output_data(self, state: SMCState, df: pd.DataFrame,
                            swing_structure: Dict, internal_structure: Dict,
                            zones: Dict) -> Dict:
        """Prepare output data dictionary"""
        # Prepare order blocks data
        swing_obs = [
            {
                'high': ob.high,
                'low': ob.low,
                'time': ob.time,
                'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                'mitigated': ob.mitigated
            }
            for ob in state.swing_order_blocks[:20]  # Last 20
        ]
        
        internal_obs = [
            {
                'high': ob.high,
                'low': ob.low,
                'time': ob.time,
                'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                'mitigated': ob.mitigated
            }
            for ob in state.internal_order_blocks[:20]  # Last 20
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
            for fvg in state.fair_value_gaps[:50]  # Last 50
        ]
        
        # Prepare EQH/EQL data
        equal_highs = [
            {
                'price': eqh.price,
                'pivot1_time': eqh.pivot1_time,
                'pivot2_time': eqh.pivot2_time,
                'swept': eqh.swept
            }
            for eqh in state.equal_highs[:20]
        ]
        
        equal_lows = [
            {
                'price': eql.price,
                'pivot1_time': eql.pivot1_time,
                'pivot2_time': eql.pivot2_time,
                'swept': eql.swept
            }
            for eql in state.equal_lows[:20]
        ]
        
        return {
            'data': df,
            'swing_structure': swing_structure,
            'internal_structure': internal_structure,
            'swing_order_blocks': swing_obs,
            'internal_order_blocks': internal_obs,
            'fair_value_gaps': fvgs,
            'equal_highs': equal_highs,
            'equal_lows': equal_lows,
            'premium_discount_zones': zones,
            'atr': self._calculate_atr(df, period=14),
            'current_price': df.iloc[-1]['close'] if (hasattr(df, 'empty') and not df.empty) else None,
            'timestamp': datetime.now()
        }

