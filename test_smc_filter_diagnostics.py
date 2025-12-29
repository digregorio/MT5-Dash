"""SMC Filter Diagnostic Script

Run this to test Mean Reversion signals against SMC Meta-Filter.
"""

from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy
import pandas as pd
import numpy as np


def test_falling_knife_scenario():
    """Simulate a falling knife where MR would trigger but SMC should block."""
    print("=" * 60)
    print("TEST: Falling Knife Scenario")
    print("=" * 60)
    
    np.random.seed(42)
    n = 150
    base_price = 4500
    
    # Base ranging market
    df = pd.DataFrame({
        'time': pd.date_range('2025-01-01', periods=n, freq='15min'),
        'open': base_price + np.random.randn(n) * 5,
        'high': base_price + np.random.randn(n) * 5 + 3,
        'low': base_price + np.random.randn(n) * 5 - 3,
        'close': base_price + np.random.randn(n) * 5,
    })
    
    # Last 5 bars: sudden drop (falling knife - all red candles)
    for i in range(-5, 0):
        drop = (5 - abs(i)) * 10
        df.iloc[i, df.columns.get_loc('open')] = base_price - drop + 5
        df.iloc[i, df.columns.get_loc('high')] = base_price - drop + 8
        df.iloc[i, df.columns.get_loc('low')] = base_price - drop - 5
        df.iloc[i, df.columns.get_loc('close')] = base_price - drop - 3
    
    # Test with SMC filter
    s = MeanReversionStrategy(use_smc_filter=True)
    df_prepared, _ = s.prepare_data(df)
    diag = s.diagnose_entry(df_prepared, -1)
    
    print(f"\nResult: {'SIGNAL' if diag.success else 'BLOCKED'}")
    print(f"Stage: {diag.stage}")
    print(f"Message: {diag.message}")
    print("\n--- Context Values ---")
    print(f"Close: {diag.details.get('close')}")
    print(f"ADX: {diag.details.get('adx')}")
    print(f"RSI(2): {diag.details.get('rsi_2')}")
    print(f"BB Lower: {diag.details.get('bb_lower')}")
    print("\n--- SMC Filter Status ---")
    print(f"Enabled: {diag.details.get('smc_filter_enabled')}")
    print(f"Structure Trend: {diag.details.get('smc_structure_trend')} (1=Bull, -1=Bear)")
    print(f"Consecutive Reds: {diag.details.get('smc_consecutive_reds')}")
    print(f"Volatility Spike: {diag.details.get('smc_volatility_spike')}")


def test_healthy_reversion_scenario():
    """Simulate a healthy mean reversion where SMC should allow."""
    print("\n" + "=" * 60)
    print("TEST: Healthy Reversion Scenario")
    print("=" * 60)
    
    np.random.seed(123)
    n = 150
    base_price = 1.17500
    
    # Ranging market with small oscillations
    df = pd.DataFrame({
        'time': pd.date_range('2025-01-01', periods=n, freq='15min'),
        'open': base_price + np.random.randn(n) * 0.001,
        'high': base_price + np.random.randn(n) * 0.001 + 0.0005,
        'low': base_price + np.random.randn(n) * 0.001 - 0.0005,
        'close': base_price + np.random.randn(n) * 0.001,
    })
    
    # Last bar: single dip (not a cascade)
    df.iloc[-1, df.columns.get_loc('close')] = base_price - 0.005
    df.iloc[-1, df.columns.get_loc('low')] = base_price - 0.006
    
    # Previous bar was green (no cascade)
    df.iloc[-2, df.columns.get_loc('open')] = base_price - 0.001
    df.iloc[-2, df.columns.get_loc('close')] = base_price + 0.001
    
    # Test with SMC filter
    s = MeanReversionStrategy(use_smc_filter=True)
    df_prepared, _ = s.prepare_data(df)
    diag = s.diagnose_entry(df_prepared, -1)
    
    print(f"\nResult: {'SIGNAL' if diag.success else 'BLOCKED'}")
    print(f"Stage: {diag.stage}")
    print(f"Message: {diag.message}")
    print("\n--- SMC Filter Status ---")
    print(f"Consecutive Reds: {diag.details.get('smc_consecutive_reds')}")
    print(f"Structure Trend: {diag.details.get('smc_structure_trend')}")


if __name__ == "__main__":
    test_falling_knife_scenario()
    test_healthy_reversion_scenario()
    print("\n" + "=" * 60)
    print("DIAGNOSTICS COMPLETE")
    print("=" * 60)
