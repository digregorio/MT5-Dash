"""Backtest Engine - Core simulation loop and logic"""
import logging
import MetaTrader5 as mt5
import pandas as pd
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime, timedelta

from .models import Trade, BacktestResult
from .metrics import calculate_metrics, create_empty_result
from .profit import calculate_trade_profit
from .sizing import normalize_volume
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
from services.economics_policy import default_economics_policy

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
        self.economics_policy = economics_policy or default_economics_policy()
    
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
            sl_tp_config: Optional[Dict] = None) -> BacktestResult:
        """Run one non-reentrant backtest with fresh state and service cleanup."""
        self._backtest_states = {}
        original_service = self.smart_money_service
        try:
            return self._run_with_service(
                symbol, timeframe, start_date, end_date,
                initial_balance=initial_balance,
                volume=volume,
                min_confluence_score=min_confluence_score,
                spread_points=spread_points,
                strategy=strategy,
                progress_callback=progress_callback,
                sl_tp_config=sl_tp_config,
            )
        finally:
            self.smart_money_service = original_service

    def _run_with_service(self, symbol: str, timeframe: int,
            start_date: datetime, end_date: datetime,
            initial_balance: float = 10000.0,
            volume: float = 0.10,
            min_confluence_score: Optional[int] = 60,
            spread_points: float = 0.0,
            strategy: Optional[object] = None,
            progress_callback: Optional[Callable[[int, int, str], None]] = None,
            sl_tp_config: Optional[Dict] = None) -> BacktestResult:
        """Run backtest simulation
        
        Args:
            sl_tp_config: Optional TP/SL config dict with mode, multipliers, etc.
        """
        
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
        if start_date > end_date:
            return create_empty_result(
                symbol, timeframe, user_start_date, user_end_date,
                error="start_date must be less than or equal to end_date",
            )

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
        
        # Get historical data WITH warmup period
        df = self._get_historical_data(symbol, timeframe, warmup_start, end_date, progress_callback)
        
        if df.empty:
            return create_empty_result(symbol, timeframe, user_start_date, user_end_date)

        # Work on a causal, position-indexed copy. Future bars never feed an
        # indicator, while the prefix remains available only for warmup.
        df = df.copy()
        df['time'] = pd.to_datetime(df['time'])
        df = df[df['time'] <= user_end_date].sort_values('time').reset_index(drop=True)
        if df.empty:
            return create_empty_result(symbol, timeframe, user_start_date, user_end_date)

        period_mask = df['time'] >= user_start_date
        if not period_mask.any():
            return create_empty_result(symbol, timeframe, user_start_date, user_end_date)
        analysis_start_idx = int(period_mask.to_numpy().argmax())
        loop_start = max(50, analysis_start_idx)
        if loop_start >= len(df):
            return create_empty_result(symbol, timeframe, user_start_date, user_end_date)

        logger.info(f"Analysis starts at index {analysis_start_idx} (bar at {df.iloc[analysis_start_idx]['time']})")
            
        # Initialize state
        balance = initial_balance
        equity = initial_balance
        trades: List[Trade] = []
        open_trade: Optional[Trade] = None
        equity_curve: List[Tuple[datetime, float]] = [(start_date, initial_balance)]
        peak_equity = initial_balance
        max_drawdown = 0.0
        max_drawdown_pct = 0.0
        
        signals_generated = 0
        signals_accepted = 0
        score_threshold = 60 if min_confluence_score is None else min_confluence_score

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
            
            # 2. Fetch and calculate context indicators locally for THIS run.
            # Cross-run caching needs a data/period/parameter fingerprint and is
            # intentionally disabled until that contract exists.
            cache_key = f"{symbol}_{context_tf}"
            context_start = datetime(2010, 1, 1)
            logger.info(f"Context Cache RUN-LOCAL: fetching full history for {cache_key}...")
            df_context = self._get_historical_data(
                symbol, context_tf, context_start, end_date, None
            )

            if not df_context.empty:
                df_context = df_context.copy()
                df_context['time'] = pd.to_datetime(df_context['time'])
                df_context = df_context[df_context['time'] <= user_end_date].sort_values('time').reset_index(drop=True)
                if not df_context.empty:
                    logger.info(f"Fetched {len(df_context)} bars (from {df_context.iloc[0]['time']})")
                    context_method = getattr(strategy, strategy_config.context_indicator_method, None)
                    if context_method:
                        df_context = context_method(df_context)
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
        
        # Symbol info for profit calculation - FORCE RETRIEVAL for accurate profit
        import time as _time
        
        # Step 1: Force symbol selection in Market Watch
        if not mt5.symbol_select(symbol, True):
            logger.warning(f"Could not select {symbol} in Market Watch")
        _time.sleep(0.05)  # Brief pause for MT5 to refresh
        
        # Step 2: Get symbol info
        symbol_info = mt5.symbol_info(symbol)
        
        # Lot size validation defaults
        volume_min = 0.01
        volume_step = 0.01
        
        if symbol_info and symbol_info.trade_tick_value > 0 and symbol_info.trade_tick_size > 0:
            # Valid MT5 symbol info - use real values
            point = symbol_info.point
            contract_size = symbol_info.trade_contract_size
            tick_value = symbol_info.trade_tick_value  # Value of 1 tick movement per lot
            tick_value_profit = getattr(symbol_info, "trade_tick_value_profit", None)
            tick_value_loss = getattr(symbol_info, "trade_tick_value_loss", None)
            tick_size = symbol_info.trade_tick_size    # Size of 1 tick
            volume_min = symbol_info.volume_min
            volume_max = symbol_info.volume_max
            volume_step = symbol_info.volume_step
            try:
                normalize_volume(volume, volume_min, volume_max, volume_step)
            except ValueError as exc:
                error_msg = f"Invalid volume metadata or requested volume for '{symbol}': {exc}"
                logger.error(error_msg)
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date, error=error_msg
                )

            account_info = mt5.account_info()
            account_currency = getattr(account_info, "currency", None)
            account_server = getattr(account_info, "server", None)
            profit_currency = symbol_info.currency_profit
            if not account_currency or not profit_currency:
                error_msg = (
                    f"Unverified currency for '{symbol}': "
                    f"currency_profit={profit_currency!r}, account_currency={account_currency!r}. "
                    "P&L is refused instead of applying approximate conversion."
                )
                logger.error(error_msg)
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date, error=error_msg
                )

            economics = self.economics_policy.resolve(
                symbol=symbol, server=account_server, account_currency=account_currency,
            )
            if economics.get("economics_basis") != "verified_metadata":
                error_msg = (
                    f"Unverified economics for '{symbol}': "
                    f"{economics.get('economics_reason', 'blocked')} "
                    f"(currency_profit={profit_currency!r}, account_currency={account_currency!r}). "
                    "P&L is refused."
                )
                logger.error(error_msg)
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date, error=error_msg
                )
            if economics.get("directional") and (
                    tick_value_profit is None or tick_value_profit <= 0
                    or tick_value_loss is None or tick_value_loss <= 0):
                error_msg = f"Directional tick values are required for '{symbol}'."
                logger.error(error_msg)
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date, error=error_msg
                )
            if tick_value_profit is None or tick_value_profit <= 0:
                tick_value_profit = tick_value
            if tick_value_loss is None or tick_value_loss <= 0:
                tick_value_loss = tick_value

            logger.info(f"✓ {symbol}: tick_val={tick_value:.6f} (currency={account_currency}), tick_size={tick_size}, contract={contract_size}, vol_min={volume_min}")
        else:
            # Symbol info unavailable or tick_value is 0 - CANNOT calculate profit accurately!
            error_msg = (
                f"Cannot get valid symbol info for '{symbol}'. "
                f"Please ensure the symbol exists in MT5 Market Watch. "
                f"Without accurate tick_value/tick_size, profit calculation will be wrong!"
            )
            logger.error(error_msg)
            
            # Return error result instead of using wrong fallbacks
            return create_empty_result(
                symbol, timeframe, user_start_date, user_end_date, error=error_msg
            )
        
        # Helper function to validate and round volume
        def validate_volume(vol):
            return normalize_volume(vol, volume_min, volume_max, volume_step)

        def custom_exit_price(trade: Trade, reason: str, open_price: float, current_price: float) -> float:
            if reason == "SL":
                if ((trade.action == "BUY" and open_price <= trade.stop_loss)
                        or (trade.action == "SELL" and open_price >= trade.stop_loss)):
                    return open_price
                return trade.stop_loss
            if reason == "TP":
                return trade.take_profit
            return current_price

        def close_trade(trade: Trade, at: datetime, price: float, reason: str) -> None:
            nonlocal balance, equity, peak_equity, max_drawdown, max_drawdown_pct
            trade.exit_time = at
            trade.exit_price = price
            trade.exit_reason = reason
            trade.duration = at - trade.entry_time
            price_diff = (
                price - trade.entry_price if trade.action == "BUY"
                else trade.entry_price - price
            )
            profit = calculate_trade_profit(
                trade=trade,
                exit_price=price,
                tick_size=tick_size,
                tick_value=tick_value,
                contract_size=contract_size,
                spread_points=spread_points,
                point=point,
                tick_value_profit=tick_value_profit,
                tick_value_loss=tick_value_loss,
            )
            if len(trades) < 3:
                logger.info(f"TRADE CALC: entry={trade.entry_price:.5f}, exit={price:.5f}, "
                            f"diff={price_diff:.5f}, tick_size={tick_size}, tick_val={tick_value}, "
                            f"vol={trade.volume}, profit=${profit:.2f}")
            trade.profit = profit
            trade.profit_pct = (profit / balance) * 100
            balance += profit
            equity = balance
            trades.append(trade)

            peak_equity = max(peak_equity, equity)
            drawdown = peak_equity - equity
            dd_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0
            max_drawdown = max(max_drawdown, drawdown)
            max_drawdown_pct = max(max_drawdown_pct, dd_pct)
            equity_point = (at, equity)
            if equity_curve and equity_curve[-1][0] == at:
                equity_curve[-1] = equity_point
            else:
                equity_curve.append(equity_point)

        def mark_equity(at: datetime, close_price: float) -> None:
            nonlocal equity, peak_equity, max_drawdown, max_drawdown_pct
            marked = balance
            if open_trade is not None:
                marked += calculate_trade_profit(
                    trade=open_trade,
                    exit_price=close_price,
                    tick_size=tick_size,
                    tick_value=tick_value,
                    contract_size=contract_size,
                    spread_points=spread_points,
                    point=point,
                    tick_value_profit=tick_value_profit,
                    tick_value_loss=tick_value_loss,
                )
            equity = marked
            peak_equity = max(peak_equity, equity)
            drawdown = peak_equity - equity
            dd_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0
            max_drawdown = max(max_drawdown, drawdown)
            max_drawdown_pct = max(max_drawdown_pct, dd_pct)
            equity_point = (at, equity)
            if equity_curve and equity_curve[-1][0] == at:
                equity_curve[-1] = equity_point
            else:
                equity_curve.append(equity_point)

        # Warm indicators only on the prefix. No entry, signal counter, trade or
        # equity accounting is allowed before loop_start.
        is_registered_mtf = strategy_config is not None and strategy_config.strategy_type == 'mtf'
        if not is_registered_mtf:
            for warmup_index in range(loop_start):
                self._get_smart_money_data_for_backtest(
                    symbol, timeframe, df.iloc[:warmup_index + 1].copy()
                )

        # Process loop
        total_candles = len(df) - loop_start
        processed = 0

        if progress_callback:
            progress_callback(0, total_candles, f"Processing {total_candles} candles...")

        # Dynamic progress update frequency based on data size
        progress_update_interval = 100 if total_candles > 10000 else 10

        for i in range(loop_start, len(df)):
            processed += 1
            if progress_callback and (processed % progress_update_interval == 0 or processed == 1):
                progress_pct = (processed / total_candles) * 100 if total_candles > 0 else 0
                msg = f"Processing {processed}/{total_candles} ({progress_pct:.1f}%) - Signals: {signals_generated} generated | {signals_accepted} accepted"
                progress_callback(processed, total_candles, msg)
                
            current_candle = df.iloc[i]
            current_time = pd.to_datetime(current_candle['time'])
            current_price = current_candle['close']
            high = current_candle['high']
            low = current_candle['low']
            
            # Prepare data slice
            # Performance Optimization: Skip SMC calculation for registered MTF strategies (they use pre-calculated indicators)
            analysis_available = True

            if is_registered_mtf:
                smart_money_data = {} # Not used by registered MTF strategies
            else:
                df_upto_current = df.iloc[:i+1].copy()
                smart_money_data = self._get_smart_money_data_for_backtest(symbol, timeframe, df_upto_current)
                analysis_available = bool(smart_money_data)

                if not analysis_available and not open_trade:
                    mark_equity(current_time, current_price)
                    continue
                
            # Exit Logic
            if open_trade:
                exit_reason = None
                exit_price = None
                
                # Use StandardSMCStrategy exit logic if available
                # Strategy imports moved to module top for performance
                
                if isinstance(strategy, StandardSMCStrategy):
                    state_key = f"{symbol}_{timeframe}"
                    state = getattr(self, '_backtest_states', {}).get(state_key)
                    if not analysis_available or state is None:
                        exit_reason, exit_price = self._check_exit_conditions(
                            open_trade, high, low, current_price,
                            open_price=current_candle['open'],
                        )
                    else:
                        try:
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
                                timestamp=open_trade.entry_time,
                                reasoning="Backtest state transition",
                            )

                            exit_reason = strategy.check_exit(
                                trade=trade_signal,
                                state=state,
                                current_price=current_price,
                                current_time=current_time
                            )

                            if exit_reason:
                                exit_price = custom_exit_price(
                                    open_trade, exit_reason, current_candle['open'], current_price
                                )
                        except (AttributeError, TypeError, ValueError) as e:
                            logger.error(f"StandardSMCStrategy exit check error: {e}", exc_info=True)
                            # Fallback to basic exit check
                            exit_reason, exit_price = self._check_exit_conditions(
                            open_trade, high, low, current_price,
                            open_price=current_candle['open'],
                        )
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
                                exit_price = custom_exit_price(
                                    open_trade, exit_reason, current_candle['open'], current_price
                                )
                        except (AttributeError, TypeError, ValueError) as e:
                            logger.error(f"Protocol strategy exit check error: {e}", exc_info=True)
                            exit_reason, exit_price = self._check_exit_conditions(
                            open_trade, high, low, current_price,
                            open_price=current_candle['open'],
                        )
                    else:
                        # Standard exit check (SL/TP only)
                        exit_reason, exit_price = self._check_exit_conditions(
                            open_trade, high, low, current_price,
                            open_price=current_candle['open'],
                        )
                
                if exit_reason:
                    close_trade(open_trade, current_time, exit_price, exit_reason)
                    open_trade = None
            
            # Entry Logic
            if open_trade is None and analysis_available:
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
                            
                            if signal and signal.action in ["BUY", "SELL"]:
                                signals_generated += 1
                                if signal.confluence_score >= score_threshold:
                                    open_trade = Trade(
                                        symbol=symbol,
                                        action=signal.action,
                                        entry_time=current_time,
                                        entry_price=signal.entry_price,
                                        exit_time=None,
                                        exit_price=None,
                                        stop_loss=signal.stop_loss,
                                        take_profit=signal.take_profit,
                                        volume=validate_volume(volume if signal.volume is None else signal.volume)
                                    )
                                    signals_accepted += 1
                                    equity_curve.append((current_time, equity))
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"StandardSMCStrategy error: {e}", exc_info=True)
                        mark_equity(current_time, current_price)
                        continue
                
                # REGISTERED MTF STRATEGY - uses registry for unified handling
                elif strategy_config and strategy_config.strategy_type == 'mtf':
                    try:
                        if df_context is None or df_context.empty:
                            logger.error(f"Missing context data for {type(strategy).__name__}")
                            mark_equity(current_time, current_price)
                            continue
                        
                        # Build kwargs dynamically from registry config
                        entry_kwargs = {
                            strategy_config.entry_df_name: df,
                            strategy_config.context_df_name: df_context,
                            'symbol': symbol,
                            'idx': i
                        }
                        
                        signal = strategy.check_entry(**entry_kwargs)
                        
                        if signal and signal.action in ["BUY", "SELL"]:
                            signals_generated += 1
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price,
                                exit_time=None,
                                exit_price=None,
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit,
                                volume=validate_volume(volume if signal.volume is None else signal.volume)
                            )
                            signals_accepted += 1
                            equity_curve.append((current_time, equity))
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"{type(strategy).__name__} error: {e}", exc_info=True)
                        mark_equity(current_time, current_price)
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
                        
                        if signal and signal.action in ["BUY", "SELL"]:
                            signals_generated += 1
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price,
                                exit_time=None,
                                exit_price=None,
                                volume=validate_volume(volume if signal.volume is None else signal.volume),
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit
                            )
                            signals_accepted += 1
                            equity_curve.append((current_time, equity))
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"Protocol strategy entry error: {e}", exc_info=True)
                        mark_equity(current_time, current_price)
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
                            signals_accepted += 1
                            equity_curve.append((current_time, equity))
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"Strategy error: {e}", exc_info=True)
                        mark_equity(current_time, current_price)
                        continue
                
                # LEGACY AUTOMATION ENTRY
                else: 
                    # SmartMoneyAutomation imported at module top
                    automation = SmartMoneyAutomation(self.smart_money_service, None, None)
                    automation.min_confluence_score = score_threshold
                    automation.default_volume = volume
                    
                    try:
                        signal = automation.generate_signal(symbol, timeframe, smart_money_data)
                        
                        if signal and signal.action in ["BUY", "SELL"]:
                            signals_generated += 1
                            if signal.confluence_score >= score_threshold:
                                open_trade = Trade(
                                    symbol=symbol,
                                    action=signal.action,
                                    entry_time=current_time,
                                    entry_price=signal.entry_price_smart if signal.entry_price_smart else current_price,
                                    exit_time=None,
                                    exit_price=None,
                                    stop_loss=signal.stop_loss_advanced or signal.stop_loss,
                                    take_profit=signal.take_profit_advanced or signal.take_profit,
                                    volume=validate_volume(volume if signal.volume is None else signal.volume)
                                )
                                signals_accepted += 1
                                equity_curve.append((current_time, equity))
                    except (AttributeError, TypeError, ValueError) as e:
                        logger.error(f"Legacy automation entry error: {e}", exc_info=True)
                        mark_equity(current_time, current_price)
                        continue
            
            mark_equity(current_time, current_price)

        if progress_callback:
            msg = f"Processing {processed}/{total_candles} (100.0%) - Signals: {signals_generated} generated | {signals_accepted} accepted"
            progress_callback(processed, total_candles, msg)

        # Restore service
        self.smart_money_service = original_smart_money_service
        
        # Close remaining trade
        if open_trade:
            close_trade(open_trade, df.iloc[-1]['time'], df.iloc[-1]['close'], "END")
            open_trade = None
            
        # Calculate metrics (use user's original dates for reporting)
        result = calculate_metrics(
            symbol, timeframe, user_start_date, user_end_date,
            initial_balance, balance, trades, equity_curve,
            max_drawdown, max_drawdown_pct
        )
        result.signals_generated = signals_generated
        result.signals_accepted = signals_accepted
        result.economics_version = economics["economics_version"]
        result.economics_basis = economics["economics_basis"]
        result.costs = "spread" if spread_points > 0 else "gross"
        result.spread_points = float(spread_points)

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
                    df = df_resampled
                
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
        except Exception as e:
            logger.error(f"Error fetching data: {e}", exc_info=True)
            return pd.DataFrame()

    def _check_exit_conditions(self, trade, high, low, close, *, open_price=None):
        """Apply the declared stop-first policy, including adverse stop gaps."""
        if trade.action == "BUY":
            if open_price is not None and open_price <= trade.stop_loss:
                return "SL", open_price
            if low <= trade.stop_loss:
                return "SL", trade.stop_loss
            if high >= trade.take_profit:
                return "TP", trade.take_profit
        else:
            if open_price is not None and open_price >= trade.stop_loss:
                return "SL", open_price
            if high >= trade.stop_loss:
                return "SL", trade.stop_loss
            if low <= trade.take_profit:
                return "TP", trade.take_profit
        return None, None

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
