"""Economic Calendar Service - Investing.com data via investpy

Fetches high-impact economic events for display in the dashboard.
Updates are cached locally and can be refreshed manually.

IMPORTANT: All times are in NY timezone. We use TimeService for consistency.

Author: AI Quant Developer
"""

import logging
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import threading

import pandas as pd

from core.time_service import TimeService

logger = logging.getLogger(__name__)

# Default countries based on user's filter preferences
DEFAULT_COUNTRIES = [
    'australia', 'canada', 'china', 'france', 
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
        self._alerted_events: set = set()  # Track notified events to prevent spam
        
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
            
            # Filter by date (use NY time, not local)
            today = TimeService.get_ny_time_from_mt5().strftime('%d/%m/%Y')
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
                # Get date range: today until end of next week
                # Use NY time (not local!) for consistency with trading logic
                today = TimeService.get_ny_time_from_mt5()
                end_date = today + timedelta(days=14)  # 2 weeks ahead for safety
                
                from_date = today.strftime('%d/%m/%Y')
                to_date = end_date.strftime('%d/%m/%Y')
                
                logger.info(f"Fetching calendar from {from_date} to {to_date} (NY time)")
                
                # Fetch events in NY timezone (events from Investing are already NY time)
                calendar = investpy.economic_calendar(
                    time_zone='GMT -5:00',  # NY timezone (EST)
                    countries=self.countries,
                    importances=['high', 'medium'],
                    from_date=from_date,
                    to_date=to_date
                )
                
                if calendar is None or calendar.empty:
                    logger.warning("No events returned from investpy")
                    return False
                
                # Keep relevant columns
                columns_to_keep = ['id', 'date', 'time', 'currency', 'importance', 'event', 'actual', 'forecast', 'previous']
                self._cache = calendar[columns_to_keep].copy()
                self._cache_time = TimeService.get_ny_time_from_mt5()
                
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
                        # Parse cache time (stored in ISO format with TZ)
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
            
    def check_upcoming_events(self, has_open_positions: bool = False) -> List[Dict]:
        """Check for high-impact events approaching and return needed alerts.
        
        Logic:
        - 1 Hour before (55-65 mins): Alert for all High Impact events.
        - 15 Minutes before (10-20 mins): Alert only if has_open_positions is True.
        
        Args:
            has_open_positions: Whether there are any open positions in the account.
            
        Returns:
            List of alert dictionaries to be processed by NotificationService.
        """
        with self._lock:
            if self._cache is None or self._cache.empty:
                return []
            
            alerts = []
            # CRITICAL: Use NY time from MT5, not local computer time
            now = TimeService.get_ny_time_from_mt5()
            today_str = now.strftime('%d/%m/%Y')
            
            # Filter for today's high impact events
            # We use the raw dataframe
            try:
                events = self._cache[
                    (self._cache['date'] == today_str) & 
                    (self._cache['importance'].str.lower() == 'high')
                ].to_dict('records')
                
                for event in events:
                    # Parse event time
                    try:
                        event_time_str = f"{event['date']} {event['time']}"
                        event_dt = datetime.strptime(event_time_str, '%d/%m/%Y %H:%M')
                        # Events are in NY time, make timezone-aware
                        from core.time_service import NY_TZ
                        event_dt = NY_TZ.localize(event_dt)
                        
                        # Calculate time diff in minutes
                        diff = (event_dt - now).total_seconds() / 60
                        
                        # Ensure ID exists (handle old cache)
                        evt_id = event.get('id')
                        if not evt_id:
                            # Fallback ID if missing in cache
                            evt_id = hash(f"{event['date']}{event['time']}{event['event']}")
                            
                        event_id = f"{evt_id}_{event['time']}_{event['currency']}"
                        
                        # 1. Check 1 Hour Alert (Window: 55-65 mins)
                        if 55 <= diff <= 65:
                            alert_key = f"{event_id}_1h"
                            if alert_key not in self._alerted_events:
                                alerts.append({
                                    'type': 'economic_event_1h',
                                    'event': event,
                                    'minutes': int(diff),
                                    'message': f"⚠️ 1h para evento de Alto Impacto: {event['event']} ({event['currency']})"
                                })
                                self._alerted_events.add(alert_key)
                                
                        # 2. Check 15 Min Alert (Window: 10-20 mins) - ONLY if open positions
                        elif 10 <= diff <= 20 and has_open_positions:
                            alert_key = f"{event_id}_15m"
                            if alert_key not in self._alerted_events:
                                alerts.append({
                                    'type': 'economic_event_15m',
                                    'event': event,
                                    'minutes': int(diff),
                                    'message': f"🚨 15min para evento! CUIDADO com posições abertas: {event['event']} ({event['currency']})"
                                })
                                self._alerted_events.add(alert_key)
                                
                    except ValueError:
                        continue # specific time parse error
                        
            except Exception as e:
                logger.error(f"Error checking upcoming events: {e}")
                
            return alerts


# Singleton instance
_calendar_service: Optional[EconomicCalendarService] = None


def get_calendar_service() -> EconomicCalendarService:
    """Get the singleton EconomicCalendarService instance."""
    global _calendar_service
    if _calendar_service is None:
        _calendar_service = EconomicCalendarService()
    return _calendar_service
