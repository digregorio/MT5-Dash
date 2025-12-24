"""Smart Money Concepts - Standard Trading Strategy"""
import logging
from typing import Dict, Optional, List
from datetime import datetime

from .state import SMCState
from .models import TradingSignal
from .risk import RiskCalculator
from .models_smc import Bias

logger = logging.getLogger(__name__)


class StandardSMCStrategy:
    """Standard Smart Money Concepts trading strategy based on LuxAlgo logic
    
    This strategy implements rule-based entry/exit logic using SMCState,
    making it suitable for backtesting and live trading.
    
    Entry Logic:
    1. Trend Bias: Swing trend must be BULLISH (for longs) or BEARISH (for shorts)
    2. Zone Confluence: Price in Discount (longs) or Premium (shorts)
    3. POI Touch: Price touches unmitigated Order Block or FVG
    4. Trigger: Latest internal structure is CHoCH in trend direction
    
    Exit Logic:
    - Take Profit: Opposing liquidity (EQH/EQL) or fixed RR ratio
    - Stop Loss: Structure-based (swing pivot) or OB/FVG invalidation
    """
    
    def __init__(self, risk_calculator: RiskCalculator = None, 
                 min_confluence_score: int = 60,
                 risk_reward_ratio: float = 2.5):
        """Initialize StandardSMCStrategy
        
        Args:
            risk_calculator: RiskCalculator instance for SL/TP calculation
            min_confluence_score: Minimum confluence score to generate signal
            risk_reward_ratio: Default risk:reward ratio for TP calculation
        """
        self.risk_calculator = risk_calculator
        self.min_confluence_score = min_confluence_score
        self.risk_reward_ratio = risk_reward_ratio
    
    def check_entry(self, state: SMCState, current_price: float, 
                   current_time: datetime, symbol: str, timeframe: int,
                   df=None) -> Optional[TradingSignal]:
        """Check for entry signal based on SMCState
        
        Args:
            state: Current SMCState
            current_price: Current price (close)
            current_time: Current bar time
            symbol: Symbol name
            timeframe: Timeframe
            df: Optional DataFrame for additional context
            
        Returns:
            TradingSignal if conditions met, None otherwise
        """
        # 1. Check Swing Trend
        if state.swing_trend == Bias.NEUTRAL:
            return None
        
        # Determine action based on trend
        action = "BUY" if state.swing_trend == Bias.BULLISH else "SELL"
        
        # 2. Check Zone Confluence
        zones = self._get_zones(state)
        if not zones:
            return None
        
        in_zone = False
        if action == "BUY":
            discount = zones.get('discount', {})
            discount_bottom = discount.get('bottom', 0)
            discount_top = discount.get('top', 0)
            if discount_bottom > 0 and discount_bottom <= current_price <= discount_top:
                in_zone = True
        else:  # SELL
            premium = zones.get('premium', {})
            premium_bottom = premium.get('bottom', 0)
            premium_top = premium.get('top', 0)
            if premium_bottom > 0 and premium_bottom <= current_price <= premium_top:
                in_zone = True
        
        if not in_zone:
            return None
        
        # 3. Check POI Touch (Order Block or FVG)
        poi_info = self._check_poi_touch(state, current_price, action)
        if not poi_info:
            return None
        
        # 4. Check Trigger (Internal CHoCH)
        trigger_valid = self._check_internal_choch(state, action)
        if not trigger_valid:
            return None
        
        # All conditions met - generate signal
        return self._create_signal(
            state=state,
            symbol=symbol,
            timeframe=timeframe,
            action=action,
            entry_price=current_price,
            current_time=current_time,
            poi_info=poi_info,
            df=df
        )
    
    def check_exit(self, trade: TradingSignal, state: SMCState, 
                  current_price: float, current_time: datetime) -> Optional[str]:
        """Check for exit conditions
        
        Args:
            trade: Current trade
            state: Current SMCState
            current_price: Current price
            current_time: Current bar time
            
        Returns:
            Exit reason if exit triggered, None otherwise
        """
        # Check stop loss
        if trade.action == "BUY":
            if current_price <= trade.stop_loss:
                return "SL"
        else:  # SELL
            if current_price >= trade.stop_loss:
                return "SL"
        
        # Check take profit
        if trade.action == "BUY":
            if current_price >= trade.take_profit:
                return "TP"
        else:  # SELL
            if current_price <= trade.take_profit:
                return "TP"
        
        # Check structure invalidation
        if self._check_structure_invalidation(trade, state):
            return "STRUCTURE_INVALID"
        
        return None
    
    def _get_zones(self, state: SMCState) -> Dict:
        """Get premium/discount zones from state"""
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
            }
        }
    
    def _get_val(self, item, key):
        """Helper to get value from dict or object"""
        if isinstance(item, dict):
            return item.get(key)
        return getattr(item, key, None)

    def _get_bias_name(self, item):
        """Helper to get bias name from dict or object"""
        bias = self._get_val(item, 'bias')
        if hasattr(bias, 'name'):
            return bias.name
        return str(bias)

    def _check_poi_touch(self, state: SMCState, current_price: float, 
                        action: str) -> Optional[Dict]:
        """Check if price touches a Point of Interest (OB or FVG)
        
        Returns:
            Dict with POI info if touched, None otherwise
        """
        bias = Bias.BULLISH if action == "BUY" else Bias.BEARISH
        
        # Check swing order blocks first (higher priority)
        for ob in state.swing_order_blocks[:10]:  # Check most recent 10
            ob_bias = self._get_bias_name(ob)
            ob_mitigated = self._get_val(ob, 'mitigated')
            ob_low = self._get_val(ob, 'low')
            ob_high = self._get_val(ob, 'high')
            
            if ob_bias == bias.name and not ob_mitigated:
                if ob_low is not None and ob_high is not None and ob_low <= current_price <= ob_high:
                    return {
                        'type': 'order_block',
                        'level': ob_low if action == "BUY" else ob_high,
                        'description': f"{'Bullish' if action == 'BUY' else 'Bearish'} Swing OB"
                    }
        
        # Check swing FVGs
        for fvg in state.fair_value_gaps[:15]:  # Check most recent 15
            fvg_bias = self._get_bias_name(fvg)
            fvg_mitigated = self._get_val(fvg, 'mitigated')
            fvg_bottom = self._get_val(fvg, 'bottom')
            fvg_top = self._get_val(fvg, 'top')
            
            if fvg_bias == bias.name and not fvg_mitigated:
                if fvg_bottom is not None and fvg_top is not None and fvg_bottom <= current_price <= fvg_top:
                    return {
                        'type': 'fvg',
                        'level': fvg_bottom if action == "BUY" else fvg_top,
                        'description': f"{'Bullish' if action == 'BUY' else 'Bearish'} Swing FVG"
                    }
        
        return None
    
    def _check_internal_choch(self, state: SMCState, action: str) -> bool:
        """Check if latest internal structure is BOS or CHoCH in trend direction
        
        Both BOS (trend continuation) and CHoCH (trend reversal) are valid
        structure breaks per LuxAlgo indicator design.
        """
        if not state.internal_structures:
            return False
        
        latest_structure = state.internal_structures[-1]
        
        # Accept both BOS and CHoCH as valid structure triggers
        if latest_structure.type not in ["CHoCH", "BOS"]:
            return False
        
        # Must match trend direction
        if action == "BUY":
            return latest_structure.bias == Bias.BULLISH
        else:  # SELL
            return latest_structure.bias == Bias.BEARISH
    
    def _check_structure_invalidation(self, trade: TradingSignal, 
                                     state: SMCState) -> bool:
        """Check if trade is invalidated by structure break"""
        if trade.action == "BUY":
            # Buy invalidated if price breaks below swing low
            sl_price = self._get_val(state.swing_low, 'price')
            if sl_price and sl_price > 0 and sl_price < trade.entry_price:
                # Check if this low was crossed after entry
                return True
        else:  # SELL
            # Sell invalidated if price breaks above swing high
            sh_price = self._get_val(state.swing_high, 'price')
            if sh_price and sh_price > 0 and sh_price > trade.entry_price:
                # Check if this high was crossed after entry
                return True
        
        return False
    
    def _create_signal(self, state: SMCState, symbol: str, timeframe: int,
                      action: str, entry_price: float, current_time: datetime,
                      poi_info: Dict, df=None) -> TradingSignal:
        """Create trading signal with SL/TP"""
        
        # Prepare smart_money_data dict for risk calculator
        swing_trend_name = state.swing_trend.name if hasattr(state.swing_trend, 'name') else str(state.swing_trend)
        
        smart_money_data = {
            'symbol': symbol,
            'swing_structure': {
                'trend': swing_trend_name,
                'structures': [
                    {
                        'type': self._get_val(s, 'type'),
                        'price': self._get_val(self._get_val(s, 'pivot'), 'price'),
                        'bias': self._get_bias_name(s)
                    }
                    for s in state.swing_structures[-5:]
                ]
            },
            'swing_order_blocks': [
                {
                    'high': self._get_val(ob, 'high'),
                    'low': self._get_val(ob, 'low'),
                    'bias': self._get_bias_name(ob),
                    'mitigated': self._get_val(ob, 'mitigated')
                }
                for ob in state.swing_order_blocks[:10]
            ],
            'fair_value_gaps': [
                {
                    'top': self._get_val(fvg, 'top'),
                    'bottom': self._get_val(fvg, 'bottom'),
                    'bias': self._get_bias_name(fvg),
                    'mitigated': self._get_val(fvg, 'mitigated')
                }
                for fvg in state.fair_value_gaps[:15]
            ],
            'premium_discount_zones': self._get_zones(state),
            'data': df
        }
        
        # Calculate stop loss
        if self.risk_calculator:
            stop_loss, sl_method = self.risk_calculator.calculate_advanced_stop_loss(
                action, entry_price, smart_money_data
            )
        else:
            # Fallback: use structure-based SL
            if action == "BUY":
                stop_loss = state.swing_low.price * 0.999 if state.swing_low.price > 0 else entry_price * 0.995
            else:
                stop_loss = state.swing_high.price * 1.001 if state.swing_high.price > 0 else entry_price * 1.005
            sl_method = "structure"
        
        # Calculate take profit
        if self.risk_calculator:
            take_profit = self.risk_calculator.calculate_take_profit(
                action, entry_price, smart_money_data, stop_loss
            )
        else:
            # Fallback: use RR ratio
            risk = abs(entry_price - stop_loss)
            reward = risk * self.risk_reward_ratio
            if action == "BUY":
                take_profit = entry_price + reward
            else:
                take_profit = entry_price - reward
        
        # Calculate confluence score
        confluences = [
            f"{state.swing_trend.name} Swing Trend",
            poi_info['description'],
            "Internal CHoCH Trigger"
        ]
        confluence_score = self._calculate_confluence_score(confluences)
        
        # Generate reasoning
        reasoning = self._generate_reasoning(action, confluences, state)
        
        # Timeframe label
        timeframe_map = {
            5: "M5",
            15: "M15",
            60: "H1",
            240: "H4"
        }
        tf_label = timeframe_map.get(timeframe, str(timeframe))
        
        return TradingSignal(
            symbol=symbol,
            action=action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            timeframe=tf_label,
            confluences=confluences,
            confluence_score=confluence_score,
            timestamp=current_time,
            reasoning=reasoning,
            entry_price_smart=entry_price,
            stop_loss_advanced=stop_loss,
            take_profit_advanced=take_profit,
            volume=0.01,  # Default volume
            entry_method=poi_info['type'],
            stop_loss_method=sl_method,
            alerted=False
        )
    
    def _calculate_confluence_score(self, confluences: List[str]) -> int:
        """Calculate confluence score (0-100)"""
        base_score = 70  # Base score for meeting all conditions
        
        # Add bonus for multiple confluences
        bonus = min(20, len(confluences) * 5)
        
        return min(100, base_score + bonus)
    
    def _generate_reasoning(self, action: str, confluences: List[str],
                           state: SMCState) -> str:
        """Generate human-readable reasoning"""
        reasoning_parts = [f"{action} signal generated based on:"]
        
        for confluence in confluences:
            reasoning_parts.append(f"- {confluence}")
        
        trend_name = state.swing_trend.name if hasattr(state.swing_trend, 'name') else str(state.swing_trend)
        reasoning_parts.append(f"\nCurrent market structure: {trend_name}")
        
        return "\n".join(reasoning_parts)

