"""Asset-Session Rules - Defines session suitability per asset

Maps assets to their ideal/danger sessions based on forensic analysis.
Used to generate warnings or block signals outside ideal trading windows.

Rules:
- US Indices (NAS100, US30): HARD BLOCK outside NY session
- GOLD in Asia: Soft warning (false breakout risk)
- Forex in Asia: Soft warning (spreads higher)
"""

from enum import Enum
from typing import Tuple, List, Optional
import logging

from services.session_service import TradingSession, SessionService
from utils.asset_classification import classify_symbol

logger = logging.getLogger(__name__)


class SessionAction(Enum):
    """Action to take based on session suitability."""
    ALLOW = "allow"   # Ideal or neutral session - proceed normally
    WARN = "warn"     # Non-ideal session - allow but add warning
    BLOCK = "block"   # Dangerous session - do not generate signal


def _is_us_index(symbol: str) -> bool:
    """Check if symbol is a US index (NAS100, US30, SPX500, etc.)."""
    s = symbol.upper()
    us_index_patterns = [
        'NAS100', 'NAS', 'NASDAQ',
        'US30', 'DOW', 'DJI',
        'SPX', 'SP500', 'S&P',
        'US500',
    ]
    return any(p in s for p in us_index_patterns)


def _is_gold(symbol: str) -> bool:
    """Check if symbol is Gold."""
    s = symbol.upper()
    return s in ('XAUUSD', 'GOLD', 'XAUUSD.', 'XAUUSD#', 'XAUUSDm')


def get_session_action(
    symbol: str, 
    active_sessions: Optional[List[TradingSession]] = None
) -> Tuple[SessionAction, str]:
    """Determine the action and reason for a symbol in current sessions.
    
    Args:
        symbol: Trading symbol (e.g., 'XAUUSD', 'NAS100', 'EURUSD')
        active_sessions: List of currently active sessions. If None, fetches current.
        
    Returns:
        Tuple of (SessionAction, reason_string)
        - ALLOW: Ideal or neutral session, empty reason
        - WARN: Non-ideal session, warning message to display
        - BLOCK: Signal should be discarded, block reason
    """
    if active_sessions is None:
        active_sessions = SessionService.get_active_sessions()
    
    # No active sessions = market closed
    if not active_sessions:
        return (SessionAction.BLOCK, "Markets are closed")
    
    # --- HARD BLOCK RULES ---
    
    # US Indices: BLOCK outside NY session
    if _is_us_index(symbol):
        if TradingSession.NEW_YORK not in active_sessions:
            return (
                SessionAction.BLOCK, 
                f"🚫 {symbol}: US Indices blocked outside NY session (15:30-22:00 MT5)"
            )
    
    # --- SOFT WARNING RULES ---
    
    # GOLD in Asia: High risk of false breakouts
    if _is_gold(symbol):
        if TradingSession.ASIA in active_sessions and TradingSession.LONDON not in active_sessions:
            return (
                SessionAction.WARN,
                f"⚠️ {symbol} in Asia: Consolidation zone. Breakouts are often traps."
            )
    
    # Forex in Asia: Spreads may be higher
    asset_type = classify_symbol(symbol).key
    if asset_type == "forex":
        if TradingSession.ASIA in active_sessions and TradingSession.LONDON not in active_sessions:
            return (
                SessionAction.WARN,
                f"⚠️ {symbol} in Asia: Lower liquidity. Spreads may be higher."
            )
    
    # Crypto: No session restrictions (24/7 market)
    if asset_type == "crypto":
        return (SessionAction.ALLOW, "")
    
    # All other cases: ALLOW
    return (SessionAction.ALLOW, "")


def is_asset_blocked(symbol: str, active_sessions: Optional[List[TradingSession]] = None) -> bool:
    """Quick check if an asset should be blocked in current session."""
    action, _ = get_session_action(symbol, active_sessions)
    return action == SessionAction.BLOCK


def get_session_warning(symbol: str, active_sessions: Optional[List[TradingSession]] = None) -> Optional[str]:
    """Get warning message for asset in current session, or None if no warning."""
    action, reason = get_session_action(symbol, active_sessions)
    if action == SessionAction.WARN:
        return reason
    return None
