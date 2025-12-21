"""Smart Money Automation - Risk Calculation"""
from typing import Dict, Tuple, Optional
import logging

logger = logging.getLogger(__name__)

class RiskCalculator:
    """Calculates risk parameters (SL/TP) for Smart Money trades"""
    
    def __init__(self, smart_money_service):
        self.smart_money_service = smart_money_service
        self.day_trading_enabled = False
        self.atr_period = 14
        self.sl_atr_multiplier = 1.5
        self.tp_atr_multiplier = 3.0
        
    def calculate_day_trade_sl_tp(self, action: str, entry_price: float,
                                  smart_money_data: Dict) -> Tuple[float, float]:
        """Calculate stop loss and take profit using ATR for day trading
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Smart Money calculated data
            
        Returns:
            Tuple of (stop_loss_price, take_profit_price)
        """
        # Get ATR from smart_money_service
        df = smart_money_data.get('data')
        if df is None or (hasattr(df, 'empty') and df.empty):
            # Fallback: use default percentages
            if action == "BUY":
                return entry_price * 0.995, entry_price * 1.015  # 0.5% SL, 1.5% TP
            else:
                return entry_price * 1.005, entry_price * 0.985
        
        # Calculate ATR
        atr = self.smart_money_service.calculate_atr(df, period=self.atr_period)
        
        if atr <= 0:
            # Fallback if ATR calculation fails
            if action == "BUY":
                return entry_price * 0.995, entry_price * 1.015
            else:
                return entry_price * 1.005, entry_price * 0.985
        
        # Calculate SL and TP based on ATR multipliers
        if action == "BUY":
            stop_loss = entry_price - (atr * self.sl_atr_multiplier)
            take_profit = entry_price + (atr * self.tp_atr_multiplier)
        else:  # SELL
            stop_loss = entry_price + (atr * self.sl_atr_multiplier)
            take_profit = entry_price - (atr * self.tp_atr_multiplier)
        
        return stop_loss, take_profit
    
    def calculate_advanced_stop_loss(self, action: str, entry_price: float,
                                    smart_money_data: Dict) -> Tuple[float, str]:
        """Calculate stop loss using combined Smart Money elements
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Smart Money calculated data
            
        Returns:
            Tuple of (stop_loss_price, stop_loss_method)
        """
        # If day trading mode is enabled, calculate ATR-based SL
        atr_sl = None
        if self.day_trading_enabled:
            atr_sl, _ = self.calculate_day_trade_sl_tp(action, entry_price, smart_money_data)
        
        candidates = []
        buffer_pct = 0.001  # 0.1% buffer for safety
        
        swing_structure = smart_money_data.get('swing_structure', {})
        pivot_low = swing_structure.get('pivot_low', {})
        pivot_high = swing_structure.get('pivot_high', {})
        
        # Candidate 1: Structure Pivot
        if action == "BUY":
            if pivot_low.get('price', 0) > 0:
                sl_price = pivot_low['price'] * (1 - buffer_pct)
                candidates.append((sl_price, 'structure'))
        else:  # SELL
            if pivot_high.get('price', 0) > 0:
                sl_price = pivot_high['price'] * (1 + buffer_pct)
                candidates.append((sl_price, 'structure'))
        
        # Candidate 2: Order Block Edge
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        relevant_obs = [ob for ob in swing_obs[:5] 
                       if ob.get('bias') == ('BULLISH' if action == "BUY" else 'BEARISH')
                       and not ob.get('mitigated', False)]
        
        for ob in relevant_obs:
            if action == "BUY":
                sl_price = ob.get('low', 0) * (1 - buffer_pct)
                if sl_price > 0 and sl_price < entry_price:
                    candidates.append((sl_price, 'order_block'))
            else:  # SELL
                sl_price = ob.get('high', 0) * (1 + buffer_pct)
                if sl_price > 0 and sl_price > entry_price:
                    candidates.append((sl_price, 'order_block'))
        
        # Candidate 3: Fair Value Gap Edge
        fvgs = smart_money_data.get('fair_value_gaps', [])
        relevant_fvgs = [fvg for fvg in fvgs[:10]
                        if fvg.get('bias') == ('BULLISH' if action == "BUY" else 'BEARISH')
                        and not fvg.get('mitigated', False)]
        
        for fvg in relevant_fvgs:
            if action == "BUY":
                sl_price = fvg.get('bottom', 0) * (1 - buffer_pct)
                if sl_price > 0 and sl_price < entry_price:
                    candidates.append((sl_price, 'fvg'))
            else:  # SELL
                sl_price = fvg.get('top', 0) * (1 + buffer_pct)
                if sl_price > 0 and sl_price > entry_price:
                    candidates.append((sl_price, 'fvg'))
        
        if not candidates:
            # Fallback: use default based on entry price
            if action == "BUY":
                sl_price = entry_price * 0.99  # 1% below
                return sl_price, "default"
            else:
                sl_price = entry_price * 1.01  # 1% above
                return sl_price, "default"
        
        # Return most conservative (furthest from entry)
        if action == "BUY":
            # For BUY, most conservative = lowest value (furthest below entry)
            sl_price, method = min(candidates, key=lambda x: x[0])
        else:
            # For SELL, most conservative = highest value (furthest above entry)
            sl_price, method = max(candidates, key=lambda x: x[0])
        
        # Determine if combined method
        methods_used = set(m[1] for m in candidates if abs(m[0] - sl_price) / entry_price < 0.001)
        if len(methods_used) > 1:
            method = "combined"
        
        # If day trading mode is enabled, compare with ATR-based SL
        # Use the tighter (more conservative) stop for day trading
        if self.day_trading_enabled and atr_sl is not None:
            if action == "BUY":
                # For BUY, tighter stop = higher value (closer to entry)
                if atr_sl > sl_price:
                    return atr_sl, "atr"
            else:  # SELL
                # For SELL, tighter stop = lower value (closer to entry)
                if atr_sl < sl_price:
                    return atr_sl, "atr"
        
        return sl_price, method

    def calculate_take_profit(self, action: str, entry_price: float,
                              smart_money_data: Dict, stop_loss: float) -> float:
        """Calculate take profit level"""
        # Risk:Reward ratio (default 1:2)
        risk = abs(entry_price - stop_loss)
        reward = risk * 2
        
        # Check for order blocks or zones as TP targets
        zones = smart_money_data.get('premium_discount_zones', {})
        
        if action == "BUY":
            # Target premium zone or next order block
            premium = zones.get('premium', {})
            if premium.get('bottom', 0) > entry_price:
                # Use premium zone as target
                take_profit = premium.get('bottom', entry_price + reward)
            else:
                # Use risk:reward
                take_profit = entry_price + reward
            
            # Check for bearish order blocks as resistance
            swing_obs = smart_money_data.get('swing_order_blocks', [])
            for ob in swing_obs[:5]:
                if (ob.get('bias') == 'BEARISH' and 
                    ob.get('low', 0) > entry_price and
                    ob.get('low', 0) < entry_price + reward * 1.5):
                    take_profit = ob.get('low', take_profit)
                    break
        
        else:  # SELL
            # Target discount zone or next order block
            discount = zones.get('discount', {})
            if discount.get('top', 0) < entry_price and discount.get('top', 0) > 0:
                take_profit = discount.get('top', entry_price - reward)
            else:
                take_profit = entry_price - reward
            
            # Check for bullish order blocks as support
            swing_obs = smart_money_data.get('swing_order_blocks', [])
            for ob in swing_obs[:5]:
                if (ob.get('bias') == 'BULLISH' and 
                    ob.get('high', 0) < entry_price and
                    ob.get('high', 0) > entry_price - reward * 1.5):
                    take_profit = ob.get('high', take_profit)
                    break
        
        return take_profit
