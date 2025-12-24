"""Backtest Engine - Core simulation loop and logic"""
import logging
import MetaTrader5 as mt5
import pandas as pd
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime, timedelta

from .models import Trade, BacktestResult
from .metrics import calculate_metrics, create_empty_result

logger = logging.getLogger(__name__)

class BacktestEngine:
    """Core engine for running backtests"""
    
    def __init__(self, smart_money_service, asset_service):
        self.smart_money_service = smart_money_service
        self.asset_service = asset_service

    def run(self, symbol: str, timeframe: int, 
            start_date: datetime, end_date: datetime,
            initial_balance: float = 10000.0,
            volume: float = 0.01,
            min_confluence_score: Optional[int] = 60,
            spread_points: float = 0.0,
            strategy: Optional[object] = None,
            progress_callback: Optional[Callable[[int, int, str], None]] = None,
            sl_tp_config: Optional[Dict] = None) -> BacktestResult:
        """Run backtest simulation
        
        Args:
            sl_tp_config: Optional TP/SL config dict with mode, multipliers, etc.
        """
        
        logger.info(f"Starting backtest for {symbol} from {start_date} to {end_date}")
        
        if progress_callback:
            progress_callback(0, 100, "Initializing backtest...")
        
        # Ensure dates are timezone-naive
        if start_date.tzinfo is not None:
            start_date = start_date.replace(tzinfo=None)
        if end_date.tzinfo is not None:
            end_date = end_date.replace(tzinfo=None)
            
        # Get historical data
        df = self._get_historical_data(symbol, timeframe, start_date, end_date, progress_callback)
        
        if df.empty:
            return create_empty_result(symbol, timeframe, start_date, end_date)
            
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
        
        # Pre-calculate IVR indicators (MTF & Performance Optimization)
        # Avoids O(N^2) indicator calculation inside the loop
        from services.smart_money_automation.strategy_ivr import IVRStrategy
        
        # Import data validator for defensive instrumentation
        try:
            from utils.mt5_data_validator import MT5DataValidator, alert_zero_trades
            has_validator = True
        except ImportError:
            has_validator = False
        
        df_h4 = None
        
        if strategy and type(strategy).__name__ == 'IVRStrategy':
            logger.info("Pre-calculating MTF indicators for IVR strategy...")
            
            # 1. Calculate Entry Indicators (M15) on full DF
            df = strategy.calculate_m15_indicators(df)
            
            # 2. Fetch and Calculate Context Indicators (H4)
            # Need H4 data starting earlier for Swing context
            h4_start = start_date - timedelta(days=20) 
            logger.info(f"Fetching H4 context data from {h4_start}")
            
            df_h4 = self._get_historical_data(
                symbol, mt5.TIMEFRAME_H4, h4_start, end_date, None
            )
            
            if not df_h4.empty:
                df_h4 = strategy.calculate_h4_indicators(df_h4)
                logger.info(f"H4 Context Data: {len(df_h4)} bars")
                
                # Validate data after indicator calculation
                if has_validator:
                    is_valid, report = MT5DataValidator.validate_for_strategy(df, df_h4, symbol)
                    if not is_valid:
                        logger.error(f"Data validation failed for {symbol}: {report}")
            else:
                logger.error("Failed to fetch H4 context data!")
        
        # IVR SCALPING Strategy - M15 context, M1 entry
        df_m15_context = None
        
        if strategy and type(strategy).__name__ == 'IVRScalpStrategy':
            logger.info("Pre-calculating MTF indicators for IVR SCALPING strategy...")
            
            # 1. Calculate Entry Indicators (M1) on full DF
            df = strategy.calculate_m1_indicators(df)
            
            # 2. Fetch and Calculate Context Indicators (M15)
            # Need M15 data starting earlier for Swing context
            m15_start = start_date - timedelta(days=5)  # Shorter lookback for M15
            logger.info(f"Fetching M15 context data from {m15_start}")
            
            df_m15_context = self._get_historical_data(
                symbol, mt5.TIMEFRAME_M15, m15_start, end_date, None
            )
            
            if not df_m15_context.empty:
                df_m15_context = strategy.calculate_m15_context_indicators(df_m15_context)
                logger.info(f"M15 Context Data: {len(df_m15_context)} bars")
            else:
                logger.error("Failed to fetch M15 context data for scalping!")
        
        # Service management
        from services.smart_money_service import SmartMoneyService
        backtest_smart_money_service = SmartMoneyService(self.asset_service)
        original_smart_money_service = self.smart_money_service
        self.smart_money_service = backtest_smart_money_service
        
        # Symbol info
        symbol_info = mt5.symbol_info(symbol)
        point = symbol_info.point if symbol_info else 0.00001
        
        # Process loop
        total_candles = len(df) - 50
        processed = 0
        
        if progress_callback:
            progress_callback(0, total_candles, f"Processing {total_candles} candles...")
        
        # Dynamic progress update frequency based on data size
        progress_update_interval = 100 if total_candles > 10000 else 10
            
        for i in range(50, len(df)):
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
            
            # Prepare data slice
            # Performance Optimization: Skip SMC calculation for IVR strategies (they use pre-calculated indicators)
            is_ivr = strategy and type(strategy).__name__ in ('IVRStrategy', 'IVRScalpStrategy')
            
            if is_ivr:
                smart_money_data = {} # Not used by IVR/Scalp
            else:
                df_upto_current = df.iloc[:i+1].copy()
                smart_money_data = self._get_smart_money_data_for_backtest(symbol, timeframe, df_upto_current)
                
                if not smart_money_data:
                    continue
                
            # Exit Logic
            if open_trade:
                exit_reason = None
                exit_price = None
                
                # Use StandardSMCStrategy exit logic if available
                from services.smart_money_automation.strategy import StandardSMCStrategy
                from services.smart_money_automation.models import TradingSignal
                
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
                    except Exception as e:
                        logger.error(f"StandardSMCStrategy exit check error: {e}", exc_info=True)
                        # Fallback to basic exit check
                        exit_reason, exit_price = self._check_exit_conditions(open_trade, high, low, current_price)
                else:
                    # Standard exit check
                    exit_reason, exit_price = self._check_exit_conditions(open_trade, high, low, current_price)
                
                if exit_reason:
                    open_trade.exit_time = current_time
                    open_trade.exit_price = exit_price
                    open_trade.exit_reason = exit_reason
                    open_trade.duration = current_time - open_trade.entry_time
                    
                    if open_trade.action == "BUY":
                        profit = (exit_price - open_trade.entry_price) * open_trade.volume * 100000
                    else:
                        profit = (open_trade.entry_price - exit_price) * open_trade.volume * 100000
                        
                    profit -= spread_points * point * open_trade.volume * 100000
                    # Commission removed
                    
                    open_trade.profit = profit
                    open_trade.profit_pct = (profit / balance) * 100
                    
                    balance += profit
                    equity = balance
                    trades.append(open_trade)
                    open_trade = None
                    
                    # Update Drawdown
                    if equity > peak_equity:
                        peak_equity = equity
                    drawdown = peak_equity - equity
                    dd_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0
                    max_drawdown = max(max_drawdown, drawdown)
                    max_drawdown_pct = max(max_drawdown_pct, dd_pct)
                    
                    equity_curve.append((current_time, equity))
            
            # Entry Logic
            if open_trade is None:
                # Check if strategy is StandardSMCStrategy (new architecture)
                from services.smart_money_automation.strategy import StandardSMCStrategy
                from services.smart_money_automation.strategy_ivr import IVRStrategy
                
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
                                    volume=signal.volume or volume
                                )
                                equity_curve.append((current_time, equity))
                    except Exception as e:
                        logger.error(f"StandardSMCStrategy error: {e}", exc_info=True)
                        continue
                
                # IVR Strategy - uses DataFrame directly (Optimized MTF)
                elif strategy and type(strategy).__name__ == 'IVRStrategy':
                    try:
                        if df_h4 is None or df_h4.empty:
                            logger.error("Missing H4 data for IVR Strategy")
                            continue
                            
                        signal = strategy.check_entry(
                            df_m15=df,  # Pass full DF (pre-calculated)
                            df_h4=df_h4, # Pass full H4 DF
                            symbol=symbol,
                            idx=i       # Current bar index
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
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit,
                                volume=signal.volume or volume
                            )
                            equity_curve.append((current_time, equity))
                    except Exception as e:
                        logger.error(f"IVRStrategy error: {e}", exc_info=True)
                        continue
                
                # IVR SCALPING Strategy - uses M15 context + M1 entry
                elif strategy and type(strategy).__name__ == 'IVRScalpStrategy':
                    try:
                        if df_m15_context is None or df_m15_context.empty:
                            logger.error("Missing M15 context data for IVR Scalping Strategy")
                            continue
                            
                        signal = strategy.check_entry(
                            df_m1=df,  # Pass full M1 DF (pre-calculated)
                            df_m15=df_m15_context,  # Pass full M15 context DF
                            symbol=symbol,
                            idx=i  # Current bar index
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
                                stop_loss=signal.stop_loss,
                                take_profit=signal.take_profit,
                                volume=signal.volume or volume
                            )
                            equity_curve.append((current_time, equity))
                    except Exception as e:
                        logger.error(f"IVRScalpStrategy error: {e}", exc_info=True)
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
                                volume=volume
                            )
                            equity_curve.append((current_time, equity))
                    except Exception as e:
                        logger.error(f"Strategy error: {e}", exc_info=True)
                        continue
                
                # LEGACY AUTOMATION ENTRY
                else: 
                    from services.smart_money_automation import SmartMoneyAutomation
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
                                volume=signal.volume or volume
                            )
                            equity_curve.append((current_time, equity))
                    except Exception:
                        continue
            
            if i == len(df) - 1:
                equity_curve.append((current_time, equity))
                
        # Restore service
        self.smart_money_service = original_smart_money_service
        
        # Close remaining trade
        if open_trade:
            last_price = df.iloc[-1]['close']
            open_trade.exit_time = df.iloc[-1]['time']
            open_trade.exit_price = last_price
            open_trade.exit_reason = "END"
            open_trade.duration = open_trade.exit_time - open_trade.entry_time
            
            if open_trade.action == "BUY":
                profit = (last_price - open_trade.entry_price) * open_trade.volume * 100000
            else:
                profit = (open_trade.entry_price - last_price) * open_trade.volume * 100000
                
            profit -= spread_points * point * open_trade.volume * 100000
            
            open_trade.profit = profit
            open_trade.profit_pct = (profit / balance) * 100
            balance += profit
            trades.append(open_trade)
            
        # Calculate metrics
        result = calculate_metrics(
            symbol, timeframe, start_date, end_date,
            initial_balance, balance, trades, equity_curve,
            max_drawdown, max_drawdown_pct
        )
        
        # Alert if zero trades (defensive instrumentation)
        if result.total_trades == 0 and "FAKE_DATA" not in symbol:
            try:
                from utils.mt5_data_validator import alert_zero_trades
                tf_name = {mt5.TIMEFRAME_M5: 'M5', mt5.TIMEFRAME_M15: 'M15', 
                          mt5.TIMEFRAME_H1: 'H1', mt5.TIMEFRAME_H4: 'H4'}.get(timeframe, str(timeframe))
                strategy_name = type(strategy).__name__ if strategy else 'Legacy'
                alert_zero_trades(symbol, tf_name, len(df), strategy_name)
            except ImportError:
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

    def _check_exit_conditions(self, trade, high, low, close):
        """Check TP/SL"""
        if trade.action == "BUY":
            if high >= trade.take_profit: return "TP", trade.take_profit
            if low <= trade.stop_loss: return "SL", trade.stop_loss
        else:
            if low <= trade.take_profit: return "TP", trade.take_profit
            if high >= trade.stop_loss: return "SL", trade.stop_loss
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
