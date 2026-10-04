"""Smart Money Automation - Trade Execution"""
from typing import Dict, Any, List, Optional
import logging
from dataclasses import dataclass
from .models import TradingSignal

logger = logging.getLogger(__name__)


@dataclass
class PartialTPConfig:
    """Configuration for partial take profit levels"""
    enabled: bool = True
    tp1_rr: float = 1.0      # 1R for TP1
    tp1_close_pct: float = 0.5  # Close 50% at TP1
    tp2_rr: float = 2.0      # 2R for TP2
    tp2_close_pct: float = 0.3  # Close 30% at TP2
    tp3_rr: float = 3.0      # 3R for TP3 (full exit)
    move_sl_to_be_at_tp1: bool = True  # Move SL to breakeven after TP1


class TradeExecutor:
    """Handles execution of Smart Money trading signals"""
    
    def __init__(self, mt5_service):
        self.mt5_service = mt5_service
        self.auto_execution_enabled = False
        self.min_confluence_score = 60
        
        # Partial TP configuration
        self.partial_tp_config = PartialTPConfig()
        
        # Track open positions for partial TP management
        # Key: position ticket, Value: tracking info
        self.tracked_positions: Dict[int, Dict] = {}
        
    def should_execute_auto(self, signal: TradingSignal, config: Dict = None) -> bool:
        """Check if signal should be executed automatically"""
        if not self.auto_execution_enabled:
            return False
        
        if config:
            min_score = config.get('min_confluence_score', self.min_confluence_score)
        else:
            min_score = self.min_confluence_score
        
        # Check confluence score
        score = getattr(signal, 'confluence_score', self.min_confluence_score)
        if score < min_score:
            return False
            
        return True
    
    def calculate_partial_tp_levels(self, signal: TradingSignal) -> Dict:
        """Calculate partial TP price levels based on signal entry and SL"""
        if not self.partial_tp_config.enabled:
            return {}
        
        entry = signal.entry_price
        sl = signal.stop_loss
        risk = abs(entry - sl)
        
        if risk <= 0:
            return {}
        
        if signal.action == "BUY":
            tp1 = entry + risk * self.partial_tp_config.tp1_rr
            tp2 = entry + risk * self.partial_tp_config.tp2_rr
            tp3 = entry + risk * self.partial_tp_config.tp3_rr
        else:  # SELL
            tp1 = entry - risk * self.partial_tp_config.tp1_rr
            tp2 = entry - risk * self.partial_tp_config.tp2_rr
            tp3 = entry - risk * self.partial_tp_config.tp3_rr
        
        return {
            'tp1': {'price': tp1, 'close_pct': self.partial_tp_config.tp1_close_pct},
            'tp2': {'price': tp2, 'close_pct': self.partial_tp_config.tp2_close_pct},
            'tp3': {'price': tp3, 'close_pct': 1.0 - self.partial_tp_config.tp1_close_pct - self.partial_tp_config.tp2_close_pct},
            'entry': entry,
            'sl': sl,
            'risk': risk
        }
        
    def execute_trade_suggestion(self, signal: TradingSignal) -> Dict:
        """Execute trade based on signal.

        Proposals are never sent as orders. When auto-execution is disabled
        (default) or MT5 is unavailable, returns a proposal-only result
        without calling mt5.order_send.
        """
        proposal = {
            'symbol': signal.symbol,
            'action': signal.action,
            'entry_price': signal.entry_price,
            'stop_loss': signal.stop_loss,
            'take_profit': signal.take_profit,
            'volume': getattr(signal, 'volume', 0.01),
            'confluence_score': getattr(signal, 'confluence_score', 0),
        }

        if not self.auto_execution_enabled:
            return {
                'success': False,
                'executed': False,
                'error': 'AUTO_EXECUTION_DISABLED: auto_execution_enabled is False',
                'proposal': proposal,
            }

        if not self.mt5_service or not getattr(self.mt5_service, 'connected', False) or not self.should_execute_auto(signal):
            return {
                'success': False,
                'executed': False,
                'error': 'AUTO_EXECUTION_DISABLED: proposal not executed (MT5 unavailable or confluence below threshold)',
                'proposal': proposal,
            }

        try:
            import MetaTrader5 as mt5

            # Get symbol info for point size
            symbol_info = mt5.symbol_info(signal.symbol)
            if symbol_info is None:
                return {
                    'success': False,
                    'executed': False,
                    'error': 'AUTO_EXECUTION_DISABLED: Symbol not found in Market Watch (proposal not executed)',
                    'proposal': proposal,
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
            
            # Track position for partial TP if enabled
            if self.partial_tp_config.enabled and result.order:
                tp_levels = self.calculate_partial_tp_levels(signal)
                self.tracked_positions[result.order] = {
                    'ticket': result.order,
                    'symbol': signal.symbol,
                    'action': signal.action,
                    'entry_price': price,
                    'original_volume': volume,
                    'remaining_volume': volume,
                    'partial_tps': tp_levels,
                    'tp1_hit': False,
                    'tp2_hit': False,
                    'sl_moved_to_be': False
                }
            
            return {
                'success': True,
                'order': result.order,
                'volume': result.volume,
                'price': result.price,
                'message': 'Trade executed successfully',
                'partial_tp_enabled': self.partial_tp_config.enabled
            }
            
        except Exception as e:
            logger.error(f"Error executing trade: {e}")
            return {
                'success': False,
                'error': str(e)
            }

