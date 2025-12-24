"""Smart Money Concepts - Backtesting Engine

A complete backtesting system that leverages the existing SMC modules
(SMCEngine, StandardSMCStrategy, SMCState) to simulate trading and
generate performance metrics.
"""
import pandas as pd
import numpy as np
import logging
from dataclasses import dataclass, field
from typing import Dict, Optional, List, Tuple
from datetime import datetime, timedelta
from enum import Enum

from .state import SMCState
from .engine import SMCEngine
from .strategy import StandardSMCStrategy
from .risk import RiskCalculator
from .models import TradingSignal
from .models_smc import Bias

logger = logging.getLogger(__name__)


class TradeStatus(Enum):
    """Trade status enumeration"""
    OPEN = "open"
    CLOSED_TP = "closed_tp"
    CLOSED_SL = "closed_sl"
    CLOSED_INVALIDATION = "closed_invalidation"
    CLOSED_SIGNAL = "closed_signal"


@dataclass
class BacktestTrade:
    """Represents a single trade in the backtest"""
    id: int
    symbol: str
    timeframe: int
    action: str  # "BUY" or "SELL"
    entry_price: float
    entry_time: datetime
    stop_loss: float
    take_profit: float
    
    # Partial TP tracking
    tp1_price: float = 0.0  # 1R target
    tp2_price: float = 0.0  # 2R target
    tp3_price: float = 0.0  # 3R target
    
    # Position sizing
    initial_risk: float = 0.0  # Distance to SL in price units
    position_size: float = 1.0  # Lot size or units
    remaining_size: float = 1.0  # After partial TPs
    
    # Exit info
    exit_price: float = 0.0
    exit_time: Optional[datetime] = None
    status: TradeStatus = TradeStatus.OPEN
    exit_reason: str = ""
    
    # Profit tracking
    realized_pnl: float = 0.0
    rr_achieved: float = 0.0
    
    # Confluences and reasoning
    confluences: List[str] = field(default_factory=list)
    reasoning: str = ""
    
    def calculate_pnl(self, exit_price: float) -> float:
        """Calculate PnL for the remaining position at given exit price"""
        if self.action == "BUY":
            return (exit_price - self.entry_price) * self.remaining_size
        else:
            return (self.entry_price - exit_price) * self.remaining_size
    
    def calculate_rr(self, exit_price: float) -> float:
        """Calculate R:R ratio achieved at given exit price"""
        if self.initial_risk == 0:
            return 0.0
        if self.action == "BUY":
            return (exit_price - self.entry_price) / self.initial_risk
        else:
            return (self.entry_price - exit_price) / self.initial_risk


@dataclass
class BacktestMetrics:
    """Performance metrics from backtest results"""
    # Core Performance
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    breakeven_trades: int = 0
    win_rate: float = 0.0
    
    # Profitability
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_profit: float = 0.0
    profit_factor: float = 0.0
    
    # Risk Metrics
    max_drawdown: float = 0.0
    max_drawdown_percent: float = 0.0
    avg_drawdown: float = 0.0
    recovery_factor: float = 0.0
    
    # Trade Quality
    avg_win: float = 0.0
    avg_loss: float = 0.0
    avg_rr_achieved: float = 0.0
    expectancy: float = 0.0
    
    # Distribution
    avg_trade_duration: float = 0.0  # In bars
    largest_win: float = 0.0
    largest_loss: float = 0.0
    
    # Ratios
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    
    # Trade breakdown by type
    tp1_exits: int = 0
    tp2_exits: int = 0
    tp3_exits: int = 0
    sl_exits: int = 0
    invalidation_exits: int = 0
    
    # ========== EXECUTION REALISM METRICS (NEW) ==========
    spread_cost_total: float = 0.0      # Total cost from spread
    slippage_cost_total: float = 0.0    # Total cost from slippage
    ambiguous_bars: int = 0             # Bars where both SL and TP could hit
    skipped_sl_too_large: int = 0       # Trades skipped due to large SL
    skipped_sl_too_small: int = 0       # Trades skipped due to small SL


@dataclass 
class BacktestConfig:
    """Configuration for backtest execution"""
    # Core settings
    symbol: str = "XAUUSD"
    timeframe: int = 15  # Minutes (M15)
    
    # ========== STRATEGY MODE ==========
    strategy_mode: str = "SMC"  # "SMC" or "IVR"
    
    # SMC Engine settings (for SMC mode)
    swing_size: int = 50
    internal_size: int = 5
    
    # IVR Strategy settings (for IVR mode)
    ivr_swing_length: int = 20
    ivr_rsi_length: int = 14
    ivr_rsi_overbought: int = 70
    ivr_rsi_oversold: int = 30
    ivr_ema_length: int = 50
    ivr_rsi_lookback: int = 15
    ivr_warmup_bars: int = 500
    h4_timeframe: int = 240  # H4 for MTF context
    
    # Risk Management
    initial_capital: float = 10000.0
    risk_per_trade_pct: float = 1.0  # % of capital per trade
    max_daily_loss_pct: float = 3.0
    max_concurrent_trades: int = 1
    
    # Risk:Reward settings
    default_rr: float = 3.0
    min_rr: float = 1.5  # Skip trades below this
    max_rr: float = 4.0  # Cap TP at this
    
    # Partial TP settings
    enable_partial_tp: bool = True
    tp1_pct: float = 0.50  # Close 50% at 1R
    tp2_pct: float = 0.30  # Close 30% at 2R
    tp3_pct: float = 0.20  # Close 20% at 3R
    move_sl_to_be_at_tp1: bool = True
    
    # Strategy settings
    min_confluence_score: int = 60
    require_zone_confluence: bool = True
    require_internal_choch: bool = False
    
    # Filtering
    max_sl_atr_multiple: float = 1.5  # Skip if SL > 1.5*ATR
    skip_large_sl: bool = True
    
    # Trade cooldown (optional)
    min_bars_between_trades: int = 0
    
    # ========== EXECUTION REALISM SETTINGS ==========
    
    # CRITICAL FIX: Next-bar entry for realistic backtesting
    next_bar_entry: bool = True  # Enter at next bar's open, not signal bar's close
    
    # Spread and slippage modeling
    spread_points: float = 20.0  # Spread in points (e.g., 20 points = 0.20 for gold)
    slippage_points: float = 5.0  # Execution slippage in points
    enable_spread_model: bool = True  # Toggle spread modeling
    
    # Tighter day trading SL validation
    max_sl_percent: float = 0.015  # 1.5% max SL distance (day trading)
    min_sl_percent: float = 0.002  # 0.2% min SL (spread protection)
    
    # Candle sequencing (SL vs TP priority on ambiguous bars)
    use_open_proximity_logic: bool = True  # Use distance-from-open to resolve ambiguity
    
    # Symbol properties (used for pip/point value calculation)
    point_value: float = 0.01  # Price value of 1 point (Gold=0.01, EURUSD=0.00001)
    
    # Debug
    verbose: bool = False
    track_execution_metrics: bool = True  # Log spread/slippage impact


class BacktestEngine:
    """
    Main backtesting engine for Smart Money Concepts strategy.
    
    Integrates with existing SMCEngine, StandardSMCStrategy, and RiskCalculator
    to simulate trades over historical data.
    
    Supports two strategy modes:
    - SMC: Standard Smart Money Concepts strategy
    - IVR: Institutional Value Reversal (MTF)
    """
    
    def __init__(self, config: BacktestConfig = None):
        """
        Initialize BacktestEngine.
        
        Args:
            config: BacktestConfig with all settings
        """
        self.config = config or BacktestConfig()
        
        # Initialize strategy based on mode
        if self.config.strategy_mode == "IVR":
            # IVR Strategy (MTF)
            from .strategy_ivr import IVRStrategy
            self.ivr_strategy = IVRStrategy(
                swing_length=self.config.ivr_swing_length,
                rsi_length=self.config.ivr_rsi_length,
                rsi_overbought=self.config.ivr_rsi_overbought,
                rsi_oversold=self.config.ivr_rsi_oversold,
                ema_length=self.config.ivr_ema_length,
                rsi_lookback=self.config.ivr_rsi_lookback,
                warmup_bars=self.config.ivr_warmup_bars,
                risk_reward_ratio=self.config.default_rr
            )
            self.strategy = None  # Not using SMC strategy
            self.smc_engine = None
            # H4 data for MTF context
            self.df_h4: Optional[pd.DataFrame] = None
            self.df_m15_with_indicators: Optional[pd.DataFrame] = None
            logger.info(f"BacktestEngine initialized in IVR mode (warmup={self.config.ivr_warmup_bars})")
        else:
            # Standard SMC Strategy
            self.ivr_strategy = None
            self.smc_engine = SMCEngine(
                swing_size=self.config.swing_size,
                internal_size=self.config.internal_size
            )
            self.risk_calculator = RiskCalculator(None)
            self.strategy = StandardSMCStrategy(
                risk_calculator=self.risk_calculator,
                min_confluence_score=self.config.min_confluence_score,
                risk_reward_ratio=self.config.default_rr
            )
            logger.info("BacktestEngine initialized in SMC mode")
        
        # State management
        self.state: Optional[SMCState] = None
        
        # Trade tracking
        self.trades: List[BacktestTrade] = []
        self.open_trades: List[BacktestTrade] = []
        self.trade_id_counter: int = 0
        
        # Pending entry (for next-bar entry)
        self.pending_signal = None
        
        # Equity tracking
        self.equity_curve: List[float] = []
        self.capital: float = self.config.initial_capital
        self.peak_capital: float = self.config.initial_capital
        self.daily_pnl: float = 0.0
        
        # Bar tracking
        self.current_bar_index: int = 0
        self.last_trade_bar: int = -999
        
    def reset(self):
        """Reset engine state for a new backtest"""
        self.state = SMCState()
        self.trades = []
        self.open_trades = []
        self.trade_id_counter = 0
        self.equity_curve = [self.config.initial_capital]
        self.capital = self.config.initial_capital
        self.peak_capital = self.config.initial_capital
        self.daily_pnl = 0.0
        self.current_bar_index = 0
        self.last_trade_bar = -999
        
        # Execution realism tracking
        self.ambiguous_bar_count = 0
        self.slippage_total = 0.0
        self.spread_total = 0.0
        self.skipped_sl_large = 0
        self.skipped_sl_small = 0
        
    def run(self, df: pd.DataFrame, df_h4: pd.DataFrame = None) -> Tuple[BacktestMetrics, List[BacktestTrade]]:
        """
        Run backtest on historical data.
        
        Args:
            df: DataFrame with columns: time, open, high, low, close, volume (optional)
                Must be sorted chronologically (oldest first)
            df_h4: Optional H4 DataFrame for IVR MTF context. If not provided,
                   will be generated from df via resampling.
        
        Returns:
            Tuple of (BacktestMetrics, List[BacktestTrade])
        """
        self.reset()
        
        min_bars = self.config.ivr_warmup_bars if self.config.strategy_mode == "IVR" else self.config.swing_size + 10
        if len(df) < min_bars:
            logger.warning(f"Insufficient data for backtest (need {min_bars}, got {len(df)})")
            return BacktestMetrics(), []
        
        # Validate DataFrame
        required_cols = ['time', 'open', 'high', 'low', 'close']
        if not all(col in df.columns for col in required_cols):
            raise ValueError(f"DataFrame must contain columns: {required_cols}")
        
        logger.info(f"Starting backtest on {len(df)} bars (mode: {self.config.strategy_mode})")
        
        # === IVR MODE: Pre-calculate indicators ===
        if self.config.strategy_mode == "IVR":
            # Generate H4 data if not provided
            if df_h4 is None:
                logger.info("Generating H4 context data via resampling...")
                df_h4 = self._resample_to_h4(df)
            
            # Pre-calculate all indicators (performance optimization)
            logger.info("Pre-calculating M15 indicators...")
            self.df_m15_with_indicators = self.ivr_strategy.calculate_m15_indicators(df.copy())
            
            logger.info("Pre-calculating H4 indicators...")
            self.df_h4 = self.ivr_strategy.calculate_h4_indicators(df_h4.copy())
            
            logger.info(f"IVR data ready: M15={len(self.df_m15_with_indicators)} bars, H4={len(self.df_h4)} bars")
        
        # Process each bar
        start_idx = self.config.ivr_warmup_bars if self.config.strategy_mode == "IVR" else self.config.swing_size + 5
        
        for idx in range(start_idx, len(df)):
            self.current_bar_index = idx
            
            current_bar = df.iloc[idx]
            current_price = current_bar['close']
            current_open = current_bar['open']
            current_high = current_bar['high']
            current_low = current_bar['low']
            current_time = pd.to_datetime(current_bar['time'])
            
            # === HANDLE PENDING SIGNALS (Next-bar entry) ===
            if self.pending_signal and self.config.next_bar_entry:
                self._execute_pending_entry(current_open, current_time)
            
            # Check daily loss limit
            if self.daily_pnl <= -self.config.max_daily_loss_pct * self.config.initial_capital / 100:
                if self.config.verbose:
                    logger.info(f"Daily loss limit reached at bar {idx}")
                continue
            
            # === STRATEGY-SPECIFIC LOGIC ===
            if self.config.strategy_mode == "IVR":
                # IVR Mode: Use pre-calculated indicators
                smc_data = {}  # Not used for IVR
                
                # 1. Check existing trades for exits
                self._process_open_trades(current_price, current_high, current_low, current_time, smc_data)
                
                # 2. Check for new entry
                if len(self.open_trades) < self.config.max_concurrent_trades:
                    if self.current_bar_index - self.last_trade_bar >= self.config.min_bars_between_trades:
                        self._check_entry_ivr(idx, current_price, current_time)
            else:
                # SMC Mode: Original logic
                window_df = df.iloc[max(0, idx - 200):idx + 1].copy()
                
                try:
                    smc_data = self.smc_engine.process_dataframe(self.state, window_df)
                except Exception as e:
                    logger.error(f"SMC processing error at bar {idx}: {e}")
                    continue
                
                # 1. Check existing trades for exits
                self._process_open_trades(current_price, current_high, current_low, current_time, smc_data)
                
                # 2. Check for new entry
                if len(self.open_trades) < self.config.max_concurrent_trades:
                    if self.current_bar_index - self.last_trade_bar >= self.config.min_bars_between_trades:
                        self._check_entry(current_price, current_time, smc_data, window_df)
            
            # Update equity curve
            unrealized = sum(t.calculate_pnl(current_price) for t in self.open_trades)
            self.equity_curve.append(self.capital + unrealized)
        
        logger.info(f"Backtest complete. Total trades: {len(self.trades)}")
        
        # Calculate final metrics
        metrics = self._calculate_metrics()
        
        return metrics, self.trades
    
    def _process_open_trades(self, current_price: float, high: float, low: float,
                            current_time: datetime, smc_data: Dict):
        """Process all open trades for potential exits
        
        FIXES IMPLEMENTED:
        1. Candle sequencing: Resolves ambiguous bars using distance-from-open
        2. Slippage: SL exits include slippage beyond the trigger level
        3. Tracking: Ambiguous bars are counted for metrics
        """
        trades_to_close = []
        bar_open = smc_data.get('data', {})
        
        # Get bar open from DataFrame if available
        if hasattr(bar_open, 'iloc') and len(bar_open) > 0:
            bar_open = bar_open.iloc[-1].get('open', current_price)
        else:
            bar_open = current_price
        
        for trade in self.open_trades:
            exit_price = None
            exit_reason = ""
            status = None
            
            # Determine what levels are hit
            if trade.action == "BUY":
                sl_hit = low <= trade.stop_loss
                tp_hit = high >= trade.take_profit
            else:  # SELL
                sl_hit = high >= trade.stop_loss
                tp_hit = low <= trade.take_profit
            
            # Handle ambiguous bars (both SL and TP potentially hit)
            if sl_hit and tp_hit:
                self.ambiguous_bar_count += 1
                
                if self.config.use_open_proximity_logic:
                    # Use distance from opening price to determine priority
                    if trade.action == "BUY":
                        sl_dist = abs(bar_open - trade.stop_loss)
                        tp_dist = abs(trade.take_profit - bar_open)
                    else:
                        sl_dist = abs(trade.stop_loss - bar_open)
                        tp_dist = abs(bar_open - trade.take_profit)
                    
                    # Whichever is closer to open was likely hit first
                    if sl_dist < tp_dist:
                        sl_hit = True
                        tp_hit = False
                    else:
                        sl_hit = False
                        tp_hit = True
                else:
                    # Default: SL takes priority (conservative)
                    tp_hit = False
            
            # Process SL exit
            if sl_hit:
                exit_price = trade.stop_loss
                
                # Apply slippage to SL exits (worse fill)
                if self.config.enable_spread_model:
                    slippage = self.config.slippage_points * self.config.point_value
                    if trade.action == "BUY":
                        exit_price -= slippage  # Filled below SL for longs
                    else:
                        exit_price += slippage  # Filled above SL for shorts
                    self.slippage_total += slippage * trade.remaining_size
                
                exit_reason = "Stop Loss Hit"
                status = TradeStatus.CLOSED_SL
            
            # Process TP exit (only if SL not hit)
            elif tp_hit:
                if self.config.enable_partial_tp:
                    exit_price, exit_reason, status = self._check_partial_tp(
                        trade, high if trade.action == "BUY" else low, 
                        is_buy=(trade.action == "BUY")
                    )
                else:
                    exit_price = trade.take_profit
                    exit_reason = "Take Profit Hit"
                    status = TradeStatus.CLOSED_TP
            
            # Check structure invalidation if no price-based exit
            if exit_price is None:
                invalidation = self._check_invalidation(trade, smc_data)
                if invalidation:
                    exit_price = current_price
                    exit_reason = invalidation
                    status = TradeStatus.CLOSED_INVALIDATION
            
            if exit_price is not None and trade.remaining_size <= 0.01:
                # Full exit
                trade.exit_price = exit_price
                trade.exit_time = current_time
                trade.status = status
                trade.exit_reason = exit_reason
                trade.rr_achieved = trade.calculate_rr(exit_price)
                trades_to_close.append(trade)
        
        # Close completed trades
        for trade in trades_to_close:
            self._close_trade(trade)
    
    def _check_partial_tp(self, trade: BacktestTrade, price: float, 
                         is_buy: bool) -> Tuple[Optional[float], str, Optional[TradeStatus]]:
        """Check and process partial take profits"""
        # Calculate TP levels if not set
        if trade.tp1_price == 0:
            if is_buy:
                trade.tp1_price = trade.entry_price + trade.initial_risk * 1.0
                trade.tp2_price = trade.entry_price + trade.initial_risk * 2.0
                trade.tp3_price = trade.entry_price + trade.initial_risk * 3.0
            else:
                trade.tp1_price = trade.entry_price - trade.initial_risk * 1.0
                trade.tp2_price = trade.entry_price - trade.initial_risk * 2.0
                trade.tp3_price = trade.entry_price - trade.initial_risk * 3.0
        
        partial_close = 0.0
        reason = ""
        
        if is_buy:
            if price >= trade.tp3_price and trade.remaining_size > 0.01:
                partial_close = trade.remaining_size  # Close all remaining
                reason = "TP3 Hit (3R)"
            elif price >= trade.tp2_price and trade.remaining_size > self.config.tp3_pct + 0.01:
                partial_close = self.config.tp2_pct
                reason = "TP2 Hit (2R)"
            elif price >= trade.tp1_price and trade.remaining_size > self.config.tp2_pct + self.config.tp3_pct + 0.01:
                partial_close = self.config.tp1_pct
                reason = "TP1 Hit (1R)"
                # Move SL to breakeven
                if self.config.move_sl_to_be_at_tp1:
                    trade.stop_loss = trade.entry_price
        else:
            if price <= trade.tp3_price and trade.remaining_size > 0.01:
                partial_close = trade.remaining_size
                reason = "TP3 Hit (3R)"
            elif price <= trade.tp2_price and trade.remaining_size > self.config.tp3_pct + 0.01:
                partial_close = self.config.tp2_pct
                reason = "TP2 Hit (2R)"
            elif price <= trade.tp1_price and trade.remaining_size > self.config.tp2_pct + self.config.tp3_pct + 0.01:
                partial_close = self.config.tp1_pct
                reason = "TP1 Hit (1R)"
                if self.config.move_sl_to_be_at_tp1:
                    trade.stop_loss = trade.entry_price
        
        if partial_close > 0:
            # Calculate PnL for partial close
            if is_buy:
                pnl = (price - trade.entry_price) * partial_close
            else:
                pnl = (trade.entry_price - price) * partial_close
            
            trade.realized_pnl += pnl
            trade.remaining_size -= partial_close
            self.capital += pnl
            
            if trade.remaining_size <= 0.01:
                return price, reason, TradeStatus.CLOSED_TP
        
        return None, "", None
    
    def _check_invalidation(self, trade: BacktestTrade, smc_data: Dict) -> Optional[str]:
        """Check for trade invalidation conditions based on SMC state"""
        # Check for opposite structure break (CHoCH against position)
        swing_structure = smc_data.get('swing_structure', {})
        structures = swing_structure.get('structures', [])
        
        if structures:
            latest = structures[-1] if structures else None
            if latest:
                if trade.action == "BUY" and latest.get('type') == 'CHoCH' and latest.get('bias') == 'bearish':
                    return "Swing CHoCH Against (Bearish)"
                elif trade.action == "SELL" and latest.get('type') == 'CHoCH' and latest.get('bias') == 'bullish':
                    return "Swing CHoCH Against (Bullish)"
        
        return None
    
    def _check_entry(self, current_price: float, current_time: datetime,
                    smc_data: Dict, df: pd.DataFrame):
        """Check for new trade entry
        
        ENHANCEMENTS:
        1. Spread modeling: Entry price adjusted for bid/ask spread
        2. Tighter SL validation: Day trading constraints (max 1.5%, min 0.2%)
        3. Skip tracking: Records why trades were skipped
        """
        # Use strategy to check for signals
        signal = self.strategy.check_entry(
            state=self.state,
            current_price=current_price,
            current_time=current_time,
            symbol=self.config.symbol,
            timeframe=self.config.timeframe,
            df=df
        )
        
        if signal is None:
            return
        
        # Calculate SL distance for validation
        sl_distance = abs(signal.entry_price - signal.stop_loss)
        sl_percent = sl_distance / signal.entry_price if signal.entry_price > 0 else 0
        
        # Tighter day trading SL validation (percentage-based)
        if sl_percent > self.config.max_sl_percent:
            self.skipped_sl_large += 1
            if self.config.verbose:
                logger.info(f"Skipping trade: SL too large ({sl_percent:.2%} > {self.config.max_sl_percent:.1%})")
            return
        
        if sl_percent < self.config.min_sl_percent:
            self.skipped_sl_small += 1
            if self.config.verbose:
                logger.info(f"Skipping trade: SL too tight ({sl_percent:.2%} < {self.config.min_sl_percent:.1%})")
            return
        
        # ATR-based validation (existing)
        if self.config.skip_large_sl:
            atr = smc_data.get('atr', current_price * 0.002)
            if sl_distance > self.config.max_sl_atr_multiple * atr:
                self.skipped_sl_large += 1
                if self.config.verbose:
                    logger.info(f"Skipping trade: SL > {self.config.max_sl_atr_multiple}x ATR")
                return
        
        # Apply spread to entry price
        entry_price = signal.entry_price
        if self.config.enable_spread_model:
            spread = self.config.spread_points * self.config.point_value
            if signal.action == "BUY":
                entry_price += spread / 2  # Buy at ask (higher)
            else:
                entry_price -= spread / 2  # Sell at bid (lower)
            self.spread_total += spread / 2  # Track half-spread per trade
        
        # Recalculate risk with adjusted entry
        initial_risk = abs(entry_price - signal.stop_loss)
        if initial_risk <= 0:
            return
        
        # Calculate position size based on risk
        risk_amount = self.capital * (self.config.risk_per_trade_pct / 100)
        position_size = risk_amount / initial_risk
        
        # Create trade
        self.trade_id_counter += 1
        trade = BacktestTrade(
            id=self.trade_id_counter,
            symbol=self.config.symbol,
            timeframe=self.config.timeframe,
            action=signal.action,
            entry_price=entry_price,  # Spread-adjusted entry
            entry_time=current_time,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            initial_risk=initial_risk,
            position_size=position_size,
            remaining_size=position_size,
            confluences=signal.confluences if hasattr(signal, 'confluences') else [],
            reasoning=signal.reasoning if hasattr(signal, 'reasoning') else ""
        )
        
        self.trades.append(trade)
        self.open_trades.append(trade)
        self.last_trade_bar = self.current_bar_index
        
        if self.config.verbose:
            logger.info(f"ENTRY: {trade.action} at {trade.entry_price:.2f} (spread adj), "
                       f"SL: {trade.stop_loss:.2f}, TP: {trade.take_profit:.2f}")
    
    def _close_trade(self, trade: BacktestTrade):
        """Finalize and close a trade"""
        # Final PnL calculation (if not already fully realized via partials)
        if trade.remaining_size > 0.01:
            final_pnl = trade.calculate_pnl(trade.exit_price)
            trade.realized_pnl += final_pnl
            self.capital += final_pnl
        
        # Update peak capital and daily PnL
        if self.capital > self.peak_capital:
            self.peak_capital = self.capital
        
        self.daily_pnl += trade.realized_pnl
        
        # Remove from open trades
        if trade in self.open_trades:
            self.open_trades.remove(trade)
        
        if self.config.verbose:
            logger.info(f"EXIT: {trade.exit_reason} at {trade.exit_price:.2f}, "
                       f"PnL: {trade.realized_pnl:.2f}, RR: {trade.rr_achieved:.2f}")
    
    def _calculate_metrics(self) -> BacktestMetrics:
        """Calculate all backtest performance metrics"""
        metrics = BacktestMetrics()
        
        if not self.trades:
            return metrics
        
        closed_trades = [t for t in self.trades if t.status != TradeStatus.OPEN]
        
        if not closed_trades:
            return metrics
        
        # Core Performance
        metrics.total_trades = len(closed_trades)
        metrics.winning_trades = sum(1 for t in closed_trades if t.realized_pnl > 0)
        metrics.losing_trades = sum(1 for t in closed_trades if t.realized_pnl < 0)
        metrics.breakeven_trades = sum(1 for t in closed_trades if t.realized_pnl == 0)
        metrics.win_rate = metrics.winning_trades / metrics.total_trades if metrics.total_trades > 0 else 0
        
        # Profitability
        metrics.gross_profit = sum(t.realized_pnl for t in closed_trades if t.realized_pnl > 0)
        metrics.gross_loss = sum(t.realized_pnl for t in closed_trades if t.realized_pnl < 0)
        metrics.net_profit = metrics.gross_profit + metrics.gross_loss
        metrics.profit_factor = abs(metrics.gross_profit / metrics.gross_loss) if metrics.gross_loss != 0 else float('inf')
        
        # Trade Quality
        winning_pnls = [t.realized_pnl for t in closed_trades if t.realized_pnl > 0]
        losing_pnls = [t.realized_pnl for t in closed_trades if t.realized_pnl < 0]
        
        metrics.avg_win = np.mean(winning_pnls) if winning_pnls else 0
        metrics.avg_loss = np.mean(losing_pnls) if losing_pnls else 0
        metrics.avg_rr_achieved = np.mean([t.rr_achieved for t in closed_trades])
        
        # Expectancy = (Win Rate × Avg Win) + (Loss Rate × Avg Loss)
        loss_rate = 1 - metrics.win_rate
        metrics.expectancy = (metrics.win_rate * metrics.avg_win) + (loss_rate * metrics.avg_loss)
        
        metrics.largest_win = max(winning_pnls) if winning_pnls else 0
        metrics.largest_loss = min(losing_pnls) if losing_pnls else 0
        
        # Drawdown
        equity = np.array(self.equity_curve)
        peak = np.maximum.accumulate(equity)
        drawdown = peak - equity
        metrics.max_drawdown = np.max(drawdown)
        metrics.max_drawdown_percent = (metrics.max_drawdown / self.config.initial_capital) * 100
        metrics.avg_drawdown = np.mean(drawdown[drawdown > 0]) if np.any(drawdown > 0) else 0
        
        # Recovery Factor
        metrics.recovery_factor = metrics.net_profit / metrics.max_drawdown if metrics.max_drawdown > 0 else 0
        
        # Exit breakdown
        metrics.sl_exits = sum(1 for t in closed_trades if t.status == TradeStatus.CLOSED_SL)
        metrics.invalidation_exits = sum(1 for t in closed_trades if t.status == TradeStatus.CLOSED_INVALIDATION)
        tp_exits = [t for t in closed_trades if t.status == TradeStatus.CLOSED_TP]
        # Rough categorization by RR achieved
        metrics.tp1_exits = sum(1 for t in tp_exits if 0.9 <= t.rr_achieved < 1.5)
        metrics.tp2_exits = sum(1 for t in tp_exits if 1.5 <= t.rr_achieved < 2.5)
        metrics.tp3_exits = sum(1 for t in tp_exits if t.rr_achieved >= 2.5)
        
        # Sharpe/Sortino (simplified)
        returns = [t.realized_pnl / self.config.initial_capital for t in closed_trades]
        if len(returns) > 1:
            mean_ret = np.mean(returns)
            std_ret = np.std(returns)
            metrics.sharpe_ratio = (mean_ret / std_ret) * np.sqrt(252) if std_ret > 0 else 0
            
            downside_returns = [r for r in returns if r < 0]
            downside_std = np.std(downside_returns) if downside_returns else 0
            metrics.sortino_ratio = (mean_ret / downside_std) * np.sqrt(252) if downside_std > 0 else 0
        
        # Execution realism metrics
        metrics.spread_cost_total = self.spread_total
        metrics.slippage_cost_total = self.slippage_total
        metrics.ambiguous_bars = self.ambiguous_bar_count
        metrics.skipped_sl_too_large = self.skipped_sl_large
        metrics.skipped_sl_too_small = self.skipped_sl_small
        
        return metrics
    
    def get_equity_curve(self) -> pd.DataFrame:
        """Get equity curve as DataFrame"""
        return pd.DataFrame({
            'equity': self.equity_curve,
            'bar_index': range(len(self.equity_curve))
        })
    
    def get_trade_log(self) -> pd.DataFrame:
        """Get all trades as DataFrame"""
        if not self.trades:
            return pd.DataFrame()
        
        return pd.DataFrame([{
            'id': t.id,
            'symbol': t.symbol,
            'action': t.action,
            'entry_time': t.entry_time,
            'entry_price': t.entry_price,
            'stop_loss': t.stop_loss,
            'take_profit': t.take_profit,
            'exit_time': t.exit_time,
            'exit_price': t.exit_price,
            'status': t.status.value if t.status else 'open',
            'exit_reason': t.exit_reason,
            'realized_pnl': t.realized_pnl,
            'rr_achieved': t.rr_achieved,
            'reasoning': t.reasoning
        } for t in self.trades])

    # ========== IVR MODE HELPER METHODS ==========
    
    def _resample_to_h4(self, df: pd.DataFrame) -> pd.DataFrame:
        """Resample M15 data to H4 for MTF context"""
        df_copy = df.copy()
        df_copy['time'] = pd.to_datetime(df_copy['time'])
        df_copy.set_index('time', inplace=True)
        
        df_h4 = df_copy.resample('4h').agg({
            'open': 'first',
            'high': 'max',
            'low': 'min',
            'close': 'last'
        }).dropna()
        
        df_h4.reset_index(inplace=True)
        return df_h4
    
    def _check_entry_ivr(self, idx: int, current_price: float, current_time: datetime):
        """Check for IVR strategy entry with spread modeling and next-bar entry"""
        # Get signal from IVR strategy
        signal = self.ivr_strategy.check_entry(
            df_m15=self.df_m15_with_indicators,
            df_h4=self.df_h4,
            symbol=self.config.symbol,
            idx=idx
        )
        
        if signal is None:
            return
        
        # For next-bar entry, store signal and execute on next bar
        if self.config.next_bar_entry:
            self.pending_signal = signal
            return
        
        # Immediate entry (less realistic but option available)
        self._create_trade_from_signal(signal, current_price, current_time)
    
    def _execute_pending_entry(self, bar_open: float, current_time: datetime):
        """Execute pending signal at bar open (next-bar entry for realism)"""
        if not self.pending_signal:
            return
        
        signal = self.pending_signal
        self.pending_signal = None
        
        # Entry at bar OPEN (realistic) with spread adjustment
        entry_price = bar_open
        if self.config.enable_spread_model:
            spread = self.config.spread_points * self.config.point_value
            if signal.action == "BUY":
                entry_price = bar_open + spread / 2  # Buy at ask
            else:
                entry_price = bar_open - spread / 2  # Sell at bid
            self.spread_total += spread / 2
        
        self._create_trade_from_signal(signal, entry_price, current_time)
    
    def _create_trade_from_signal(self, signal, entry_price: float, current_time: datetime):
        """Create a trade from IVR signal with validation"""
        # Apply spread to entry if not already done
        if not self.config.next_bar_entry and self.config.enable_spread_model:
            spread = self.config.spread_points * self.config.point_value
            if signal.action == "BUY":
                entry_price += spread / 2
            else:
                entry_price -= spread / 2
            self.spread_total += spread / 2
        
        # Recalculate SL distance with adjusted entry
        initial_risk = abs(entry_price - signal.stop_loss)
        if initial_risk <= 0:
            return
        
        # SL validation
        sl_percent = initial_risk / entry_price if entry_price > 0 else 0
        if sl_percent > self.config.max_sl_percent:
            self.skipped_sl_large += 1
            if self.config.verbose:
                logger.info(f"IVR: Skipping trade, SL too large ({sl_percent:.2%})")
            return
        if sl_percent < self.config.min_sl_percent:
            self.skipped_sl_small += 1
            if self.config.verbose:
                logger.info(f"IVR: Skipping trade, SL too small ({sl_percent:.2%})")
            return
        
        # Calculate position size based on risk
        risk_amount = self.capital * (self.config.risk_per_trade_pct / 100)
        position_size = risk_amount / initial_risk
        
        # Create trade
        self.trade_id_counter += 1
        trade = BacktestTrade(
            id=self.trade_id_counter,
            symbol=self.config.symbol,
            timeframe=self.config.timeframe,
            action=signal.action,
            entry_price=entry_price,
            entry_time=current_time,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            initial_risk=initial_risk,
            position_size=position_size,
            remaining_size=position_size,
            confluences=signal.confluences if hasattr(signal, 'confluences') else [],
            reasoning=signal.reasoning if hasattr(signal, 'reasoning') else ""
        )
        
        self.trades.append(trade)
        self.open_trades.append(trade)
        self.last_trade_bar = self.current_bar_index
        
        if self.config.verbose:
            logger.info(f"IVR ENTRY: {trade.action} at {trade.entry_price:.2f}, "
                       f"SL: {trade.stop_loss:.2f}, TP: {trade.take_profit:.2f}")


def run_quick_backtest(df: pd.DataFrame, config: BacktestConfig = None) -> Dict:
    """
    Convenience function to run a quick backtest.
    
    Args:
        df: OHLCV DataFrame
        config: Optional BacktestConfig
    
    Returns:
        Dict with metrics and summary
    """
    engine = BacktestEngine(config)
    metrics, trades = engine.run(df)
    
    return {
        'metrics': metrics,
        'trades': trades,
        'equity_curve': engine.get_equity_curve(),
        'trade_log': engine.get_trade_log(),
        'summary': {
            'total_trades': metrics.total_trades,
            'win_rate': f"{metrics.win_rate:.1%}",
            'profit_factor': f"{metrics.profit_factor:.2f}",
            'net_profit': f"${metrics.net_profit:.2f}",
            'max_drawdown': f"{metrics.max_drawdown_percent:.1f}%",
            'expectancy': f"${metrics.expectancy:.2f}",
            'avg_rr': f"{metrics.avg_rr_achieved:.2f}R"
        }
    }
