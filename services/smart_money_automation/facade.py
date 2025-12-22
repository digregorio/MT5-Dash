"""Smart Money Automation - Main Service Facade"""
import logging
from typing import Dict, Optional, List, Tuple
from datetime import datetime

from .models import TradingSignal
from .risk import RiskCalculator
from .executor import TradeExecutor
from .signals import SignalGenerator

logger = logging.getLogger(__name__)

class SmartMoneyAutomation:
    """Service for generating trading signals based on Smart Money Concepts
    
    This class acts as a facade, delegating logic to specialized components:
    - SignalGenerator: Signal creation and scoring
    - RiskCalculator: SL/TP and position sizing
    - TradeExecutor: MT5 order execution
    """
    
    def __init__(self, smart_money_service, mt5_service=None, alert_service=None):
        """Initialize SmartMoneyAutomation"""
        self.smart_money_service = smart_money_service
        self.mt5_service = mt5_service
        self.alert_service = alert_service
        
        # Initialize components
        self.risk_calculator = RiskCalculator(smart_money_service)
        self.trade_executor = TradeExecutor(mt5_service)
        self.signal_generator = SignalGenerator(smart_money_service, self.risk_calculator)
        
        # Configuration
        self.auto_execution_enabled = False
        self.min_confluence_score = 60
        self.signal_alerts_enabled = True
        
        # Track alerted signals to avoid duplicates
        # Key: f"{symbol}_{timeframe}", Value: {'signal_id': str, ...}
        self.alerted_signals: Dict[str, Dict] = {}
        
    @property
    def day_trading_enabled(self):
        return self.risk_calculator.day_trading_enabled
        
    @day_trading_enabled.setter
    def day_trading_enabled(self, value):
        self.risk_calculator.day_trading_enabled = value
        
    def generate_signal(self, symbol: str, timeframe: int, 
                       smart_money_data: Dict, data_storage=None) -> Optional[TradingSignal]:
        """Generate trading signal based on Smart Money data"""
        # Delegate to signal generator
        signal = self.signal_generator.generate_signal(symbol, timeframe, smart_money_data)
        
        if signal:
            # Send alert if generated
            self.alert_new_signal(signal)
            signal.alerted = True
            
            # Save signal to storage if data_storage is provided
            if data_storage:
                try:
                    signal_dict = {
                        'symbol': signal.symbol,
                        'action': signal.action,
                        'entry_price': signal.entry_price,
                        'stop_loss': signal.stop_loss,
                        'take_profit': signal.take_profit,
                        'timeframe': signal.timeframe,
                        'confluence_score': signal.confluence_score,
                        'confluences': signal.confluences,
                        'timestamp': signal.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                        'reasoning': signal.reasoning,
                        # Logic tagging for statistical separation
                        'logic_type': 'legacy_confluence',
                        'logic_label': 'Legacy (Confluence Score)',
                    }
                    data_storage.save_smart_money_signal(signal_dict)
                except Exception as e:
                    logger.error(f"Error saving signal to storage: {e}")
            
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
        """Send alert for a new trading signal"""
        if not self._should_alert_signal(signal):
            return
        
        if not self.alert_service:
            logger.warning("AlertService not available, cannot send signal alert")
            return
        
        # Create alert message
        from utils.emojis import BUY, SELL
        action_emoji = BUY if signal.action == "BUY" else SELL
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
                'timestamp': signal.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                'title': title,
                'message': message
            })
        
        # Store as last alerted signal
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        self.alerted_signals[cache_key] = {
            'signal_id': f"{signal.symbol}_{signal.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
            'timestamp': signal.timestamp,
            'action': signal.action,
            'entry_price': signal.entry_price,
            'stop_loss': signal.stop_loss,
            'take_profit': signal.take_profit
        }
        
        logger.info(f"Signal alert sent: {signal.action} {signal.symbol} @ {signal.entry_price}")
