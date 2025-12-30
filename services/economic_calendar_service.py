"""Economic Calendar Service - Investing.com data via investpy

Fetches high-impact economic events for display in the dashboard.
Updates are cached locally and can be refreshed manually.

Author: AI Quant Developer
"""

import logging
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import threading

import pandas as pd

logger = logging.getLogger(__name__)

# Default countries based on user's filter preferences
DEFAULT_COUNTRIES = [
    'australia', 'canada', 'france', 
    'germany', 'japan', 'switzerland', 
    'united kingdom', 'united states'
]

# Cache file location
CACHE_DIR = Path(__file__).parent.parent / 'data'
CACHE_FILE = CACHE_DIR / 'economic_calendar_cache.json'


class EconomicCalendarService:
    """Service to fetch and cache economic calendar events from Investing.com."""
    
    def __init__(self, countries: Optional[List[str]] = None):
        """Initialize the service.
        
        Args:
            countries: List of country names to filter events. Defaults to major economies.
        """
        self.countries = countries or DEFAULT_COUNTRIES
        self._cache: Optional[pd.DataFrame] = None
        self._cache_time: Optional[datetime] = None
        self._lock = threading.RLock()
        
        # Ensure cache directory exists
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        
        # Load cache on init
        self._load_cache()
    
    def get_events(self, date_filter: str = 'today') -> pd.DataFrame:
        """Get economic events for the specified date range.
        
        Args:
            date_filter: 'today' for today's events, 'week' for the full week.
            
        Returns:
            DataFrame with columns: date, time, currency, importance, event, actual, forecast, previous
        """
        with self._lock:
            if self._cache is None or self._cache.empty:
                logger.warning("No cached calendar data. Call refresh_calendar() first.")
                return pd.DataFrame()
            
            df = self._cache.copy()
            
            # Filter by date
            today = datetime.now().strftime('%d/%m/%Y')
            if date_filter == 'today':
                df = df[df['date'] == today]
            # 'week' returns all cached data (already weekly)
            
            return df
    
    def refresh_calendar(self) -> bool:
        """Fetch fresh calendar data from Investing.com.
        
        Returns:
            True if successful, False otherwise.
        """
        try:
            import investpy
        except ImportError:
            logger.error("investpy not installed. Run: pip install investpy")
            return False
        
        with self._lock:
            try:
                # Get this week's range
                today = datetime.now()
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                
                from_date = start_of_week.strftime('%d/%m/%Y')
                to_date = end_of_week.strftime('%d/%m/%Y')
                
                logger.info(f"Fetching calendar from {from_date} to {to_date}")
                
                calendar = investpy.economic_calendar(
                    time_zone='GMT -3:00',  # Brazil timezone
                    countries=self.countries,
                    importances=['high', 'medium'],
                    from_date=from_date,
                    to_date=to_date
                )
                
                if calendar is None or calendar.empty:
                    logger.warning("No events returned from investpy")
                    return False
                
                # Keep relevant columns
                columns_to_keep = ['date', 'time', 'currency', 'importance', 'event', 'actual', 'forecast', 'previous']
                self._cache = calendar[columns_to_keep].copy()
                self._cache_time = datetime.now()
                
                # Save to file
                self._save_cache()
                
                logger.info(f"Calendar refreshed: {len(self._cache)} events cached")
                return True
                
            except Exception as e:
                logger.error(f"Failed to fetch calendar: {e}", exc_info=True)
                return False
    
    def _save_cache(self):
        """Save cache to JSON file."""
        if self._cache is None:
            return
        
        try:
            cache_data = {
                'updated_at': self._cache_time.isoformat() if self._cache_time else None,
                'events': self._cache.to_dict(orient='records')
            }
            with open(CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump(cache_data, f, ensure_ascii=False, indent=2)
            logger.info(f"Cache saved to {CACHE_FILE}")
        except Exception as e:
            logger.error(f"Failed to save cache: {e}")
    
    def _load_cache(self):
        """Load cache from JSON file."""
        try:
            if CACHE_FILE.exists():
                with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                    cache_data = json.load(f)
                
                if cache_data.get('events'):
                    self._cache = pd.DataFrame(cache_data['events'])
                    if cache_data.get('updated_at'):
                        self._cache_time = datetime.fromisoformat(cache_data['updated_at'])
                    logger.info(f"Cache loaded: {len(self._cache)} events")
        except Exception as e:
            logger.warning(f"Failed to load cache: {e}")
            self._cache = None
    
    def get_cache_info(self) -> Dict[str, Any]:
        """Get information about the current cache."""
        with self._lock:
            return {
                'has_cache': self._cache is not None and not self._cache.empty,
                'event_count': len(self._cache) if self._cache is not None else 0,
                'last_updated': self._cache_time.strftime('%Y-%m-%d %H:%M') if self._cache_time else None
            }


# Singleton instance
_calendar_service: Optional[EconomicCalendarService] = None


def get_calendar_service() -> EconomicCalendarService:
    """Get the singleton EconomicCalendarService instance."""
    global _calendar_service
    if _calendar_service is None:
        _calendar_service = EconomicCalendarService()
    return _calendar_service
