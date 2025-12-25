"""Symbol Validator - Case-insensitive symbol matching and validation

This module provides utilities to:
1. Normalize user-input symbols to match broker's exact naming
2. Validate symbols exist in the broker's symbol list
3. Cache available symbols for performance
"""
import logging
from typing import Dict, List, Optional, Tuple
from functools import lru_cache
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# Global cache for symbol list
_symbol_cache: Dict[str, str] = {}  # lowercase -> exact
_cache_timestamp: Optional[datetime] = None
_CACHE_TTL = timedelta(hours=1)


def _refresh_symbol_cache() -> bool:
    """Refresh the symbol cache from MT5.
    
    Returns:
        True if cache was refreshed successfully, False otherwise
    """
    global _symbol_cache, _cache_timestamp
    
    try:
        import MetaTrader5 as mt5
        
        if not mt5.initialize():
            logger.warning("MT5 not initialized, cannot refresh symbol cache")
            return False
        
        symbols = mt5.symbols_get()
        if symbols is None:
            logger.warning("Failed to get symbols from MT5")
            return False
        
        # Build case-insensitive lookup
        _symbol_cache = {s.name.lower(): s.name for s in symbols}
        _cache_timestamp = datetime.now()
        
        logger.info(f"Symbol cache refreshed: {len(_symbol_cache)} symbols")
        return True
        
    except Exception as e:
        logger.error(f"Error refreshing symbol cache: {e}")
        return False


def _ensure_cache() -> bool:
    """Ensure cache is populated and not stale."""
    global _cache_timestamp
    
    if not _symbol_cache or _cache_timestamp is None:
        return _refresh_symbol_cache()
    
    if datetime.now() - _cache_timestamp > _CACHE_TTL:
        return _refresh_symbol_cache()
    
    return True


def get_available_symbols() -> List[str]:
    """Get list of all available symbols from broker.
    
    Returns:
        List of symbol names (exact casing from broker)
    """
    _ensure_cache()
    return list(_symbol_cache.values())


def normalize_symbol(user_input: str) -> str:
    """Normalize user input to match broker's exact symbol name.
    
    Performs case-insensitive matching against available symbols.
    
    Args:
        user_input: Symbol name as entered by user (e.g., "us500cash")
        
    Returns:
        Exact symbol name from broker if found (e.g., "US500Cash"),
        or original input if no match found
    """
    if not user_input:
        return user_input
    
    _ensure_cache()
    
    # Direct lookup (case-insensitive)
    lower_input = user_input.lower()
    if lower_input in _symbol_cache:
        exact_name = _symbol_cache[lower_input]
        if exact_name != user_input:
            logger.info(f"Symbol normalized: '{user_input}' -> '{exact_name}'")
        return exact_name
    
    # No match found
    logger.warning(f"Symbol '{user_input}' not found in broker symbol list")
    return user_input


def validate_symbol(symbol: str) -> Tuple[bool, str, Optional[str]]:
    """Validate a symbol and return detailed status.
    
    Args:
        symbol: Symbol name to validate
        
    Returns:
        Tuple of (is_valid, status_message, normalized_name)
        - is_valid: True if symbol exists
        - status_message: Human-readable status
        - normalized_name: Correct symbol name if found, None otherwise
    """
    if not symbol:
        return False, "Empty symbol name", None
    
    _ensure_cache()
    
    lower_input = symbol.lower()
    
    if lower_input in _symbol_cache:
        exact_name = _symbol_cache[lower_input]
        if exact_name == symbol:
            return True, "✅ Valid", exact_name
        else:
            return True, f"⚠️ Case mismatch: use '{exact_name}'", exact_name
    
    # Try fuzzy match for suggestions
    suggestions = []
    for cached_lower, exact in _symbol_cache.items():
        if lower_input in cached_lower or cached_lower in lower_input:
            suggestions.append(exact)
    
    if suggestions:
        return False, f"❌ Not found. Did you mean: {', '.join(suggestions[:3])}?", None
    
    return False, "❌ Symbol not found in broker", None


def validate_watchlist(watchlist: List[str]) -> Dict[str, Dict]:
    """Validate all symbols in a watchlist.
    
    Args:
        watchlist: List of symbol names
        
    Returns:
        Dict mapping symbol -> {is_valid, message, normalized}
    """
    results = {}
    
    for symbol in watchlist:
        is_valid, message, normalized = validate_symbol(symbol)
        results[symbol] = {
            'is_valid': is_valid,
            'message': message,
            'normalized': normalized
        }
    
    return results


def normalize_watchlist(watchlist: List[str]) -> Tuple[List[str], List[str]]:
    """Normalize all symbols in a watchlist.
    
    Args:
        watchlist: List of symbol names (possibly with wrong casing)
        
    Returns:
        Tuple of (normalized_list, warnings)
        - normalized_list: Symbols with correct casing
        - warnings: List of warning messages for invalid symbols
    """
    normalized = []
    warnings = []
    
    for symbol in watchlist:
        is_valid, message, exact_name = validate_symbol(symbol)
        
        if is_valid and exact_name:
            normalized.append(exact_name)
            if exact_name != symbol:
                warnings.append(f"'{symbol}' -> '{exact_name}'")
        else:
            normalized.append(symbol)  # Keep original if not found
            warnings.append(f"'{symbol}': {message}")
    
    return normalized, warnings


def get_symbol_info(symbol: str) -> Optional[Dict]:
    """Get detailed info for a symbol.
    
    Args:
        symbol: Symbol name
        
    Returns:
        Dict with symbol info or None if not found
    """
    try:
        import MetaTrader5 as mt5
        
        # Normalize first
        exact_name = normalize_symbol(symbol)
        
        info = mt5.symbol_info(exact_name)
        if info is None:
            return None
        
        return {
            'name': info.name,
            'description': info.description,
            'point': info.point,
            'digits': info.digits,
            'trade_mode': info.trade_mode,
            'visible': info.visible,
            'spread': info.spread,
        }
    except Exception as e:
        logger.error(f"Error getting symbol info for {symbol}: {e}")
        return None
