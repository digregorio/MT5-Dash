"""Backtest Engine - Core simulation loop and logic"""
import logging
import MetaTrader5 as mt5
import pandas as pd
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime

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
            progress_callback: Optional[Callable[[int, int, str], None]] = None) -> BacktestResult:
        """Run backtest simulation"""
        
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
        
        # Counters
        signals_generated = 0
        signals_accepted = 0
        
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
            
        for i in range(50, len(df)):
            processed += 1
            if progress_callback and (processed % 10 == 0 or processed == 1):
                progress_pct = (processed / total_candles) * 100 if total_candles > 0 else 0
                msg = f"Processing {processed}/{total_candles} ({progress_pct:.1f}%) - Signal detected: {signals_generated} | Trades: {len(trades)}"
                progress_callback(processed, total_candles, msg)
                
            current_candle = df.iloc[i]
            current_time = pd.to_datetime(current_candle['time'])
            current_price = current_candle['close']
            high = current_candle['high']
            low = current_candle['low']
            
            # Prepare data slice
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
                
                # STRATEGY-BASED ENTRY (legacy Strategy interface)
                elif strategy:
                    # Enrich context with ATR (simple approx or calc)
                    # For now using simple High-Low range as proxy or 0
                    current_atr = high - low # Fallback
                    
                    context = {
                        'smart_money_data': {
                            'swing_structure': smart_money_data['swing_structure'],
                            'internal_structure': smart_money_data['internal_structure'],
                            # Convert objects to dicts if needed by strategy
                            'swing_order_blocks': [
                                {
                                    'high': ob.high, 'low': ob.low, 'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                                    'mitigated': ob.mitigated, 'time': ob.time
                                } for ob in smart_money_data.get('swing_order_blocks', [])
                            ],
                            'internal_order_blocks': [
                                {
                                    'high': ob.high, 'low': ob.low, 'bias': ob.bias.name if hasattr(ob.bias, 'name') else str(ob.bias),
                                    'mitigated': ob.mitigated, 'time': ob.time
                                } for ob in smart_money_data.get('internal_order_blocks', [])
                            ],
                            'fair_value_gaps': [
                                {
                                    'top': fvg.top, 'bottom': fvg.bottom, 'bias': fvg.bias.name if hasattr(fvg.bias, 'name') else str(fvg.bias),
                                    'mitigated': fvg.mitigated, 'time': fvg.time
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
            
        return calculate_metrics(
            symbol, timeframe, start_date, end_date,
            initial_balance, balance, trades, equity_curve,
            max_drawdown, max_drawdown_pct
        )

    def _get_historical_data(self, symbol, timeframe, start, end, cb):
        """Fetch historical data"""
        try:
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
            
            # Format data for SignalGenerator
            return {
                'symbol': symbol,
                'timeframe': timeframe,
                'data': df,
                'swing_structure': swing_structure,
                'internal_structure': internal_structure,
                'swing_order_blocks': self.smart_money_service.swing_order_blocks[-20:], # objects
                'internal_order_blocks': self.smart_money_service.internal_order_blocks[-20:],
                'fair_value_gaps': self.smart_money_service.fair_value_gaps[-20:],
                'premium_discount_zones': zones
            }
        except Exception as e:
            logger.error(f"Error getting smart money data: {e}", exc_info=True)
            return None
