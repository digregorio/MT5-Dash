"""Smart Money Automation - Main Service Facade"""
import logging
from typing import Dict, Optional, List, Tuple
from datetime import datetime

from .models import TradingSignal
from .risk import RiskCalculator
from .executor import TradeExecutor
from .signals import SignalGenerator
from utils.alerts_state import AlertStateManager

logger = logging.getLogger(__name__)

class SmartMoneyAutomation:
    """Service for generating trading signals based on Smart Money Concepts
    
    This class acts as a facade, delegating logic to specialized components:
    - SignalGenerator: Signal creation and scoring
    - RiskCalculator: SL/TP and position sizing
    - TradeExecutor: MT5 order execution
    """
    
    def __init__(self, smart_money_service, mt5_service=None, alert_service=None, data_storage=None):
        """Initialize SmartMoneyAutomation"""
        self.smart_money_service = smart_money_service
        self.mt5_service = mt5_service
        self.alert_service = alert_service
        # Use provided data_storage or fall back to alert_service's
        self.data_storage = data_storage or (alert_service.data_storage if alert_service else None)
        
        # Initialize components
        self.risk_calculator = RiskCalculator(smart_money_service)
        self.trade_executor = TradeExecutor(mt5_service)
        self.signal_generator = SignalGenerator(smart_money_service, self.risk_calculator)
        
        # Alert state manager for persistence
        self.alert_state_manager = None
        if self.data_storage:
            self.alert_state_manager = AlertStateManager(self.data_storage)
        
        # Configuration
        self.auto_execution_enabled = False
        self.min_confluence_score = 60
        self.signal_alerts_enabled = True
        
        # Track alerted signals to avoid duplicates (in-memory cache)
        self.alerted_signals: Dict[str, Dict] = {}

        # Cache stateful strategy instances per symbol/timeframe (SMC Flow)
        self.live_strategies: Dict[str, object] = {}

    def generate_signal(self, symbol: str, timeframe: int, 
                       smart_money_data: Dict, data_storage=None) -> Optional[TradingSignal]:
        """Generate trading signal based on Smart Money data.
        
        Executes BOTH:
        1. Legacy 'SignalGenerator' (Confluence Score)
        2. New 'SMCTrendFollowingStrategy' (LuxAlgo Flow)
        """
        actual_storage = data_storage or self.data_storage
        
        # --- 1. NEW SMC FLOW STRATEGY ---
        smc_flow_signal = None
        try:
            smc_flow_signal = self._process_smc_flow_strategy(symbol, timeframe, smart_money_data, actual_storage)
        except Exception as e:
            # Never allow the new strategy path to block Legacy signal generation.
            logger.exception("SMC Flow strategy processing failed (falling back to Legacy): %s", e)

        # --- 2. LEGACY LOGIC ---
        legacy_signal = self.signal_generator.generate_signal(symbol, timeframe, smart_money_data)
        
        if legacy_signal:
            # Check bar ID for persistence
            bar_id = None
            df = smart_money_data.get('data')
            if df is not None and not (hasattr(df, 'empty') and df.empty):
                last_bar_time = df.iloc[-1]['time']
                if self.alert_state_manager:
                    bar_id = self.alert_state_manager.generate_bar_id(symbol, str(timeframe), last_bar_time)

            # Alert
            self.alert_new_signal(legacy_signal, bar_id=bar_id)
            legacy_signal.alerted = True
            
            # Save
            if actual_storage:
                self._save_signal_to_storage(legacy_signal, actual_storage, 'legacy_confluence', 'Legacy (Confluence Score)')

        # Return the SMC Flow signal if it exists (higher quality), otherwise Legacy
        return smc_flow_signal if smc_flow_signal else legacy_signal

    def _process_smc_flow_strategy(self, symbol: str, timeframe: int, 
                                  smart_money_data: Dict, data_storage) -> Optional[TradingSignal]:
        """Execute the stateful SMC Trend Following strategy."""

        try:
            from services.strategies.smc_trend import SMCTrendFollowingStrategy
        except Exception as e:
            logger.debug("SMCTrendFollowingStrategy unavailable: %s", e)
            return None
        
        key = f"{symbol}_{timeframe}"
        if key not in self.live_strategies:
            self.live_strategies[key] = SMCTrendFollowingStrategy()
            
        strategy = self.live_strategies[key]
        
        # Prepare inputs for strategy.on_bar
        df = smart_money_data.get('data')
        if df is None or (hasattr(df, 'empty') and df.empty):
            return None
            
        current_candle = df.iloc[-1].to_dict()
        
        # Context needs atr
        atr_value = 0.0
        if 'high' in current_candle and 'low' in current_candle:
            atr_value = current_candle['high'] - current_candle['low']

        context = {
            'smart_money_data': smart_money_data,
            'symbol': symbol,
            'timeframe': timeframe,
            'atr': atr_value
        }
        
        try:
            raw_signal = strategy.on_bar(current_candle, context)
        except Exception as e:
            logger.error(f"Error in SMC Flow Strategy: {e}")
            return None
        
        if raw_signal:
            # Map to TradingSignal
            ts_signal = TradingSignal(
                symbol=raw_signal.symbol,
                action=raw_signal.action,
                entry_price=raw_signal.price,
                stop_loss=raw_signal.stop_loss,
                take_profit=raw_signal.take_profit,
                timeframe=str(raw_signal.timeframe),
                confluences=["LuxAlgo SMC Flow", raw_signal.reason],
                confluence_score=95, # High confidence by definition
                timestamp=raw_signal.time if isinstance(raw_signal.time, datetime) else datetime.now(),
                reasoning=raw_signal.reason,
                entry_price_smart=raw_signal.price,
                stop_loss_advanced=raw_signal.stop_loss,
                take_profit_advanced=raw_signal.take_profit,
                alerted=False
            )
            
            # Use unique ID for SMC flow to separate from legacy
            bar_id = None
            if self.alert_state_manager:
                # Append '_smcflow' to make the ID unique for this logic type
                base_id = self.alert_state_manager.generate_bar_id(symbol, str(timeframe), raw_signal.time)
                bar_id = f"{base_id}_smcflow"

            self.alert_new_signal(ts_signal, bar_id=bar_id)
            ts_signal.alerted = True
            
            if data_storage:
                self._save_signal_to_storage(ts_signal, data_storage, 'smc_trend_following', 'SMC Trend Following')
                
            return ts_signal
            
        return None

    def _save_signal_to_storage(self, signal: TradingSignal, data_storage, logic_type: str, logic_label: str):
        """Helper to save signal dict to storage."""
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
                'timestamp': signal.timestamp.strftime("%Y-%m-%d %H:%M:%S") if isinstance(signal.timestamp, datetime) else str(signal.timestamp),
                'reasoning': signal.reasoning,
                'logic_type': logic_type,
                'logic_label': logic_label,
            }
            data_storage.save_smart_money_signal(signal_dict)
        except Exception as e:
            logger.error(f"Error saving signal to storage: {e}")

    def _should_alert_signal(self, signal: TradingSignal, bar_id: Optional[str] = None) -> bool:
        """Check if signal should be alerted (new or significantly different from last)"""
        if not self.signal_alerts_enabled:
            return False
        
        cache_key = f"{signal.symbol}_{signal.timeframe}"
        
        # Persistent check first
        if self.alert_state_manager and bar_id:
            persistent_key = f"sm_signal_{cache_key}"
            if not self.alert_state_manager.should_trigger(persistent_key, bar_id):
                return False

        last_alerted = self.alerted_signals.get(cache_key)
        if not last_alerted:
            return True
        
        # Create a unique signature for this signal
        # Consider signal "same" if: same action, similar entry price, same SL/TP levels
        signal_signature = {
            'action': signal.action,
            'entry_price_rounded': round(signal.entry_price, 4),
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
    
    def alert_new_signal(self, signal: TradingSignal, bar_id: Optional[str] = None):
        """Send alert for a new trading signal"""
        if not self._should_alert_signal(signal, bar_id=bar_id):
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
        
        # Add Liquidity Context if available in reasoning
        if "Liquidity" in signal.reasoning:
             message_lines.append(f"Targeting Liquidity")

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

        # Persist the alert state
        if self.alert_state_manager and bar_id:
            persistent_key = f"sm_signal_{cache_key}"
            self.alert_state_manager.set_last_alert_id(persistent_key, bar_id)
        
        logger.info(f"Signal alert sent: {signal.action} {signal.symbol} @ {signal.entry_price}")
