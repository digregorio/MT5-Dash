"""
TimeService: The Single Source of Truth for Time & Scheduling.

Handles conversion between System Time, UTC, and New York Strategy Time.
"""

from datetime import datetime, time
import pytz
from typing import Optional, Union

# Constants
NY_TZ = pytz.timezone('America/New_York')
UTC_TZ = pytz.utc

class TimeService:
    """Centralized time handling service."""

    @staticmethod
    def get_current_utc() -> datetime:
        """Get current time in UTC."""
        return datetime.now(UTC_TZ)

    @staticmethod
    def get_ny_time(dt: Optional[datetime] = None) -> datetime:
        """
        Convert a datetime to NY time. 
        If no datetime provided, returns current NY time.
        """
        if dt is None:
            return datetime.now(NY_TZ)
        
        # If naive, assume UTC (safest default for internal ops)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC_TZ)
            
        return dt.astimezone(NY_TZ)

    @staticmethod
    def get_current_ny_hour() -> int:
        """Get current hour (0-23) in New York."""
        return TimeService.get_ny_time().hour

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
