"""Smart Money Automation - Trade Execution"""
from typing import Dict, Any
import logging
from .models import TradingSignal

logger = logging.getLogger(__name__)

class TradeExecutor:
    """Handles execution of Smart Money trading signals"""
    
    def __init__(self, mt5_service):
        self.mt5_service = mt5_service
        self.auto_execution_enabled = False
        self.min_confluence_score = 60
        
    def should_execute_auto(self, signal: TradingSignal, config: Dict = None) -> bool:
        """Check if signal should be executed automatically"""
        if not self.auto_execution_enabled:
            return False
        
        if config:
            min_score = config.get('min_confluence_score', self.min_confluence_score)
        else:
            min_score = self.min_confluence_score
        
        # Check confluence score
        if signal.confluence_score < min_score:
            return False
            
        return True
        
    def execute_trade_suggestion(self, signal: TradingSignal) -> Dict:
        """Execute trade based on signal"""
        if not self.mt5_service or not self.mt5_service.connected:
            return {
                'success': False,
                'error': 'MT5 not connected'
            }
        
        # Note: We don't check should_execute_auto here because this method
        # can be called manually from the UI button. The caller should check
        # auto execution flags if calling from automation loop.
        
        try:
            import MetaTrader5 as mt5
            
            # Get symbol info for point size
            symbol_info = mt5.symbol_info(signal.symbol)
            if symbol_info is None:
                return {
                    'success': False,
                    'error': f'Symbol {signal.symbol} not found'
                }
            
            # Map action to MT5 order type
            if signal.action == "BUY":
                order_type = mt5.ORDER_TYPE_BUY
                price = mt5.symbol_info_tick(signal.symbol).ask
            else:
                order_type = mt5.ORDER_TYPE_SELL
                price = mt5.symbol_info_tick(signal.symbol).bid
            
            # Use volume from signal
            volume = signal.volume if hasattr(signal, 'volume') else 0.01
            
            # Normalize price, SL, TP to symbol precision
            point = symbol_info.point
            digits = symbol_info.digits
            
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": signal.symbol,
                "volume": volume,
                "type": order_type,
                "price": round(price, digits),
                "sl": round(signal.stop_loss, digits),
                "tp": round(signal.take_profit, digits),
                "deviation": 20,
                "magic": 234000,
                "comment": f"Smart Money {signal.action}",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            # Send order
            result = mt5.order_send(request)
            
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return {
                    'success': False,
                    'error': f'Order failed: {result.retcode} - {result.comment}'
                }
            
            return {
                'success': True,
                'order': result.order,
                'volume': result.volume,
                'price': result.price,
                'message': 'Trade executed successfully'
            }
            
        except Exception as e:
            logger.error(f"Error executing trade: {e}")
            return {
                'success': False,
                'error': str(e)
            }
