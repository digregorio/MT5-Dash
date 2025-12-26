"""Signal Diagnostics Service

Provides diagnostic information about why symbols are not generating signals.
This service runs strategy logic in "diagnostic mode" to identify exactly
which filter condition is blocking signal generation.

Architecture:
- Does NOT modify original strategy classes
- Returns structured diagnostic results for UI consumption
- Caches results to avoid repeated expensive calculations
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Any
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class DiagnosticResult:
    """Result of diagnosing a symbol for signal generation."""
    symbol: str
    strategy: str
    status: str  # "SIGNAL", "FILTERED", "ERROR", "NO_DATA"
    filter_stage: Optional[str] = None  # Which filter blocked the signal
    filter_reason: Optional[str] = None  # Human-readable explanation
    context_values: Dict[str, Any] = field(default_factory=dict)  # Debug values
    timestamp: datetime = field(default_factory=datetime.now)
    error_message: Optional[str] = None


class SignalDiagnosticsService:
    """Service for diagnosing why signals are or aren't being generated.
    
    This service provides visibility into the signal generation pipeline,
    showing exactly where each symbol fails the strategy filters.
    """
    
    # Cache settings
    CACHE_TTL_SECONDS = 30.0
    
    def __init__(self, smart_money_service, data_storage):
        self.smart_money_service = smart_money_service
        self.data_storage = data_storage
        
        # Cache
        self._cache: Dict[str, DiagnosticResult] = {}
        self._cache_time: float = 0.0
    
    def diagnose_watchlist(
        self, 
        strategy_name: str = "IVR",
        force_refresh: bool = False
    ) -> List[DiagnosticResult]:
        """Diagnose all symbols in the watchlist.
        
        Args:
            strategy_name: Strategy to diagnose ("IVR", "SMC_LIQUIDITY", etc.)
            force_refresh: If True, bypass cache
            
        Returns:
            List of DiagnosticResult for each symbol
        """
        # Check cache
        cache_key = f"watchlist_{strategy_name}"
        if not force_refresh and self._is_cache_valid():
            cached = self._cache.get(cache_key)
            if cached:
                return cached
        
        watchlist = self.data_storage.load_watchlist()
        if not watchlist:
            return []
        
        results = []
        for symbol in watchlist:
            try:
                result = self.diagnose_symbol(symbol, strategy_name)
                results.append(result)
            except Exception as e:
                logger.error(f"Error diagnosing {symbol}: {e}")
                results.append(DiagnosticResult(
                    symbol=symbol,
                    strategy=strategy_name,
                    status="ERROR",
                    error_message=str(e)
                ))
        
        # Update cache
        self._cache[cache_key] = results
        self._cache_time = time.time()
        
        return results
    
    def diagnose_symbol(
        self, 
        symbol: str, 
        strategy_name: str = "IVR"
    ) -> DiagnosticResult:
        """Diagnose why a specific symbol is or isn't generating a signal.
        
        Args:
            symbol: The trading symbol to diagnose
            strategy_name: Strategy to use for diagnosis
            
        Returns:
            DiagnosticResult with detailed filter information
        """
        # Load config
        sm_config = self.data_storage.load_smart_money_config()
        tf_label = sm_config.get('default_timeframe', 'H1')
        
        # Strategy-specific warmup requirements (official values from strategy files)
        # These are the MINIMUM bars needed before signals can be generated
        strategy_warmup = {
            # IVR: EMA 50 + RSI 14 + swing 20 = needs ~500 bars
            'IVRStrategy': 500,
            # IVR Scalping: EMA 20 + RSI 7 + swing 10 = needs ~200 bars
            'IVRScalpStrategy': 200,
            # SMC Liquidity: 4H EMA 50 + swing 50 + Asia session = 1700 bars
            # Reason: 50 × 16 M15/H4 × 2 (EMA) + buffer = 1700
            'SMCLiquidityRaidsStrategy': 1700,
            # BTC Liquidation: EMA 200 4H (converges in ~600 H4 bars = 2000 M15)
            # Note: modes.py says 10000, but strategy file optimized to 2000
            'BTCLiquidationRaidStrategy': 2000,
        }
        warmup = strategy_warmup.get(strategy_name, 500)
        
        # Calculate bars needed for analysis AFTER warmup
        # Rule: Need at least 200 bars beyond warmup for meaningful signal generation
        analysis_buffer = 200
        bars_needed = warmup + analysis_buffer
        
        # Config candles is a floor - user can override higher
        config_candles = int(sm_config.get('default_candles_count', 2000))
        candles = max(config_candles, bars_needed)
        
        # Map timeframe
        from utils.constants import TIMEFRAME_MAP
        timeframe = TIMEFRAME_MAP.get(tf_label)
        
        if timeframe is None:
            return DiagnosticResult(
                symbol=symbol,
                strategy=strategy_name,
                status="ERROR",
                error_message=f"Invalid timeframe: {tf_label}"
            )
        
        # Fetch data
        try:
            sm_data = self.smart_money_service.get_all_data(symbol, timeframe, count=candles)
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy=strategy_name,
                status="ERROR",
                error_message=f"Data fetch failed: {e}"
            )
        
        if not sm_data or 'data' not in sm_data:
            return DiagnosticResult(
                symbol=symbol,
                strategy=strategy_name,
                status="NO_DATA",
                filter_stage="data_fetch",
                filter_reason="No data returned from smart_money_service"
            )
        
        df = sm_data['data']
        if df is None or (hasattr(df, 'empty') and df.empty):
            return DiagnosticResult(
                symbol=symbol,
                strategy=strategy_name,
                status="NO_DATA",
                filter_stage="data_empty",
                filter_reason="DataFrame is empty"
            )
        
        # Delegate to strategy-specific diagnosis based on class name
        if strategy_name in ('IVR', 'IVRStrategy'):
            return self._diagnose_ivr(symbol, timeframe, df)
        elif strategy_name in ('IVRScalpStrategy', 'IVR Scalping'):
            return self._diagnose_ivr(symbol, timeframe, df)  # Same logic, different config
        elif strategy_name in ('SMC_LIQUIDITY', 'SMCLiquidityRaidsStrategy', 'SMC Liquidity Raids'):
            return self._diagnose_smc_liquidity(symbol, timeframe, df)
        elif strategy_name in ('BTCLiquidationRaidStrategy', 'BTC Liquidation Raid'):
            return self._diagnose_btc_liquidation(symbol, timeframe, df)
        else:
            return DiagnosticResult(
                symbol=symbol,
                strategy=strategy_name,
                status="FILTERED",
                filter_stage="not_implemented",
                filter_reason=f"Diagnostics for '{strategy_name}' not yet implemented"
            )
    
    def _diagnose_ivr(
        self, 
        symbol: str, 
        timeframe: int, 
        df: pd.DataFrame
    ) -> DiagnosticResult:
        """Diagnose IVR strategy filters."""
        from services.smart_money_automation.strategy_ivr import IVRStrategy, IVRLiveAdapter
        from core.modes import STANDARD_IVR_MODE
        import MetaTrader5 as mt5
        
        context_values = {
            "entry_bars": len(df),
            "timeframe": timeframe,
        }
        
        # Check 1: Minimum bars
        if len(df) < 50:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="minimum_bars",
                filter_reason=f"Need 50 bars, have {len(df)}",
                context_values=context_values
            )
        
        # Create strategy
        strategy = IVRStrategy(config=STANDARD_IVR_MODE)
        
        # Calculate entry indicators
        try:
            df_entry = strategy.calculate_entry_indicators(df)
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="ERROR",
                filter_stage="entry_indicators",
                error_message=f"Indicator calculation failed: {e}",
                context_values=context_values
            )
        
        # Fetch context data
        try:
            ctx_tf = strategy.config.context_timeframe
            ctx_data = self.smart_money_service.get_all_data(symbol, ctx_tf, count=100)
            if not ctx_data or 'data' not in ctx_data:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="IVR",
                    status="FILTERED",
                    filter_stage="context_data",
                    filter_reason="No context (H4) data available",
                    context_values=context_values
                )
            df_context = ctx_data['data']
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="ERROR",
                filter_stage="context_fetch",
                error_message=f"Context fetch failed: {e}",
                context_values=context_values
            )
        
        # Check context bars
        if len(df_context) < 20:
            context_values["context_bars"] = len(df_context)
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="context_bars",
                filter_reason=f"Need 20 context bars, have {len(df_context)}",
                context_values=context_values
            )
        
        # Calculate context indicators
        try:
            df_context = strategy.calculate_context_indicators(df_context)
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="ERROR",
                filter_stage="context_indicators",
                error_message=f"Context indicator calculation failed: {e}",
                context_values=context_values
            )
        
        # Get latest values
        idx = len(df_entry) - 1
        bar_entry = df_entry.iloc[idx]
        ts_entry = pd.to_datetime(bar_entry['time'])
        
        # Find matching context bar
        ctx_candidates = df_context[df_context['time'] < ts_entry]
        if ctx_candidates.empty:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="context_alignment",
                filter_reason="No context bar before entry time",
                context_values=context_values
            )
        
        bar_ctx = ctx_candidates.iloc[-1]
        
        # Extract values for diagnosis
        ctx_trend = bar_ctx.get('trend', 0)
        ctx_equil = bar_ctx.get('equilibrium', 0)
        ctx_trend_strength = bar_ctx.get('trend_strength', 1)
        current_price = bar_entry['close']
        rsi = bar_entry.get('rsi', 50)
        ema = bar_entry.get('ema', current_price)
        
        context_values.update({
            "ctx_trend": "BULLISH" if ctx_trend == 1 else ("BEARISH" if ctx_trend == -1 else "NEUTRAL"),
            "ctx_trend_strength": ctx_trend_strength,
            "ctx_equilibrium": round(ctx_equil, 5) if ctx_equil else None,
            "current_price": round(current_price, 5),
            "rsi": round(rsi, 2) if rsi else None,
            "ema": round(ema, 5) if ema else None,
            "price_vs_equilibrium": "DISCOUNT" if current_price < ctx_equil else "PREMIUM",
            "sufficient_volatility": bar_entry.get('sufficient_volatility', True),
            "volume_confirmed": bar_entry.get('volume_confirmed', True),
            "ema_slope_bullish": bar_entry.get('ema_slope_bullish', None),
            "ema_slope_bearish": bar_entry.get('ema_slope_bearish', None),
        })
        
        # Check filters in order
        
        # Filter: Trend Strength
        if ctx_trend_strength == 0:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="trend_strength",
                filter_reason="4H trend is weak/choppy (EMA slope < 0.2%)",
                context_values=context_values
            )
        
        # Filter: Volatility
        if not bar_entry.get('sufficient_volatility', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="volatility",
                filter_reason="ATR < 0.15% of price (lateral market)",
                context_values=context_values
            )
        
        # Filter: Volume
        if not bar_entry.get('volume_confirmed', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="volume",
                filter_reason="Volume below 20-period average",
                context_values=context_values
            )
        
        # Filter: Bias Alignment
        is_discount = current_price < ctx_equil
        is_premium = current_price > ctx_equil
        long_bias = (ctx_trend == 1) and is_discount
        short_bias = (ctx_trend == -1) and is_premium
        
        if not long_bias and not short_bias:
            if ctx_trend == 1:
                reason = f"Bullish trend but price in PREMIUM zone (above {ctx_equil:.5f})"
            elif ctx_trend == -1:
                reason = f"Bearish trend but price in DISCOUNT zone (below {ctx_equil:.5f})"
            else:
                reason = "No clear trend direction"
            
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="bias_alignment",
                filter_reason=reason,
                context_values=context_values
            )
        
        # Filter: Structure Break
        prev_local_high = df_entry.iloc[idx-1].get('local_high', 0) if idx > 0 else 0
        prev_local_low = df_entry.iloc[idx-1].get('local_low', float('inf')) if idx > 0 else float('inf')
        
        if long_bias:
            struct_break = current_price > prev_local_high
            if not struct_break:
                context_values["prev_local_high"] = round(prev_local_high, 5)
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="IVR",
                    status="FILTERED",
                    filter_stage="structure_break",
                    filter_reason=f"Price ({current_price:.5f}) hasn't broken local high ({prev_local_high:.5f})",
                    context_values=context_values
                )
        else:  # short_bias
            struct_break = current_price < prev_local_low
            if not struct_break:
                context_values["prev_local_low"] = round(prev_local_low, 5)
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="IVR",
                    status="FILTERED",
                    filter_stage="structure_break",
                    filter_reason=f"Price ({current_price:.5f}) hasn't broken local low ({prev_local_low:.5f})",
                    context_values=context_values
                )
        
        # Filter: EMA Alignment
        ema_aligned = (current_price > ema) if long_bias else (current_price < ema)
        if not ema_aligned:
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="ema_alignment",
                filter_reason=f"Price not aligned with EMA ({ema:.5f})",
                context_values=context_values
            )
        
        # Filter: EMA Slope
        if long_bias and not bar_entry.get('ema_slope_bullish', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="ema_slope",
                filter_reason="EMA slope is not bullish (EMA pointing down)",
                context_values=context_values
            )
        if short_bias and not bar_entry.get('ema_slope_bearish', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="ema_slope",
                filter_reason="EMA slope is not bearish (EMA pointing up)",
                context_values=context_values
            )
        
        # Filter: RSI Memory
        rsi_lookback = 15
        lookback_start = max(0, idx - rsi_lookback)
        rsi_window = df_entry['rsi'].iloc[lookback_start:idx+1]
        
        if long_bias:
            was_oversold = (rsi_window < 30).any()
            if not was_oversold:
                context_values["rsi_min_15bars"] = round(rsi_window.min(), 2) if not rsi_window.empty else None
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="IVR",
                    status="FILTERED",
                    filter_stage="rsi_memory",
                    filter_reason=f"RSI hasn't touched oversold (<30) in last 15 bars. Min: {rsi_window.min():.2f}",
                    context_values=context_values
                )
        else:  # short_bias
            was_overbought = (rsi_window > 70).any()
            if not was_overbought:
                context_values["rsi_max_15bars"] = round(rsi_window.max(), 2) if not rsi_window.empty else None
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="IVR",
                    status="FILTERED",
                    filter_stage="rsi_memory",
                    filter_reason=f"RSI hasn't touched overbought (>70) in last 15 bars. Max: {rsi_window.max():.2f}",
                    context_values=context_values
                )
        
        # Filter: OBV Confirmation
        if long_bias and not bar_entry.get('obv_bullish', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="obv",
                filter_reason="OBV is bearish (below EMA20)",
                context_values=context_values
            )
        if short_bias and not bar_entry.get('obv_bearish', True):
            return DiagnosticResult(
                symbol=symbol,
                strategy="IVR",
                status="FILTERED",
                filter_stage="obv",
                filter_reason="OBV is bullish (above EMA20)",
                context_values=context_values
            )
        
        # All filters passed - signal would be generated!
        return DiagnosticResult(
            symbol=symbol,
            strategy="IVR",
            status="SIGNAL",
            filter_stage=None,
            filter_reason=f"{'BUY' if long_bias else 'SELL'} signal conditions met",
            context_values=context_values
        )
    
    def _diagnose_smc_liquidity(
        self, 
        symbol: str, 
        timeframe: int, 
        df: pd.DataFrame
    ) -> DiagnosticResult:
        """Diagnose SMC Liquidity Raids strategy filters.
        
        Checks the full filter chain:
        1. Warmup bars
        2. Macro bias from 4H context
        3. Trend strength (weak=skip)
        4. ChoCH cooldown
        5. Daily trade limit
        6. Killzone (08:00-16:00 NY)
        7. Asia levels exist
        8. Sweep detection
        9. MSS/Structure break trigger
        """
        from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy, SMC_LIQUIDITY_CONFIG
        import numpy as np
        
        warmup_required = 1700
        context_values = {
            "entry_bars": len(df),
            "warmup_required": warmup_required,
            "bars_after_warmup": max(0, len(df) - warmup_required),
        }
        
        # Check 1: Warmup
        if len(df) < warmup_required:
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="FILTERED",
                filter_stage="warmup",
                filter_reason=f"Need {warmup_required} bars warmup, have {len(df)}",
                context_values=context_values
            )
        
        # Create strategy instance to calculate indicators
        try:
            strategy = SMCLiquidityRaidsStrategy(config=SMC_LIQUIDITY_CONFIG)
            df_entry = strategy.calculate_entry_indicators(df.copy())
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="ERROR",
                filter_stage="entry_indicators",
                error_message=f"Indicator calculation failed: {e}",
                context_values=context_values
            )
        
        # Get latest bar (after warmup)
        idx = len(df_entry) - 1
        bar = df_entry.iloc[idx]
        ts = pd.to_datetime(bar['time'])
        
        # Update context values with available data
        context_values.update({
            "current_time": ts.strftime("%Y-%m-%d %H:%M"),
            "in_killzone": bar.get('in_killzone', False),
            "is_asia": bar.get('is_asia', False),
            "asia_high": round(bar.get('asia_high', 0), 5) if not pd.isna(bar.get('asia_high')) else None,
            "asia_low": round(bar.get('asia_low', 0), 5) if not pd.isna(bar.get('asia_low')) else None,
        })
        
        # Check 6: Killzone (must be in 08:00-16:00 NY to trade)
        in_killzone = bar.get('in_killzone', False)
        if not in_killzone:
            # Get hour info for context
            hour = ts.hour
            context_values["current_hour_utc"] = hour
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="FILTERED",
                filter_stage="killzone",
                filter_reason=f"Not in killzone (08:00-16:00 NY). Current UTC hour: {hour}",
                context_values=context_values
            )
        
        # Check 7: Asia levels exist
        asia_high = bar.get('asia_high', np.nan)
        asia_low = bar.get('asia_low', np.nan)
        if pd.isna(asia_high) or pd.isna(asia_low):
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="FILTERED",
                filter_stage="asia_levels",
                filter_reason="Asia High/Low not yet established (waiting for 00:00 NY)",
                context_values=context_values
            )
        
        # Check 8: Sweep detection
        is_asia = bar.get('is_asia', False)
        current_low = bar['low']
        current_high = bar['high']
        
        # Get macro bias (need context data)
        macro_bias = bar.get('ctx_bias', 0)
        context_values["macro_bias"] = "BULLISH" if macro_bias == 1 else ("BEARISH" if macro_bias == -1 else "NEUTRAL")
        
        if macro_bias == 0 or pd.isna(macro_bias):
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="FILTERED",
                filter_stage="macro_bias",
                filter_reason="No macro bias from 4H context (need bullish or bearish trend)",
                context_values=context_values
            )
        
        # Check for sweep
        sweep_long_valid = bar.get('sweep_long_valid', False)
        sweep_short_valid = bar.get('sweep_short_valid', False)
        
        # Simple sweep as fallback
        sweep_long = (macro_bias == 1) and (not is_asia) and (current_low < asia_low)
        sweep_short = (macro_bias == -1) and (not is_asia) and (current_high > asia_high)
        
        context_values.update({
            "sweep_long": sweep_long or sweep_long_valid,
            "sweep_short": sweep_short or sweep_short_valid,
            "current_low": round(current_low, 5),
            "current_high": round(current_high, 5),
        })
        
        has_sweep = sweep_long or sweep_long_valid or sweep_short or sweep_short_valid
        if not has_sweep:
            if macro_bias == 1:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="sweep",
                    filter_reason=f"No Asia Low sweep (bullish bias). Low {current_low:.5f} vs Asia Low {asia_low:.5f}",
                    context_values=context_values
                )
            else:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="sweep",
                    filter_reason=f"No Asia High sweep (bearish bias). High {current_high:.5f} vs Asia High {asia_high:.5f}",
                    context_values=context_values
                )
        
        # Check 9: MSS trigger (structure break)
        swing_high = bar.get('swing_high', np.nan)
        swing_low = bar.get('swing_low', np.nan)
        current_close = bar['close']
        
        context_values.update({
            "swing_high": round(swing_high, 5) if not pd.isna(swing_high) else None,
            "swing_low": round(swing_low, 5) if not pd.isna(swing_low) else None,
            "current_close": round(current_close, 5),
        })
        
        if sweep_long or sweep_long_valid:
            # Need close above swing high for BUY
            if pd.isna(swing_high):
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="mss_trigger",
                    filter_reason="No swing high detected for MSS (Market Structure Shift)",
                    context_values=context_values
                )
            if current_close <= swing_high:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="mss_trigger",
                    filter_reason=f"Close {current_close:.5f} hasn't broken swing high {swing_high:.5f}",
                    context_values=context_values
                )
        else:
            # Need close below swing low for SELL
            if pd.isna(swing_low):
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="mss_trigger",
                    filter_reason="No swing low detected for MSS (Market Structure Shift)",
                    context_values=context_values
                )
            if current_close >= swing_low:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="SMC_LIQUIDITY",
                    status="FILTERED",
                    filter_stage="mss_trigger",
                    filter_reason=f"Close {current_close:.5f} hasn't broken swing low {swing_low:.5f}",
                    context_values=context_values
                )
        
        # All filters passed!
        action = "BUY" if (sweep_long or sweep_long_valid) else "SELL"
        return DiagnosticResult(
            symbol=symbol,
            strategy="SMC_LIQUIDITY",
            status="SIGNAL",
            filter_stage=None,
            filter_reason=f"{action} signal conditions met - Asia sweep + MSS trigger",
            context_values=context_values
        )
    
    def _diagnose_btc_liquidation(
        self, 
        symbol: str, 
        timeframe: int, 
        df: pd.DataFrame
    ) -> DiagnosticResult:
        """Diagnose BTC Liquidation Raid strategy filters.
        
        Checks the full filter chain:
        1. Warmup bars (2000)
        2. Macro bias (EMA 200 4H)
        3. PDH/PDL levels exist
        4. Expansion filter (price > PDH+ATR*0.5 or < PDL-ATR*0.5)
        5. Killzone (00:00-03:00 or 13:00-16:00 UTC)
        6. Reclaim logic (price back inside range)
        7. Swing break
        8. FVG confirmation
        """
        from services.smart_money_automation.strategy_btc_liquidation_raid import (
            calculate_btc_strategy, WARMUP_BARS_M15
        )
        import numpy as np
        
        warmup_required = WARMUP_BARS_M15  # 2000
        context_values = {
            "entry_bars": len(df),
            "warmup_required": warmup_required,
            "bars_after_warmup": max(0, len(df) - warmup_required),
        }
        
        # Check 1: Warmup
        if len(df) < warmup_required:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="warmup",
                filter_reason=f"Need {warmup_required} bars warmup, have {len(df)}",
                context_values=context_values
            )
        
        # Calculate strategy indicators
        try:
            # Rename 'time' to 'timestamp' if needed
            df_calc = df.copy()
            if 'time' in df_calc.columns and 'timestamp' not in df_calc.columns:
                df_calc = df_calc.rename(columns={'time': 'timestamp'})
            
            signals_df = calculate_btc_strategy(df_calc, expansion_mode="ATR")
        except Exception as e:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="ERROR",
                filter_stage="indicators",
                error_message=f"Indicator calculation failed: {e}",
                context_values=context_values
            )
        
        # Get latest bar (after warmup)
        idx = len(signals_df) - 1
        bar = signals_df.iloc[idx]
        
        # Update context values
        context_values.update({
            "current_time": str(bar.get('timestamp', '')),
            "macro_bias": "BULLISH" if bar.get('macro_bias', 0) == 1 else ("BEARISH" if bar.get('macro_bias', 0) == -1 else "NEUTRAL"),
            "ema_200_4h": round(bar.get('ema_200_4h', 0), 2) if not pd.isna(bar.get('ema_200_4h')) else None,
            "current_close": round(bar.get('close', 0), 2),
        })
        
        # Check 2: Macro bias
        macro_bias = bar.get('macro_bias', 0)
        if macro_bias == 0 or pd.isna(bar.get('ema_200_4h')):
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="macro_bias",
                filter_reason="No macro bias (EMA 200 4H not established yet)",
                context_values=context_values
            )
        
        # Check 3: PDH/PDL levels
        pdh = bar.get('pdh', np.nan)
        pdl = bar.get('pdl', np.nan)
        context_values.update({
            "pdh": round(pdh, 2) if not pd.isna(pdh) else None,
            "pdl": round(pdl, 2) if not pd.isna(pdl) else None,
        })
        
        if pd.isna(pdh) or pd.isna(pdl):
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="pdh_pdl",
                filter_reason="Previous Day High/Low not established (need at least 2 days of data)",
                context_values=context_values
            )
        
        # Check 4: Expansion filter
        valid_long_raid = bar.get('valid_long_raid', False)
        valid_short_raid = bar.get('valid_short_raid', False)
        context_values.update({
            "valid_long_raid": bool(valid_long_raid),
            "valid_short_raid": bool(valid_short_raid),
        })
        
        # We need to check if there was a raid in recent bars, not just current
        has_recent_raid = valid_long_raid or valid_short_raid
        
        # Check 5: Killzone
        in_killzone = bar.get('in_killzone', False)
        hour_utc = bar.get('hour_utc', 0)
        context_values.update({
            "in_killzone": bool(in_killzone),
            "current_hour_utc": int(hour_utc) if not pd.isna(hour_utc) else None,
        })
        
        if not in_killzone:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="killzone",
                filter_reason=f"Not in killzone (00:00-03:00 or 13:00-16:00 UTC). Current hour: {hour_utc}",
                context_values=context_values
            )
        
        # Check expansion + reclaim together
        if macro_bias == 1:  # Looking for LONG
            reclaim_pdl = bar.get('reclaim_pdl', False)
            context_values["reclaim_pdl"] = bool(reclaim_pdl)
            
            if not valid_long_raid:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="expansion",
                    filter_reason=f"No PDL raid (price didn't sweep below PDL {pdl:.2f} with expansion)",
                    context_values=context_values
                )
            
            if not reclaim_pdl:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="reclaim",
                    filter_reason=f"Price hasn't reclaimed PDL (close must be above {pdl:.2f})",
                    context_values=context_values
                )
        else:  # Looking for SHORT (macro_bias == -1)
            reclaim_pdh = bar.get('reclaim_pdh', False)
            context_values["reclaim_pdh"] = bool(reclaim_pdh)
            
            if not valid_short_raid:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="expansion",
                    filter_reason=f"No PDH raid (price didn't sweep above PDH {pdh:.2f} with expansion)",
                    context_values=context_values
                )
            
            if not reclaim_pdh:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="reclaim",
                    filter_reason=f"Price hasn't reclaimed PDH (close must be below {pdh:.2f})",
                    context_values=context_values
                )
        
        # Check swing break
        swing_high = bar.get('swing_high', np.nan)
        swing_low = bar.get('swing_low', np.nan)
        current_close = bar.get('close', 0)
        
        context_values.update({
            "swing_high": round(swing_high, 2) if not pd.isna(swing_high) else None,
            "swing_low": round(swing_low, 2) if not pd.isna(swing_low) else None,
        })
        
        if macro_bias == 1:
            if pd.isna(swing_high) or current_close <= swing_high:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="swing_break",
                    filter_reason=f"Close {current_close:.2f} hasn't broken swing high {swing_high:.2f}",
                    context_values=context_values
                )
        else:
            if pd.isna(swing_low) or current_close >= swing_low:
                return DiagnosticResult(
                    symbol=symbol,
                    strategy="BTC_LIQUIDATION",
                    status="FILTERED",
                    filter_stage="swing_break",
                    filter_reason=f"Close {current_close:.2f} hasn't broken swing low {swing_low:.2f}",
                    context_values=context_values
                )
        
        # Check FVG confirmation
        fvg_bull = bar.get('fvg_bull', False)
        fvg_bear = bar.get('fvg_bear', False)
        context_values.update({
            "fvg_bull": bool(fvg_bull),
            "fvg_bear": bool(fvg_bear),
        })
        
        if macro_bias == 1 and not fvg_bull:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="fvg",
                filter_reason="No bullish FVG (Fair Value Gap) in recent bars",
                context_values=context_values
            )
        if macro_bias == -1 and not fvg_bear:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="fvg",
                filter_reason="No bearish FVG (Fair Value Gap) in recent bars",
                context_values=context_values
            )
        
        # Check final signal
        signal = bar.get('signal', 0)
        if signal == 0:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="final_trigger",
                filter_reason="All filters passed but no final trigger (timing mismatch)",
                context_values=context_values
            )
        
        # All filters passed!
        action = "BUY" if signal == 1 else "SELL"
        return DiagnosticResult(
            symbol=symbol,
            strategy="BTC_LIQUIDATION",
            status="SIGNAL",
            filter_stage=None,
            filter_reason=f"{action} signal conditions met - PDH/PDL raid + reclaim + swing break + FVG",
            context_values=context_values
        )
    
    def _is_cache_valid(self) -> bool:
        """Check if cache is still valid."""
        return (time.time() - self._cache_time) < self.CACHE_TTL_SECONDS
    
    def clear_cache(self):
        """Clear the diagnostic cache."""
        self._cache.clear()
        self._cache_time = 0.0
