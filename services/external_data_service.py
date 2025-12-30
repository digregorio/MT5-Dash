"""External Data Service - FRED API Integration

Provides external data for strategies requiring non-MT5 data sources.

Design Principles:
- Daily Bias Only: FRED US10Y is EOD data, use only as D1 filter (NOT intraday trigger)
- Caching: Minimize API calls with intelligent caching
- Graceful Fallback: Continue operation if APIs fail

Author: AI Quant Developer
"""

import logging
import requests
from datetime import datetime, timedelta
from typing import Dict, Optional, Any
from dataclasses import dataclass
import threading

# Import API key from centralized config
try:
    from config import FRED_API_KEY as CONFIG_FRED_KEY
except ImportError:
    CONFIG_FRED_KEY = ""

logger = logging.getLogger(__name__)


# =============================================================================
# CONFIGURATION
# =============================================================================

@dataclass
class ExternalDataConfig:
    """Configuration for external data sources"""
    # FRED API
    fred_api_key: Optional[str] = None
    fred_series_id: str = "DGS10"  # 10-Year Treasury Constant Maturity Rate
    fred_cache_hours: int = 24  # Cache for 24 hours (daily data)


@dataclass 
class US10YData:
    """US 10-Year Treasury Yield data"""
    value: float
    date: datetime
    trend: str  # "UP", "DOWN", "NEUTRAL"
    fetched_at: datetime
    is_stale: bool = False


# =============================================================================
# EXTERNAL DATA SERVICE
# =============================================================================

class ExternalDataService:
    """Fetches and caches external data from FRED API.
    
    Thread-safe with caching to minimize API calls and latency.
    
    Usage:
        service = ExternalDataService()  # Uses FRED_API_KEY from config.py
        
        # Get US10Y daily bias
        us10y = service.get_us10y_daily_bias()
        if us10y.trend == "UP":
            allowed_direction = "SELL_ONLY"  # Gold inverse correlation
    """
    
    def __init__(self, 
                 fred_api_key: Optional[str] = None,
                 config: Optional[ExternalDataConfig] = None):
        """Initialize ExternalDataService.
        
        Args:
            fred_api_key: FRED API key (defaults to FRED_API_KEY from config.py)
            config: Optional ExternalDataConfig for advanced settings
        """
        self.config = config or ExternalDataConfig()
        # Use passed key, or fall back to config.py, or empty string
        self.config.fred_api_key = fred_api_key or CONFIG_FRED_KEY or self.config.fred_api_key
        
        # Cache
        self._us10y_cache: Optional[US10YData] = None
        self._us10y_cache_time: Optional[datetime] = None
        
        # Thread safety
        self._lock = threading.RLock()
        
        # Statistics
        self._api_calls = {"fred": 0}
        self._api_errors = {"fred": 0}
    
    # =========================================================================
    # US10Y (FRED API)
    # =========================================================================
    
    def get_us10y_daily_bias(self) -> Optional[US10YData]:
        """Get US 10-Year Treasury Yield with daily bias.
        
        IMPORTANT: This is EOD data with ~1 day lag. Use ONLY as D1 bias filter,
        NOT as intraday trigger.
        
        Returns:
            US10YData with current value and trend, or None if unavailable
        """
        with self._lock:
            # Check cache validity
            if self._us10y_cache and self._us10y_cache_time:
                cache_age = datetime.now() - self._us10y_cache_time
                if cache_age < timedelta(hours=self.config.fred_cache_hours):
                    return self._us10y_cache
            
            # Fetch fresh data
            try:
                data = self._fetch_fred_us10y()
                if data:
                    self._us10y_cache = data
                    self._us10y_cache_time = datetime.now()
                    return data
            except Exception as e:
                logger.error(f"Failed to fetch US10Y from FRED: {e}")
                self._api_errors["fred"] += 1
                
                # Return stale cache if available
                if self._us10y_cache:
                    stale = US10YData(
                        value=self._us10y_cache.value,
                        date=self._us10y_cache.date,
                        trend=self._us10y_cache.trend,
                        fetched_at=self._us10y_cache.fetched_at,
                        is_stale=True
                    )
                    return stale
            
            return None
    
    def _fetch_fred_us10y(self) -> Optional[US10YData]:
        """Fetch US10Y data from FRED API."""
        if not self.config.fred_api_key:
            logger.warning("FRED API key not configured")
            return None
        
        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            "series_id": self.config.fred_series_id,
            "api_key": self.config.fred_api_key,
            "file_type": "json",
            "limit": 10,  # Get last 10 observations for trend
            "sort_order": "desc"
        }
        
        self._api_calls["fred"] += 1
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        observations = data.get("observations", [])
        
        if not observations:
            logger.warning("No US10Y observations returned from FRED")
            return None
        
        # Get latest value
        latest = observations[0]
        value = float(latest["value"]) if latest["value"] != "." else None
        
        if value is None:
            # Handle missing data (weekends, holidays)
            for obs in observations[1:]:
                if obs["value"] != ".":
                    value = float(obs["value"])
                    break
        
        if value is None:
            return None
        
        # Calculate trend (compare to 5-day SMA)
        values = [float(o["value"]) for o in observations if o["value"] != "."][:5]
        if len(values) >= 3:
            sma = sum(values) / len(values)
            if value > sma * 1.01:  # 1% above SMA
                trend = "UP"
            elif value < sma * 0.99:  # 1% below SMA
                trend = "DOWN"
            else:
                trend = "NEUTRAL"
        else:
            trend = "NEUTRAL"
        
        return US10YData(
            value=value,
            date=datetime.strptime(latest["date"], "%Y-%m-%d"),
            trend=trend,
            fetched_at=datetime.now()
        )
    
    # =========================================================================
    # UTILITY
    # =========================================================================
    
    def get_stats(self) -> Dict[str, Any]:
        """Get API call statistics."""
        return {
            "api_calls": self._api_calls.copy(),
            "api_errors": self._api_errors.copy(),
            "us10y_cached": self._us10y_cache is not None,
            "us10y_cache_age_hours": self._get_cache_age_hours(self._us10y_cache_time),
        }
    
    def _get_cache_age_hours(self, cache_time: Optional[datetime]) -> Optional[float]:
        if not cache_time:
            return None
        return (datetime.now() - cache_time).total_seconds() / 3600
    
    def clear_cache(self):
        """Clear all cached data (force refresh on next call)."""
        with self._lock:
            self._us10y_cache = None
            self._us10y_cache_time = None
            logger.info("External data cache cleared")
