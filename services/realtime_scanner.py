"""Real-time scanner service.

Centralizes "background" tasks that should run during real-time UI refreshes,
without duplicating loops inside tab render functions.

Current responsibilities:
- Check watchlist price alerts
- Run MULTI-STRATEGY signal scan with killzone filtering
- Run registered indicator scans (divergence, patterns, etc.)

Architecture (v2 - Multi-Strategy):
- Iterates through ALL registered strategies (not just IVR/SMC)
- Uses StrategyFactory to instantiate each strategy
- Applies killzone filter: signals outside active hours are discarded
- Default scan interval: 60 seconds (configurable)

This service is designed to be stored in Streamlit session state.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Optional, Dict, Any, TYPE_CHECKING
from core.time_service import TimeService

from utils.constants import TIMEFRAME_MAP
from utils.constants import TIMEFRAME_MAP
from utils.spread_normalizer import normalize_spread_to_price
from services.smart_money_automation.risk import RiskCalculator

if TYPE_CHECKING:
    from services.indicators.indicator_scanner import IndicatorScanner

logger = logging.getLogger(__name__)

# Default multi-strategy scan interval (60s for performance)
DEFAULT_MULTI_STRATEGY_INTERVAL_S = 60.0


class RealtimeScanner:
    """Runs lightweight background scans during UI refresh."""

    def __init__(
        self,
        *,
        data_storage,
        asset_service,
        price_alert_service,
        smart_money_service,
        smart_money_automation,
        mt5_service,
        default_sm_interval_s: float = DEFAULT_MULTI_STRATEGY_INTERVAL_S,
        indicator_scanner: Optional["IndicatorScanner"] = None,
    ):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.price_alert_service = price_alert_service
        self.smart_money_service = smart_money_service
        self.smart_money_automation = smart_money_automation
        self.mt5_service = mt5_service

        self.default_sm_interval_s = float(default_sm_interval_s)
        self._last_sm_scan_ts: float = 0.0
        
        # Track last scan time per strategy for diagnostics
        self._strategy_scan_times: Dict[str, float] = {}
        
        # OPTIMIZATION: Track last processed candle time per symbol+timeframe
        # Key: (symbol, timeframe), Value: datetime of last processed candle
        # This prevents running strategies when no new candle has closed
        self._last_candle_processed: Dict[tuple, datetime] = {}
        
        # Indicator scanner for divergence, patterns, etc.
        # Indicator scanner for divergence, patterns, etc.
        self.indicator_scanner = indicator_scanner
        
        # Initialize Unified Risk Calculator
        self.risk_calculator = RiskCalculator(smart_money_service)

    def run_watchlist_tasks(self) -> None:
        """Run all watchlist-driven background tasks."""
        if not getattr(self.mt5_service, "connected", False):
            return

        watchlist = self.data_storage.load_watchlist()
        if not watchlist:
            return

        self._check_price_alerts_for_watchlist(watchlist)
        self._run_multi_strategy_scan(watchlist)
        self._run_indicator_scan(watchlist)
    
    def is_new_candle_closed(
        self, 
        symbol: str, 
        timeframe: int, 
        latest_candle_time: datetime
    ) -> bool:
        """Check if a new candle has closed since last scan.
        
        OPTIMIZATION: Prevents running strategies multiple times on the same candle.
        All strategies use idx=-1 (last candle) for entry detection, so there's no
        point checking for signals until a new candle closes.
        
        Example: M15 candle closes at 00:00, 00:15, 00:30, etc.
        - At 00:01, 00:02... 00:14 → Same candle, skip processing
        - At 00:15 → New candle, run strategies
        
        This reduces CPU/MT5 calls by ~15x for M15, ~60x for H1!
        
        Args:
            symbol: Trading symbol
            timeframe: MT5 timeframe constant (e.g., mt5.TIMEFRAME_M15)
            latest_candle_time: Timestamp of latest candle in fetched data
            
        Returns:
            True if new candle closed since last check, False if same candle
        """
        cache_key = (symbol, timeframe)
        last_time = self._last_candle_processed.get(cache_key)
        
        # First scan or new candle detected
        if last_time is None or latest_candle_time > last_time:
            self._last_candle_processed[cache_key] = latest_candle_time
            return True
        
        # Same candle as last scan
        return False

    def _check_price_alerts_for_watchlist(self, watchlist: list[str]) -> None:
        for symbol in watchlist:
            try:
                price_data = self.asset_service.get_current_price(symbol)
                if not price_data:
                    continue

                current_price = (
                    price_data.get("last")
                    or price_data.get("bid")
                    or price_data.get("ask")
                )
                if isinstance(current_price, (int, float)) and current_price > 0:
                    self.price_alert_service.check_price_alerts(symbol, float(current_price))
            except (AttributeError, KeyError, TypeError) as e:
                logger.debug("Error checking price alerts for %s: %s", symbol, e)

    def _run_multi_strategy_scan(self, watchlist: list[str]) -> None:
        """
        Run ALL registered strategies against the watchlist.
        
        Architecture:
        1. Check scan interval (default 60s)
        2. Get all strategies from StrategyFactory
        3. For each symbol × strategy combination:
           - CHECK: Is market open? (trade_mode validation)
           - Fetch OHLCV data (cached by smart_money_service)
           - Call strategy.check_entry()
           - If signal generated, check killzone filter
           - If active in killzone, persist and alert
           - If outside killzone, discard with log
        """
        sm_config = self.data_storage.load_smart_money_config()
        sm_interval_s = float(sm_config.get("watchlist_scan_interval_s", self.default_sm_interval_s))

        now = time.time()
        if now - self._last_sm_scan_ts < sm_interval_s:
            return
        self._last_sm_scan_ts = now

        tf_label = sm_config.get("default_timeframe", "H1")
        # CRITICAL FIX: Ensure enough data for strategies with long warmups (e.g. BTC Liquidation needs 2000)
        # Default to 5000 to be safe, and enforce minimum
        config_candles = int(sm_config.get("default_candles_count", 5000))
        candles = max(config_candles, 5000)
        
        signal_alerts_enabled = bool(sm_config.get("signal_alerts_enabled", True))

        timeframe = TIMEFRAME_MAP.get(tf_label)
        if not signal_alerts_enabled or timeframe is None:
            return

        # Import here to avoid circular imports
        from services.strategy_factory import StrategyFactory
        from services.schedule_config import is_strategy_active, get_current_ny_hour
        
        # Get current NY hour once for the entire scan
        ny_hour = get_current_ny_hour()
        
        # Get all registered strategies
        all_strategies = StrategyFactory.get_available_strategies()
        
        # Performance metrics
        signals_generated = 0
        signals_discarded = 0
        symbols_skipped_closed = 0
        symbols_skipped_same_candle = 0  # NEW: Track candle-based optimization
        symbols_processed = 0
        
        for symbol in watchlist:
            try:
                # PERFORMANCE OPTIMIZATION: Check if market is open BEFORE fetching data
                if not self.asset_service.is_market_open(symbol):
                    logger.debug(f"Market closed for {symbol}, skipping signal generation")
                    symbols_skipped_closed += 1
                    continue
                
                # Fetch data ONCE per symbol (shared across strategies)
                sm_data = self.smart_money_service.get_all_data(
                    symbol, timeframe, count=candles
                )
                if not sm_data:
                    continue
                
                df = sm_data.get('data')
                if df is None or (hasattr(df, 'empty') and df.empty):
                    continue
                
                # CANDLE OPTIMIZATION: Check if new candle closed since last scan
                # All strategies use idx=-1 (last candle), so no point scanning same candle
                import pandas as pd
                latest_candle_time = pd.to_datetime(df.iloc[-1]['time'])
                
                if not self.is_new_candle_closed(symbol, timeframe, latest_candle_time):
                    logger.debug(
                        f"No new candle for {symbol} @ {tf_label} "
                        f"(last: {latest_candle_time}), skipping strategies"
                    )
                    symbols_skipped_same_candle += 1
                    continue
                
                symbols_processed += 1
                
                # Run each strategy on this symbol
                for strategy_name in all_strategies.keys():
                    try:
                        signal = self._run_strategy_for_symbol(
                            strategy_name=strategy_name,
                            symbol=symbol,
                            timeframe=timeframe,
                            df=df,
                            ny_hour=ny_hour
                        )
                        
                        if signal:
                            # Check killzone filter
                            if is_strategy_active(strategy_name, ny_hour):
                                # SESSION FILTER: Check asset-session suitability
                                from services.session_service import SessionService
                                from services.asset_session_rules import (
                                    get_session_action, SessionAction
                                )
                                
                                active_sessions = SessionService.get_active_sessions()
                                action, reason = get_session_action(symbol, active_sessions)
                                
                                if action == SessionAction.BLOCK:
                                    # BLOCKED: Do not persist (e.g., US Indices outside NY)
                                    logger.warning(
                                        "Signal BLOCKED (session filter): %s %s %s - %s",
                                        strategy_name, signal.get('action', '?'), symbol, reason
                                    )
                                    signals_discarded += 1
                                    continue
                                
                                if action == SessionAction.WARN:
                                    # WARNING: Add warning to signal but still persist
                                    signal['session_warning'] = reason
                                    logger.info(
                                        "Signal WARNING (session filter): %s %s %s - %s",
                                        strategy_name, signal.get('action', '?'), symbol, reason
                                    )
                                
                                # ACTIVE: Persist and alert
                                self._persist_and_alert_signal(signal, strategy_name)
                                signals_generated += 1
                            else:
                                # INACTIVE: Discard with log
                                logger.debug(
                                    "Signal discarded (outside killzone): %s %s %s @ NY hour %d",
                                    strategy_name, signal.get('action', '?'), symbol, ny_hour
                                )
                                signals_discarded += 1
                                
                    except (AttributeError, KeyError, TypeError) as e:
                        logger.debug("Error running %s for %s: %s", strategy_name, symbol, e)
                        
            except (RuntimeError, ValueError) as e:
                logger.warning("Error in multi-strategy scan for %s: %s", symbol, e)
            except Exception as e:
                logger.exception("Unexpected error in multi-strategy scan for %s: %s", symbol, e)
        
        # Log scan summary with performance metrics
        if signals_generated > 0 or signals_discarded > 0 or symbols_skipped_closed > 0 or symbols_skipped_same_candle > 0:
            logger.info(
                "Multi-strategy scan complete: %d signals generated, %d discarded (killzone), "
                "%d symbols processed, %d skipped (market closed), %d skipped (same candle)",
                signals_generated, signals_discarded, symbols_processed, 
                symbols_skipped_closed, symbols_skipped_same_candle
            )


    def _run_strategy_for_symbol(
        self,
        strategy_name: str,
        symbol: str,
        timeframe: int,
        df: Any,
        ny_hour: int
    ) -> Optional[Dict[str, Any]]:
        """
        Run a single strategy check_entry for a symbol.
        
        Returns signal dict if entry conditions met, None otherwise.
        """
        from services.strategy_factory import StrategyFactory
        
        # Create strategy instance with injected Risk Calculator
        strategy = StrategyFactory.create_strategy(strategy_name, risk_calculator=self.risk_calculator)
        if strategy is None:
            return None
        
        # CRITICAL: Make a copy to avoid mutation issues across strategies
        df_copy = df.copy()
        
        # Prepare data with indicators
        # CRITICAL FIX: Handle Multi-Timeframe (MTF) strategies that need context data
        df_entry = df_copy
        df_context = None
        
        # Check if strategy needs MTF context data (different entry/context timeframes)
        config = getattr(strategy, 'config', None)
        needs_mtf = False
        context_tf = None
        
        if config:
            entry_tf = getattr(config, 'entry_timeframe', timeframe)
            context_tf = getattr(config, 'context_timeframe', timeframe)
            needs_mtf = (entry_tf != context_tf)
        
        # CRITICAL FIX: Fetch context data for MTF strategies
        if needs_mtf and context_tf and self.smart_money_service:
            try:
                ctx_data = self.smart_money_service.get_all_data(
                    symbol, context_tf, count=200  # Smaller count for context
                )
                if ctx_data and 'data' in ctx_data:
                    df_context = ctx_data['data']
                    logger.debug(f"Fetched MTF context data for {strategy_name}/{symbol}: {len(df_context)} bars")
            except (AttributeError, KeyError, TypeError) as e:
                logger.debug(f"Failed to fetch MTF context for {strategy_name}: {e}")
        
        # SPECIAL HANDLING: SMTDivergenceStrategy needs DXY data
        df_dxy = None
        if strategy_name == 'SMTDivergenceStrategy':
            # This strategy only works with GOLD
            if 'XAU' not in symbol.upper() and 'GOLD' not in symbol.upper():
                logger.debug(f"SMTDivergenceStrategy: Skipping {symbol} (not GOLD)")
                return None
            
            # Get configured DXY symbol from strategy
            dxy_symbol = getattr(strategy, 'dxy_symbol', 'USDY-MAR26')
            try:
                dxy_data = self.smart_money_service.get_all_data(
                    dxy_symbol, timeframe, count=len(df_copy)
                )
                if dxy_data and 'data' in dxy_data:
                    df_dxy = dxy_data['data']
                    logger.debug(f"Fetched DXY data for SMT Divergence: {len(df_dxy)} bars from {dxy_symbol}")
                else:
                    logger.warning(f"SMTDivergenceStrategy: No DXY data from {dxy_symbol}. Strategy will run without correlation.")
            except (AttributeError, KeyError, TypeError) as e:
                logger.warning(f"Failed to fetch DXY data for SMT Divergence: {e}")
        
        if hasattr(strategy, 'prepare_data'):
            try:
                # Pass context data to prepare_data if available
                if strategy_name == 'SMTDivergenceStrategy':
                    # SMT Divergence has special signature: (df_entry, df_context, df_dxy)
                    prepare_result = strategy.prepare_data(df_copy, df_context, df_dxy)
                elif needs_mtf and df_context is not None:
                    prepare_result = strategy.prepare_data(df_copy, df_context)
                else:
                    prepare_result = strategy.prepare_data(df_copy)
                
                if isinstance(prepare_result, tuple) and len(prepare_result) >= 2:
                    # MTF strategies return (entry_df, context_df)
                    df_entry = prepare_result[0]
                    # Use returned context_df if present, otherwise keep fetched df_context
                    if prepare_result[1] is not None:
                        df_context = prepare_result[1]
                elif isinstance(prepare_result, tuple):
                    df_entry = prepare_result[0] if prepare_result[0] is not None else df_copy
                else:
                    df_entry = prepare_result if prepare_result is not None else df_copy
            except TypeError:
                # Strategy's prepare_data doesn't accept df_context, try without it
                try:
                    prepare_result = strategy.prepare_data(df_copy)
                    if isinstance(prepare_result, tuple):
                        df_entry = prepare_result[0] if prepare_result[0] is not None else df_copy
                    else:
                        df_entry = prepare_result if prepare_result is not None else df_copy
                except TypeError as e:
                    logger.debug("prepare_data failed for %s on %s: %s", strategy_name, symbol, e)
                    df_entry = df_copy
            except (AttributeError, ValueError) as e:
                logger.debug("prepare_data failed for %s on %s: %s", strategy_name, symbol, e)
                df_entry = df_copy
        
        # Check entry
        signal = None
        if hasattr(strategy, 'check_entry'):
            # CRITICAL FIX: Determine bar index based on strategy requirements
            # - Breakout strategies (requires_confirmed_close=True): Use idx=-2 (closed bar)
            # - Mean Reversion strategies (requires_confirmed_close=False): Use idx=-1 (live bar)
            # This prevents "wick fakeouts" where signals fire on intra-bar spikes
            requires_confirmed = getattr(
                config, 
                'requires_confirmed_close', 
                False
            ) if config else False
            signal_idx = -2 if requires_confirmed else -1
            
            try:
                # CRITICAL FIX: Pass BOTH df_entry and df_context for MTF strategies
                signal = strategy.check_entry(
                    df_entry=df_entry,
                    df_context=df_context,  # Now properly passed!
                    symbol=symbol,
                    idx=signal_idx
                )
            except TypeError as te:
                # Some strategies have different signatures
                try:
                    signal = strategy.check_entry(df_entry, symbol=symbol)
                except Exception as e2:
                    logger.debug("check_entry fallback failed for %s: %s", strategy_name, e2)
            except Exception as e:
                logger.debug("check_entry failed for %s on %s: %s", strategy_name, symbol, e)
        
        if signal is None:
            return None
            
        # --- UNIVERSAL SPREAD PROTECTION ---
        # "Real-Life" Check: If spread is too large relative to potential profit,
        # the trade is mathematically doomed. Discard it.
        try:
            current_spread = self.asset_service.get_spread(symbol)
            if current_spread is not None and current_spread > 0:
                # Normalize spread from points to price units
                spread_normalized = normalize_spread_to_price(current_spread, symbol)
                entry = getattr(signal, 'entry_price', 0)
                tp = getattr(signal, 'take_profit', 0)
                
                if entry > 0 and tp > 0:
                    profit_distance = abs(tp - entry)
                    
                    # Max Spread Threshold: 30% of Profit Distance
                    # e.g. If TP is $10 away, Spread must be < $3
                    MAX_SPREAD_RATIO = 0.3
                    
                    if spread_normalized > (profit_distance * MAX_SPREAD_RATIO):
                        logger.warning(
                            "Signal DISCARDED (Spread Protection): %s %s - Spread %.5f > %.0f%% of Profit Dist %.5f",
                            strategy_name, symbol, spread_normalized, MAX_SPREAD_RATIO*100, profit_distance
                        )
                        return None
        except (AttributeError, KeyError, ZeroDivisionError) as e:
            logger.debug("Spread check failed for %s: %s", symbol, e)
        
        # DEBUG: Log when signal is found
        logger.debug(
            "Signal detected: %s %s %s (entry: %.5f)",
            strategy_name, getattr(signal, 'action', '?'), symbol, 
            getattr(signal, 'entry_price', 0)
        )
        
        # Convert signal object to dict
        if hasattr(signal, '__dict__'):
            signal_dict = {
                'symbol': getattr(signal, 'symbol', symbol),
                'action': getattr(signal, 'action', 'UNKNOWN'),
                'entry_price': getattr(signal, 'entry_price', 0),
                'stop_loss': getattr(signal, 'stop_loss', 0),
                'take_profit': getattr(signal, 'take_profit', 0),
                'timeframe': timeframe,
                'confluence_score': getattr(signal, 'confluence_score', 70),
                'confluences': getattr(signal, 'confluences', []),
                'reasoning': getattr(signal, 'reasoning', ''),
                'timestamp': TimeService.get_iso_now(),
                'strategy_name': strategy_name,
                'logic_type': strategy_name  # For UI display
            }
            return signal_dict
        
        return None

    def _persist_and_alert_signal(self, signal_dict: Dict[str, Any], strategy_name: str) -> None:
        """Persist signal to storage and send alert.
        
        DEDUPLICATION: Checks if an active signal already exists for the same
        (symbol, action, strategy) combination. If so, skips persistence to
        prevent duplicate signals and repeated alerts.
        """
        try:
            symbol = signal_dict['symbol']
            action = signal_dict['action']
            
            # DEDUPLICATION CHECK: Look for existing signals with same key
            existing_signals = self.data_storage.get_smart_money_signals(limit=50)
            
            for existing in existing_signals:
                # Match (Symbol + Action + Strategy)
                if (existing.get('symbol') == symbol and 
                    existing.get('action') == action and
                    existing.get('strategy_name') == strategy_name):
                    
                    status = existing.get('status')
                    
                    # 1. If ACTIVE -> Skip (Duplicate)
                    if status == 'active':
                        logger.debug(
                            "Duplicate ACTIVE signal skipped: %s %s %s",
                            strategy_name, action, symbol
                        )
                        return

                    # 2. If COMPLETED -> Check recency (Re-entry block)
                    if status == 'completed':
                        # Prefer completed_at for re-entry calculation, fallback to creation timestamp
                        ts_str = existing.get('completed_at') or existing.get('timestamp', '')
                        try:
                            # Use TimeService to handle potentially naive legacy timestamps
                            ts = TimeService.parse_to_utc(ts_str)
                            
                            # Check against current UTC time
                            if (TimeService.get_current_utc() - ts).total_seconds() < 3600:
                                logger.debug(
                                    "Duplicate COMPLETED signal skipped (Cooldown): %s %s %s",
                                    strategy_name, action, symbol
                                )
                                return
                        except Exception:
                            pass
            
            # Generate unique ID (without timestamp to enable deduplication lookup)
            signal_id = f"{symbol}_{action}_{signal_dict['entry_price']:.5f}_{strategy_name}"
            signal_dict['id'] = signal_id
            signal_dict['status'] = 'active'  # Mark as active
            
            # Persist
            self.data_storage.save_smart_money_signal(signal_dict)
            
            # Alert via smart_money_automation (handles deduplication)
            if self.smart_money_automation.signal_alerts_enabled:
                from services.smart_money_automation.models import TradingSignal
                
                ts = TradingSignal(
                    symbol=signal_dict['symbol'],
                    action=signal_dict['action'],
                    entry_price=signal_dict['entry_price'],
                    stop_loss=signal_dict['stop_loss'],
                    take_profit=signal_dict['take_profit'],
                    timeframe=signal_dict['timeframe'],
                    confluence_score=signal_dict['confluence_score'],
                    confluences=signal_dict.get('confluences', []),
                    reasoning=f"[{strategy_name}] {signal_dict.get('reasoning', '')}",
                    timestamp=TimeService.get_current_utc()
                )
                self.smart_money_automation.alert_new_signal(ts)
                
            logger.info(
                "NEW Signal persisted: %s %s %s @ %.5f",
                strategy_name, signal_dict['action'], signal_dict['symbol'], signal_dict['entry_price']
            )
            
        except (KeyError, ValueError, AttributeError) as e:
            logger.error("Error persisting signal: %s", e, exc_info=True)

    def _run_indicator_scan(self, watchlist: list[str]) -> None:
        """
        Run registered indicator scans for watchlist symbols.
        
        This delegates to IndicatorScanner which handles:
        - Per-indicator throttling
        - Alert deduplication
        - Notification triggering
        """
        if self.indicator_scanner is None:
            return
        
        try:
            self.indicator_scanner.scan_all(watchlist)
        except (RuntimeError, AttributeError) as e:
            logger.debug("Error running indicator scan: %s", e)

