"""Smart Money Automation - Generate trading signals based on Smart Money Concepts"""
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class TradingSignal:
    """Represents a trading signal"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_price: float
    stop_loss: float
    take_profit: float
    timeframe: str
    confluences: List[str]  # List of confluence factors
    confluence_score: int  # 0-100
    timestamp: datetime
    reasoning: str
    # Advanced fields
    entry_price_smart: float = None  # Entry calculated by smart logic
    stop_loss_advanced: float = None  # Stop loss with advanced logic
    take_profit_advanced: float = None  # Take profit with advanced logic
    volume: float = 0.01  # Volume to use for trade
    entry_method: str = "current_price"  # Method used: "order_block", "fvg", "current_price"
    stop_loss_method: str = "default"  # Method used: "structure", "order_block", "fvg", "combined", "default"
    alerted: bool = False  # Whether signal has been alerted


class SmartMoneyAutomation:
    """Service for generating trading signals based on Smart Money Concepts"""
    
    def __init__(self, smart_money_service, mt5_service=None, alert_service=None):
        """Initialize SmartMoneyAutomation
        
        Args:
            smart_money_service: SmartMoneyService instance
            mt5_service: Optional MT5Service for order execution
            alert_service: Optional AlertService for sending notifications
        """
        self.smart_money_service = smart_money_service
        self.mt5_service = mt5_service
        self.alert_service = alert_service
        self.auto_execution_enabled = False
        self.min_confluence_score = 60  # Minimum score for auto execution
        
        # Track alerted signals to avoid duplicates
        # Key: f"{symbol}_{timeframe}", Value: {'signal_id': str, 'timestamp': datetime, 'action': str, 'entry': float}
        self.alerted_signals: Dict[str, Dict] = {}
        
        # Alert settings
        self.signal_alerts_enabled = True
        
        # Day trading ATR settings
        self.day_trading_enabled = False
        self.atr_period = 14
        self.sl_atr_multiplier = 1.5
        self.tp_atr_multiplier = 3.0
        
    def generate_signal(self, symbol: str, timeframe: int, 
                       smart_money_data: Dict) -> Optional[TradingSignal]:
        """Generate trading signal based on Smart Money data
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            smart_money_data: Smart Money calculated data
            
        Returns:
            TradingSignal if conditions met, None otherwise
        """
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
        
        # Get volume (default 0.01, can be set via UI/config)
        volume = self.default_volume if hasattr(self, 'default_volume') else 0.01
        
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
        
        # Send alert for new signal
        self.alert_new_signal(signal)
        signal.alerted = True
        
        return signal
    
    def _evaluate_entry_conditions(self, smart_money_data: Dict, 
                                   current_price: float) -> Dict:
        """Evaluate entry conditions using priority-based scoring system
        
        Signals are generated based on single strong confluence rather than requiring
        multiple conditions. Priority order:
        1. Order Block Touch (80-90 score)
        2. Structure Break ChoCH/BOS (70-80 score)
        3. Premium/Discount Zone + Structure (60-70 score)
        4. FVG Fill (50-60 score)
        
        Args:
            smart_money_data: Smart Money calculated data
            current_price: Current market price
            
        Returns:
            Dict with entry condition evaluation including score
        """
        from datetime import datetime, timedelta
        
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
        
        # Helper to check if structure is recent (within last 50 candles roughly)
        # Since we don't have exact candle count, we check if structure exists
        def is_recent_structure(struct, max_age_candles=50):
            """Check if structure is recent enough to be relevant"""
            if not struct:
                return False
            struct_time = struct.get('time')
            if not struct_time:
                return True  # Assume recent if no time info
            
            # If time is a string, try to parse it
            if isinstance(struct_time, str):
                try:
                    struct_time = datetime.fromisoformat(struct_time.replace('Z', '+00:00'))
                except:
                    return True  # Assume recent if can't parse
            
            # For backtest, we consider structures from the calculation as recent
            return True
        
        # PRIORITY 1: Order Block Touch (Score: 80-90)
        # Most important signal - price touching an unmitigated Order Block
        # Check order blocks in reverse order (most recent first)
        for idx, ob in enumerate(swing_obs[:10]):  # Check last 10 order blocks
            ob_bias = ob.get('bias', '').upper()
            ob_high = ob.get('high', 0)
            ob_low = ob.get('low', 0)
            
            if ob.get('mitigated', False):
                continue
            
            # Calculate proximity score (more recent = higher score)
            freshness_bonus = max(0, (10 - idx) * 2)  # Up to 20 points for most recent
            
            # Check if price is within Order Block range (exact touch = highest score)
            if ob_low <= current_price <= ob_high:
                # Price is directly in Order Block
                ob_score = 85 + min(freshness_bonus, 5)  # Up to 90 for most recent
                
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
                break  # Use first matching OB
            else:
                # Check proximity to Order Block edges (within 0.5% of range)
                ob_range = ob_high - ob_low
                proximity_threshold = ob_range * 0.005  # 0.5% of OB range
                
                distance_to_low = abs(current_price - ob_low)
                distance_to_high = abs(current_price - ob_high)
                min_distance = min(distance_to_low, distance_to_high)
                
                if min_distance <= proximity_threshold and ob_range > 0:
                    # Price is very close to Order Block - slightly lower score
                    ob_score = 80 + min(freshness_bonus, 5)  # Up to 85 for most recent
                    
                    if ob_bias == 'BULLISH' and current_price < ob_high:
                        # Approaching bullish OB from below
                        score = max(score, ob_score)
                        action = "BUY"
                        valid = True
                        confluences.append('Bullish OB Touch')
                        break
                    elif ob_bias == 'BEARISH' and current_price > ob_low:
                        # Approaching bearish OB from above
                        score = max(score, ob_score)
                        action = "SELL"
                        valid = True
                        confluences.append('Bearish OB Touch')
                        break
        
        # PRIORITY 2: Structure Break ChoCH/BOS (Score: 70-80)
        # Recent structure break in the direction of the trend
        if swing_structures:
            # Get most recent structure
            last_struct = swing_structures[-1] if swing_structures else None
            
            if last_struct and is_recent_structure(last_struct):
                struct_type = last_struct.get('type', '')
                struct_bias = last_struct.get('bias', '').upper()
                
                if struct_type in ['BOS', 'CHoCH']:
                    if struct_bias == 'BULLISH' and swing_trend == 'BULLISH':
                        # Bullish structure break = BUY signal
                        if not valid or action != "BUY":  # Only if no OB signal yet
                            score = max(score, 75)
                            action = "BUY"
                            valid = True
                        confluences.append('Bullish BOS/CHoCH')
                    elif struct_bias == 'BEARISH' and swing_trend == 'BEARISH':
                        # Bearish structure break = SELL signal
                        if not valid or action != "SELL":  # Only if no OB signal yet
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
        
        # Price in Discount zone + Bullish structure = BUY
        if discount_bottom > 0 and discount_bottom <= current_price <= discount_top:
            if swing_trend == 'BULLISH':
                if not valid or action != "BUY":
                    score = max(score, 65)
                    action = "BUY"
                    valid = True
                confluences.append('Discount Zone + Bullish Structure')
        
        # Price in Premium zone + Bearish structure = SELL
        if premium_bottom > 0 and premium_bottom <= current_price <= premium_top:
            if swing_trend == 'BEARISH':
                if not valid or action != "SELL":
                    score = max(score, 65)
                    action = "SELL"
                    valid = True
                confluences.append('Premium Zone + Bearish Structure')
        
        # PRIORITY 4: FVG Fill (Score: 50-60)
        # Price filling an unmitigated FVG
        for fvg in fvgs[:15]:  # Check last 15 FVGs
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
            'confluences': list(set(confluences)),  # Remove duplicates
            'score': score  # Include score in return
        }
    
    def calculate_smart_entry(self, action: str, current_price: float,
                             smart_money_data: Dict) -> Tuple[float, str]:
        """Calculate entry price based on Smart Money priority
        
        Priority:
        1. Order Block touch (most conservative)
        2. FVG zone
        3. Current price (fallback)
        
        Args:
            action: "BUY" or "SELL"
            current_price: Current market price
            smart_money_data: Smart Money calculated data
            
        Returns:
            Tuple of (entry_price, entry_method)
        """
        # Priority 1: Order Block
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        
        if action == "BUY":
            # Look for bullish order blocks
            for ob in swing_obs[:5]:  # Check last 5 order blocks
                if (ob.get('bias') == 'BULLISH' and 
                    not ob.get('mitigated', False) and
                    ob.get('low', 0) <= current_price <= ob.get('high', 0)):
                    # Price is in order block zone
                    return current_price, "order_block"
        else:  # SELL
            # Look for bearish order blocks
            for ob in swing_obs[:5]:
                if (ob.get('bias') == 'BEARISH' and 
                    not ob.get('mitigated', False) and
                    ob.get('low', 0) <= current_price <= ob.get('high', 0)):
                    # Price is in order block zone
                    return current_price, "order_block"
        
        # Priority 2: Fair Value Gap
        fvgs = smart_money_data.get('fair_value_gaps', [])
        
        if action == "BUY":
            # Look for bullish FVGs
            for fvg in fvgs[:10]:  # Check last 10 FVGs
                if (fvg.get('bias') == 'BULLISH' and 
                    not fvg.get('mitigated', False) and
                    fvg.get('bottom', 0) <= current_price <= fvg.get('top', 0)):
                    # Price is in FVG zone
                    return current_price, "fvg"
        else:  # SELL
            # Look for bearish FVGs
            for fvg in fvgs[:10]:
                if (fvg.get('bias') == 'BEARISH' and 
                    not fvg.get('mitigated', False) and
                    fvg.get('bottom', 0) <= current_price <= fvg.get('top', 0)):
                    # Price is in FVG zone
                    return current_price, "fvg"
        
        # Priority 3: Current price (fallback)
        return current_price, "current_price"
    
    def calculate_day_trade_sl_tp(self, action: str, entry_price: float,
                                  smart_money_data: Dict) -> Tuple[float, float]:
        """Calculate stop loss and take profit using ATR for day trading
        
        Uses ATR (Average True Range) to set dynamic stops and targets
        based on recent volatility, which is essential for day trading.
        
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
        
        Finds all valid candidates (structure pivot, order block edge, FVG edge)
        and returns the most conservative (furthest from entry).
        
        If day trading mode is enabled, also considers ATR-based stops and
        uses the tighter of ATR-based or Smart Money-based stop.
        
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
    
    def _create_signal(self, symbol: str, timeframe: int, action: str,
                      current_price: float, smart_money_data: Dict,
                      confluences: List[str], volume: float = 0.01,
                      base_score: int = 0) -> TradingSignal:
        """Create a trading signal with advanced SL/TP levels
        
        Args:
            symbol: Symbol name
            timeframe: Timeframe
            action: "BUY" or "SELL"
            current_price: Current price
            smart_money_data: Smart Money data
            confluences: List of confluence factors
            volume: Volume to use for trade
            base_score: Optional base score from entry conditions
            
        Returns:
            TradingSignal object
        """
        # Calculate smart entry (priority: OB > FVG > Current)
        entry_price_smart, entry_method = self.calculate_smart_entry(
            action, current_price, smart_money_data
        )
        
        # Calculate advanced stop loss (combined Smart Money elements)
        stop_loss_advanced, sl_method = self.calculate_advanced_stop_loss(
            action, entry_price_smart, smart_money_data
        )
        
        # Calculate advanced take profit (zones, OBs, structure)
        take_profit_advanced = self._calculate_take_profit(
            action, entry_price_smart, smart_money_data, stop_loss_advanced
        )
        
        # Calculate confluence score (pass base_score if available)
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
            entry_price=entry_price_smart,  # Use smart entry
            stop_loss=stop_loss_advanced,  # Use advanced stop loss
            take_profit=take_profit_advanced,  # Use advanced take profit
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
    
    def _calculate_stop_loss(self, action: str, entry_price: float,
                            smart_money_data: Dict) -> float:
        """Calculate stop loss level
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Smart Money data
            
        Returns:
            Stop loss price level
        """
        swing_structure = smart_money_data.get('swing_structure', {})
        pivot_low = swing_structure.get('pivot_low', {})
        pivot_high = swing_structure.get('pivot_high', {})
        
        if action == "BUY":
            # Stop loss below recent swing low or order block low
            stop_candidates = []
            
            # Use pivot low if available
            if pivot_low.get('price', 0) > 0:
                stop_candidates.append(pivot_low['price'] * 0.999)  # 0.1% below pivot
            
            # Check for order block low
            swing_obs = smart_money_data.get('swing_order_blocks', [])
            for ob in swing_obs[:3]:
                if ob.get('bias') == 'BULLISH' and not ob.get('mitigated', False):
                    stop_candidates.append(ob.get('low', 0) * 0.999)
                    break
            
            if stop_candidates:
                stop_loss = min(stop_candidates)
            else:
                # Default: 1% below entry
                stop_loss = entry_price * 0.99
            
        else:  # SELL
            # Stop loss above recent swing high or order block high
            stop_candidates = []
            
            if pivot_high.get('price', 0) > 0:
                stop_candidates.append(pivot_high['price'] * 1.001)  # 0.1% above pivot
            
            swing_obs = smart_money_data.get('swing_order_blocks', [])
            for ob in swing_obs[:3]:
                if ob.get('bias') == 'BEARISH' and not ob.get('mitigated', False):
                    stop_candidates.append(ob.get('high', 0) * 1.001)
                    break
            
            if stop_candidates:
                stop_loss = max(stop_candidates)
            else:
                # Default: 1% above entry
                stop_loss = entry_price * 1.01
        
        return stop_loss
    
    def _calculate_take_profit(self, action: str, entry_price: float,
                              smart_money_data: Dict, stop_loss: float) -> float:
        """Calculate take profit level
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Smart Money data
            stop_loss: Stop loss level
            
        Returns:
            Take profit price level
        """
        # Risk:Reward ratio (default 1:2)
        risk = abs(entry_price - stop_loss)
        reward = risk * 2
        
        return self._calculate_smart_money_tp(action, entry_price, smart_money_data, stop_loss)
    
    def _calculate_smart_money_tp(self, action: str, entry_price: float,
                                  smart_money_data: Dict, stop_loss: float) -> float:
        """Calculate take profit using Smart Money zones and risk:reward
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Smart Money data
            stop_loss: Stop loss level
            
        Returns:
            Take profit price level
        """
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
    
    def _calculate_confluence_score(self, confluences: List[str], base_score: int = 0) -> int:
        """Calculate confluence score (0-100)
        
        Args:
            confluences: List of confluence factors
            base_score: Optional base score from _evaluate_entry_conditions
            
        Returns:
            Score from 0 to 100
        """
        # If base_score was provided, use it (it's already priority-based)
        if base_score > 0:
            # Add small bonus for multiple confluences (but keep it capped)
            bonus = min(10, len(confluences) * 2)  # Max 10 bonus points
            return min(100, base_score + bonus)
        
        # Fallback: calculate from confluences (for backward compatibility)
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
        
        # Get highest priority score
        max_score = 0
        for conf in confluences:
            if conf in priority_scores:
                max_score = max(max_score, priority_scores[conf])
        
        # If no priority match, give base score
        if max_score == 0:
            max_score = 40 + (len(confluences) * 5)
        
        return min(100, max_score)
    
    def _generate_reasoning(self, action: str, confluences: List[str],
                           smart_money_data: Dict) -> str:
        """Generate human-readable reasoning for the signal
        
        Args:
            action: "BUY" or "SELL"
            confluences: List of confluence factors
            smart_money_data: Smart Money data
            
        Returns:
            Reasoning string
        """
        reasoning_parts = [f"{action} signal generated based on:"]
        
        for confluence in confluences:
            reasoning_parts.append(f"- {confluence}")
        
        swing_structure = smart_money_data.get('swing_structure', {})
        trend = swing_structure.get('trend', 'NEUTRAL')
        reasoning_parts.append(f"\nCurrent market structure: {trend}")
        
        return "\n".join(reasoning_parts)
    
    def suggest_trade(self, symbol: str, timeframe: int) -> Optional[TradingSignal]:
        """Generate trade suggestion for symbol and timeframe
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant
            
        Returns:
            TradingSignal if conditions met, None otherwise
        """
        # Get Smart Money data
        smart_money_data = self.smart_money_service.get_all_data(
            symbol, timeframe, count=1000
        )
        
        if not smart_money_data:
            return None
        
        # Generate signal
        signal = self.generate_signal(symbol, timeframe, smart_money_data)
        
        return signal
    
    def should_execute_auto(self, signal: TradingSignal, 
                           config: Dict = None) -> bool:
        """Check if signal should be executed automatically
        
        Args:
            signal: TradingSignal to evaluate
            config: Configuration dict (optional)
            
        Returns:
            True if should execute, False otherwise
        """
        if not self.auto_execution_enabled:
            return False
        
        if config:
            min_score = config.get('min_confluence_score', self.min_confluence_score)
        else:
            min_score = self.min_confluence_score
        
        # Check confluence score
        if signal.confluence_score < min_score:
            return False
        
        # Additional safety checks can be added here
        # e.g., max risk per trade, max daily trades, etc.
        
        return True
    
    def _should_alert_signal(self, signal: TradingSignal) -> bool:
        """Check if signal should be alerted (new or different from last)
        
        Args:
            signal: TradingSignal to check
            
        Returns:
            True if should alert, False otherwise
        """
        if not self.signal_alerts_enabled:
            return False
        
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        last_alerted = self.alerted_signals.get(cache_key)
        
        if not last_alerted:
            # No previous alert for this symbol/timeframe
            return True
        
        # Check if signal is significantly different
        time_diff = signal.timestamp - last_alerted['timestamp']
        
        # Alert if:
        # 1. Different action (BUY vs SELL)
        # 2. Significantly different entry price (>0.5%)
        # 3. More than 1 hour has passed
        if signal.action != last_alerted.get('action'):
            return True
        
        if abs(signal.entry_price - last_alerted.get('entry_price', 0)) / last_alerted.get('entry_price', 1) > 0.005:
            return True
        
        if time_diff.total_seconds() > 3600:  # 1 hour
            return True
        
        return False
    
    def alert_new_signal(self, signal: TradingSignal):
        """Send alert for a new trading signal
        
        Args:
            signal: TradingSignal to alert
        """
        if not self._should_alert_signal(signal):
            return
        
        if not self.alert_service:
            logger.warning("AlertService not available, cannot send signal alert")
            return
        
        # Create alert message
        action_emoji = "🟢" if signal.action == "BUY" else "🔴"
        title = f"{action_emoji} Smart Money {signal.action} Signal - {signal.symbol}"
        
        message_lines = [
            f"Symbol: {signal.symbol} ({signal.timeframe})",
            f"Action: {signal.action}",
            f"Entry: {signal.entry_price:.5f}",
            f"Stop Loss: {signal.stop_loss:.5f}",
            f"Take Profit: {signal.take_profit:.5f}",
            f"Confluence Score: {signal.confluence_score}/100",
            f"Confluences: {', '.join(signal.confluences)}"
        ]
        message = "\n".join(message_lines)
        
        # Send desktop notification
        self.alert_service.send_desktop_notification(title, message)
        
        # Send sound alert
        frequency = 1500 if signal.action == "BUY" else 1000
        duration = 800
        self.alert_service.send_sound_alert(
            frequency=frequency,
            duration=duration,
            alert_type="smart_money_signal"
        )
        
        # Add to alert history
        if hasattr(self.alert_service, '_add_to_history'):
            self.alert_service._add_to_history({
                'type': 'smart_money_signal',
                'symbol': signal.symbol,
                'action': signal.action,
                'entry_price': signal.entry_price,
                'stop_loss': signal.stop_loss,
                'take_profit': signal.take_profit,
                'confluence_score': signal.confluence_score,
                'timeframe': signal.timeframe,
                'timestamp': signal.timestamp.isoformat(),
                'title': title,
                'message': message
            })
        
        # Store as last alerted signal
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        self.alerted_signals[cache_key] = {
            'signal_id': f"{signal.symbol}_{signal.timestamp.isoformat()}",
            'timestamp': signal.timestamp,
            'action': signal.action,
            'entry_price': signal.entry_price,
            'stop_loss': signal.stop_loss,
            'take_profit': signal.take_profit
        }
        
        logger.info(f"Signal alert sent: {signal.action} {signal.symbol} @ {signal.entry_price}")
    
    def execute_trade_suggestion(self, signal: TradingSignal) -> Dict:
        """Execute trade based on signal
        
        Args:
            signal: TradingSignal to execute
            
        Returns:
            Dict with execution result
        """
        if not self.mt5_service or not self.mt5_service.connected:
            return {
                'success': False,
                'error': 'MT5 not connected'
            }
        
        if not self.should_execute_auto(signal):
            return {
                'success': False,
                'error': 'Auto execution conditions not met'
            }
        
        try:
            import MetaTrader5 as mt5
            
            # Get symbol info for point size
            symbol_info = mt5.symbol_info(signal.symbol)
            if symbol_info is None:
                return {
                    'success': False,
                    'error': f'Symbol {signal.symbol} not found'
                }
            
            # Map action to MT5 order type
            if signal.action == "BUY":
                order_type = mt5.ORDER_TYPE_BUY
                price = mt5.symbol_info_tick(signal.symbol).ask
            else:
                order_type = mt5.ORDER_TYPE_SELL
                price = mt5.symbol_info_tick(signal.symbol).bid
            
            # Use volume from signal
            volume = signal.volume if hasattr(signal, 'volume') else 0.01
            
            # Normalize price, SL, TP to symbol precision
            point = symbol_info.point
            digits = symbol_info.digits
            
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": signal.symbol,
                "volume": volume,
                "type": order_type,
                "price": round(price, digits),
                "sl": round(signal.stop_loss, digits),
                "tp": round(signal.take_profit, digits),
                "deviation": 20,
                "magic": 234000,
                "comment": f"Smart Money {signal.action}",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            # Send order
            result = mt5.order_send(request)
            
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return {
                    'success': False,
                    'error': f'Order failed: {result.retcode} - {result.comment}'
                }
            
            return {
                'success': True,
                'order': result.order,
                'volume': result.volume,
                'price': result.price,
                'message': 'Trade executed successfully'
            }
            
        except Exception as e:
            logger.error(f"Error executing trade: {e}")
            return {
                'success': False,
                'error': str(e)
            }

