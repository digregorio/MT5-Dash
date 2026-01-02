"""Session Service - Trading Session Detection and Management

Provides centralized session detection for the MT5 trading dashboard.
Sessions are defined using MT5 Server Time (UTC+2 Winter / UTC+3 Summer).

Key Sessions:
- Asia: 01:00-08:00 MT5 (Low liquidity, range-bound)
- London: 09:00-18:00 MT5 (High volume, trend-following)
- New York: 15:30-22:00 MT5 (Maximum volatility)
- London/NY Overlap: 15:30-18:00 MT5 (70% of major moves)
"""

from enum import Enum
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


class TradingSession(Enum):
    """Trading session identifiers."""
    ASIA = "asia"
    LONDON = "london"
    NEW_YORK = "new_york"
    OVERLAP = "overlap"  # London/NY overlap - the "Killzone"


@dataclass(frozen=True)
class SessionInfo:
    """Session definition with timing and metadata."""
    session: TradingSession
    label: str
    mt5_start_hour: int  # Hour in MT5 time (UTC+2)
    mt5_start_minute: int
    mt5_end_hour: int
    mt5_end_minute: int
    emoji: str
    description: str
    
    @property
    def start_minutes(self) -> int:
        """Total minutes from midnight for start."""
        return self.mt5_start_hour * 60 + self.mt5_start_minute
    
    @property
    def end_minutes(self) -> int:
        """Total minutes from midnight for end."""
        return self.mt5_end_hour * 60 + self.mt5_end_minute


# Session definitions in MT5 Server Time (UTC+2)
# NY opens at 09:30 NY = 15:30 MT5 (winter) / 14:30 MT5 (summer)
# Using winter time (UTC+2) as reference
SESSION_DEFINITIONS: Dict[TradingSession, SessionInfo] = {
    TradingSession.ASIA: SessionInfo(
        session=TradingSession.ASIA,
        label="Asia",
        mt5_start_hour=1, mt5_start_minute=0,
        mt5_end_hour=8, mt5_end_minute=0,
        emoji="🌏",
        description="Low liquidity, range-bound. Avoid breakouts."
    ),
    TradingSession.LONDON: SessionInfo(
        session=TradingSession.LONDON,
        label="London",
        mt5_start_hour=9, mt5_start_minute=0,  # Frankfurt opens 09:00, London 10:00
        mt5_end_hour=18, mt5_end_minute=0,
        emoji="🇬🇧",
        description="High volume. Trend-following works well."
    ),
    TradingSession.NEW_YORK: SessionInfo(
        session=TradingSession.NEW_YORK,
        label="New York",
        mt5_start_hour=15, mt5_start_minute=30,  # 09:30 NY = 15:30 MT5 (winter)
        mt5_end_hour=22, mt5_end_minute=0,       # 16:00 NY = 22:00 MT5 (winter)
        emoji="🇺🇸",
        description="Maximum volatility. News-driven moves."
    ),
    TradingSession.OVERLAP: SessionInfo(
        session=TradingSession.OVERLAP,
        label="L/NY Overlap",
        mt5_start_hour=15, mt5_start_minute=30,  # Overlap starts when NY opens
        mt5_end_hour=18, mt5_end_minute=0,       # London closes at 18:00 MT5
        emoji="⚔️",
        description="70% of major moves occur here. The Killzone."
    ),
}


class SessionService:
    """Centralized trading session detection service."""
    
    # Track alerted sessions to avoid duplicates
    _alerted_sessions: set = set()
    
    @staticmethod
    def _get_current_mt5_time() -> datetime:
        """Get current time in MT5 server timezone (UTC+2).
        
        Note: In production, this should ideally read from MT5 tick time.
        For now, we calculate from system time assuming UTC+2.
        """
        import pytz
        # MT5 server is typically UTC+2 (EET) or UTC+3 (EEST)
        # Using EET (winter time) as base
        mt5_tz = pytz.timezone('EET')  # Eastern European Time = UTC+2
        return datetime.now(mt5_tz)
    
    @staticmethod
    def _time_in_session(current_minutes: int, session: SessionInfo) -> bool:
        """Check if current time (in minutes from midnight) is within session."""
        start = session.start_minutes
        end = session.end_minutes
        
        # Handle sessions that don't cross midnight
        if start < end:
            return start <= current_minutes < end
        else:
            # Session crosses midnight (e.g., 22:00 to 06:00)
            return current_minutes >= start or current_minutes < end
    
    @classmethod
    def get_active_sessions(cls, mt5_time: Optional[datetime] = None) -> List[TradingSession]:
        """Get all currently active trading sessions.
        
        Args:
            mt5_time: Optional MT5 server time. If None, uses current time.
            
        Returns:
            List of active TradingSession enums.
        """
        if mt5_time is None:
            mt5_time = cls._get_current_mt5_time()
        
        current_minutes = mt5_time.hour * 60 + mt5_time.minute
        
        active = []
        for session, info in SESSION_DEFINITIONS.items():
            if cls._time_in_session(current_minutes, info):
                active.append(session)
        
        return active
    
    @classmethod
    def get_session_status(cls, mt5_time: Optional[datetime] = None) -> Dict[str, Any]:
        """Get comprehensive session status for UI display.
        
        Returns:
            Dict with:
            - active_sessions: List of dicts with emoji, label, session
            - is_overlap: bool (True if in killzone)
            - current_mt5_time: str (HH:MM format)
            - market_status: str (description)
        """
        if mt5_time is None:
            mt5_time = cls._get_current_mt5_time()
        
        active = cls.get_active_sessions(mt5_time)
        
        sessions_info = []
        for sess in active:
            info = SESSION_DEFINITIONS[sess]
            sessions_info.append({
                'session': sess.value,
                'label': info.label,
                'emoji': info.emoji,
                'description': info.description,
            })
        
        is_overlap = TradingSession.OVERLAP in active
        
        # Determine market status
        if not active:
            market_status = "Markets Closed"
        elif is_overlap:
            market_status = "KILLZONE ACTIVE - Maximum Opportunity"
        elif TradingSession.NEW_YORK in active:
            market_status = "NY Session - High Volatility"
        elif TradingSession.LONDON in active:
            market_status = "London Session - Trending Markets"
        elif TradingSession.ASIA in active:
            market_status = "Asia Session - Range Trading"
        else:
            market_status = "Transition Period"
        
        return {
            'active_sessions': sessions_info,
            'is_overlap': is_overlap,
            'current_mt5_time': mt5_time.strftime('%H:%M'),
            'market_status': market_status,
        }
    
    @classmethod
    def get_upcoming_transitions(
        cls, 
        minutes_ahead: int = 35,
        mt5_time: Optional[datetime] = None
    ) -> List[Dict[str, Any]]:
        """Get session transitions (starts/ends) within the next N minutes.
        
        Used for sending "15 min before start" and "30 min before end" notifications.
        
        Args:
            minutes_ahead: How far ahead to look (default 35 to catch 30-min warnings)
            mt5_time: Optional MT5 server time.
            
        Returns:
            List of dicts with:
            - session: TradingSession value
            - type: 'start' or 'end'
            - label: Session label
            - emoji: Session emoji
            - minutes_until: Minutes until transition
            - mt5_hour: Hour of transition in MT5 time
        """
        if mt5_time is None:
            mt5_time = cls._get_current_mt5_time()
        
        current_minutes = mt5_time.hour * 60 + mt5_time.minute
        transitions = []
        
        # Only check main sessions for notifications (not overlap separately)
        notification_sessions = [
            TradingSession.ASIA,
            TradingSession.LONDON,
            TradingSession.NEW_YORK,
            TradingSession.OVERLAP,  # Killzone gets its own notification
        ]
        
        for session in notification_sessions:
            info = SESSION_DEFINITIONS[session]
            
            # Check session start
            start_delta = info.start_minutes - current_minutes
            if start_delta < 0:
                start_delta += 24 * 60  # Next day
            
            if 0 < start_delta <= minutes_ahead:
                transitions.append({
                    'session': session.value,
                    'type': 'start',
                    'label': info.label,
                    'emoji': info.emoji,
                    'minutes_until': start_delta,
                    'mt5_hour': info.mt5_start_hour,
                    'mt5_minute': info.mt5_start_minute,
                })
            
            # Check session end
            end_delta = info.end_minutes - current_minutes
            if end_delta < 0:
                end_delta += 24 * 60  # Next day
            
            if 0 < end_delta <= minutes_ahead:
                transitions.append({
                    'session': session.value,
                    'type': 'end',
                    'label': info.label,
                    'emoji': info.emoji,
                    'minutes_until': end_delta,
                    'mt5_hour': info.mt5_end_hour,
                    'mt5_minute': info.mt5_end_minute,
                })
        
        return transitions
    
    @classmethod
    def is_in_killzone(cls, mt5_time: Optional[datetime] = None) -> bool:
        """Quick check if currently in London/NY overlap."""
        return TradingSession.OVERLAP in cls.get_active_sessions(mt5_time)
    
    @classmethod
    def is_ny_session(cls, mt5_time: Optional[datetime] = None) -> bool:
        """Quick check if currently in NY session."""
        return TradingSession.NEW_YORK in cls.get_active_sessions(mt5_time)
    
    @classmethod
    def reset_alerts(cls):
        """Reset alerted sessions tracking (for testing or daily reset)."""
        cls._alerted_sessions.clear()


# Convenience function for external use
def get_session_service() -> type:
    """Get the SessionService class (it's stateless, so returns class itself)."""
    return SessionService
