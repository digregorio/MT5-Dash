import logging
from typing import Dict, Optional
from datetime import datetime
from services.strategies.base import Strategy, Signal
from services.smart_money_service import Bias

logger = logging.getLogger(__name__)

class SMCTrendFollowingStrategy(Strategy):
    """
    SMC Trend Following Strategy: "The Discounted Reversal"
    
    Rules:
    LONG:
    1. Swing Trend is BULLISH
    2. Price is in DISCOUNT Zone (< 50% of range)
    3. Price touches Bullish Order Block OR Bullish FVG
    
    SHORT:
    1. Swing Trend is BEARISH
    2. Price is in PREMIUM Zone (> 50% of range)
    3. Price touches Bearish Order Block OR Bearish FVG
    """
    
    def __init__(self, risk_reward_ratio: float = 2.0, sl_buffer_atr: float = 0.5):
        self.risk_reward_ratio = risk_reward_ratio
        self.sl_buffer_atr = sl_buffer_atr
        self.name = "SMC Trend Following"

    def get_name(self) -> str:
        return self.name

    def on_bar(self, current_candle: Dict, context: Dict) -> Optional[Signal]:
        """
        Evaluate entry conditions based on SMC logic.
        
        Context expected to contain:
        - 'smart_money_data': Output from SmartMoneyService.get_all_data or updated state
        - 'atr': Current ATR value
        """
        sm_data = context.get('smart_money_data', {})
        if not sm_data:
            return None

        # Extract key SMC elements
        swing_structure = sm_data.get('swing_structure', {})
        trend_str = swing_structure.get('trend', 'NEUTRAL')
        zones = sm_data.get('premium_discount_zones', {})
        
        # Determine Trend Bias
        is_bullish = trend_str == 'BULLISH'
        is_bearish = trend_str == 'BEARISH'
        
        if not (is_bullish or is_bearish):
            return None
            
        current_close = current_candle['close']
        current_low = current_candle['low']
        current_high = current_candle['high']
        current_time = current_candle['time']
        
        atr = context.get('atr', 0.0)
        if atr == 0:
            atr = (current_high - current_low) # Fallback if no ATR
            
        signal = None

        # --- LONG LOGIC ---
        if is_bullish:
            # 1. Location Filter: Discount Zone
            discount_top = zones.get('discount', {}).get('top')
            if discount_top and current_close < discount_top:
                
                # 2. Confluence: Order Block or FVG
                triggers = []
                
                # Check Bullish OBs
                obs = sm_data.get('swing_order_blocks', []) + sm_data.get('internal_order_blocks', [])
                for ob in obs:
                    if ob['bias'] == 'BULLISH' and not ob['mitigated']:
                        # Check touch
                        if current_low <= ob['high'] and current_high >= ob['low']:
                            triggers.append(f"Bullish OB at {ob['high']}")
                            # Found a valid trigger
                            break
                            
                # Check Bullish FVGs (if no OB found yet, or to add weight)
                if not triggers:
                    fvgs = sm_data.get('fair_value_gaps', [])
                    for fvg in fvgs:
                        if fvg['bias'] == 'BULLISH' and not fvg['mitigated']:
                            if current_low <= fvg['top'] and current_high >= fvg['bottom']:
                                triggers.append(f"Bullish FVG at {fvg['top']}")
                                break
                
                if triggers:
                    # Valid Long Setup
                    sl_price = self._calculate_sl_long(current_low, atr, sm_data)
                    risk_dist = current_close - sl_price
                    if risk_dist > 0:
                        tp_price = current_close + (risk_dist * self.risk_reward_ratio)
                        
                        signal = Signal(
                            symbol=context.get('symbol', 'Unknown'),
                            timeframe=context.get('timeframe', 0),
                            time=current_time,
                            action='BUY',
                            signal_type='ENTRY',
                            price=current_close,
                            stop_loss=sl_price,
                            take_profit=tp_price,
                            reason=f"Trend Bullish + Discount + {triggers[0]}"
                        )

        # --- SHORT LOGIC ---
        elif is_bearish:
            # 1. Location Filter: Premium Zone
            premium_bottom = zones.get('premium', {}).get('bottom')
            if premium_bottom and current_close > premium_bottom:
                
                # 2. Confluence
                triggers = []
                
                # Check Bearish OBs
                obs = sm_data.get('swing_order_blocks', []) + sm_data.get('internal_order_blocks', [])
                for ob in obs:
                    if ob['bias'] == 'BEARISH' and not ob['mitigated']:
                        if current_high >= ob['low'] and current_low <= ob['high']:
                            triggers.append(f"Bearish OB at {ob['low']}")
                            break
                            
                # Check Bearish FVGs
                if not triggers:
                    fvgs = sm_data.get('fair_value_gaps', [])
                    for fvg in fvgs:
                        if fvg['bias'] == 'BEARISH' and not fvg['mitigated']:
                            if current_high >= fvg['bottom'] and current_low <= fvg['top']:
                                triggers.append(f"Bearish FVG at {fvg['bottom']}")
                                break
                                
                if triggers:
                    # Valid Short Setup
                    sl_price = self._calculate_sl_short(current_high, atr, sm_data)
                    risk_dist = sl_price - current_close
                    if risk_dist > 0:
                        tp_price = current_close - (risk_dist * self.risk_reward_ratio)
                        
                        signal = Signal(
                            symbol=context.get('symbol', 'Unknown'),
                            timeframe=context.get('timeframe', 0),
                            time=current_time,
                            action='SELL',
                            signal_type='ENTRY',
                            price=current_close,
                            stop_loss=sl_price,
                            take_profit=tp_price,
                            reason=f"Trend Bearish + Premium + {triggers[0]}"
                        )

        return signal

    def _calculate_sl_long(self, current_low: float, atr: float, sm_data: Dict) -> float:
        """Calculate Stop Loss for Long: Below Swing Low or local Low"""
        # Option 1: Below recent Swing Low (Safer)
        swing_low = sm_data.get('premium_discount_zones', {}).get('trailing_bottom')
        
        sl_candidate = current_low - (atr * self.sl_buffer_atr) # Default: just below candle
        
        if swing_low and swing_low < current_low:
             # If swing low is close enough, use it + buffer for structural stop
             if (current_low - swing_low) < (atr * 5): # Verify it's not absurdly far
                 sl_candidate = swing_low - (atr * 0.2)
        
        return sl_candidate

    def _calculate_sl_short(self, current_high: float, atr: float, sm_data: Dict) -> float:
        """Calculate Stop Loss for Short: Above Swing High or local High"""
        swing_high = sm_data.get('premium_discount_zones', {}).get('trailing_top')
        
        sl_candidate = current_high + (atr * self.sl_buffer_atr)
        
        if swing_high and swing_high > current_high:
            if (swing_high - current_high) < (atr * 5):
                sl_candidate = swing_high + (atr * 0.2)
                
        return sl_candidate
