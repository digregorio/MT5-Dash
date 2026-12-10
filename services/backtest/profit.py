"""Profit calculation logic for backtesting"""
import logging
from .models import Trade

logger = logging.getLogger(__name__)

def calculate_trade_profit(trade: Trade, exit_price: float, tick_size: float,
                          tick_value: float, contract_size: float,
                          spread_points: float = 0.0, point: float = 0.0,
                          tick_value_profit: float = None,
                          tick_value_loss: float = None) -> float:
    """
    Calculate net profit for a trade, accounting for spread.
    
    Args:
        trade: Trade object
        exit_price: Price at exit
        tick_size: Symbol tick size
        tick_value: Symbol tick value (in account currency)
        contract_size: Symbol contract size (used as fallback)
        spread_points: Spread in points (e.g. 10)
        point: Point size (e.g. 0.01)
        
    Returns:
        Net profit in account currency
    """
    if trade.action == "BUY":
        price_diff = exit_price - trade.entry_price
    else:
        price_diff = trade.entry_price - exit_price
    
    directional_value = tick_value_profit if price_diff >= 0 else tick_value_loss
    if directional_value is None or directional_value <= 0:
        directional_value = tick_value

    # Gross Profit
    if tick_size > 0:
        profit = (price_diff / tick_size) * directional_value * trade.volume
    else:
        # Fallback for when tick data is missing or zero
        profit = price_diff * trade.volume * contract_size
        
        # Log warning only if significant volume/price (avoid noise)
        if abs(profit) > 0.01: 
             # Only log once per trade or backtest to avoid spamming? 
             # We'll leave logging to the caller if needed
             pass

    # Spread Cost
    # spread_points is e.g. 20.0
    # point is e.g. 0.01
    # Cost = (SpreadPoints * Point / TickSize) * TickValue * Volume
    spread_cost = 0.0
    if spread_points > 0 and tick_size > 0:
        spread_cost = (spread_points * point / tick_size) * directional_value * trade.volume
    
    return profit - spread_cost
