"""Smart Money Automation - Main Service Facade"""
import logging
from typing import Dict, Optional, List, Tuple
from datetime import datetime

from .models import TradingSignal
from .risk import RiskCalculator
from .executor import TradeExecutor
from .live_adapter import LiveSignalAdapter
from .strategy_ivr import IVRLiveAdapter, IVRSignal

logger = logging.getLogger(__name__)

class SmartMoneyAutomation:
    """Service for generating trading signals based on Smart Money Concepts
    
    This class acts as a facade, delegating logic to specialized components:
    - LiveSignalAdapter: Unified logic for live signals (State+Engine+Strategy)
    - IVRLiveAdapter: Alternative IVR strategy for live signals
    - RiskCalculator: SL/TP and position sizing
    - TradeExecutor: MT5 order execution
    """
    
    # Strategy modes
    STRATEGY_SMC = "SMC"
    STRATEGY_IVR = "IVR"
    
    def __init__(self, smart_money_service, mt5_service=None, alert_service=None):
        """Initialize SmartMoneyAutomation"""
        self.smart_money_service = smart_money_service
        self.mt5_service = mt5_service
        self.alert_service = alert_service
        
        # Initialize components
        self.risk_calculator = RiskCalculator(smart_money_service)
        self.trade_executor = TradeExecutor(mt5_service)
        self.live_adapter = LiveSignalAdapter()
        self.ivr_adapter = IVRLiveAdapter(smart_money_service=smart_money_service)  # Inject service for MTF data fetching
        
        # Strategy mode: "SMC" or "IVR" - Default to IVR (primary strategy)
        self._strategy_mode = self.STRATEGY_IVR
        
        # Configuration
        self.auto_execution_enabled = False
        self.min_confluence_score = 60
        self.signal_alerts_enabled = True
        
        # Signal cooldown (prevents rapid-fire signals on same symbol/timeframe)
        self.signal_cooldown_seconds = 300  # 5 minutes default
        
        # Track alerted signals to avoid duplicates
        # Key: f"{symbol}_{timeframe}", Value: {'signal_id': str, ...}
        self.alerted_signals: Dict[str, Dict] = {}
    
    @property
    def strategy_mode(self) -> str:
        """Get current strategy mode (SMC or IVR)"""
        return self._strategy_mode
    
    @strategy_mode.setter
    def strategy_mode(self, mode: str):
        """Set strategy mode (SMC or IVR)"""
        if mode in [self.STRATEGY_SMC, self.STRATEGY_IVR]:
            self._strategy_mode = mode
            logger.info(f"Strategy mode set to: {mode}")
        else:
            logger.warning(f"Invalid strategy mode: {mode}, keeping {self._strategy_mode}")
        
    @property
    def day_trading_enabled(self):
        return self.risk_calculator.day_trading_enabled
        
    @day_trading_enabled.setter
    def day_trading_enabled(self, value):
        self.risk_calculator.day_trading_enabled = value
    
    @property
    def required_bars(self) -> int:
        """Get minimum bars required based on active strategy's warmup.
        
        Returns the warmup_bars from the active strategy plus a safety buffer.
        This allows the scanner to dynamically fetch the right amount of data.
        """
        if self._strategy_mode == self.STRATEGY_IVR:
            # IVR uses warmup from config (default 500)
            if hasattr(self.ivr_adapter, 'strategies') and self.ivr_adapter.strategies:
                # Get from first configured strategy
                for strategy in self.ivr_adapter.strategies.values():
                    if hasattr(strategy, 'warmup_bars'):
                        return strategy.warmup_bars + 100  # 100 bar buffer
            return 600  # Default IVR warmup + buffer
        else:
            # SMC strategy - typically uses StandardSMCStrategy which doesn't have warmup
            return 500  # Default for SMC
    
    def _is_in_cooldown(self, signal: TradingSignal) -> bool:
        """Check if signal is within cooldown period from last signal.
        
        Prevents rapid-fire signal generation on the same symbol/timeframe.
        """
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        last_processed = self.alerted_signals.get(cache_key)
        
        if not last_processed:
            return False
        
        last_timestamp = last_processed.get('timestamp')
        if not last_timestamp:
            return False
        
        # Calculate time since last signal
        time_diff = (signal.timestamp - last_timestamp).total_seconds()
        
        if time_diff < self.signal_cooldown_seconds:
            logger.debug(f"Signal for {cache_key} in cooldown ({time_diff:.0f}s < {self.signal_cooldown_seconds}s)")
            return True
        
        return False
        
    def _is_duplicate_signal(self, signal: TradingSignal) -> bool:
        """Check if signal is a duplicate (same params) as last processed"""
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        last_processed = self.alerted_signals.get(cache_key)
        
        if not last_processed:
            return False
            
        # Create a unique signature
        signal_signature = {
            'action': signal.action,
            'entry_price_rounded': round(signal.entry_price, 4),
            'stop_loss_rounded': round(signal.stop_loss, 4),
            'take_profit_rounded': round(signal.take_profit, 4),
        }
        
        last_signature = {
            'action': last_processed.get('action'),
            'entry_price_rounded': round(last_processed.get('entry_price', 0), 4),
            'stop_loss_rounded': round(last_processed.get('stop_loss', 0), 4),
            'take_profit_rounded': round(last_processed.get('take_profit', 0), 4),
        }
        
        return signal_signature == last_signature

    def _update_signal_cache(self, signal: TradingSignal):
        """Update the processed signals cache"""
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        self.alerted_signals[cache_key] = {
            'signal_id': f"{signal.symbol}_{signal.timestamp.isoformat()}",
            'timestamp': signal.timestamp,
            'action': signal.action,
            'entry_price': signal.entry_price,
            'stop_loss': signal.stop_loss,
            'take_profit': signal.take_profit
        }

    def generate_signal(self, symbol: str, timeframe: int, 
                       smart_money_data: Dict, data_storage=None) -> Optional[TradingSignal]:
        """Generate trading signal based on Smart Money data
        
        Uses SMC or IVR adapter based on strategy_mode setting.
        """
        # Extract DataFrame from legacy dictionary wrapper
        df = smart_money_data.get('data')
        
        if df is None or (hasattr(df, 'empty') and df.empty):
            return None
        
        # Delegate to appropriate adapter based on strategy mode
        if self._strategy_mode == self.STRATEGY_IVR:
            # Use IVR strategy
            ivr_signal = self.ivr_adapter.process_live_candle(symbol, timeframe, df)
            if ivr_signal:
                # Convert IVRSignal to TradingSignal for compatibility
                signal = TradingSignal(
                    symbol=ivr_signal.symbol,
                    action=ivr_signal.action,
                    entry_price=ivr_signal.entry_price,
                    stop_loss=ivr_signal.stop_loss,
                    take_profit=ivr_signal.take_profit,
                    timeframe=ivr_signal.timeframe,
                    confluences=ivr_signal.confluences,
                    confluence_score=ivr_signal.confluence_score,
                    timestamp=ivr_signal.timestamp,
                    reasoning=ivr_signal.reasoning,
                    volume=ivr_signal.volume,
                    alerted=False
                )
            else:
                signal = None
        else:
            # Use SMC strategy (default)
            signal = self.live_adapter.process_live_candle(symbol, timeframe, df)
        
        if signal:
            # Ensure volume is set (Strategy doesn't always set it)
            if not signal.volume:
                signal.volume = 0.01
                
            # Filter by minimum score
            if signal.confluence_score < self.min_confluence_score:
                return None
            
            # COOLDOWN: Check if we're in cooldown period from last signal
            if self._is_in_cooldown(signal):
                return None  # Suppress signal during cooldown
            
            # DEDUPLICATION: Check if we just processed this exact signal
            if self._is_duplicate_signal(signal):
                # It's a duplicate. Do not save, do not alert.
                signal.alerted = True # Assume already alerted
                return signal
                
            # New Signal logic - Mark as seen and process
            self._update_signal_cache(signal)
            signal.alerted = False

            # 1. Save signal to storage if data_storage is provided
            if data_storage:
                try:
                    timestamp_iso = signal.timestamp.isoformat()
                    # Generate unique ID for persistence
                    signal_id = f"{signal.symbol}_{signal.action}_{signal.entry_price}_{timestamp_iso}"
                    signal_dict = {
                        'id': signal_id,
                        'symbol': signal.symbol,
                        'action': signal.action,
                        'entry_price': signal.entry_price,
                        'stop_loss': signal.stop_loss,
                        'take_profit': signal.take_profit,
                        'timeframe': signal.timeframe,
                        'confluence_score': signal.confluence_score,
                        'confluences': signal.confluences,
                        'timestamp': timestamp_iso,
                        'reasoning': signal.reasoning
                    }
                    data_storage.save_smart_money_signal(signal_dict)
                except Exception as e:
                    logger.error(f"Error saving signal to storage: {e}")

            # 2. Send alert (if enabled)
            if self.signal_alerts_enabled:
                self.alert_new_signal(signal)
                signal.alerted = True
            
        return signal
        
    def suggest_trade(self, symbol: str, timeframe: int) -> Optional[TradingSignal]:
        """Generate trade suggestion for symbol and timeframe"""
        # Get Smart Money data
        smart_money_data = self.smart_money_service.get_all_data(
            symbol, timeframe, count=1000
        )
        
        if not smart_money_data:
            return None
        
        # Generate signal
        return self.generate_signal(symbol, timeframe, smart_money_data)

    def execute_trade_suggestion(self, signal: TradingSignal) -> Dict:
        """Execute trade based on signal"""
        return self.trade_executor.execute_trade_suggestion(signal)
    
    def calculate_advanced_stop_loss(self, action: str, entry_price: float,
                                    smart_money_data: Dict) -> Tuple[float, str]:
        """Calculate stop loss (delegated to risk calculator)"""
        return self.risk_calculator.calculate_advanced_stop_loss(action, entry_price, smart_money_data)
    
    def should_execute_auto(self, signal: TradingSignal, config: Dict = None) -> bool:
        """Check if signal should be executed automatically"""
        # Update executor config
        self.trade_executor.auto_execution_enabled = self.auto_execution_enabled
        self.trade_executor.min_confluence_score = self.min_confluence_score
        
        return self.trade_executor.should_execute_auto(signal, config)

    def _should_alert_signal(self, signal: TradingSignal) -> bool:
        """Check if signal should be alerted (new or significantly different from last)"""
        if not self.signal_alerts_enabled:
            return False
        
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        last_alerted = self.alerted_signals.get(cache_key)
        
        if not last_alerted:
            return True
        
        # Create a unique signature for this signal
        # Consider signal "same" if: same action, similar entry price, same SL/TP levels
        signal_signature = {
            'action': signal.action,
            'entry_price_rounded': round(signal.entry_price, 4),  # Round to avoid minor price differences
            'stop_loss_rounded': round(signal.stop_loss, 4),
            'take_profit_rounded': round(signal.take_profit, 4),
        }
        
        last_signature = {
            'action': last_alerted.get('action'),
            'entry_price_rounded': round(last_alerted.get('entry_price', 0), 4),
            'stop_loss_rounded': round(last_alerted.get('stop_loss', 0), 4),
            'take_profit_rounded': round(last_alerted.get('take_profit', 0), 4),
        }
        
        # If signature is the same, don't alert (same signal)
        if signal_signature == last_signature:
            logger.debug(f"Signal for {cache_key} is duplicate, skipping alert")
            return False
        
        # Signal is different - allow alert
        return True
    
    def alert_new_signal(self, signal: TradingSignal):
        """Send alert for a new trading signal (Internal helper)
        
        Note: Deduplication and checks happen in generate_signal.
        This method just formats and sends the alert.
        """
        if not self.alert_service:
            logger.warning("AlertService not available, cannot send signal alert")
            return
        
        # Create alert message
        action_emoji = "🟢" if signal.action == "BUY" else "🔴"
        title = f"{action_emoji} Smart Money {signal.action} Signal - {signal.symbol}"
        
        message_lines = [
            f"Symbol: {signal.symbol} ({signal.timeframe})",
            f"Action: {signal.action}",
            f"Entry: {signal.entry_price:.5f}",
            f"Stop Loss: {signal.stop_loss:.5f}",
            f"Take Profit: {signal.take_profit:.5f}",
            f"Confluence Score: {signal.confluence_score}/100",
            f"Confluences: {', '.join(signal.confluences)}"
        ]
        message = "\n".join(message_lines)
        
        # Send desktop notification
        self.alert_service.send_desktop_notification(title, message)
        
        # Send sound alert
        frequency = 1500 if signal.action == "BUY" else 1000
        duration = 800
        self.alert_service.send_sound_alert(
            frequency=frequency,
            duration=duration,
            alert_type="smart_money_signal"
        )
        
        # Send mobile notification (ntfy)
        ntfy_priority = "high"
        ntfy_tags = ["chart_with_upwards_trend" if signal.action == "BUY" else "chart_with_downwards_trend", "moneybag"]
        
        ntfy_message = (
            f"{action_emoji} {signal.action} {signal.symbol}\n"
            f"💵 Entry: {signal.entry_price:.5f}\n"
            f"🛑 SL: {signal.stop_loss:.5f}\n"
            f"🎯 TP: {signal.take_profit:.5f}\n"
            f"📊 Score: {signal.confluence_score}/100"
        )
        
        self.alert_service.send_ntfy_notification(
            title=title,
            message=ntfy_message,
            priority=ntfy_priority,
            tags=ntfy_tags
        )
        
        # Add to alert history
        if hasattr(self.alert_service, '_add_to_history'):
            self.alert_service._add_to_history({
                'type': 'smart_money_signal',
                'symbol': signal.symbol,
                'action': signal.action,
                'entry_price': signal.entry_price,
                'stop_loss': signal.stop_loss,
                'take_profit': signal.take_profit,
                'confluence_score': signal.confluence_score,
                'timeframe': signal.timeframe,
                'timestamp': signal.timestamp.isoformat(),
                'title': title,
                'message': message
            })
            
        logger.info(f"Signal alert sent: {signal.action} {signal.symbol} @ {signal.entry_price}")
