"""
Risk Management Service - Unit-Aware Stop Loss and Take Profit Calculation
"""
import math
import logging
from typing import Dict, Tuple, Optional

logger = logging.getLogger(__name__)

class RiskCalculator:
    def __init__(self, smart_money_service):
        self.smart_money_service = smart_money_service
        self.day_trading_enabled = False # Can be toggled via UI

    def _get_symbol_properties(self, symbol: str, price: float) -> Tuple[float, int]:
        """
        Determines tick size and precision based on price magnitude if MT5 info is unavailable.
        This fixes the 'Gold vs Forex' scaling issue.
        """
        # Attempt to infer from price magnitude
        if price < 50.0:
            # Likely Forex (e.g., 1.0500) or low-value stock
            # Heuristic: Check number of decimals in string representation if needed,
            # but for safety we usually assume standard Forex precision unless specified.
            if "JPY" in symbol:
                return 0.001, 3
            return 0.00001, 5
        elif price < 1000.0:
            # Likely Mid-cap stock, Oil, etc.
            return 0.01, 2
        else:
            # Likely Gold, Crypto, Indices (e.g., 4443.00, 90000.00)
            return 0.01, 2

    def calculate_advanced_stop_loss(self, action: str, entry_price: float, 
                                    smart_money_data: Dict) -> Tuple[float, str]:
        """
        Calculates a Day Trading Stop Loss.
        Priority: 
        1. Recent Structural Low/High (Swing Points)
        2. Volatility (ATR) fallback
        """
        if entry_price <= 0:
            return 0.0, "invalid"

        # 1. Get Asset Properties
        tick_size, precision = self._get_symbol_properties(smart_money_data.get('symbol', ''), entry_price)

        # 2. Get Volatility Data (ATR)
        # We assume smart_money_data contains recent candles to calc ATR if not provided
        # For this snippet, we look for pre-calculated ATR or derive a safe fallback (0.2% of price)
        atr = smart_money_data.get('atr_value', entry_price * 0.002) 
        
        # Day Trading Multiplier (Tight stops)
        atr_multiplier = 1.5 
        buffer = atr * atr_multiplier

        stop_loss = 0.0
        method = "volatility"

        # 3. Strategy: Structure Based (Preferred)
        swing_structure = smart_money_data.get('swing_structure', {})
        structures = swing_structure.get('structures', [])
        
        structure_found = False
        
        if action == "BUY":
            # Look for most recent Low
            # In a real scenario, iterate backwards through structures to find the relevant low
            # Here we simulate finding a recent swing low from the data
            if structures:
                # Find the most recent Swing Low that is BELOW entry
                valid_lows = [s.get('price') for s in structures if s.get('type') == 'LOW' and s.get('price') < entry_price]
                if valid_lows:
                    last_low = max(valid_lows) # The highest of the lows (closest support)
                    stop_loss = last_low - (atr * 0.5) # Small buffer below structure
                    method = "structure_low"
                    structure_found = True
            
            if not structure_found:
                stop_loss = entry_price - buffer
                method = "atr_volatility"

        elif action == "SELL":
            # Look for most recent High
            if structures:
                # Find the most recent Swing High that is ABOVE entry
                valid_highs = [s.get('price') for s in structures if s.get('type') == 'HIGH' and s.get('price') > entry_price]
                if valid_highs:
                    last_high = min(valid_highs) # The lowest of the highs (closest resistance)
                    stop_loss = last_high + (atr * 0.5)
                    method = "structure_high"
                    structure_found = True
            
            if not structure_found:
                stop_loss = entry_price + buffer
                method = "atr_volatility"

        # 4. Validation Clamp
        stop_loss = self._validate_and_clamp(action, entry_price, stop_loss, tick_size, precision)
        
        return round(stop_loss, precision), method

    def calculate_take_profit(self, action: str, entry_price: float, 
                             smart_money_data: Dict, stop_loss: float) -> float:
        """
        Calculates Take Profit based on Risk:Reward Ratio.
        Day Trading Standard: 1:2 to 1:3
        """
        if entry_price <= 0 or stop_loss <= 0:
            return 0.0

        # 1. Calculate Risk Distance
        risk = abs(entry_price - stop_loss)
        
        # Safety check: If risk is effectively zero (bad data), default to 0.5% of price
        if risk < (entry_price * 0.0005): 
            risk = entry_price * 0.005

        # 2. Define Reward Ratio
        # Can be dynamic based on trend strength, but fixed 2.5 is good for consistency
        rr_ratio = 2.5 
        reward = risk * rr_ratio

        # 3. Calculate Target
        if action == "BUY":
            take_profit = entry_price + reward
        else:
            take_profit = entry_price - reward

        # 4. Get Precision for rounding
        _, precision = self._get_symbol_properties(smart_money_data.get('symbol', ''), entry_price)

        # 5. Validation Clamp (Reuse the same logic, but wider tolerance)
        take_profit = self._validate_and_clamp(action, entry_price, take_profit, 0.01, precision, is_tp=True)

        return round(take_profit, precision)

    def _validate_and_clamp(self, action: str, entry: float, level: float, 
                           tick_size: float, precision: int, is_tp: bool = False) -> float:
        """
        Critical Safety Logic: Prevents '119,000' errors.
        Ensures SL/TP are within realistic percentage bounds of the entry price.
        """
        # 1. Basic Math Checks
        if level <= 0: return entry # Fail safe
        
        dist = abs(entry - level)
        dist_pct = dist / entry

        # 2. Define Bounds (Day Trading Context)
        # SL shouldn't be more than 5% away (unless crypto, maybe 10%)
        # TP shouldn't be more than 20% away
        MAX_DIST_PCT = 0.20 if is_tp else 0.05
        MIN_DIST_PCT = 0.001 # 0.1% minimum distance (Spread protection)

        # 3. Clamp Maximum Distance
        if dist_pct > MAX_DIST_PCT:
            logger.warning(f"Calculated level {level} is too far ({dist_pct:.2%}). Clamping to {MAX_DIST_PCT:.0%}")
            clamp_dist = entry * MAX_DIST_PCT
            level = entry + clamp_dist if level > entry else entry - clamp_dist

        # 4. Clamp Minimum Distance (avoid spread kills)
        if dist_pct < MIN_DIST_PCT:
            # logger.warning(f"Calculated level {level} is too close. pushing out.")
            clamp_dist = entry * MIN_DIST_PCT
            level = entry + clamp_dist if level > entry else entry - clamp_dist
            
        # 5. Directionality Check
        # Ensure Buy SL is below entry, Sell SL is above, etc.
        if action == "BUY":
            if not is_tp and level >= entry: level = entry * 0.995 # Force SL below
            if is_tp and level <= entry: level = entry * 1.01 # Force TP above
        elif action == "SELL":
            if not is_tp and level <= entry: level = entry * 1.005 # Force SL above
            if is_tp and level >= entry: level = entry * 0.99 # Force TP below

        return level

    # ==================== HYBRID SL METHOD (SMC + ATR) ====================
    
    def get_optimal_stop_loss(
        self, 
        symbol: str, 
        action: str, 
        entry_price: float, 
        df, 
        atr: float,
        lookback: int = 20
    ) -> Tuple[float, str]:
        """
        Hybrid SL Calculation: Chooses the best SL between SMC Structure and ATR.
        
        Decision Logic (Confluence):
        1. First, try to find a structural SL (swing low/high) from price action
        2. If structural SL is within acceptable risk limits, use it
        3. If structural SL is too far (risk too high), fall back to ATR-based SL
        4. Finally, clamp to ensure SL is not too close (spread protection)
        
        Args:
            symbol: Trading symbol for asset class lookup
            action: "BUY" or "SELL"
            entry_price: Entry price for the trade
            df: DataFrame with OHLCV data for structural analysis
            atr: Current ATR value
            lookback: Number of bars to look back for swing levels
            
        Returns:
            Tuple of (stop_loss_price, method_used)
            method_used is one of: "SMC_Structure", "ATR_Volatility", "Min_Clamp"
        """
        from services.smart_money_automation.sl_config import get_sl_tp_config
        
        config = get_sl_tp_config(symbol)
        _, precision = self._get_symbol_properties(symbol, entry_price)
        
        # 1. SL Based on ATR (Volatility)
        atr_sl_dist = atr * config['sl_atr_mult']
        if action == "BUY":
            sl_atr = entry_price - atr_sl_dist
        else:
            sl_atr = entry_price + atr_sl_dist
        
        # 2. SL Based on SMC Structure (Swing Levels)
        sl_smc = self.calculate_structural_stop_loss(
            df=df, 
            action=action, 
            entry_price=entry_price, 
            atr=atr,
            lookback=lookback,
            buffer_mult=config['atr_buffer_mult']
        )
        
        # 3. Decision Logic (Confluence)
        dist_atr = abs(entry_price - sl_atr)
        dist_smc = abs(entry_price - sl_smc) if sl_smc else float('inf')
        
        # Maximum allowed distance (risk limit)
        max_allowed_dist = entry_price * config['max_sl_pct']
        # Minimum required distance (spread protection)
        min_required_dist = entry_price * config['min_sl_pct']
        
        # Choose the best SL
        if sl_smc and dist_smc <= max_allowed_dist:
            # Prefer structural SL if it's within risk limits
            final_sl = sl_smc
            method = "SMC_Structure"
        else:
            # Structure too far or unavailable, use ATR
            final_sl = sl_atr
            method = "ATR_Volatility"
            
            # Log why structure was rejected if available but too far
            if sl_smc and dist_smc > max_allowed_dist:
                logger.debug(
                    f"SMC SL rejected for {symbol}: dist={dist_smc:.5f} > max={max_allowed_dist:.5f}"
                )
        
        # 4. Min Clamp (Spread Protection)
        # Ensure SL is not too close to entry
        final_dist = abs(entry_price - final_sl)
        
        if final_dist < min_required_dist:
            logger.debug(
                f"SL too tight for {symbol}: {final_dist:.5f} < min {min_required_dist:.5f}, clamping"
            )
            if action == "BUY":
                final_sl = entry_price - min_required_dist
            else:
                final_sl = entry_price + min_required_dist
            method = "Min_Clamp"
        
        return round(final_sl, precision), method
    
    def calculate_structural_stop_loss(
        self,
        df,
        action: str,
        entry_price: float,
        atr: float,
        lookback: int = 20,
        buffer_mult: float = 0.3
    ) -> Optional[float]:
        """
        Calculate SL based on recent swing structure (SMC-style).
        
        For BUY: Find the lowest low in recent bars (support zone)
        For SELL: Find the highest high in recent bars (resistance zone)
        
        Args:
            df: DataFrame with OHLCV data
            action: "BUY" or "SELL"
            entry_price: Entry price
            atr: ATR for buffer calculation
            lookback: Number of bars to analyze
            buffer_mult: ATR multiplier for buffer beyond structure
            
        Returns:
            Structural SL price or None if not found
        """
        if df is None or len(df) < lookback:
            return None
        
        try:
            # Get recent price data
            recent = df.iloc[-lookback:]
            buffer = atr * buffer_mult
            
            if action == "BUY":
                # Find lowest low as support
                swing_low = recent['low'].min()
                
                # Only use if below entry (valid for BUY SL)
                if swing_low < entry_price:
                    # Add buffer below the swing low
                    sl = swing_low - buffer
                    return sl
                    
            else:  # SELL
                # Find highest high as resistance
                swing_high = recent['high'].max()
                
                # Only use if above entry (valid for SELL SL)
                if swing_high > entry_price:
                    # Add buffer above the swing high
                    sl = swing_high + buffer
                    return sl
                    
        except Exception as e:
            logger.debug(f"Error calculating structural SL: {e}")
            
        return None

    # ==================== ATR-Based TP/SL Methods ====================
    
    def calculate_atr_stop_loss(self, action: str, entry_price: float, 
                                atr: float, multiplier: float = 1.5) -> float:
        """
        Calculate Stop Loss using ATR multiplier.
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            atr: Average True Range value
            multiplier: ATR multiplier for SL distance (default 1.5)
            
        Returns:
            Stop loss price
        """
        if entry_price <= 0 or atr <= 0:
            return 0.0
        
        sl_distance = atr * multiplier
        _, precision = self._get_symbol_properties("", entry_price)
        
        if action == "BUY":
            stop_loss = entry_price - sl_distance
        else:
            stop_loss = entry_price + sl_distance
        
        # Validate and clamp
        stop_loss = self._validate_and_clamp(action, entry_price, stop_loss, 0.01, precision)
        return round(stop_loss, precision)
    
    def calculate_atr_take_profit(self, action: str, entry_price: float,
                                  atr: float, multiplier: float = 4.5) -> float:
        """
        Calculate Take Profit using ATR multiplier.
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            atr: Average True Range value
            multiplier: ATR multiplier for TP distance (default 4.5)
            
        Returns:
            Take profit price
        """
        if entry_price <= 0 or atr <= 0:
            return 0.0
        
        tp_distance = atr * multiplier
        _, precision = self._get_symbol_properties("", entry_price)
        
        if action == "BUY":
            take_profit = entry_price + tp_distance
        else:
            take_profit = entry_price - tp_distance
        
        # Validate and clamp
        take_profit = self._validate_and_clamp(action, entry_price, take_profit, 0.01, precision, is_tp=True)
        return round(take_profit, precision)
    
    def calculate_sl_tp_from_config(self, action: str, entry_price: float,
                                    smart_money_data: Dict, config: Dict) -> Tuple[float, float]:
        """
        Calculate SL and TP based on configuration mode.
        
        Args:
            action: "BUY" or "SELL"
            entry_price: Entry price
            smart_money_data: Dict with SMC data including ATR
            config: Dict with sl_tp_mode and related params
            
        Returns:
            Tuple of (stop_loss, take_profit)
        """
        mode = config.get('sl_tp_mode', 'fixed_rr')
        atr = smart_money_data.get('atr_value', entry_price * 0.002)
        
        if mode == 'atr_based':
            # Pure ATR-based calculation
            sl_mult = config.get('sl_atr_mult', 1.5)
            tp_mult = config.get('tp_atr_mult', 4.5)
            
            stop_loss = self.calculate_atr_stop_loss(action, entry_price, atr, sl_mult)
            take_profit = self.calculate_atr_take_profit(action, entry_price, atr, tp_mult)
        else:
            # Fixed R:R - use structure-based SL, then apply ratio for TP
            stop_loss, _ = self.calculate_advanced_stop_loss(action, entry_price, smart_money_data)
            rr_ratio = config.get('risk_reward', 3.0)
            
            risk = abs(entry_price - stop_loss)
            if risk < (entry_price * 0.0005):
                risk = entry_price * 0.005
            
            reward = risk * rr_ratio
            _, precision = self._get_symbol_properties(smart_money_data.get('symbol', ''), entry_price)
            
            if action == "BUY":
                take_profit = entry_price + reward
            else:
                take_profit = entry_price - reward
            
            take_profit = self._validate_and_clamp(action, entry_price, take_profit, 0.01, precision, is_tp=True)
            take_profit = round(take_profit, precision)
        
        return stop_loss, take_profit