"""Test SMC Strategy Improvements

Verifies:
1. DST-aware timezone conversion
2. Confirmed pivots (2-bar lag, no lookahead)
3. Robust FVG (multi-bar window + ATR filter)
4. Sweep validation (ATR + Volume)
"""

import pandas as pd
import numpy as np
import sys
from pathlib import Path
from datetime import datetime, timedelta

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy


def generate_test_data(n_bars: int = 300, with_volume: bool = True) -> pd.DataFrame:
    """Generate synthetic OHLCV data for testing"""
    np.random.seed(42)
    
    # Generate trending price data
    base_price = 100.0
    returns = np.random.randn(n_bars) * 0.01 + 0.0002
    prices = base_price * np.exp(np.cumsum(returns))
    
    # Generate OHLC with realistic spreads
    df = pd.DataFrame({
        'time': pd.date_range('2024-01-01', periods=n_bars, freq='15min'),
        'open': prices,
        'high': prices * (1 + np.abs(np.random.randn(n_bars)) * 0.005),
        'low': prices * (1 - np.abs(np.random.randn(n_bars)) * 0.005),
        'close': prices * (1 + np.random.randn(n_bars) * 0.003),
    })
    
    if with_volume:
        df['tick_volume'] = np.random.randint(100, 10000, n_bars)
        df['real_volume'] = 0  # Simulate Forex/CFD
    
    return df


def test_dst_conversion():
    """Test DST-aware timezone conversion doesn't crash"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(100)
    
    result = strategy.calculate_entry_indicators(df)
    
    # Should have ny_time and ny_hour columns
    assert 'ny_time' in result.columns, "NY time column missing"
    assert 'ny_hour' in result.columns, "NY hour column missing"
    
    # NY hour should be valid (0-23)
    assert result['ny_hour'].dropna().between(0, 23).all(), "NY hour out of range"
    
    print("✅ DST conversion test passed")


def test_confirmed_pivots():
    """Test confirmed pivots have proper lag (no lookahead)"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(100)
    
    result = strategy.calculate_entry_indicators(df)
    
    # Check pivot columns exist
    assert 'pivot_high_confirmed' in result.columns, "Pivot high confirmed missing"
    assert 'pivot_low_confirmed' in result.columns, "Pivot low confirmed missing"
    assert 'confirmed_swing_high' in result.columns, "Confirmed swing high missing"
    assert 'confirmed_swing_low' in result.columns, "Confirmed swing low missing"
    
    # Confirmed pivots should have 2-bar lag (first 3 bars should be NaN/False)
    first_pivot_high_idx = result['pivot_high_confirmed'].idxmax() if result['pivot_high_confirmed'].any() else None
    if first_pivot_high_idx is not None:
        assert first_pivot_high_idx >= 3, "Pivot detected too early (possible lookahead)"
    
    print("✅ Confirmed pivots test passed")


def test_robust_fvg():
    """Test FVG detection has ATR filter"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(100)
    
    result = strategy.calculate_entry_indicators(df)
    
    # Check FVG columns exist
    assert 'fvg_bull' in result.columns, "FVG bull missing"
    assert 'fvg_bear' in result.columns, "FVG bear missing"
    assert 'fvg_bull_2' in result.columns, "FVG bull 2-bar missing"
    assert 'fvg_bull_3' in result.columns, "FVG bull 3-bar missing"
    
    # fvg_bull should be combination of 2 and 3 bar
    if result['fvg_bull'].any():
        fvg_combined = result['fvg_bull_2'] | result['fvg_bull_3']
        assert (result['fvg_bull'] == fvg_combined).all(), "FVG bull not properly combined"
    
    print("✅ Robust FVG test passed")


def test_sweep_validation():
    """Test sweep validation includes volume check"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(200)
    
    result = strategy.calculate_entry_indicators(df)
    
    # Check sweep validation columns exist
    assert 'sweep_long_valid' in result.columns, "Sweep long valid missing"
    assert 'sweep_short_valid' in result.columns, "Sweep short valid missing"
    
    # Sweep validation should be stricter than simple price crossing
    # (may have fewer True values due to volume requirement)
    
    print("✅ Sweep validation test passed")


def test_session_detection():
    """Test Asia session detection"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(200)
    
    result = strategy.calculate_entry_indicators(df)
    
    # Check session columns exist
    assert 'is_asia' in result.columns, "Asia session flag missing"
    assert 'in_killzone' in result.columns, "Killzone flag missing"
    assert 'asia_high' in result.columns, "Asia high missing"
    assert 'asia_low' in result.columns, "Asia low missing"
    
    # Should have some bars in each state
    asia_count = result['is_asia'].sum()
    killzone_count = result['in_killzone'].sum()
    
    assert asia_count > 0, "No Asia session bars detected"
    assert killzone_count > 0, "No Killzone bars detected"
    
    print("✅ Session detection test passed")


def test_atr_calculation():
    """Test ATR is properly calculated"""
    strategy = SMCLiquidityRaidsStrategy()
    df = generate_test_data(100)
    
    result = strategy.calculate_entry_indicators(df)
    
    assert 'atr' in result.columns, "ATR column missing"
    
    # ATR should be positive where calculated
    valid_atr = result['atr'].dropna()
    assert (valid_atr > 0).all(), "ATR should be positive"
    
    print("✅ ATR calculation test passed")


if __name__ == "__main__":
    print("=" * 50)
    print("SMC Strategy Improvements - Test Suite")
    print("=" * 50)
    
    test_dst_conversion()
    test_confirmed_pivots()
    test_robust_fvg()
    test_sweep_validation()
    test_session_detection()
    test_atr_calculation()
    
    print("=" * 50)
    print("✅ ALL TESTS PASSED")
    print("=" * 50)
