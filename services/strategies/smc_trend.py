import logging
from typing import Dict, Optional, List
from datetime import datetime
from services.strategies.base import Strategy, Signal
from services.smart_money_automation.models_smc import Bias
from services.smart_money_automation.risk import RiskCalculator

logger = logging.getLogger(__name__)

class SMCTrendFollowingStrategy(Strategy):
    """
    LuxAlgo SMC Flow Strategy (Stateless Implementation)
    
    A strict rule-based implementation of Smart Money Concepts.
    
    Flow:
    1. Identify Swing Trend (Bullish/Bearish).
    2. Wait for Price to be in Premium (for Short) or Discount (for Long).
    3. Confluence: Price must have touched an unmitigated Swing Order Block or Swing FVG.
    4. Trigger: The LATEST internal structure must be a CHoCH in the trend direction.
    """
    
    def __init__(self, risk_reward_ratio: float = 2.5, sl_buffer_atr: float = 0.5):
        self.risk_reward_ratio = risk_reward_ratio
        self.sl_buffer_atr = sl_buffer_atr
        self.name = "SMC Trend Following (LuxAlgo)"
        self.risk_calculator = RiskCalculator(None)

    def get_name(self) -> str:
        return self.name

    def on_bar(self, current_candle: Dict, context: Dict) -> Optional[Signal]:
        sm_data = context.get('smart_money_data', {})
        if not sm_data:
            return None

        # Data extraction
        swing_structure = sm_data.get('swing_structure', {})
        internal_structure = sm_data.get('internal_structure', {})
        trend_str = swing_structure.get('trend', 'NEUTRAL')
        zones = sm_data.get('premium_discount_zones', {})
        
        current_close = current_candle['close']
        current_low = current_candle['low']
        current_high = current_candle['high']
        current_time = current_candle['time']
        
        # Ensure symbol is present
        if 'symbol' not in sm_data:
            sm_data['symbol'] = context.get('symbol', 'Unknown')

        # 1. Check Swing Trend
        if trend_str not in ('BULLISH', 'BEARISH'):
            return None

        # 2. Check Zone
        if trend_str == 'BULLISH':
            discount_top = zones.get('discount', {}).get('top')
            if not discount_top or current_close >= discount_top:
                return None
        else: # BEARISH
            premium_bottom = zones.get('premium', {}).get('bottom')
            if not premium_bottom or current_close <= premium_bottom:
                return None

        # 3. Check POI Confluence (Did we touch a POI?)
        # We check if the current candle or recent history touched a POI
        poi = self._check_poi_intersection(current_low, current_high, sm_data, trend_str)
        if not poi:
            return None

        # 4. Check Trigger (Internal CHoCH)
        # LuxAlgo: Trigger is the latest internal structure being a CHoCH in the right direction
        latest_structure = internal_structure.get('new_structure')
        if not latest_structure:
            return None

        struct_type = latest_structure.get('type')
        struct_bias = latest_structure.get('bias')
        
        valid_trigger = False
        if trend_str == 'BULLISH':
            if struct_bias == 'BULLISH' and struct_type == 'CHoCH':
                valid_trigger = True
        elif trend_str == 'BEARISH':
            if struct_bias == 'BEARISH' and struct_type == 'CHoCH':
                valid_trigger = True
        
        if not valid_trigger:
            return None

        # FIRE SIGNAL
        action = 'BUY' if trend_str == 'BULLISH' else 'SELL'
        entry_price = current_close
        
        # Calculate Risk
        sl_price, _ = self.risk_calculator.calculate_advanced_stop_loss(action, entry_price, sm_data)
        tp_price = self.risk_calculator.calculate_take_profit(action, entry_price, sm_data, sl_price)
        
        if sl_price <= 0 or tp_price <= 0:
            return None

        return Signal(
            symbol=context.get('symbol', 'Unknown'),
            timeframe=context.get('timeframe', 0),
            time=current_time,
            action=action,
            signal_type='ENTRY',
            price=entry_price,
            stop_loss=sl_price,
            take_profit=tp_price,
            reason=f"LuxAlgo SMC: {poi['desc']} -> Internal CHoCH"
        )

    def _check_poi_intersection(self, low: float, high: float, sm_data: Dict, bias: str) -> Optional[Dict]:
        """Check if price intersects a relevant Swing POI"""
        
        # Check Order Blocks
        obs = sm_data.get('swing_order_blocks', [])
        for ob in obs:
            if ob['bias'] == bias and not ob.get('mitigated', False):
                # Intersection logic
                if bias == 'BULLISH':
                    if low <= ob['high'] and high >= ob['low']:
                        return {'desc': f"Bullish Swing OB {ob['high']}", 'invalid_level': ob['low']}
                else:
                    if high >= ob['low'] and low <= ob['high']:
                        return {'desc': f"Bearish Swing OB {ob['low']}", 'invalid_level': ob['high']}
        
        # Check FVGs
        fvgs = sm_data.get('fair_value_gaps', [])
        for fvg in fvgs:
            if fvg['bias'] == bias and not fvg.get('mitigated', False):
                if bias == 'BULLISH':
                    if low <= fvg['top'] and high >= fvg['bottom']:
                        return {'desc': f"Bullish Swing FVG {fvg['top']}", 'invalid_level': fvg['bottom']}
                else:
                    if high >= fvg['bottom'] and low <= fvg['top']:
                        return {'desc': f"Bearish Swing FVG {fvg['bottom']}", 'invalid_level': fvg['top']}
        
        return None
