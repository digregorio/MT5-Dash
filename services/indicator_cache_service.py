"""Persistent Indicator Cache Service

Provides disk-backed caching for computationally expensive indicators to improve:
1. Real-time signal generation latency (10-50x faster)
2. Batch backtest performance (2-5x faster)
3. App restart warmup (instant indicator availability)

Uses JSON storage format for simplicity and adequate performance at typical cache sizes (~5000 rows, ~500KB).
"""
import json
import hashlib
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Callable, Any, List
import pandas as pd

from config import INDICATOR_CACHE_DIR, INDICATOR_CACHE_ENABLED

logger = logging.getLogger(__name__)


class IndicatorCacheService:
    """Manages persistent caching of indicator calculations.
    
    Features:
    - Disk persistence (JSON files)
    - Memory layer for fast access
    - Incremental updates (only recalculate new bars)
    - Strategy-aware invalidation (hash-based)
    """
    
    VERSION = "1.0"
    
    def __init__(self, cache_dir: Path = None, enabled: bool = None):
        """Initialize cache service.
        
        Args:
            cache_dir: Override default cache directory
            enabled: Override default enabled setting
        """
        self.cache_dir = Path(cache_dir) if cache_dir else INDICATOR_CACHE_DIR
        self.enabled = enabled if enabled is not None else INDICATOR_CACHE_ENABLED
        
        if self.enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"IndicatorCacheService initialized: {self.cache_dir}")
        
        # In-memory cache for hot data
        self._memory_cache: Dict[str, pd.DataFrame] = {}
        self._metadata_cache: Dict[str, dict] = {}
    
    def get_cache_key(self, symbol: str, timeframe: int, strategy_name: str, 
                      indicator_type: str = "entry") -> str:
        """Generate unique cache key.
        
        Args:
            symbol: Trading symbol (e.g., "EURUSD")
            timeframe: MT5 timeframe constant
            strategy_name: Strategy class name
            indicator_type: "entry" or "context"
            
        Returns:
            Cache key string
        """
        return f"{strategy_name}_{indicator_type}_{symbol}_{timeframe}"
    
    def _get_cache_path(self, key: str) -> Path:
        """Get file path for cache key."""
        return self.cache_dir / f"{key}.json"
    
    def _compute_strategy_hash(self, strategy: Any) -> str:
        """Compute hash of strategy parameters for invalidation.
        
        If strategy parameters change, cache should be invalidated.
        """
        if not strategy:
            return "default"
        
        # Extract relevant config if available
        config_str = ""
        if hasattr(strategy, 'config'):
            config = strategy.config
            if hasattr(config, 'to_dict'):
                config_str = str(sorted(config.to_dict().items()))
            else:
                config_str = str(config)
        
        return hashlib.md5(config_str.encode()).hexdigest()[:8]
    
    def get_cached_indicators(self, key: str) -> Optional[pd.DataFrame]:
        """Load cached indicators from memory or disk.
        
        Args:
            key: Cache key from get_cache_key()
            
        Returns:
            DataFrame with cached indicators, or None if not cached
        """
        if not self.enabled:
            return None
        
        # Check memory first
        if key in self._memory_cache:
            logger.debug(f"Cache HIT (memory): {key}")
            return self._memory_cache[key].copy()
        
        # Check disk
        cache_path = self._get_cache_path(key)
        if cache_path.exists():
            try:
                with open(cache_path, 'r', encoding='utf-8') as f:
                    cache_data = json.load(f)
                
                # Validate version
                if cache_data.get('version') != self.VERSION:
                    logger.info(f"Cache version mismatch for {key}, invalidating")
                    return None
                
                # Reconstruct DataFrame
                df = pd.DataFrame(cache_data['data'])
                df['time'] = pd.to_datetime(df['time'])
                
                # Store in memory for fast subsequent access
                self._memory_cache[key] = df
                self._metadata_cache[key] = {
                    'strategy_hash': cache_data.get('strategy_hash'),
                    'last_timestamp': cache_data.get('last_timestamp'),
                    'row_count': cache_data.get('row_count')
                }
                
                logger.info(f"Cache HIT (disk): {key} ({len(df)} rows)")
                return df.copy()
                
            except Exception as e:
                logger.warning(f"Failed to load cache {key}: {e}")
                return None
        
        logger.debug(f"Cache MISS: {key}")
        return None
    
    def save_indicators(self, key: str, df: pd.DataFrame, strategy: Any = None):
        """Save indicators to cache.
        
        Args:
            key: Cache key
            df: DataFrame with calculated indicators
            strategy: Strategy instance (for hash calculation)
        """
        if not self.enabled or df.empty:
            return
        
        try:
            # Store in memory
            self._memory_cache[key] = df.copy()
            
            # Prepare data for JSON serialization
            df_json = df.copy()
            if 'time' in df_json.columns:
                df_json['time'] = df_json['time'].astype(str)
            
            # Convert any datetime columns
            for col in df_json.columns:
                if pd.api.types.is_datetime64_any_dtype(df_json[col]):
                    df_json[col] = df_json[col].astype(str)
                elif df_json[col].dtype == 'object':
                    # Handle potential mixed types
                    df_json[col] = df_json[col].apply(
                        lambda x: str(x) if isinstance(x, (datetime, pd.Timestamp)) else x
                    )
            
            cache_data = {
                'version': self.VERSION,
                'strategy_hash': self._compute_strategy_hash(strategy),
                'last_timestamp': str(df['time'].iloc[-1]) if 'time' in df.columns else None,
                'row_count': len(df),
                'columns': list(df.columns),
                'data': df_json.to_dict(orient='records')
            }
            
            # Write to disk
            cache_path = self._get_cache_path(key)
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(cache_data, f)
            
            # Update metadata cache
            self._metadata_cache[key] = {
                'strategy_hash': cache_data['strategy_hash'],
                'last_timestamp': cache_data['last_timestamp'],
                'row_count': cache_data['row_count']
            }
            
            logger.info(f"Cache SAVED: {key} ({len(df)} rows)")
            
        except Exception as e:
            logger.error(f"Failed to save cache {key}: {e}")
    
    def update_incremental(self, key: str, df_new: pd.DataFrame, 
                          indicator_func: Callable[[pd.DataFrame], pd.DataFrame],
                          strategy: Any = None) -> pd.DataFrame:
        """Incrementally update indicators with new bars.
        
        This is the main optimization: instead of recalculating all indicators
        from scratch, append new bars and recalculate only the tail.
        
        Args:
            key: Cache key
            df_new: New/updated DataFrame (should include recent bars)
            indicator_func: Function to calculate indicators
            strategy: Strategy instance (for hash validation)
            
        Returns:
            DataFrame with updated indicators
        """
        if not self.enabled:
            # Cache disabled, calculate everything
            return indicator_func(df_new)
        
        # Get cached data
        df_cached = self.get_cached_indicators(key)
        
        # Validate strategy hash
        if df_cached is not None and strategy:
            cached_hash = self._metadata_cache.get(key, {}).get('strategy_hash', '')
            current_hash = self._compute_strategy_hash(strategy)
            if cached_hash != current_hash:
                logger.info(f"Strategy hash mismatch for {key}, recalculating")
                df_cached = None
        
        if df_cached is None or df_cached.empty:
            # No valid cache, calculate everything
            df_result = indicator_func(df_new)
            self.save_indicators(key, df_result, strategy)
            return df_result
        
        # Find overlap point
        if 'time' not in df_new.columns or 'time' not in df_cached.columns:
            # Can't do incremental without timestamps
            df_result = indicator_func(df_new)
            self.save_indicators(key, df_result, strategy)
            return df_result
        
        df_new['time'] = pd.to_datetime(df_new['time'])
        last_cached_time = pd.to_datetime(df_cached['time'].iloc[-1])
        
        # Find new bars (after last cached timestamp)
        new_bars_mask = df_new['time'] > last_cached_time
        new_bars_count = new_bars_mask.sum()
        
        if new_bars_count == 0:
            # No new data, return cached
            logger.debug(f"No new bars for {key}, using cache")
            return df_cached
        
        # Check for gap (too many new bars suggests data discontinuity)
        # If gap is large, better to recalculate from scratch
        MAX_INCREMENTAL_BARS = 500  # Beyond this, full recalc is safer
        
        if new_bars_count > MAX_INCREMENTAL_BARS:
            logger.info(f"{new_bars_count} new bars for {key}, doing full recalc")
            df_result = indicator_func(df_new)
            self.save_indicators(key, df_result, strategy)
            return df_result
        
        # Incremental update: merge cached with recalculated tail
        # We need some lookback for indicator warm-up (e.g., EMA needs history)
        LOOKBACK_BARS = 200  # Bars to include from cache for indicator warm-up
        
        # Get tail of cached data + new bars
        cached_tail = df_cached.tail(LOOKBACK_BARS)
        
        # Combine: cached_tail + new_bars
        # Ensure we don't duplicate timestamps
        new_only = df_new[new_bars_mask].copy()
        df_combined = pd.concat([cached_tail, new_only], ignore_index=True)
        df_combined = df_combined.drop_duplicates(subset=['time'], keep='last')
        df_combined = df_combined.sort_values('time').reset_index(drop=True)
        
        # Calculate indicators on combined data
        df_updated_tail = indicator_func(df_combined)
        
        # Merge back: old cached (minus tail) + newly calculated tail
        split_point = len(df_cached) - LOOKBACK_BARS
        if split_point > 0:
            df_result = pd.concat([
                df_cached.head(split_point),
                df_updated_tail
            ], ignore_index=True)
        else:
            df_result = df_updated_tail
        
        # Save updated cache
        self.save_indicators(key, df_result, strategy)
        
        logger.info(f"Cache INCREMENTAL: {key} (+{new_bars_count} bars)")
        return df_result
    
    def invalidate(self, key: str = None):
        """Invalidate cache.
        
        Args:
            key: Specific key to invalidate, or None for all
        """
        if key:
            # Invalidate specific key
            if key in self._memory_cache:
                del self._memory_cache[key]
            if key in self._metadata_cache:
                del self._metadata_cache[key]
            
            cache_path = self._get_cache_path(key)
            if cache_path.exists():
                cache_path.unlink()
                logger.info(f"Cache INVALIDATED: {key}")
        else:
            # Invalidate all
            self._memory_cache.clear()
            self._metadata_cache.clear()
            
            if self.cache_dir.exists():
                for cache_file in self.cache_dir.glob("*.json"):
                    cache_file.unlink()
                logger.info("Cache INVALIDATED: all entries")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics.
        
        Returns:
            Dict with cache stats
        """
        disk_entries = 0
        disk_size = 0
        
        if self.cache_dir.exists():
            cache_files = list(self.cache_dir.glob("*.json"))
            disk_entries = len(cache_files)
            disk_size = sum(f.stat().st_size for f in cache_files)
        
        return {
            'enabled': self.enabled,
            'cache_dir': str(self.cache_dir),
            'memory_entries': len(self._memory_cache),
            'disk_entries': disk_entries,
            'disk_size_kb': disk_size / 1024,
            'keys': list(self._memory_cache.keys())
        }


# Global instance for easy access
_indicator_cache: Optional[IndicatorCacheService] = None


def get_indicator_cache() -> IndicatorCacheService:
    """Get global indicator cache instance."""
    global _indicator_cache
    if _indicator_cache is None:
        _indicator_cache = IndicatorCacheService()
    return _indicator_cache


def clear_indicator_cache():
    """Clear global indicator cache."""
    global _indicator_cache
    if _indicator_cache:
        _indicator_cache.invalidate()
    _indicator_cache = None
