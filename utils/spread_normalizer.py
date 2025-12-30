"""Spread Normalization Utility

Converts MT5 spread values from points to price units for consistent
comparison with ATR and other price-based metrics.

Problem Solved:
- MT5 returns bar['spread'] in POINTS (integer, e.g., 30 for GOLD)
- ATR is calculated in PRICE UNITS (float, e.g., $7.76 for GOLD)
- Direct comparison (30 > 1.16) causes false blocking of valid signals

Solution:
- Normalize spread to price units: spread_price = spread_points * point
- GOLD example: 30 * 0.01 = $0.30 (correctly below $1.16 threshold)
"""

import logging
from typing import Optional, Dict
from functools import lru_cache

logger = logging.getLogger(__name__)

# Cache for symbol point values to minimize MT5 calls
_point_cache: Dict[str, float] = {}


def get_symbol_point(symbol: str) -> float:
    """Get the point value for a symbol from MT5.
    
    The 'point' represents the minimum price change for a symbol:
    - EURUSD: 0.00001 (5 decimal places)
    - USDJPY: 0.001 (3 decimal places)  
    - XAUUSD: 0.01 (2 decimal places)
    - BTCUSD: 1.0 (0 decimal places for whole dollars)
    
    Args:
        symbol: MT5 symbol name
        
    Returns:
        Point value in price units
    """
    global _point_cache
    
    # Check cache first
    if symbol in _point_cache:
        return _point_cache[symbol]
    
    try:
        import MetaTrader5 as mt5
        
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is not None:
            point = symbol_info.point
            _point_cache[symbol] = point
            return point
    except Exception as e:
        logger.debug(f"Could not get point for {symbol}: {e}")
    
    # Fallback: estimate based on symbol name patterns
    # IMPORTANT: These are rough estimates. Real values from MT5 are preferred.
    symbol_upper = symbol.upper()
    
    # Gold/Metals (2 decimals) - XAUUSD ~$2600, point=0.01
    if any(x in symbol_upper for x in ['XAU', 'GOLD', 'XAG', 'SILVER']):
        return 0.01
    
    # Crypto - VERY IMPORTANT: Most MT5 brokers use point=0.01 for BTC (not 1.0!)
    # BTC ~$95000, typical spread ~50-500 points, point=0.01 → spread=$0.50-$5.00
    # This makes sense: spread should be < 0.01% of price = $9.50
    if any(x in symbol_upper for x in ['BTC', 'ETH', 'CRYPTO', 'USDT', 'BITCOIN', 'ETHEREUM']):
        # Use 0.01 as default - most brokers use 2 decimal points for crypto
        # If actual spread seems too high, the MT5 lookup should be used instead
        return 0.01
    
    # JPY pairs (3 decimals) - USDJPY ~150, point=0.001
    if 'JPY' in symbol_upper:
        return 0.001
    
    # Indices with high values (US500, NAS100, etc.) typically use 0.01 or 0.1
    if any(x in symbol_upper for x in ['US500', 'US30', 'NAS100', 'US100', 'SPX', 'NDX']):
        return 0.01
    
    # Default: assume 5-digit forex (most common) - EURUSD ~1.10, point=0.00001
    return 0.00001


def normalize_spread_to_price(spread_points: float, symbol: str) -> float:
    """Convert spread from MT5 points to price units.
    
    This is the main function to use when checking spread filters.
    
    Args:
        spread_points: Raw spread value from bar['spread'] or MT5 tick
        symbol: Symbol name for point value lookup
        
    Returns:
        Spread in price units (same unit as ATR, price, etc.)
        
    Example:
        >>> normalize_spread_to_price(30, "XAUUSD")
        0.30  # $0.30 instead of 30 points
        
        >>> normalize_spread_to_price(10, "EURUSD")
        0.0001  # 0.0001 instead of 10 points
    """
    point = get_symbol_point(symbol)
    return spread_points * point


def get_spread_from_tick(symbol: str) -> Optional[float]:
    """Get current live spread in price units from MT5 tick.
    
    This returns the spread already in price units (ask - bid),
    no normalization needed.
    
    Args:
        symbol: Symbol name
        
    Returns:
        Current spread in price units, or None if unavailable
    """
    try:
        import MetaTrader5 as mt5
        
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return None
        
        # ask - bid is already in price units
        return tick.ask - tick.bid
        
    except Exception as e:
        logger.debug(f"Could not get live spread for {symbol}: {e}")
        return None


def check_spread_filter(
    spread_points: float,
    symbol: str,
    atr: float,
    max_spread_atr_ratio: float = 0.15
) -> tuple[bool, str]:
    """Check if spread passes the ATR-based filter.
    
    Centralizes spread filtering logic used across all strategies.
    
    Args:
        spread_points: Raw spread from bar['spread']
        symbol: Symbol name
        atr: Current ATR value in price units
        max_spread_atr_ratio: Maximum allowed spread as fraction of ATR (default 15%)
        
    Returns:
        Tuple of (passes_filter, reason_string)
        
    Example:
        >>> passes, reason = check_spread_filter(30, "XAUUSD", 7.76, 0.15)
        >>> passes
        True  # $0.30 < $1.16 threshold
        >>> reason
        "✓ Spread: 0.30 < 1.16 (15% of ATR)"
    """
    if atr <= 0:
        return True, "ATR not available, skipping spread check"
    
    spread_price = normalize_spread_to_price(spread_points, symbol)
    max_spread = atr * max_spread_atr_ratio
    
    if spread_price > max_spread:
        return False, f"Spread {spread_price:.5f} > Max {max_spread:.5f} (Too Expensive)"
    
    return True, f"✓ Spread: {spread_price:.5f} < {max_spread:.5f}"


def clear_point_cache():
    """Clear the cached point values (useful for testing)."""
    global _point_cache
    _point_cache.clear()
