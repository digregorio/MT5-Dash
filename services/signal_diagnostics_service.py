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
        
        # Use higher of config value or strategy-specific minimum
        # This ensures diagnostic matches what scanner would use
        config_candles = int(sm_config.get('default_candles_count', 2000))
        
        # Strategy-specific minimums (from modes.py warmup_bars)
        strategy_minimums = {
            'IVRStrategy': 600,
            'IVRScalpStrategy': 300,
            'SMCLiquidityRaidsStrategy': 1800,
            'BTCLiquidationRaidStrategy': 10100,
        }
        strategy_min = strategy_minimums.get(strategy_name, 600)
        candles = max(config_candles, strategy_min)
        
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
        """Diagnose SMC Liquidity Raids strategy filters."""
        # Simplified diagnosis - just check warmup for now
        context_values = {
            "entry_bars": len(df),
            "warmup_required": 1700,
        }
        
        if len(df) < 1700:
            return DiagnosticResult(
                symbol=symbol,
                strategy="SMC_LIQUIDITY",
                status="FILTERED",
                filter_stage="warmup",
                filter_reason=f"Need 1700 bars warmup, have {len(df)}",
                context_values=context_values
            )
        
        # For now, return a placeholder
        return DiagnosticResult(
            symbol=symbol,
            strategy="SMC_LIQUIDITY",
            status="FILTERED",
            filter_stage="not_implemented",
            filter_reason="Full SMC diagnostics not yet implemented",
            context_values=context_values
        )
    
    def _diagnose_btc_liquidation(
        self, 
        symbol: str, 
        timeframe: int, 
        df: pd.DataFrame
    ) -> DiagnosticResult:
        """Diagnose BTC Liquidation Raid strategy filters."""
        context_values = {
            "entry_bars": len(df),
            "warmup_required": 1700,  # Similar to SMC Liquidity
        }
        
        # No symbol filter - strategy can be applied to any asset
        # User will manually assess if signals are pertinent
        
        if len(df) < 1700:
            return DiagnosticResult(
                symbol=symbol,
                strategy="BTC_LIQUIDATION",
                status="FILTERED",
                filter_stage="warmup",
                filter_reason=f"Need 1700 bars warmup, have {len(df)}",
                context_values=context_values
            )
        
        return DiagnosticResult(
            symbol=symbol,
            strategy="BTC_LIQUIDATION",
            status="FILTERED",
            filter_stage="not_implemented",
            filter_reason="Full BTC Liquidation diagnostics not yet implemented",
            context_values=context_values
        )
    
    def _is_cache_valid(self) -> bool:
        """Check if cache is still valid."""
        return (time.time() - self._cache_time) < self.CACHE_TTL_SECONDS
    
    def clear_cache(self):
        """Clear the diagnostic cache."""
        self._cache.clear()
        self._cache_time = 0.0
