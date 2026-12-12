"""Backtest Engine - Core simulation loop and logic"""
import logging
import math
import MetaTrader5 as mt5
import pandas as pd
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime, timedelta, timezone

from services.economics_policy import ECONOMICS_VERSION, default_economics_policy
from .models import Trade, BacktestResult
from .metrics import calculate_metrics, create_empty_result
from .profit import calculate_trade_profit
from .strategy_registry import get_strategy_config, is_registered_strategy

# Optional imports - may not be available in all environments
try:
    from utils.mt5_data_validator import MT5DataValidator, alert_zero_trades
    HAS_DATA_VALIDATOR = True
except ImportError:
    HAS_DATA_VALIDATOR = False

# Strategy imports (used for isinstance checks)
from services.smart_money_automation.strategy import StandardSMCStrategy
from services.smart_money_automation.models import TradingSignal
from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_automation import SmartMoneyAutomation
from services.smart_money_service import SmartMoneyService

# Persistent indicator cache for disk persistence (optional)
try:
    from services.indicator_cache_service import get_indicator_cache
    HAS_INDICATOR_CACHE = True
except ImportError:
    HAS_INDICATOR_CACHE = False

logger = logging.getLogger(__name__)

# Bars per day for each timeframe (approximate, forex 24h market)
BARS_PER_DAY = {
    mt5.TIMEFRAME_M1: 1440,
    mt5.TIMEFRAME_M5: 288,
    mt5.TIMEFRAME_M15: 96,
    mt5.TIMEFRAME_M30: 48,
    mt5.TIMEFRAME_H1: 24,
    mt5.TIMEFRAME_H4: 6,
    mt5.TIMEFRAME_D1: 1,
}


def calculate_warmup_days(timeframe: int, warmup_bars: int, buffer_factor: float = 1.5) -> int:
    """Calculate how many extra days to fetch for warmup period.
    
    Args:
        timeframe: MT5 timeframe constant
        warmup_bars: Number of bars needed for warmup
        buffer_factor: Safety multiplier to account for weekends/gaps (default 1.5)
        
    Returns:
        Number of days to fetch before start_date
    """
    bars_per_day = BARS_PER_DAY.get(timeframe, 96)  # Default to M15
    days_needed = (warmup_bars / bars_per_day) * buffer_factor
    return max(1, int(days_needed) + 1)  # At least 1 day, round up

class BacktestEngine:
    """Core engine for running backtests"""
    
    # Class-level context cache for performance optimization
    # Stores {"symbol_timeframe": df_context_with_indicators}
    _context_cache = {}
    _cache_strategy_name = None  # Track which strategy's indicators are cached
    
    def __init__(self, smart_money_service, asset_service, economics_policy=None):
        self.smart_money_service = smart_money_service
        self.asset_service = asset_service
        self.economics_policy = (
            economics_policy if economics_policy is not None else default_economics_policy()
        )
        # B7/§5.9: cache is per instance, never a shared class-level dict.
        self._context_cache = {}
        self._cache_strategy_name = None
        self._backtest_states = {}

    def _reset_run_state(self) -> None:
        """Clear per-run caches and states (B7/§5.9)."""
        self._context_cache = {}
        self._cache_strategy_name = None
        self._backtest_states = {}

    def _analysis_start_index(self, df: pd.DataFrame, user_start_date: datetime) -> int:
        """B2/§5.6: first eligible bar is the first bar on/after from.

        If no bar is on/after from, return len(df) so the loop is empty rather
        than counting warmup bars.
        """
        times = pd.to_datetime(df["time"])
        mask = times >= pd.Timestamp(user_start_date)
        if not mask.any():
            return len(df)
        return int(mask.idxmax())

    def _ensure_non_empty_after_resample(self, df: pd.DataFrame) -> pd.DataFrame:
        """B11: an empty resample/dropna is an error, never a silent empty result."""
        if df is None or df.empty:
            raise ValueError("dropna/resample produced an empty dataframe")
        return df
    
    @classmethod
    def clear_context_cache(cls):
        """Clear the context cache (call when strategy changes or app restarts)"""
        cls._context_cache.clear()
        cls._cache_strategy_name = None
        # Also clear persistent cache
        if HAS_INDICATOR_CACHE:
            try:
                get_indicator_cache().invalidate()
            except (ImportError, AttributeError):
                pass
        logger.info("Context cache cleared")

    def run(self, symbol: str, timeframe: int, 
            start_date: datetime, end_date: datetime,
            initial_balance: float = 10000.0,
            volume: float = 0.10,
            min_confluence_score: Optional[int] = 60,
            spread_points: float = 0.0,
            strategy: Optional[object] = None,
            progress_callback: Optional[Callable[[int, int, str], None]] = None,
            sl_tp_config: Optional[Dict] = None,
            bars: Optional[List[Dict]] = None,
            bars_provider: Optional[Callable[[], List[Dict]]] = None,
            rf_annual: float = 0.0) -> BacktestResult:
        """Run backtest simulation.

        Args:
            sl_tp_config: Optional TP/SL config dict with mode, multipliers, etc.
            bars: ADR-1 injected bars (list of dicts); bypasses MT5 fetch.
            bars_provider: lazy alternative to ``bars``; called once.
            rf_annual: constant annual risk-free rate used by Sharpe v1.
        """
        
        # B7/§5.9: every run starts with fresh caches and strategy state.
        self._reset_run_state()

        # Normalize symbol name (case-insensitive matching)
        try:
            from utils.symbol_validator import normalize_symbol
            original_symbol = symbol
            symbol = normalize_symbol(symbol)
            if symbol != original_symbol:
                logger.info(f"Symbol normalized: '{original_symbol}' -> '{symbol}'")
        except ImportError:
            pass  # Validator not available, use original
        
        logger.info(f"Starting backtest for {symbol} from {start_date} to {end_date}")
        
        if progress_callback:
            progress_callback(0, 100, "Initializing backtest...")
        
        # Ensure dates are timezone-naive
        if start_date.tzinfo is not None:
            start_date = start_date.replace(tzinfo=None)
        if end_date.tzinfo is not None:
            end_date = end_date.replace(tzinfo=None)
        
        # Store original dates for result reporting
        user_start_date = start_date
        user_end_date = end_date
        
        # SMART WARMUP: Calculate extra days needed for indicator stabilization
        # This ensures the user's requested period is fully analyzed
        warmup_bars = 500  # Default, will be overridden by strategy if available
        if strategy and hasattr(strategy, 'warmup_bars'):
            warmup_bars = strategy.warmup_bars
        
        # CRITICAL: Reset strategy state for fresh backtest
        # This prevents state accumulation bugs where filters (daily limits, cooldowns)
        # persist incorrectly across long backtests or batch runs
        if strategy and hasattr(strategy, 'reset'):
            strategy.reset()
            logger.info(f"Strategy state reset for clean backtest")
        
        warmup_days = calculate_warmup_days(timeframe, warmup_bars)
        warmup_start = start_date - timedelta(days=warmup_days)
        
        logger.info(f"Smart Warmup: Fetching {warmup_days} extra days (from {warmup_start.date()}) for {warmup_bars} bar warmup")
        
        # Get historical data WITH warmup period. ADR-1: injected bars bypass
        # the MT5/FAKE_DATA path; otherwise the current behavior is preserved.
        if bars is None and bars_provider is not None:
            bars = bars_provider()
        if bars is not None:
            df = pd.DataFrame(list(bars))
        else:
            df = self._get_historical_data(symbol, timeframe, warmup_start, end_date, progress_callback)

        # Capture account and symbol economics once, before any simulated trade.
        economics = {
            "economics_version": ECONOMICS_VERSION,
            "economics_basis": "blocked",
            "economics_reason": "account_info_unavailable",
            "evidence": None,
            "evidence_scope": None,
            "directional": False,
            "costs": "gross",
            "spread_points": spread_points,
            "account_currency": None,
            "symbol_info_snapshot": None,
        }

        def _failed_economics(error_code, error_msg, reason):
            economics["economics_basis"] = "blocked"
            economics["economics_reason"] = reason
            logger.error(error_msg)
            return create_empty_result(
                symbol, timeframe, user_start_date, user_end_date,
                error=error_msg, error_code=error_code, economics=economics,
            )

        try:
            account_info = mt5.account_info()
        except Exception as exc:
            return _failed_economics(
                "ACCOUNT_INFO_UNAVAILABLE",
                f"Cannot read MT5 account info for '{symbol}': {exc}",
                "account_info_unavailable",
            )
        if account_info is None:
            return _failed_economics(
                "ACCOUNT_INFO_UNAVAILABLE",
                f"Cannot run '{symbol}' without MT5 account info",
                "account_info_unavailable",
            )

        server = str(getattr(account_info, "server", "") or "").strip()
        raw_account_currency = str(getattr(account_info, "currency", "") or "").strip()
        if not server or not raw_account_currency:
            return _failed_economics(
                "ACCOUNT_INFO_UNAVAILABLE",
                f"MT5 account server/currency is required for '{symbol}'",
                "account_info_unavailable",
            )
        account_currency = raw_account_currency.upper()
        economics["account_currency"] = account_currency

        import time as _time
        if not mt5.symbol_select(symbol, True):
            logger.warning(f"Could not select {symbol} in Market Watch")
        _time.sleep(0.05)  # Brief pause for MT5 to refresh
        symbol_info = mt5.symbol_info(symbol)

        if symbol_info is not None:
            point = getattr(symbol_info, "point", None)
            contract_size = getattr(symbol_info, "trade_contract_size", None)
            tick_value = getattr(symbol_info, "trade_tick_value", None)
            tick_size = getattr(symbol_info, "trade_tick_size", None)
            tick_value_profit = getattr(symbol_info, "trade_tick_value_profit", None)
            tick_value_loss = getattr(symbol_info, "trade_tick_value_loss", None)
            volume_min = getattr(symbol_info, "volume_min", None)
            volume_step = getattr(symbol_info, "volume_step", None)
            profit_currency = str(getattr(symbol_info, "currency_profit", "") or "").strip()
            economics["symbol_info_snapshot"] = {
                "point": point,
                "trade_contract_size": contract_size,
                "trade_tick_size": tick_size,
                "trade_tick_value": tick_value,
                "trade_tick_value_profit": tick_value_profit,
                "trade_tick_value_loss": tick_value_loss,
                "volume_min": volume_min,
                "volume_step": volume_step,
                "currency_profit": profit_currency,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }

        try:
            resolution = self.economics_policy.resolve(symbol, server, account_currency)
            if not isinstance(resolution, dict):
                raise TypeError("policy resolution must be a dict")
        except Exception as exc:
            logger.error(f"Invalid economics policy for '{symbol}': {exc}")
            resolution = {
                "economics_version": ECONOMICS_VERSION,
                "economics_basis": "blocked",
                "economics_reason": "invalid_policy",
                "evidence": None,
                "evidence_scope": None,
                "directional": False,
            }
        for field in (
            "economics_version", "economics_basis", "economics_reason",
            "evidence", "evidence_scope", "directional",
        ):
            if field in resolution:
                economics[field] = resolution[field]

        def _positive(value):
            try:
                return math.isfinite(value) and value > 0
            except (TypeError, ValueError):
                return False

        if symbol_info is None:
            return _failed_economics(
                "SYMBOL_INFO_UNAVAILABLE",
                f"Cannot get symbol info for '{symbol}'",
                "symbol_info_unavailable",
            )
        if not _positive(tick_size):
            return _failed_economics(
                "SYMBOL_INFO_UNAVAILABLE",
                f"Symbol '{symbol}' has invalid trade_tick_size: {tick_size!r}",
                "invalid_tick_size",
            )
        if not _positive(tick_value):
            return _failed_economics(
                "SYMBOL_INFO_UNAVAILABLE",
                f"Symbol '{symbol}' has invalid trade_tick_value: {tick_value!r}",
                "invalid_tick_value",
            )
        if not profit_currency:
            return _failed_economics(
                "SYMBOL_INFO_UNAVAILABLE",
                f"Symbol '{symbol}' has no currency_profit",
                "missing_profit_currency",
            )
        if not all(_positive(value) for value in (
            point, contract_size, volume_min, volume_step,
        )):
            return _failed_economics(
                "SYMBOL_INFO_UNAVAILABLE",
                f"Symbol '{symbol}' has incomplete contract/volume metadata",
                "invalid_symbol_metadata",
            )
        if economics.get("economics_basis") != "verified_metadata":
            reason = economics.get("economics_reason") or "invalid_policy"
            return _failed_economics(
                "ECONOMICS_UNVERIFIED",
                f"Economics policy rejected '{symbol}': {reason}",
                reason,
            )
        if economics.get("directional") and not all(
            _positive(value) for value in (tick_value_profit, tick_value_loss)
        ):
            return _failed_economics(
                "DIRECTIONAL_TICK_VALUES_REQUIRED",
                f"Directional symbol '{symbol}' requires positive profit/loss tick values",
                "directional_tick_values_required",
            )

        logger.info(
            f"✓ {symbol}: tick_val={tick_value:.6f} (currency={profit_currency}), "
            f"tick_size={tick_size}, contract={contract_size}, vol_min={volume_min}; "
            f"economics={economics['economics_basis']}"
        )

        if df.empty:
            return create_empty_result(
                symbol, timeframe, user_start_date, user_end_date, economics=economics,
            )
        
        # Find index where user's analysis period starts (B2/§5.6).
        # Warmup bars never generate counted signals/trades.
        df['time'] = pd.to_datetime(df['time'])
        analysis_start_idx = self._analysis_start_index(df, user_start_date)
        
        logger.info(f"Analysis starts at index {analysis_start_idx} (bar at {df.iloc[analysis_start_idx]['time'] if analysis_start_idx < len(df) else 'N/A'})")
            
        # Initialize state
        balance = initial_balance
        equity = initial_balance
        trades: List[Trade] = []
        open_trade: Optional[Trade] = None
        equity_curve: List[Tuple[datetime, float]] = [(start_date, initial_balance)]
        peak_equity = initial_balance
        max_drawdown = 0.0
        max_drawdown_pct = 0.0
        max_ohlc_adverse_drawdown = 0.0
        
        signals_generated = 0
        signals_accepted = 0
        
        # Pre-calculate indicators using Strategy Registry (MTF & Performance Optimization)
        # Avoids O(N^2) indicator calculation inside the loop
        # Note: Imports moved to module top for performance
        has_validator = HAS_DATA_VALIDATOR
        
        # Context data for MTF strategies (unified via registry)
        df_context = None
        strategy_config = get_strategy_config(strategy)
        
        # Protocol-based Strategy Initialization (Generic)
        if hasattr(strategy, 'prepare_data'):
            logger.info(f"Initializing protocol-based strategy: {type(strategy).__name__}")
            try:
                # Prepare data (calculate indicators/signals)
                # We don't overwrite df here as strategy might store its own state, 
                # but we pass the engine's df which has everything needed.
                strategy.prepare_data(df)
            except (AttributeError, TypeError, ValueError) as e:
                logger.error(f"Failed to prepare data for strategy: {e}", exc_info=True)
        
        if strategy_config and strategy_config.strategy_type == 'mtf':
            strategy_name = type(strategy).__name__
            logger.info(f"Pre-calculating MTF indicators for {strategy_name}...")
            
            # Resolve Context Timeframe (Dynamic Support)
            context_tf = strategy_config.context_timeframe
            # Check if strategy instance has a specific config (e.g. IVRStrategy ModeConfig)
            if hasattr(strategy, 'config') and hasattr(strategy.config, 'context_timeframe'):
                context_tf = strategy.config.context_timeframe
            
            # 1. Calculate Entry Indicators on main DF
            entry_method = getattr(strategy, strategy_config.entry_indicator_method, None)
            if entry_method:
                df = entry_method(df)
            
            # 2. Fetch and Calculate Context Indicators (WITH CACHING)
            # Cache key: symbol_contextTF (e.g., "AUS200Cash_H4")
            cache_key = f"{symbol}_{context_tf}"
            
            # Clear cache if strategy changed (different indicator calculations)
            if BacktestEngine._cache_strategy_name != strategy_name:
                BacktestEngine._context_cache.clear()
                BacktestEngine._cache_strategy_name = strategy_name
                logger.info(f"Context cache reset for new strategy: {strategy_name}")
            
            # Check cache first (memory, then disk, then fetch)
            if cache_key in BacktestEngine._context_cache:
                df_context = BacktestEngine._context_cache[cache_key]
                logger.info(f"Context Cache HIT (memory): {cache_key} ({len(df_context)} bars)")
            else:
                # Try persistent disk cache (for instant warmup after app restart)
                disk_cached = False
                if HAS_INDICATOR_CACHE:
                    try:
                        persistent_cache = get_indicator_cache()
                        disk_key = f"{strategy_name}_context_{symbol}_{context_tf}"
                        df_from_disk = persistent_cache.get_cached_indicators(disk_key)
                        if df_from_disk is not None and not df_from_disk.empty:
                            df_context = df_from_disk
                            BacktestEngine._context_cache[cache_key] = df_context
                            disk_cached = True
                            logger.info(f"Context Cache HIT (disk): {cache_key} ({len(df_context)} bars)")
                    except (AttributeError, KeyError) as e:
                        logger.debug(f"Disk cache error: {e}")
                
                if not disk_cached:
                    # FULL CONVERGENCE: Fetch ALL available context data for EMA convergence
                    context_start = datetime(2010, 1, 1)  # Request from far past
                    logger.info(f"Context Cache MISS: Fetching full history for {cache_key}...")
                    
                    df_context = self._get_historical_data(
                        symbol, context_tf, context_start, end_date, None
                    )
                    
                    if not df_context.empty:
                        logger.info(f"Fetched {len(df_context)} bars (from {df_context.iloc[0]['time']})")
                        context_method = getattr(strategy, strategy_config.context_indicator_method, None)
                        if context_method:
                            df_context = context_method(df_context)
                        
                        # Store in memory cache
                        BacktestEngine._context_cache[cache_key] = df_context
                        
                        # Store in persistent disk cache
                        if HAS_INDICATOR_CACHE:
                            try:
                                disk_key = f"{strategy_name}_context_{symbol}_{context_tf}"
                                get_indicator_cache().save_indicators(disk_key, df_context, strategy)
                            except (OSError, IOError, KeyError) as e:
                                logger.debug(f"Failed to persist cache: {e}")
                        
                        logger.info(f"Cached context for {cache_key}")
                    else:
                        logger.error(f"Failed to fetch context data for {strategy_name}!")
            
            # Validate data after indicator calculation
            if not df_context.empty and has_validator:
                is_valid, report = MT5DataValidator.validate_for_strategy(df, df_context, symbol)
                if not is_valid:
                    logger.error(f"Data validation failed for {symbol}: {report}")
        
        # Service management
        from services.smart_money_service import SmartMoneyService
        backtest_smart_money_service = SmartMoneyService(self.asset_service)
        original_smart_money_service = self.smart_money_service
        self.smart_money_service = backtest_smart_money_service
        
        # Helper function to validate and round volume
        def validate_volume(vol):
            if vol < volume_min:
                logger.warning(f"Volume {vol} below minimum {volume_min} for {symbol}, adjusting")
                return volume_min
            # Round to nearest step
            return round(vol / volume_step) * volume_step
        
        def _update_intrabar_adverse(trade, high, low):
            """Track adverse OHLC excursion separately from close drawdown."""
            nonlocal max_ohlc_adverse_drawdown
            if trade is None:
                return
            adverse_price = low if trade.action == "BUY" else high
            unrealized = calculate_trade_profit(
                trade=trade, exit_price=adverse_price, tick_size=tick_size,
                tick_value=tick_value, contract_size=contract_size,
                spread_points=spread_points, point=point,
                tick_value_profit=tick_value_profit, tick_value_loss=tick_value_loss,
            )
            adverse_equity = balance + unrealized
            max_ohlc_adverse_drawdown = max(
                max_ohlc_adverse_drawdown, peak_equity - adverse_equity,
            )

        def _record_bar_close(index):
            """B4b epilogue: one MTM point per bar, even across continues."""
            nonlocal equity, peak_equity, max_drawdown, max_drawdown_pct
            candle = df.iloc[index]
            if open_trade is not None:
                unrealized = calculate_trade_profit(
                    trade=open_trade, exit_price=float(candle["close"]),
                    tick_size=tick_size, tick_value=tick_value,
                    contract_size=contract_size, spread_points=spread_points,
                    point=point, tick_value_profit=tick_value_profit,
                    tick_value_loss=tick_value_loss,
                )
                equity = balance + unrealized
            else:
                equity = balance
            if equity > peak_equity:
                peak_equity = equity
            drawdown = peak_equity - equity
            dd_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0.0
            max_drawdown = max(max_drawdown, drawdown)
            max_drawdown_pct = max(max_drawdown_pct, dd_pct)
            self._upsert_equity_point(equity_curve, pd.to_datetime(candle["time"]), equity)

        def _indices_with_close_epilogue():
            # Resuming the generator records the previous bar regardless of
            # whether its body ended normally or via ``continue``.
            previous = None
            for index in range(max(50, analysis_start_idx), len(df)):
                if previous is not None:
                    _record_bar_close(previous)
                previous = index
                yield index
            if previous is not None:
                _record_bar_close(previous)

        # Process loop
        total_candles = len(df) - 50
        processed = 0
        
        if progress_callback:
            progress_callback(0, total_candles, f"Processing {total_candles} candles...")
        
        # Dynamic progress update frequency based on data size
        progress_update_interval = 100 if total_candles > 10000 else 10
            
        for i in _indices_with_close_epilogue():
            processed += 1
            if progress_callback and (processed % progress_update_interval == 0 or processed == 1):
                progress_pct = (processed / total_candles) * 100 if total_candles > 0 else 0
                msg = f"Processing {processed}/{total_candles} ({progress_pct:.1f}%) - Signals: {signals_generated} | Trades: {len(trades)}"
                progress_callback(processed, total_candles, msg)
                
            current_candle = df.iloc[i]
            current_time = pd.to_datetime(current_candle['time'])
            current_price = current_candle['close']
            high = current_candle['high']
            low = current_candle['low']
            _update_intrabar_adverse(open_trade, high, low)
            
            # Prepare data slice
            # Performance Optimization: Skip SMC calculation for registered MTF strategies (they use pre-calculated indicators)
            is_registered_mtf = strategy_config is not None and strategy_config.strategy_type == 'mtf'
            
            if is_registered_mtf:
                smart_money_data = {} # Not used by registered MTF strategies
            else:
                df_upto_current = df.iloc[:i+1].copy()
                smart_money_data = self._get_smart_money_data_for_backtest(symbol, timeframe, df_upto_current)
                # N3: when SMC calculation fails, still manage the open trade's
                # price exits (SL/TP) instead of skipping the whole bar.
                if not smart_money_data and not open_trade:
                    continue
                
            # Exit Logic
            if open_trade:
                exit_reason = None
                exit_price = None
                
                # Use StandardSMCStrategy exit logic if available
                # Strategy imports moved to module top for performance
                
                if isinstance(strategy, StandardSMCStrategy):
                    try:
                        state_key = f"{symbol}_{timeframe}"
                        if hasattr(self, '_backtest_states') and state_key in self._backtest_states:
                            state = self._backtest_states[state_key]
                            
                            # Convert Trade to TradingSignal for check_exit
                            trade_signal = TradingSignal(
                                symbol=open_trade.symbol,
                                action=open_trade.action,
                                entry_price=open_trade.entry_price,
                                stop_loss=open_trade.stop_loss,
                                take_profit=open_trade.take_profit,
                                timeframe=str(timeframe),
                                confluences=[],
                                confluence_score=0,
                                timestamp=open_trade.entry_time
                            )
                            
                            exit_reason = strategy.check_exit(
                                trade=trade_signal,
                                state=state,
                                current_price=current_price,
                                current_time=current_time
                            )
                            
                            if exit_reason:
                                if exit_reason == "SL":
                                    exit_price = open_trade.stop_loss
                                elif exit_reason == "TP":
                                    exit_price = open_trade.take_profit
                                else:
                                    exit_price = current_price
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"StandardSMCStrategy exit check error: {e}", exc_info=True)
                        # Fallback to basic exit check
                        exit_reason, exit_price = self._check_exit_conditions(open_trade, high, low, current_price)
                else:
                    # Protocol-based strategy exit check (e.g., LMVProtocolStrategy)
                    # Check if strategy has custom check_exit() method
                    if hasattr(strategy, 'check_exit') and callable(getattr(strategy, 'check_exit', None)):
                        try:
                            exit_reason = strategy.check_exit(
                                trade=open_trade,
                                df_entry=df,
                                idx=i,
                                current_bar=current_candle.to_dict()
                            )
                            if exit_reason:
                                if exit_reason == "SL":
                                    exit_price = open_trade.stop_loss
                                elif exit_reason == "TP":
                                    exit_price = open_trade.take_profit
                                else:
                                    exit_price = current_price
                        except (AttributeError, TypeError, ValueError) as e:
                            logger.error(f"Protocol strategy exit check error: {e}", exc_info=True)
                            exit_reason, exit_price = self._check_exit_conditions(open_trade, high, low, current_price)
                    else:
                        # Standard exit check (SL/TP only)
                        exit_reason, exit_price = self._check_exit_conditions(open_trade, high, low, current_price)
                
                if exit_reason:
                    balance, equity, peak_equity, max_drawdown, max_drawdown_pct = self._close_trade(
                        open_trade, current_time, exit_price, exit_reason,
                        balance=balance, peak_equity=peak_equity,
                        max_drawdown=max_drawdown, max_drawdown_pct=max_drawdown_pct,
                        equity_curve=equity_curve, tick_size=tick_size,
                        tick_value=tick_value, contract_size=contract_size,
                        spread_points=spread_points, point=point,
                        tick_value_profit=tick_value_profit,
                        tick_value_loss=tick_value_loss,
                    )
                    trades.append(open_trade)
                    open_trade = None
            
            # Entry Logic
            if open_trade is None:
                # Check if strategy is StandardSMCStrategy (new architecture)
                # Strategy imports moved to module top for performance
                
                if isinstance(strategy, StandardSMCStrategy):
                    # Use new SMCState-based strategy
                    try:
                        state_key = f"{symbol}_{timeframe}"
                        if hasattr(self, '_backtest_states') and state_key in self._backtest_states:
                            state = self._backtest_states[state_key]
                            
                            signal = strategy.check_entry(
                                state=state,
                                current_price=current_price,
                                current_time=current_time,
                                symbol=symbol,
                                timeframe=timeframe,
                                df=df_upto_current
                            )
                            
                            if signal and signal.confluence_score >= (min_confluence_score or 60):
                                signals_generated += 1
                                signals_accepted += 1
                                
                                open_trade = Trade(
                                    symbol=symbol,
                                    action=signal.action,
                                    entry_time=current_time,
                                    entry_price=signal.entry_price,
                                    exit_time=None,
                                    exit_price=None,
                                    stop_loss=signal.stop_loss,
                                    take_profit=signal.take_profit,
                                    volume=validate_volume(signal.volume or volume)
                                )
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"StandardSMCStrategy error: {e}", exc_info=True)
                        continue
                
                # REGISTERED MTF STRATEGY - uses registry for unified handling
                elif strategy_config and strategy_config.strategy_type == 'mtf':
                    try:
                        if df_context is None or df_context.empty:
                            logger.error(f"Missing context data for {type(strategy).__name__}")
                            continue
                        
                        # Build kwargs dynamically from registry config
                        entry_kwargs = {
                            strategy_config.entry_df_name: df,
                            strategy_config.context_df_name: df_context,
                            'symbol': symbol,
                            'idx': i
                        }
                        
                        signal = strategy.check_entry(**entry_kwargs)
                        
                        if signal:
                            signals_generated += 1
                            signals_accepted += 1
                            
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price,
                                exit_time=None,
                                exit_price=None,
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit,
                                volume=validate_volume(signal.volume or volume)
                            )
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"{type(strategy).__name__} error: {e}", exc_info=True)
                        continue
                
                # PROTOCOL-BASED STRATEGY (BacktestStrategy)
                elif hasattr(strategy, 'check_entry'):
                    try:
                        # Protocol: check_entry(df_entry, [df_context], idx, symbol)
                        signal = strategy.check_entry(
                            df_entry=df,
                            idx=i,
                            symbol=symbol
                        )
                        
                        if signal:
                            signals_generated += 1
                            signals_accepted += 1
                            
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price,
                                exit_time=None,
                                exit_price=None,
                                volume=validate_volume(signal.volume or volume),
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit
                            )
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"Protocol strategy entry error: {e}", exc_info=True)
                        continue
                
                # STRATEGY-BASED ENTRY (legacy Strategy interface)
                elif strategy:
                    # Enrich context with ATR (simple approx or calc)
                    # For now using simple High-Low range as proxy or 0
                    current_atr = high - low # Fallback
                    
                    # Helper to get value from dict or object
                    def get_val(item, key):
                        if isinstance(item, dict):
                            return item.get(key)
                        return getattr(item, key, None)
                    
                    def get_bias_name(item):
                        bias = get_val(item, 'bias')
                        if hasattr(bias, 'name'):
                            return bias.name
                        return str(bias)

                    context = {
                        'smart_money_data': {
                            'swing_structure': smart_money_data['swing_structure'],
                            'internal_structure': smart_money_data['internal_structure'],
                            'swing_order_blocks': [
                                {
                                    'high': get_val(ob, 'high'), 
                                    'low': get_val(ob, 'low'), 
                                    'bias': get_bias_name(ob),
                                    'mitigated': get_val(ob, 'mitigated'), 
                                    'time': get_val(ob, 'time')
                                } for ob in smart_money_data.get('swing_order_blocks', [])
                            ],
                            'internal_order_blocks': [
                                {
                                    'high': get_val(ob, 'high'), 
                                    'low': get_val(ob, 'low'), 
                                    'bias': get_bias_name(ob),
                                    'mitigated': get_val(ob, 'mitigated'), 
                                    'time': get_val(ob, 'time')
                                } for ob in smart_money_data.get('internal_order_blocks', [])
                            ],
                            'fair_value_gaps': [
                                {
                                    'top': get_val(fvg, 'top'), 
                                    'bottom': get_val(fvg, 'bottom'), 
                                    'bias': get_bias_name(fvg),
                                    'mitigated': get_val(fvg, 'mitigated'), 
                                    'time': get_val(fvg, 'time')
                                } for fvg in smart_money_data.get('fair_value_gaps', [])
                            ],
                            'premium_discount_zones': smart_money_data.get('premium_discount_zones', {})
                        },
                        'symbol': symbol,
                        'timeframe': timeframe,
                        'atr': current_atr
                    }
                    
                    try:
                        signal = strategy.on_bar(current_candle.to_dict(), context)
                        
                        if signal and signal.action in ["BUY", "SELL"]:
                            signals_generated += 1
                            signals_accepted += 1
                            
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.price,
                                exit_time=None,
                                exit_price=None,
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit,
                                volume=validate_volume(volume)
                            )
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"Strategy error: {e}", exc_info=True)
                        continue
                
                # LEGACY AUTOMATION ENTRY
                else: 
                    # SmartMoneyAutomation imported at module top
                    automation = SmartMoneyAutomation(self.smart_money_service, None, None)
                    automation.min_confluence_score = min_confluence_score or 60
                    automation.default_volume = volume
                    
                    try:
                        signal = automation.generate_signal(symbol, timeframe, smart_money_data)
                        
                        if signal and signal.confluence_score >= (min_confluence_score or 60):
                            signals_generated += 1
                            signals_accepted += 1
                            
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price_smart if signal.entry_price_smart else current_price,
                                exit_time=None,
                                exit_price=None,
                                stop_loss=signal.stop_loss_advanced or signal.stop_loss,
                                take_profit=signal.take_profit_advanced or signal.take_profit,
                                volume=validate_volume(signal.volume or volume)
                            )
                    except (AttributeError, TypeError, ValueError):
                        continue
            
        # Restore service
        self.smart_money_service = original_smart_money_service
        
        # Close remaining trade through the same B4a path as a normal close.
        if open_trade:
            last_price = df.iloc[-1]['close']
            balance, equity, peak_equity, max_drawdown, max_drawdown_pct = self._close_trade(
                open_trade, df.iloc[-1]['time'], last_price, "END",
                balance=balance, peak_equity=peak_equity,
                max_drawdown=max_drawdown, max_drawdown_pct=max_drawdown_pct,
                equity_curve=equity_curve, tick_size=tick_size,
                tick_value=tick_value, contract_size=contract_size,
                spread_points=spread_points, point=point,
                tick_value_profit=tick_value_profit, tick_value_loss=tick_value_loss,
            )
            trades.append(open_trade)
            open_trade = None
            
        # Calculate metrics (use user's original dates for reporting)
        result = calculate_metrics(
            symbol, timeframe, user_start_date, user_end_date,
            initial_balance, balance, trades, equity_curve,
            max_drawdown, max_drawdown_pct,
            max_ohlc_adverse_drawdown=max_ohlc_adverse_drawdown,
            rf_annual=rf_annual,
            economics=economics,
        )
        
        # Alert if zero trades (defensive instrumentation)
        if result.total_trades == 0 and "FAKE_DATA" not in symbol:
            if HAS_DATA_VALIDATOR:
                tf_name = {mt5.TIMEFRAME_M5: 'M5', mt5.TIMEFRAME_M15: 'M15', 
                          mt5.TIMEFRAME_H1: 'H1', mt5.TIMEFRAME_H4: 'H4'}.get(timeframe, str(timeframe))
                strategy_name = type(strategy).__name__ if strategy else 'Legacy'
                alert_zero_trades(symbol, tf_name, len(df), strategy_name)
            else:
                logger.warning(f"Zero trades generated for {symbol} - consider running diagnostic")
        
        return result

    def _get_historical_data(self, symbol, timeframe, start, end, cb):
        """Fetch historical data"""
        try:
            # FAKE DATA SUPPORT
            if "FAKE_DATA" in symbol:
                from utils.fake_data import generate_fake_market_data
                
                # Determine timeframe from request or symbol name
                tf_minutes = 15
                if timeframe == mt5.TIMEFRAME_M5: tf_minutes = 5
                elif timeframe == mt5.TIMEFRAME_H1: tf_minutes = 60
                elif timeframe == mt5.TIMEFRAME_H4: tf_minutes = 240
                
                # CONSISTENCY FIX:
                # Always generate M15 data as base, then aggregate if needed.
                # This ensures H4 and M15 are correlated.
                
                base_start = start - timedelta(days=5) # Buffer
                
                # Generate high-res base data (M15)
                logger.info(f"Generating BASE FAKE DATA (M15) for {symbol}...")
                df_base = generate_fake_market_data(
                    symbol=symbol,
                    timeframe_minutes=15,
                    num_bars=10000, # Large enough to cover range
                    start_date=base_start
                )
                
                if tf_minutes == 15:
                    df = df_base
                else:
                    # Resample to target timeframe
                    rule = f'{tf_minutes}min'
                    logger.info(f"Resampling fake data to {rule}...")
                    
                    df_base.set_index('time', inplace=True)
                    df_resampled = df_base.resample(rule).agg({
                        'open': 'first',
                        'high': 'max',
                        'low': 'min',
                        'close': 'last',
                        'tick_volume': 'sum',
                        'spread': 'mean',
                        'real_volume': 'sum'
                    }).dropna()
                    df_resampled.reset_index(inplace=True)
                    # B11: empty resample/dropna must raise, never return an
                    # empty dataframe that becomes a silent "0 trades" result.
                    df = self._ensure_non_empty_after_resample(df_resampled)
                
                    df = df_resampled
                
                # Filter by date range
                df = df[(df['time'] >= start) & (df['time'] <= end)].copy()
                df = df.sort_values('time').reset_index(drop=True)
                
                # FIX: Ensure types match MT5 standard to prevent DTypePromotionError in iloc
                # MT5: spread (int), tick_volume (int/uint), others float
                # We cast to standard types to ensure Pandas block manager is happy
                df['spread'] = df['spread'].astype(int)
                df['tick_volume'] = df['tick_volume'].astype(int)
                df['real_volume'] = df['real_volume'].astype(int)
                
                logger.info(f"Generated {len(df)} fake bars (Timeframe: {tf_minutes}m).")
                return df

            # Ensure connection
            if not mt5.initialize():
                logger.error(f"MT5 initialize failed in backtest engine: {mt5.last_error()}")
                return pd.DataFrame()

            logger.info(f"Fetching rates for {symbol} TF:{timeframe} from {start} to {end}")
            rates = mt5.copy_rates_range(symbol, timeframe, start, end)
            
            if rates is None or len(rates) == 0:
                logger.warning(f"No rates returned for {symbol} range {start}-{end}. Error: {mt5.last_error()}")
                # Fallback logic
                time_diff = end - start
                count = 10000 
                logger.info(f"Attempting fallback: copy_rates_from {count} bars from {end}")
                rates = mt5.copy_rates_from(symbol, timeframe, end, count)
                
            if rates is None or len(rates) == 0:
                logger.error(f"Fallback failed. No data for {symbol}.")
                return pd.DataFrame()
            
            logger.info(f"Retrieved {len(rates)} bars.")
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            df = df[(df['time'] >= start) & (df['time'] <= end)].copy()
            df = df.sort_values('time').reset_index(drop=True)
            logger.info(f"Final dataframe size: {len(df)}")
            return df
        except ValueError:
            # B11: an empty resample/dropna is a hard error, not a silent empty result.
            raise
        except Exception as e:
            logger.error(f"Error fetching data: {e}", exc_info=True)
            return pd.DataFrame()

    @staticmethod
    def _upsert_equity_point(equity_curve, at, equity):
        """Replace a same-timestamp sample instead of duplicating it."""
        if equity_curve and equity_curve[-1][0] == at:
            equity_curve[-1] = (at, equity)
        else:
            equity_curve.append((at, equity))

    def _close_trade(self, trade, at, price, reason, *, balance, peak_equity,
                     max_drawdown, max_drawdown_pct, equity_curve, tick_size,
                     tick_value, contract_size, spread_points, point,
                     tick_value_profit=None, tick_value_loss=None):
        """B4a: one close path for price/signal exits and forced END.

        Updates trade, balance/equity, drawdown and upserts the final equity
        point. Returns the new scalar state; the caller owns the trades list.
        """
        trade.exit_time = at
        trade.exit_price = price
        trade.exit_reason = reason
        trade.duration = at - trade.entry_time
        if reason == "END":
            trade.exit_kind = "end"
            trade.forced_end = True
        else:
            trade.exit_kind = "price" if reason in {"TP", "SL"} else "signal"

        profit = calculate_trade_profit(
            trade=trade, exit_price=price, tick_size=tick_size,
            tick_value=tick_value, contract_size=contract_size,
            spread_points=spread_points, point=point,
            tick_value_profit=tick_value_profit, tick_value_loss=tick_value_loss,
        )
        trade.profit = profit
        trade.profit_pct = (profit / balance) * 100 if balance else 0.0
        balance += profit
        equity = balance

        if equity > peak_equity:
            peak_equity = equity
        drawdown = peak_equity - equity
        dd_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0.0
        max_drawdown = max(max_drawdown, drawdown)
        max_drawdown_pct = max(max_drawdown_pct, dd_pct)
        self._upsert_equity_point(equity_curve, at, equity)
        return balance, equity, peak_equity, max_drawdown, max_drawdown_pct

    def _check_exit_conditions(self, trade, high, low, close, open=None, policy="sl_first"):
        """Check TP/SL with a single execution policy across all branches.

        Policy (contract §5.2):
        * ``sl_first`` (default, conservative): SL wins when both are touched.
        * ``tp_first``: legacy behavior (TP checked first).
        * Gap open beyond stop fills at the open price (min(open, SL) for long,
          max(open, SL) for short). Caller records ``gap=True`` when the fill
          differs from the stop level.
        """
        if open is not None:
            if trade.action == "BUY" and open <= trade.stop_loss:
                return "SL", open
            if trade.action == "SELL" and open >= trade.stop_loss:
                return "SL", open

        if trade.action == "BUY":
            tp_hit = high >= trade.take_profit
            sl_hit = low <= trade.stop_loss
        else:
            tp_hit = low <= trade.take_profit
            sl_hit = high >= trade.stop_loss

        if tp_hit and sl_hit:
            if policy == "tp_first":
                return "TP", trade.take_profit
            return "SL", trade.stop_loss
        if tp_hit:
            return "TP", trade.take_profit
        if sl_hit:
            return "SL", trade.stop_loss
        return None, None

    def _mark_to_market(self, trade, close, tick_size, tick_value, contract_size, point,
                        tick_value_profit=None, tick_value_loss=None):
        """N4/§5.6: open trade stays open with PnL in a separate field."""
        unrealized = calculate_trade_profit(
            trade=trade, exit_price=close, tick_size=tick_size,
            tick_value=tick_value, contract_size=contract_size, point=point,
            tick_value_profit=tick_value_profit, tick_value_loss=tick_value_loss,
        )
        return {
            "status": "open",
            "symbol": trade.symbol,
            "action": trade.action,
            "entry_price": trade.entry_price,
            "exit_price": None,
            "mark_price": close,
            "unrealized_profit": unrealized,
            "stop_loss": trade.stop_loss,
            "take_profit": trade.take_profit,
        }

    def _get_smart_money_data_for_backtest(self, symbol, timeframe, df):
        """Get SM Data - Uses new SMCEngine architecture if available"""
        try:
            if len(df) < 50: 
                return None
            
            # Try to use new SMCEngine architecture if available
            try:
                from services.smart_money_automation.engine import SMCEngine
                from services.smart_money_automation.state import SMCState
                
                # Get or create state for this symbol/timeframe
                state_key = f"{symbol}_{timeframe}"
                if not hasattr(self, '_backtest_states'):
                    self._backtest_states = {}
                
                if state_key not in self._backtest_states:
                    self._backtest_states[state_key] = SMCState()
                
                state = self._backtest_states[state_key]
                engine = SMCEngine(swing_size=50, internal_size=5)
                
                # Process dataframe
                result = engine.process_dataframe(state, df)
                
                if result:
                    result['symbol'] = symbol
                    result['timeframe'] = timeframe
                    return result
            except ImportError:
                # Fallback to old method if new architecture not available
                pass
            
            # Legacy method: Use temp service instance
            swing_structure = self.smart_money_service.calculate_structure(df, size=50, internal=False)
            internal_structure = self.smart_money_service.calculate_structure(df, size=5, internal=True)
            
            from services.smart_money_automation.models_smc import Bias
            
            if swing_structure.get('new_structure'):
                struct = swing_structure['new_structure']
                pivot = self.smart_money_service.swing_high if struct['bias'] == 'BULLISH' else self.smart_money_service.swing_low
                bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
                self.smart_money_service.detect_order_blocks(df, pivot, bias, internal=False)
                
            if internal_structure.get('new_structure'):
                struct = internal_structure['new_structure']
                pivot = self.smart_money_service.internal_high if struct['bias'] == 'BULLISH' else self.smart_money_service.internal_low
                bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
                self.smart_money_service.detect_order_blocks(df, pivot, bias, internal=True)
            
            self.smart_money_service.update_order_block_mitigation(df)
            self.smart_money_service.detect_fair_value_gaps(df)
            self.smart_money_service.update_fvg_mitigation(df)
            zones = self.smart_money_service.calculate_premium_discount_zones()
            
            # Format data for SignalGenerator (ensure consistency with new engine output dicts)
            return {
                'symbol': symbol,
                'timeframe': timeframe,
                'data': df,
                'swing_structure': swing_structure,
                'internal_structure': internal_structure,
                'swing_order_blocks': [
                    {
                        'high': ob.high, 'low': ob.low, 
                        'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                        'mitigated': ob.mitigated, 'time': ob.time
                    } for ob in self.smart_money_service.swing_order_blocks[-20:]
                ],
                'internal_order_blocks': [
                    {
                        'high': ob.high, 'low': ob.low, 
                        'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                        'mitigated': ob.mitigated, 'time': ob.time
                    } for ob in self.smart_money_service.internal_order_blocks[-20:]
                ],
                'fair_value_gaps': [
                    {
                        'top': fvg.top, 'bottom': fvg.bottom, 
                        'bias': fvg.bias.name if hasattr(fvg.bias, 'name') else str(fvg.bias),
                        'mitigated': fvg.mitigated, 'time': fvg.time
                    } for fvg in self.smart_money_service.fair_value_gaps[-20:]
                ],
                'premium_discount_zones': zones
            }
        except Exception as e:
            logger.error(f"Error getting smart money data: {e}", exc_info=True)
            return None
