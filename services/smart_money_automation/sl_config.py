"""Stop Loss / Take Profit Configuration by Asset Class

Centralized configuration for SL/TP calculations based on asset class volatility profiles.
This module provides per-asset ATR multipliers, minimum distances, and maximum risk limits.
"""

from typing import Dict, Any

# Per-asset minimum SL distances and ATR multipliers tuned for day-trading
SL_TP_CONFIG: Dict[str, Dict[str, float]] = {
    'Forex': {
        'sl_atr_mult': 1.5,      # Standard forex volatility
        'tp_atr_mult': 3.0,      # 1:2 RR minimum
        'min_sl_pct': 0.002,     # 0.2% (~20 pips on majors)
        'max_sl_pct': 0.03,      # 3% max risk per trade
        'atr_buffer_mult': 0.3,  # 30% ATR buffer below structure
        'max_rr': 4.0            # Max R:R for day trade (prevents chasing)
    },
    'Commodities': {
        'sl_atr_mult': 2.0,      # Higher for GOLD volatility
        'tp_atr_mult': 4.0,      # 1:2 RR
        'min_sl_pct': 0.003,     # 0.3% (~$7.80 on GOLD @ $2600)
        'max_sl_pct': 0.05,      # 5% max (commodities can spike)
        'atr_buffer_mult': 0.3,
        'max_rr': 5.0
    },
    'Crypto': {
        'sl_atr_mult': 2.5,      # Highest for crypto volatility
        'tp_atr_mult': 5.0,      # 1:2 RR
        'min_sl_pct': 0.005,     # 0.5% (~$475 on BTC @ $95000)
        'max_sl_pct': 0.10,      # 10% max (crypto can swing hard)
        'atr_buffer_mult': 0.4,  # Larger buffer for crypto wicks
        'max_rr': 6.0            # Crypto can move more
    },
    'Indices': {
        'sl_atr_mult': 2.0,
        'tp_atr_mult': 4.0,
        'min_sl_pct': 0.003,     # 0.3% (~45 pts on NAS100)
        'max_sl_pct': 0.05,
        'atr_buffer_mult': 0.3,
        'max_rr': 4.0
    },
    'Stocks': {
        'sl_atr_mult': 2.5,      # Stocks can gap
        'tp_atr_mult': 5.0,
        'min_sl_pct': 0.005,     # 0.5% (typical stock volatility)
        'max_sl_pct': 0.08,      # 8% max
        'atr_buffer_mult': 0.35,
        'max_rr': 5.0
    }
}

# Default fallback config
DEFAULT_CONFIG = SL_TP_CONFIG['Forex']


def classify_asset_type(symbol: str) -> str:
    """Classify a symbol into an asset type.
    
    Uses pattern matching to determine asset class.
    Falls back to 'Forex' if no patterns match.
    """
    symbol_upper = symbol.upper()
    
    # Asset type classification patterns
    ASSET_PATTERNS = {
        'Commodities': ['GOLD', 'XAU', 'SILVER', 'XAG', 'OIL', 'BRENT', 'WTI', 'COPPER', 'PLATINUM', 'PALLADIUM'],
        'Crypto': ['BTC', 'ETH', 'LTC', 'XRP', 'BCH', 'ADA', 'DOT', 'LINK', 'SOL', 'DOGE', 'SHIB', 'AVAX', 'MATIC'],
        'Indices': ['US30', 'US500', 'US100', 'DAX', 'FTSE', 'NIKKEI', 'NAS', 'SPX', 'DJI', 'NDX', 'VIX'],
        'Stocks': ['AAPL', 'APPLE', 'GOOGL', 'GOOG', 'MSFT', 'AMZN', 'TSLA', 'TESLA', 'META', 'NVDA', 'NVIDIA', 'AMD', 'NFLX']
    }
    
    for asset_type, patterns in ASSET_PATTERNS.items():
        for pattern in patterns:
            if pattern in symbol_upper:
                return asset_type
    
    # Default to Forex for currency pairs
    return 'Forex'


def get_sl_tp_config(symbol: str) -> Dict[str, float]:
    """Get SL/TP config for a symbol based on asset class.
    
    Args:
        symbol: Trading symbol (e.g., 'EURUSD', 'XAUUSD', 'BTCUSD')
        
    Returns:
        Dict with keys: sl_atr_mult, tp_atr_mult, min_sl_pct, max_sl_pct, atr_buffer_mult
    """
    asset_type = classify_asset_type(symbol)
    return SL_TP_CONFIG.get(asset_type, DEFAULT_CONFIG)


def get_min_sl_distance(symbol: str, entry_price: float) -> float:
    """Get minimum SL distance in price units for a symbol.
    
    Args:
        symbol: Trading symbol
        entry_price: Entry price for the trade
        
    Returns:
        Minimum SL distance in price units
    """
    config = get_sl_tp_config(symbol)
    return entry_price * config['min_sl_pct']


def get_max_sl_distance(symbol: str, entry_price: float) -> float:
    """Get maximum SL distance in price units for a symbol.
    
    Args:
        symbol: Trading symbol
        entry_price: Entry price for the trade
        
    Returns:
        Maximum SL distance in price units
    """
    config = get_sl_tp_config(symbol)
    return entry_price * config['max_sl_pct']
