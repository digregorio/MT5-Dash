"""Backtest Service - Simulate Smart Money trading strategy on historical data"""
import logging
import MetaTrader5 as mt5
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime, timedelta
import pandas as pd
import numpy as np
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Trade:
    """Represents a simulated trade"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_time: datetime
    entry_price: float
    exit_time: Optional[datetime]
    exit_price: Optional[float]
    stop_loss: float
    take_profit: float
    volume: float
    profit: Optional[float] = None
    profit_pct: Optional[float] = None
    exit_reason: Optional[str] = None  # "TP", "SL", "END"
    duration: Optional[timedelta] = None


@dataclass
class BacktestResult:
    """Backtest results for a symbol"""
    symbol: str
    timeframe: str
    start_date: datetime
    end_date: datetime
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_profit: float
    total_profit_pct: float
    avg_profit: float
    avg_loss: float
    profit_factor: float
    max_drawdown: float
    max_drawdown_pct: float
    sharpe_ratio: float
    trades: List[Trade]
    equity_curve: List[Tuple[datetime, float]]


class BacktestService:
    """Service for backtesting Smart Money trading strategy"""
    
    def __init__(self, smart_money_service, asset_service):
        """Initialize BacktestService
        
        Args:
            smart_money_service: SmartMoneyService instance
            asset_service: AssetService instance
        """
        self.smart_money_service = smart_money_service
        self.asset_service = asset_service
    
    def run_backtest(self, symbol: str, timeframe: int, 
                    start_date: datetime, end_date: datetime,
                    initial_balance: float = 10000.0,
                    volume: float = 0.01,
                    min_confluence_score: int = 60,
                    commission: float = 0.0,
                    spread_points: float = 0.0,
                    progress_callback: Optional[Callable[[int, int, str], None]] = None) -> BacktestResult:
        """Run backtest on historical data
        
        Args:
            symbol: Symbol to test
            timeframe: MT5 timeframe constant
            start_date: Start date for backtest
            end_date: End date for backtest
            initial_balance: Starting balance
            volume: Volume per trade
            min_confluence_score: Minimum confluence score for signal
            commission: Commission per trade (optional)
            spread_points: Spread in points (optional)
            progress_callback: Optional callback function(current, total, message) for progress updates
            
        Returns:
            BacktestResult with all metrics
        """
        logger.info(f"Starting backtest for {symbol} from {start_date} to {end_date}")
        logger.info(f"Backtest parameters: timeframe={timeframe}, volume={volume}, min_confluence_score={min_confluence_score}, initial_balance={initial_balance}")
        
        if progress_callback:
            progress_callback(0, 100, "Initializing backtest...")
        
        # Ensure dates are timezone-naive datetime objects (MT5 requirement)
        if start_date.tzinfo is not None:
            start_date = start_date.replace(tzinfo=None)
        if end_date.tzinfo is not None:
            end_date = end_date.replace(tzinfo=None)
        
        # Get historical data using copy_rates_range for better reliability
        try:
            import MetaTrader5 as mt5
            
            # Try copy_rates_range first (works better for date ranges)
            logger.info(f"Fetching data using copy_rates_range for {symbol}")
            rates = mt5.copy_rates_range(symbol, timeframe, start_date, end_date)
            
            if rates is None or len(rates) == 0:
                # Fallback: try copy_rates_from with calculated count
                logger.warning(f"copy_rates_range returned no data, trying copy_rates_from")
                time_diff = end_date - start_date
                if timeframe == 5:  # M5
                    candles_needed = int(time_diff.total_seconds() / 300)
                elif timeframe == 15:  # M15
                    candles_needed = int(time_diff.total_seconds() / 900)
                elif timeframe == 60:  # H1
                    candles_needed = int(time_diff.total_seconds() / 3600)
                elif timeframe == 240:  # H4
                    candles_needed = int(time_diff.total_seconds() / 14400)
                else:
                    candles_needed = 1000
                
                candles_needed = min(candles_needed + 500, 10000)
                rates = mt5.copy_rates_from(symbol, timeframe, end_date, candles_needed)
            
            if rates is None or len(rates) == 0:
                logger.warning(f"No historical data available for {symbol} from {start_date} to {end_date}")
                return self._empty_result(symbol, timeframe, start_date, end_date)
            
            # Convert to DataFrame
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            # Filter data by date range (in case we got extra data)
            df = df[(df['time'] >= start_date) & (df['time'] <= end_date)].copy()
            
            # Sort by time to ensure chronological order
            df = df.sort_values('time').reset_index(drop=True)
            
            logger.info(f"Retrieved {len(df)} candles for backtest (from {df['time'].min()} to {df['time'].max()})")
            
            if progress_callback:
                progress_callback(0, 100, f"Data retrieved: {len(df)} candles")
            
            # Validate data quality
            if df.isnull().any().any():
                null_cols = df.columns[df.isnull().any()].tolist()
                logger.warning(f"Data contains NaN values in columns: {null_cols}")
            
            logger.info(f"Data columns: {df.columns.tolist()}")
            logger.info(f"Data shape: {df.shape}")
        except Exception as e:
            logger.error(f"Error retrieving historical data: {e}", exc_info=True)
            return self._empty_result(symbol, timeframe, start_date, end_date)
        
        if df.empty:
            logger.warning(f"No data in date range for {symbol}")
            return self._empty_result(symbol, timeframe, start_date, end_date)
        
        # Initialize backtest state
        balance = initial_balance
        equity = initial_balance
        trades: List[Trade] = []
        open_trade: Optional[Trade] = None
        equity_curve: List[Tuple[datetime, float]] = [(start_date, initial_balance)]
        peak_equity = initial_balance
        max_drawdown = 0.0
        max_drawdown_pct = 0.0
        
        # Track signals for debugging
        signals_generated = 0
        signals_accepted = 0
        signals_rejected_low_score = 0
        signals_failed_conditions = 0
        smart_money_data_failures = 0
        
        # Reset SmartMoneyService state before backtest (create fresh instance)
        # This is important because the service maintains state that can interfere with backtesting
        from services.smart_money_service import SmartMoneyService
        backtest_smart_money_service = SmartMoneyService(self.asset_service)
        original_smart_money_service = self.smart_money_service
        self.smart_money_service = backtest_smart_money_service
        
        # Get symbol info for spread calculation
        symbol_info = mt5.symbol_info(symbol)
        point = symbol_info.point if symbol_info else 0.00001
        digits = symbol_info.digits if symbol_info else 5
        
        # Process each candle (simulate real-time)
        # Start from index 50 to ensure we have enough data for structure calculation
        total_candles_to_process = len(df) - 50
        processed_candles = 0
        
        logger.info(f"Processing {total_candles_to_process} candles for backtest (starting from index 50, total: {len(df)})")
        
        if progress_callback:
            progress_callback(0, total_candles_to_process, f"Starting to process {total_candles_to_process} candles...")
        
        for i in range(50, len(df)):
            processed_candles += 1
            
            # Update progress every 10 candles or at important milestones
            if progress_callback and (processed_candles % 10 == 0 or processed_candles == 1 or processed_candles == total_candles_to_process):
                progress_pct = (processed_candles / total_candles_to_process) * 100 if total_candles_to_process > 0 else 0
                status_msg = f"Processing candle {processed_candles}/{total_candles_to_process} ({progress_pct:.1f}%) - Signals: {signals_generated} generated, {signals_accepted} accepted, {len(trades)} trades"
                progress_callback(processed_candles, total_candles_to_process, status_msg)
            current_candle = df.iloc[i]
            current_time = pd.to_datetime(current_candle['time'])
            current_price = current_candle['close']
            high = current_candle['high']
            low = current_candle['low']
            
            # Get data up to current candle for Smart Money calculation
            df_upto_current = df.iloc[:i+1].copy()
            
            # Calculate Smart Money data with exception handling
            try:
                smart_money_data = self._get_smart_money_data_for_backtest(
                    symbol, timeframe, df_upto_current
                )
                
                # Check if smart_money_data is valid (avoid DataFrame boolean ambiguity)
                if not smart_money_data:
                    smart_money_data_failures += 1
                    if i % 100 == 0:  # Log every 100 candles to avoid spam
                        logger.debug(f"Smart Money data calculation returned None at candle {i}")
                    continue
                data_df = smart_money_data.get('data')
                if data_df is None or (hasattr(data_df, 'empty') and data_df.empty):
                    smart_money_data_failures += 1
                    if i % 100 == 0:
                        logger.debug(f"Smart Money data is empty at candle {i}")
                    continue
            except Exception as e:
                smart_money_data_failures += 1
                if i % 100 == 0:
                    logger.warning(f"Exception calculating Smart Money data at candle {i}: {e}")
                continue
            
            # Check if we have an open trade
            if open_trade:
                # Check for exit conditions
                exit_reason, exit_price = self._check_exit_conditions(
                    open_trade, high, low, current_price
                )
                
                if exit_reason:
                    # Close trade
                    open_trade.exit_time = current_time
                    open_trade.exit_price = exit_price
                    open_trade.exit_reason = exit_reason
                    open_trade.duration = current_time - open_trade.entry_time
                    
                    # Calculate profit
                    if open_trade.action == "BUY":
                        profit = (exit_price - open_trade.entry_price) * open_trade.volume * 100000  # Lot size
                    else:  # SELL
                        profit = (open_trade.entry_price - exit_price) * open_trade.volume * 100000
                    
                    # Apply spread and commission
                    profit -= spread_points * point * open_trade.volume * 100000
                    profit -= commission
                    
                    open_trade.profit = profit
                    open_trade.profit_pct = (profit / balance) * 100
                    
                    balance += profit
                    equity = balance
                    trades.append(open_trade)
                    logger.info(f"Trade closed at {current_time}: {open_trade.action} @ {exit_price}, reason={exit_reason}, profit=${profit:.2f}")
                    open_trade = None
                    
                    # Update drawdown
                    if equity > peak_equity:
                        peak_equity = equity
                    
                    drawdown = peak_equity - equity
                    drawdown_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0
                    if drawdown > max_drawdown:
                        max_drawdown = drawdown
                    if drawdown_pct > max_drawdown_pct:
                        max_drawdown_pct = drawdown_pct
                    
                    equity_curve.append((current_time, equity))
            
            # Check for new signal (only if no open trade)
            if open_trade is None:
                # Generate signal using SmartMoneyAutomation
                from services.smart_money_automation import SmartMoneyAutomation
                automation = SmartMoneyAutomation(self.smart_money_service, None, None)
                automation.min_confluence_score = min_confluence_score
                automation.default_volume = volume
                
                try:
                    signal = automation.generate_signal(symbol, timeframe, smart_money_data)
                    
                    if signal:
                        signals_generated += 1
                        if signals_generated <= 10:  # Log first 10 signals for debugging
                            logger.debug(f"Signal generated at {current_time}: {signal.action}, score={signal.confluence_score}, confluences={signal.confluences}")
                        
                        if signal.confluence_score >= min_confluence_score:
                            signals_accepted += 1
                            # Open new trade
                            open_trade = Trade(
                                symbol=symbol,
                                action=signal.action,
                                entry_time=current_time,
                                entry_price=signal.entry_price_smart if signal.entry_price_smart else current_price,
                                exit_time=None,
                                exit_price=None,
                                stop_loss=signal.stop_loss_advanced if signal.stop_loss_advanced else signal.stop_loss,
                                take_profit=signal.take_profit_advanced if signal.take_profit_advanced else signal.take_profit,
                                volume=signal.volume if signal.volume else volume
                            )
                            
                            logger.info(f"Trade opened at {current_time}: {signal.action} @ {open_trade.entry_price}, SL={open_trade.stop_loss:.5f}, TP={open_trade.take_profit:.5f}, score={signal.confluence_score}")
                            
                            # Update equity curve
                            equity_curve.append((current_time, equity))
                        else:
                            signals_rejected_low_score += 1
                            if signals_rejected_low_score <= 10:  # Log first 10 rejections
                                logger.debug(f"Signal rejected: score {signal.confluence_score} < min {min_confluence_score}")
                    else:
                        signals_failed_conditions += 1
                except Exception as e:
                    logger.warning(f"Error generating signal at {current_time}: {e}", exc_info=True)
                    # Don't stop backtest on signal generation errors, just continue
                    continue
            
            # Update equity curve at end of data
            if i == len(df) - 1:
                equity_curve.append((current_time, equity))
        
        # Restore original service
        self.smart_money_service = original_smart_money_service
        
        if progress_callback:
            progress_callback(total_candles_to_process, total_candles_to_process, "Calculating final metrics...")
        
        logger.info(f"Backtest completed statistics:")
        logger.info(f"  - Signals generated: {signals_generated}")
        logger.info(f"  - Signals accepted (score >= {min_confluence_score}): {signals_accepted}")
        logger.info(f"  - Signals rejected (low score): {signals_rejected_low_score}")
        logger.info(f"  - Signals failed (no conditions met): {signals_failed_conditions}")
        logger.info(f"  - Smart Money data failures: {smart_money_data_failures}")
        logger.info(f"  - Trades executed: {len(trades)}")
        
        # Close any remaining open trade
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
            profit -= commission
            
            open_trade.profit = profit
            open_trade.profit_pct = (profit / balance) * 100
            
            balance += profit
            trades.append(open_trade)
        
        # Calculate metrics
        return self._calculate_metrics(
            symbol, timeframe, start_date, end_date,
            initial_balance, balance, trades, equity_curve,
            max_drawdown, max_drawdown_pct
        )
    
    def _get_smart_money_data_for_backtest(self, symbol: str, timeframe: int,
                                          df: pd.DataFrame) -> Optional[Dict]:
        """Get Smart Money data for backtest
        
        Args:
            symbol: Symbol name
            timeframe: Timeframe
            df: DataFrame with historical data up to current point
            
        Returns:
            Smart Money data dict or None
        """
        try:
            if df is None:
                return None
            if hasattr(df, 'empty') and df.empty:
                return None
            if len(df) < 50:
                return None
            
            # Validate required columns exist
            required_cols = ['time', 'open', 'high', 'low', 'close']
            missing_cols = [col for col in required_cols if col not in df.columns]
            if missing_cols:
                logger.warning(f"DataFrame missing required columns: {missing_cols}")
                return None
            
            # Create a fresh SmartMoneyService instance to avoid state issues
            # Use the asset_service to create a temporary service instance
            from services.smart_money_service import SmartMoneyService
            temp_service = SmartMoneyService(self.asset_service)
            
            # Use get_all_data which properly calculates everything
            # But we need to manually set the data
            # Actually, let's use the existing service but ensure we use the provided df
            # The issue is that get_all_data fetches from asset_service, so we need a workaround
            
            # Calculate swing structure (size 50)
            swing_structure = self.smart_money_service.calculate_structure(df, size=50, internal=False)
            
            # Calculate internal structure (size 5)
            internal_structure = self.smart_money_service.calculate_structure(df, size=5, internal=True)
            
            # Detect order blocks if new structure found
            if swing_structure.get('new_structure'):
                struct = swing_structure['new_structure']
                pivot = self.smart_money_service.swing_high if struct['bias'] == 'BULLISH' else self.smart_money_service.swing_low
                from services.smart_money_service import Bias
                bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
                self.smart_money_service.detect_order_blocks(df, pivot, bias, internal=False)
            
            if internal_structure.get('new_structure'):
                struct = internal_structure['new_structure']
                pivot = self.smart_money_service.internal_high if struct['bias'] == 'BULLISH' else self.smart_money_service.internal_low
                from services.smart_money_service import Bias
                bias = Bias.BULLISH if struct['bias'] == 'BULLISH' else Bias.BEARISH
                self.smart_money_service.detect_order_blocks(df, pivot, bias, internal=True)
            
            # Update order block mitigation
            self.smart_money_service.update_order_block_mitigation(df)
            
            # Detect Fair Value Gaps
            self.smart_money_service.detect_fair_value_gaps(df)
            self.smart_money_service.update_fvg_mitigation(df)
            
            # Calculate Premium/Discount zones
            zones = self.smart_money_service.calculate_premium_discount_zones()
            
            # Prepare order blocks data
            swing_obs = []
            for ob in self.smart_money_service.swing_order_blocks[-20:]:
                try:
                    bias_str = 'BULLISH' if hasattr(ob.bias, 'value') and ob.bias.value == 1 else 'BEARISH'
                    swing_obs.append({
                        'bias': bias_str,
                        'high': ob.bar_high,
                        'low': ob.bar_low,
                        'time': ob.bar_time.isoformat() if ob.bar_time else None,
                        'mitigated': ob.mitigated
                    })
                except:
                    continue
            
            internal_obs = []
            for ob in self.smart_money_service.internal_order_blocks[-20:]:
                try:
                    bias_str = 'BULLISH' if hasattr(ob.bias, 'value') and ob.bias.value == 1 else 'BEARISH'
                    internal_obs.append({
                        'bias': bias_str,
                        'high': ob.bar_high,
                        'low': ob.bar_low,
                        'time': ob.bar_time.isoformat() if ob.bar_time else None,
                        'mitigated': ob.mitigated
                    })
                except:
                    continue
            
            # Prepare FVGs
            fvgs = []
            for fvg in self.smart_money_service.fair_value_gaps[-20:]:
                try:
                    bias_str = 'BULLISH' if hasattr(fvg.bias, 'value') and fvg.bias.value == 1 else 'BEARISH'
                    fvgs.append({
                        'bias': bias_str,
                        'top': fvg.top,
                        'bottom': fvg.bottom,
                        'time': fvg.time.isoformat() if fvg.time else None,
                        'mitigated': fvg.mitigated
                    })
                except:
                    continue
            
            # Prepare structure data
            swing_pivot_high = {
                'price': self.smart_money_service.swing_high.current_level if hasattr(self.smart_money_service.swing_high, 'current_level') and self.smart_money_service.swing_high.current_level else 0,
                'time': self.smart_money_service.swing_high.bar_time.isoformat() if hasattr(self.smart_money_service.swing_high, 'bar_time') and self.smart_money_service.swing_high.bar_time else None
            }
            swing_pivot_low = {
                'price': self.smart_money_service.swing_low.current_level if hasattr(self.smart_money_service.swing_low, 'current_level') and self.smart_money_service.swing_low.current_level else 0,
                'time': self.smart_money_service.swing_low.bar_time.isoformat() if hasattr(self.smart_money_service.swing_low, 'bar_time') and self.smart_money_service.swing_low.bar_time else None
            }
            
            # Timeframe label
            tf_map = {5: "M5", 15: "M15", 60: "H1", 240: "H4"}
            tf_label = tf_map.get(timeframe, str(timeframe))
            
            # Get structures from swing_structure result
            structures_list = swing_structure.get('structures', [])
            # If empty, try to get from service's structure list (fallback)
            if not structures_list and hasattr(self.smart_money_service, 'swing_structures'):
                structures_list = [
                    {
                        'type': s.type,
                        'price': s.pivot.price if hasattr(s.pivot, 'price') else 0,
                        'time': s.time.isoformat() if s.time else None,
                        'bias': s.bias.name if hasattr(s.bias, 'name') else str(s.bias)
                    }
                    for s in self.smart_money_service.swing_structures[-10:] if s
                ]
            
            return {
                'symbol': symbol,
                'timeframe': tf_label,
                'data': df,
                'swing_structure': {
                    'trend': swing_structure.get('trend', 'NEUTRAL'),
                    'pivot_high': swing_pivot_high,
                    'pivot_low': swing_pivot_low,
                    'structures': structures_list  # Include actual structures
                },
                'internal_structure': internal_structure,
                'swing_order_blocks': swing_obs,
                'internal_order_blocks': internal_obs,
                'fair_value_gaps': fvgs,
                'premium_discount_zones': zones
            }
        except Exception as e:
            logger.error(f"Error getting Smart Money data for backtest: {e}", exc_info=True)
            return None
    
    def _check_exit_conditions(self, trade: Trade, high: float, low: float,
                               close: float) -> Tuple[Optional[str], Optional[float]]:
        """Check if trade should be closed
        
        Returns:
            Tuple of (exit_reason, exit_price) or (None, None)
        """
        if trade.action == "BUY":
            # Check TP
            if high >= trade.take_profit:
                return "TP", trade.take_profit
            
            # Check SL
            if low <= trade.stop_loss:
                return "SL", trade.stop_loss
        else:  # SELL
            # Check TP
            if low <= trade.take_profit:
                return "TP", trade.take_profit
            
            # Check SL
            if high >= trade.stop_loss:
                return "SL", trade.stop_loss
        
        return None, None
    
    def _calculate_metrics(self, symbol: str, timeframe: int,
                          start_date: datetime, end_date: datetime,
                          initial_balance: float, final_balance: float,
                          trades: List[Trade], equity_curve: List[Tuple[datetime, float]],
                          max_drawdown: float, max_drawdown_pct: float) -> BacktestResult:
        """Calculate backtest metrics
        
        Args:
            symbol: Symbol name
            timeframe: Timeframe
            start_date: Start date
            end_date: End date
            initial_balance: Starting balance
            final_balance: Final balance
            trades: List of completed trades
            equity_curve: Equity curve data
            max_drawdown: Maximum drawdown
            max_drawdown_pct: Maximum drawdown percentage
            
        Returns:
            BacktestResult object
        """
        total_trades = len(trades)
        winning_trades = [t for t in trades if t.profit and t.profit > 0]
        losing_trades = [t for t in trades if t.profit and t.profit <= 0]
        
        win_rate = (len(winning_trades) / total_trades * 100) if total_trades > 0 else 0
        
        total_profit = final_balance - initial_balance
        total_profit_pct = (total_profit / initial_balance * 100) if initial_balance > 0 else 0
        
        avg_profit = np.mean([t.profit for t in winning_trades]) if winning_trades else 0
        avg_loss = np.mean([t.profit for t in losing_trades]) if losing_trades else 0
        
        gross_profit = sum([t.profit for t in winning_trades]) if winning_trades else 0
        gross_loss = abs(sum([t.profit for t in losing_trades])) if losing_trades else 1
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0
        
        # Calculate Sharpe ratio (simplified)
        if len(equity_curve) > 1:
            returns = [equity_curve[i+1][1] / equity_curve[i][1] - 1 
                      for i in range(len(equity_curve)-1)]
            if returns:
                mean_return = np.mean(returns)
                std_return = np.std(returns)
                sharpe_ratio = (mean_return / std_return * np.sqrt(252)) if std_return > 0 else 0
            else:
                sharpe_ratio = 0
        else:
            sharpe_ratio = 0
        
        # Timeframe label - handle MT5 constants (they're integers like 5, 15, 60, 240, 16385 for H1, etc.)
        import MetaTrader5 as mt5
        # Map MT5 constants to labels
        tf_map = {
            mt5.TIMEFRAME_M5: "M5",
            mt5.TIMEFRAME_M15: "M15", 
            mt5.TIMEFRAME_M30: "M30",
            mt5.TIMEFRAME_H1: "H1",
            mt5.TIMEFRAME_H4: "H4",
            mt5.TIMEFRAME_D1: "D1",
            # Fallback for integer values
            5: "M5",
            15: "M15",
            30: "M30",
            60: "H1",
            240: "H4",
            1440: "D1"
        }
        tf_label = tf_map.get(timeframe, str(timeframe))
        logger.debug(f"Timeframe conversion: {timeframe} -> {tf_label}")
        
        return BacktestResult(
            symbol=symbol,
            timeframe=tf_label,
            start_date=start_date,
            end_date=end_date,
            total_trades=total_trades,
            winning_trades=len(winning_trades),
            losing_trades=len(losing_trades),
            win_rate=win_rate,
            total_profit=total_profit,
            total_profit_pct=total_profit_pct,
            avg_profit=avg_profit,
            avg_loss=avg_loss,
            profit_factor=profit_factor,
            max_drawdown=max_drawdown,
            max_drawdown_pct=max_drawdown_pct,
            sharpe_ratio=sharpe_ratio,
            trades=trades,
            equity_curve=equity_curve
        )
    
    def _empty_result(self, symbol: str, timeframe: int,
                     start_date: datetime, end_date: datetime) -> BacktestResult:
        """Create empty backtest result"""
        import MetaTrader5 as mt5
        tf_map = {
            mt5.TIMEFRAME_M5: "M5",
            mt5.TIMEFRAME_M15: "M15",
            mt5.TIMEFRAME_M30: "M30",
            mt5.TIMEFRAME_H1: "H1",
            mt5.TIMEFRAME_H4: "H4",
            mt5.TIMEFRAME_D1: "D1",
            5: "M5", 15: "M15", 30: "M30", 60: "H1", 240: "H4", 1440: "D1"
        }
        tf_label = tf_map.get(timeframe, str(timeframe))
        
        return BacktestResult(
            symbol=symbol,
            timeframe=tf_label,
            start_date=start_date,
            end_date=end_date,
            total_trades=0,
            winning_trades=0,
            losing_trades=0,
            win_rate=0.0,
            total_profit=0.0,
            total_profit_pct=0.0,
            avg_profit=0.0,
            avg_loss=0.0,
            profit_factor=0.0,
            max_drawdown=0.0,
            max_drawdown_pct=0.0,
            sharpe_ratio=0.0,
            trades=[],
            equity_curve=[]
        )
    
    def generate_report(self, result: BacktestResult) -> Dict:
        """Generate detailed report from backtest result
        
        Args:
            result: BacktestResult object
            
        Returns:
            Dict with report data
        """
        return {
            'symbol': result.symbol,
            'timeframe': result.timeframe,
            'period': f"{result.start_date.strftime('%Y-%m-%d')} to {result.end_date.strftime('%Y-%m-%d')}",
            'total_trades': result.total_trades,
            'winning_trades': result.winning_trades,
            'losing_trades': result.losing_trades,
            'win_rate': f"{result.win_rate:.2f}%",
            'total_profit': f"${result.total_profit:.2f}",
            'total_profit_pct': f"{result.total_profit_pct:.2f}%",
            'avg_profit': f"${result.avg_profit:.2f}",
            'avg_loss': f"${result.avg_loss:.2f}",
            'profit_factor': f"{result.profit_factor:.2f}",
            'max_drawdown': f"${result.max_drawdown:.2f}",
            'max_drawdown_pct': f"{result.max_drawdown_pct:.2f}%",
            'sharpe_ratio': f"{result.sharpe_ratio:.2f}",
            'trades_count': len(result.trades)
        }
    
    def _diagnose_data_issue(self, symbol: str, timeframe: int, 
                             start_date: datetime, end_date: datetime) -> Dict:
        """Diagnose data availability issues
        
        Returns:
            Dict with diagnosis information
        """
        diagnosis = {
            'symbol': symbol,
            'timeframe': timeframe,
            'date_range': f"{start_date} to {end_date}",
            'mt5_connected': False,
            'symbol_exists': False,
            'data_available': False,
            'candles_retrieved': 0,
            'errors': []
        }
        
        try:
            import MetaTrader5 as mt5
            
            # Check MT5 connection
            account_info = mt5.account_info()
            diagnosis['mt5_connected'] = account_info is not None
            
            if not diagnosis['mt5_connected']:
                diagnosis['errors'].append("MT5 not connected")
                return diagnosis
            
            # Check if symbol exists
            symbol_info = mt5.symbol_info(symbol)
            diagnosis['symbol_exists'] = symbol_info is not None
            
            if not diagnosis['symbol_exists']:
                diagnosis['errors'].append(f"Symbol {symbol} not found")
                return diagnosis
            
            # Try to retrieve data
            rates = mt5.copy_rates_range(symbol, timeframe, start_date, end_date)
            if rates is None or len(rates) == 0:
                diagnosis['errors'].append(f"No data returned from copy_rates_range")
                return diagnosis
            
            diagnosis['data_available'] = True
            diagnosis['candles_retrieved'] = len(rates)
            
            # Convert to DataFrame for additional checks
            df = pd.DataFrame(rates)
            if 'time' in df.columns:
                df['time'] = pd.to_datetime(df['time'], unit='s')
                diagnosis['data_start'] = df['time'].min().isoformat()
                diagnosis['data_end'] = df['time'].max().isoformat()
            
        except Exception as e:
            diagnosis['errors'].append(f"Error during diagnosis: {str(e)}")
            logger.error(f"Error in data diagnosis: {e}", exc_info=True)
        
        return diagnosis
    
    def _validate_smart_money_data(self, smart_money_data: Dict) -> Dict:
        """Validate Smart Money data structure
        
        Returns:
            Dict with validation results
        """
        validation = {
            'valid': False,
            'has_data': False,
            'has_structure': False,
            'has_order_blocks': False,
            'has_fvgs': False,
            'has_zones': False,
            'errors': []
        }
        
        if not smart_money_data:
            validation['errors'].append("smart_money_data is None or empty")
            return validation
        
        # Check data DataFrame
        data_df = smart_money_data.get('data')
        if data_df is None:
            validation['errors'].append("No 'data' key in smart_money_data")
            return validation
        
        if hasattr(data_df, 'empty') and data_df.empty:
            validation['errors'].append("Data DataFrame is empty")
            return validation
        
        validation['has_data'] = True
        
        # Check structure
        swing_structure = smart_money_data.get('swing_structure')
        if swing_structure:
            validation['has_structure'] = True
        
        # Check order blocks
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        internal_obs = smart_money_data.get('internal_order_blocks', [])
        if swing_obs or internal_obs:
            validation['has_order_blocks'] = True
        
        # Check FVGs
        fvgs = smart_money_data.get('fair_value_gaps', [])
        if fvgs:
            validation['has_fvgs'] = True
        
        # Check zones
        zones = smart_money_data.get('premium_discount_zones')
        if zones:
            validation['has_zones'] = True
        
        validation['valid'] = validation['has_data']
        
        return validation

