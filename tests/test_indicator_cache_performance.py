"""Benchmark test for indicator cache performance.

Compares:
1. Full indicator calculation from scratch
2. Incremental update with cache

Expected result: Incremental should be 10-50x faster for typical scenarios.
"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import time
import logging
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def generate_test_data(num_bars: int = 5000) -> pd.DataFrame:
    """Generate synthetic OHLCV data for testing."""
    base_price = 1.1000
    dates = pd.date_range(start='2024-01-01', periods=num_bars, freq='15min')
    
    # Random walk for prices
    returns = np.random.randn(num_bars) * 0.001
    prices = base_price * (1 + np.cumsum(returns))
    
    df = pd.DataFrame({
        'time': dates,
        'open': prices * (1 + np.random.randn(num_bars) * 0.0001),
        'high': prices * (1 + np.abs(np.random.randn(num_bars)) * 0.002),
        'low': prices * (1 - np.abs(np.random.randn(num_bars)) * 0.002),
        'close': prices,
        'tick_volume': np.random.randint(100, 10000, num_bars),
        'real_volume': np.random.randint(1000, 100000, num_bars),
        'spread': np.random.randint(1, 10, num_bars)
    })
    
    return df


def simulate_indicator_calculation(df: pd.DataFrame) -> pd.DataFrame:
    """Simulate typical indicator calculations (EMA, RSI, ATR, etc.)."""
    df = df.copy()
    
    # EMA 50
    df['ema_50'] = df['close'].ewm(span=50, adjust=False).mean()
    
    # RSI 14
    delta = df['close'].diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1/14, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.inf)
    df['rsi'] = 100 - (100 / (1 + rs))
    
    # ATR 14
    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift()).abs()
    low_close = (df['low'] - df['close'].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df['atr'] = true_range.rolling(window=14, min_periods=14).mean()
    
    # Swing High/Low (50 bar)
    df['swing_high'] = df['high'].rolling(window=50, min_periods=50).max()
    df['swing_low'] = df['low'].rolling(window=50, min_periods=50).min()
    
    # OBV
    df['obv'] = (np.sign(df['close'].diff()) * df['tick_volume']).fillna(0).cumsum()
    
    return df


def run_benchmark():
    """Run benchmark comparing full vs incremental calculation."""
    from services.indicator_cache_service import IndicatorCacheService
    import tempfile
    from pathlib import Path
    
    print("=" * 60)
    print("INDICATOR CACHE PERFORMANCE BENCHMARK")
    print("=" * 60)
    
    # Use temp directory for test cache
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = IndicatorCacheService(cache_dir=Path(tmpdir))
        
        # Generate test data
        print("\n1. Generating 5000 bars of test data...")
        df_full = generate_test_data(5000)
        
        # Test 1: Full calculation (baseline)
        print("\n2. FULL CALCULATION (baseline):")
        start = time.time()
        df_calculated = simulate_indicator_calculation(df_full)
        full_time = time.time() - start
        print(f"   Time: {full_time*1000:.1f} ms")
        
        # Save to cache
        cache_key = "test_benchmark"
        cache.save_indicators(cache_key, df_calculated)
        
        # Test 2: Add 10 new bars and do incremental update
        print("\n3. INCREMENTAL UPDATE (+10 bars):")
        
        # Generate 10 new bars
        new_bars = generate_test_data(10)
        new_bars['time'] = pd.date_range(
            start=df_full['time'].iloc[-1] + timedelta(minutes=15),
            periods=10, freq='15min'
        )
        df_with_new = pd.concat([df_full, new_bars], ignore_index=True)
        
        start = time.time()
        df_incremental = cache.update_incremental(
            cache_key, df_with_new, 
            simulate_indicator_calculation
        )
        incremental_time = time.time() - start
        print(f"   Time: {incremental_time*1000:.1f} ms")
        
        # Test 3: Cached read (no new data)
        print("\n4. CACHE READ (no new data):")
        start = time.time()
        df_cached = cache.update_incremental(
            cache_key, df_with_new,
            simulate_indicator_calculation
        )
        cached_time = time.time() - start
        print(f"   Time: {cached_time*1000:.1f} ms")
        
        # Test 4: Full recalc for comparison
        print("\n5. FULL RECALC (same data, for comparison):")
        start = time.time()
        df_recalc = simulate_indicator_calculation(df_with_new)
        recalc_time = time.time() - start
        print(f"   Time: {recalc_time*1000:.1f} ms")
        
        # Summary
        print("\n" + "=" * 60)
        print("RESULTS SUMMARY")
        print("=" * 60)
        print(f"Full calculation:     {full_time*1000:>8.1f} ms")
        print(f"Incremental update:   {incremental_time*1000:>8.1f} ms  ({full_time/incremental_time:.1f}x faster)")
        print(f"Cache read (no new):  {cached_time*1000:>8.1f} ms  ({full_time/cached_time:.1f}x faster)")
        print(f"Full recalc:          {recalc_time*1000:>8.1f} ms")
        
        # Cache stats
        print("\n" + "-" * 60)
        stats = cache.get_cache_stats()
        print(f"Cache Stats:")
        print(f"  Memory entries: {stats['memory_entries']}")
        print(f"  Disk entries:   {stats['disk_entries']}")
        print(f"  Disk size:      {stats['disk_size_kb']:.1f} KB")
        
        # Verify data integrity
        print("\n" + "-" * 60)
        print("Data Integrity Check:")
        print(f"  Rows match: {len(df_incremental) == len(df_with_new)}")
        print(f"  Columns: {list(df_incremental.columns)}")


if __name__ == "__main__":
    run_benchmark()
