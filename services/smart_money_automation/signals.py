"""Smart Money Automation - Signal Generation"""
from typing import Dict, List, Optional, Tuple, Any
from datetime import datetime
from .models import TradingSignal
from .risk import RiskCalculator

class SignalGenerator:
    """Generates trading signals based on Smart Money Concepts"""
    
    def __init__(self, smart_money_service, risk_calculator: RiskCalculator):
        self.smart_money_service = smart_money_service
        self.risk_calculator = risk_calculator
        self.default_volume = 0.01

    def generate_signal(self, symbol: str, timeframe: int, 
                       smart_money_data: Dict) -> Optional[TradingSignal]:
        """Generate trading signal based on Smart Money data"""
        if not smart_money_data:
            return None
        
        df = smart_money_data.get('data')
        if df is None or (hasattr(df, 'empty') and df.empty):
            return None
        
        current_price = df.iloc[-1]['close']
        
        # Evaluate entry conditions
        entry_conditions = self._evaluate_entry_conditions(smart_money_data, current_price)
        
        if not entry_conditions['valid']:
            return None
        
        # Get volume 
        volume = self.default_volume
        
        # Get base score from entry conditions if available
        base_score = entry_conditions.get('score', 0)
        
        # Generate signal
        signal = self._create_signal(
            symbol=symbol,
            timeframe=timeframe,
            action=entry_conditions['action'],
            current_price=current_price,
            smart_money_data=smart_money_data,
            confluences=entry_conditions['confluences'],
            volume=volume,
            base_score=base_score
        )
        
        return signal

    def _evaluate_entry_conditions(self, smart_money_data: Dict, 
                                   current_price: float) -> Dict:
        """Evaluate entry conditions using priority-based scoring system"""
        confluences = []
        action = None
        valid = False
        score = 0
        
        swing_structure = smart_money_data.get('swing_structure', {})
        internal_structure = smart_money_data.get('internal_structure', {})
        
        swing_trend = swing_structure.get('trend', 'NEUTRAL')
        swing_structures = swing_structure.get('structures', [])
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        fvgs = smart_money_data.get('fair_value_gaps', [])
        zones = smart_money_data.get('premium_discount_zones', {})
        
        def is_recent_structure(struct, max_age_candles=50):
            if not struct:
                return False
            struct_time = struct.get('time')
            if not struct_time:
                return True
            if isinstance(struct_time, str):
                try:
                    struct_time = datetime.fromisoformat(struct_time.replace('Z', '+00:00'))
                except:
                    return True
            return True
        
        # PRIORITY 1: Order Block Touch (Score: 80-90)
        for idx, ob in enumerate(swing_obs[:10]):
            ob_bias = ob.get('bias', '').upper()
            ob_high = ob.get('high', 0)
            ob_low = ob.get('low', 0)
            
            if ob.get('mitigated', False):
                continue
            
            freshness_bonus = max(0, (10 - idx) * 2)
            
            if ob_low <= current_price <= ob_high:
                ob_score = 85 + min(freshness_bonus, 5)
                if ob_bias == 'BULLISH':
                    score = max(score, ob_score)
                    action = "BUY"
                    valid = True
                    confluences.append('Bullish OB Touch')
                elif ob_bias == 'BEARISH':
                    score = max(score, ob_score)
                    action = "SELL"
                    valid = True
                    confluences.append('Bearish OB Touch')
                break
            else:
                ob_range = ob_high - ob_low
                proximity_threshold = ob_range * 0.005
                distance_to_low = abs(current_price - ob_low)
                distance_to_high = abs(current_price - ob_high)
                min_distance = min(distance_to_low, distance_to_high)
                
                if min_distance <= proximity_threshold and ob_range > 0:
                    ob_score = 80 + min(freshness_bonus, 5)
                    if ob_bias == 'BULLISH' and current_price < ob_high:
                        score = max(score, ob_score)
                        action = "BUY"
                        valid = True
                        confluences.append('Bullish OB Touch')
                        break
                    elif ob_bias == 'BEARISH' and current_price > ob_low:
                        score = max(score, ob_score)
                        action = "SELL"
                        valid = True
                        confluences.append('Bearish OB Touch')
                        break
        
        # PRIORITY 2: Structure Break ChoCH/BOS (Score: 70-80)
        if swing_structures:
            last_struct = swing_structures[-1] if swing_structures else None
            if last_struct and is_recent_structure(last_struct):
                struct_type = last_struct.get('type', '')
                struct_bias = last_struct.get('bias', '').upper()
                
                if struct_type in ['BOS', 'CHoCH']:
                    if struct_bias == 'BULLISH' and swing_trend == 'BULLISH':
                        if not valid or action != "BUY":
                            score = max(score, 75)
                            action = "BUY"
                            valid = True
                        confluences.append('Bullish BOS/CHoCH')
                    elif struct_bias == 'BEARISH' and swing_trend == 'BEARISH':
                        if not valid or action != "SELL":
                            score = max(score, 75)
                            action = "SELL"
                            valid = True
                        confluences.append('Bearish BOS/CHoCH')
        
        # PRIORITY 3: Premium/Discount Zone + Structure Alignment (Score: 60-70)
        discount = zones.get('discount', {})
        premium = zones.get('premium', {})
        discount_bottom = discount.get('bottom', 0)
        discount_top = discount.get('top', 0)
        premium_bottom = premium.get('bottom', 0)
        premium_top = premium.get('top', 0)
        
        if discount_bottom > 0 and discount_bottom <= current_price <= discount_top:
            if swing_trend == 'BULLISH':
                if not valid or action != "BUY":
                    score = max(score, 65)
                    action = "BUY"
                    valid = True
                confluences.append('Discount Zone + Bullish Structure')
        
        if premium_bottom > 0 and premium_bottom <= current_price <= premium_top:
            if swing_trend == 'BEARISH':
                if not valid or action != "SELL":
                    score = max(score, 65)
                    action = "SELL"
                    valid = True
                confluences.append('Premium Zone + Bearish Structure')
        
        # PRIORITY 4: FVG Fill (Score: 50-60)
        for fvg in fvgs[:15]:
            if fvg.get('mitigated', False):
                continue
            fvg_top = fvg.get('top', 0)
            fvg_bottom = fvg.get('bottom', 0)
            fvg_bias = fvg.get('bias', '').upper()
            
            if fvg_bottom <= current_price <= fvg_top:
                if fvg_bias == 'BULLISH':
                    if not valid or action != "BUY":
                        score = max(score, 55)
                        action = "BUY"
                        valid = True
                    confluences.append('Bullish FVG')
                    break
                elif fvg_bias == 'BEARISH':
                    if not valid or action != "SELL":
                        score = max(score, 55)
                        action = "SELL"
                        valid = True
                    confluences.append('Bearish FVG')
                    break

        return {
            'valid': valid,
            'action': action,
            'confluences': list(set(confluences)),
            'score': score
        }

    def calculate_smart_entry(self, action: str, current_price: float,
                             smart_money_data: Dict) -> Tuple[float, str]:
        """Calculate entry price based on Smart Money priority"""
        # Priority 1: Order Block
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        
        if action == "BUY":
            for ob in swing_obs[:5]:
                if (ob.get('bias') == 'BULLISH' and 
                    not ob.get('mitigated', False) and
                    ob.get('low', 0) <= current_price <= ob.get('high', 0)):
                    return current_price, "order_block"
        else:  # SELL
            for ob in swing_obs[:5]:
                if (ob.get('bias') == 'BEARISH' and 
                    not ob.get('mitigated', False) and
                    ob.get('low', 0) <= current_price <= ob.get('high', 0)):
                    return current_price, "order_block"
        
        # Priority 2: Fair Value Gap
        fvgs = smart_money_data.get('fair_value_gaps', [])
        
        if action == "BUY":
            for fvg in fvgs[:10]:
                if (fvg.get('bias') == 'BULLISH' and 
                    not fvg.get('mitigated', False) and
                    fvg.get('bottom', 0) <= current_price <= fvg.get('top', 0)):
                    return current_price, "fvg"
        else:  # SELL
            for fvg in fvgs[:10]:
                if (fvg.get('bias') == 'BEARISH' and 
                    not fvg.get('mitigated', False) and
                    fvg.get('bottom', 0) <= current_price <= fvg.get('top', 0)):
                    return current_price, "fvg"
        
        # Priority 3: Current price (fallback)
        return current_price, "current_price"

    def _create_signal(self, symbol: str, timeframe: int, action: str,
                      current_price: float, smart_money_data: Dict,
                      confluences: List[str], volume: float = 0.01,
                      base_score: int = 0) -> TradingSignal:
        """Create a trading signal with advanced SL/TP levels"""
        
        # Calculate smart entry (priority: OB > FVG > Current)
        entry_price_smart, entry_method = self.calculate_smart_entry(
            action, current_price, smart_money_data
        )
        
        # Calculate advanced stop loss (combined Smart Money elements)
        stop_loss_advanced, sl_method = self.risk_calculator.calculate_advanced_stop_loss(
            action, entry_price_smart, smart_money_data
        )
        
        # Calculate advanced take profit (zones, OBs, structure)
        take_profit_advanced = self.risk_calculator.calculate_take_profit(
            action, entry_price_smart, smart_money_data, stop_loss_advanced
        )
        
        # Calculate confluence score
        confluence_score = self._calculate_confluence_score(confluences, base_score=base_score)
        
        # Generate reasoning
        reasoning = self._generate_reasoning(action, confluences, smart_money_data)
        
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
            entry_price=entry_price_smart,
            stop_loss=stop_loss_advanced,
            take_profit=take_profit_advanced,
            timeframe=tf_label,
            confluences=confluences,
            confluence_score=confluence_score,
            timestamp=datetime.now(),
            reasoning=reasoning,
            entry_price_smart=entry_price_smart,
            stop_loss_advanced=stop_loss_advanced,
            take_profit_advanced=take_profit_advanced,
            volume=volume,
            entry_method=entry_method,
            stop_loss_method=sl_method,
            alerted=False
        )

    def _calculate_confluence_score(self, confluences: List[str], base_score: int = 0) -> int:
        """Calculate confluence score (0-100)"""
        if base_score > 0:
            bonus = min(10, len(confluences) * 2)
            return min(100, base_score + bonus)
        
        priority_scores = {
            'Bullish OB Touch': 85,
            'Bearish OB Touch': 85,
            'Bullish BOS/CHoCH': 75,
            'Bearish BOS/CHoCH': 75,
            'Discount Zone + Bullish Structure': 65,
            'Premium Zone + Bearish Structure': 65,
            'Bullish FVG': 55,
            'Bearish FVG': 55,
        }
        
        max_score = 0
        for conf in confluences:
            if conf in priority_scores:
                max_score = max(max_score, priority_scores[conf])
        
        if max_score == 0:
            max_score = 40 + (len(confluences) * 5)
        
        return min(100, max_score)

    def _generate_reasoning(self, action: str, confluences: List[str],
                           smart_money_data: Dict) -> str:
        """Generate human-readable reasoning for the signal"""
        reasoning_parts = [f"{action} signal generated based on:"]
        
        for confluence in confluences:
            reasoning_parts.append(f"- {confluence}")
        
        swing_structure = smart_money_data.get('swing_structure', {})
        trend = swing_structure.get('trend', 'NEUTRAL')
        reasoning_parts.append(f"\nCurrent market structure: {trend}")
        
        return "\n".join(reasoning_parts)
