"""
TimeService: The Single Source of Truth for Time & Scheduling.

ARCHITECTURE:
- MT5 Server Time (UTC+2) is the authoritative source
- All times are derived from MT5, never from local computer time
- NY time is used for all trading logic (killzones, calendar alerts)

Handles conversion between MT5 Time, UTC, and New York Strategy Time.
"""

from datetime import datetime, time, timedelta
import pytz
from typing import Optional, Union
import logging

logger = logging.getLogger(__name__)

# Constants
NY_TZ = pytz.timezone('America/New_York')
UTC_TZ = pytz.utc
MT5_TZ = pytz.FixedOffset(2 * 60)  # legacy default; ICT path must use bridge-derived offset via services.trade_enrichment.server_now()

class TimeService:
    """Centralized time handling service."""
    
    # Cache for detected MT5 offset (in hours)
    _detected_mt5_offset_hours: Optional[int] = None
    
    @staticmethod
    def get_mt5_server_time() -> datetime:
        """Get current MT5 server time.
        
        CRITICAL: MT5's tick.time stores server time as a Unix-like integer.
        
        IMPORTANT: We must use utcfromtimestamp(), NOT fromtimestamp()!
        - fromtimestamp() adds LOCAL timezone offset (e.g., Berlin +1h)
        - utcfromtimestamp() gives the raw value without local conversion
        
        The raw value IS the server time (typically UTC+2 for EET brokers).
        
        Returns:
            Timezone-aware datetime in MT5 server timezone (UTC+2).
        """
        try:
            import MetaTrader5 as mt5
            
            # Try to get a tick from a liquid symbol
            tick = mt5.symbol_info_tick("EURUSD")
            if tick and tick.time > 0:
                # CRITICAL: Use utcfromtimestamp to get raw value!
                # This gives us the server time directly without local offset
                server_time_naive = datetime.utcfromtimestamp(tick.time)
                
                # The server time IS already in MT5 timezone (UTC+2)
                # Attach the correct timezone info
                return server_time_naive.replace(tzinfo=MT5_TZ)
                
        except Exception as e:
            logger.debug(f"Could not get MT5 tick time: {e}")
        
        # Fallback: Use system time with MT5 offset
        return datetime.now(MT5_TZ)
    
    @staticmethod
    def get_current_utc() -> datetime:
        """Get current time in UTC (derived from MT5 time)."""
        mt5_time = TimeService.get_mt5_server_time()
        return mt5_time.astimezone(UTC_TZ)
    
    @staticmethod
    def get_ny_time_from_mt5(mt5_time: Optional[datetime] = None) -> datetime:
        """Get NY time derived from MT5 server time (NOT local computer time).
        
        This is the preferred method for all trading logic.
        
        Args:
            mt5_time: Optional MT5 datetime. If None, gets current MT5 time.
            
        Returns:
            Timezone-aware datetime in NY timezone.
        """
        if mt5_time is None:
            mt5_time = TimeService.get_mt5_server_time()
        return mt5_time.astimezone(NY_TZ)

    @staticmethod
    def get_ny_time(dt: Optional[datetime] = None) -> datetime:
        """
        Convert a datetime to NY time. 
        If no datetime provided, returns current NY time FROM MT5 (not local).
        
        DEPRECATED for new code: Prefer get_ny_time_from_mt5() for clarity.
        """
        if dt is None:
            # Use MT5-derived time, not local
            return TimeService.get_ny_time_from_mt5()
        
        # If naive, assume UTC (safest default for internal ops)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC_TZ)
            
        return dt.astimezone(NY_TZ)

    @staticmethod
    def get_current_ny_hour() -> int:
        """Get current hour (0-23) in New York (from MT5 time)."""
        return TimeService.get_ny_time_from_mt5().hour

    @staticmethod
    def is_time_between(start_hour: int, end_hour: int, current_ny_hour: Optional[int] = None) -> bool:
        """
        Check if current NY time is between start and end hours.
        Inclusive of start, Exclusive of end: [start, end).
        Handles midnight wrapping (e.g. 22 to 02).
        """
        if current_ny_hour is None:
            current_ny_hour = TimeService.get_current_ny_hour()

        if start_hour <= end_hour:
            return start_hour <= current_ny_hour < end_hour
        else:
            # Over midnight (e.g. 22 to 02)
            # Active if >= 22 OR < 02
            return current_ny_hour >= start_hour or current_ny_hour < end_hour

    @staticmethod
    def get_day_of_week() -> int:
        """Get NY day of week (0=Monday, 6=Sunday)."""
        return TimeService.get_ny_time().weekday()

    @staticmethod
    def is_weekend() -> bool:
        """Check if it's weekend in NY (Saturday or Sunday)."""
        # 5=Saturday, 6=Sunday
        return TimeService.get_day_of_week() >= 5

    @staticmethod
    def get_iso_now() -> str:
        """Get current UTC time as ISO string for storage."""
        return datetime.now(UTC_TZ).isoformat()

    @staticmethod
    def parse_to_utc(ts_str: Optional[str]) -> datetime:
        """
        Parse a timestamp string to a timezone-aware UTC datetime.
        
        Handles backward compatibility:
        - If input is None/Empty -> Returns min UTC time
        - If input is Naive -> Assumes Local System Time (legacy) -> Converts to UTC
        - If input is Aware -> Converts to UTC
        """
        if not ts_str:
            return datetime.min.replace(tzinfo=UTC_TZ)
        
        try:
            dt = datetime.fromisoformat(ts_str)
            if dt.tzinfo is None:
                # Legacy Naive (Local) -> Make Aware (Local) -> Convert to UTC
                return dt.astimezone().astimezone(UTC_TZ)
            return dt.astimezone(UTC_TZ)
        except ValueError:
            # Fallback for invalid strings
            return datetime.min.replace(tzinfo=UTC_TZ)
