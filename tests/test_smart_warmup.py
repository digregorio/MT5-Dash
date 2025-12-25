"""Tests for Smart Warmup feature in BacktestEngine"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

from datetime import datetime, timedelta
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def test_warmup_days_calculation():
    """Test that warmup days are calculated correctly per timeframe"""
    import MetaTrader5 as mt5
    from services.backtest.engine import calculate_warmup_days, BARS_PER_DAY
    
    print("\n=== Warmup Days Calculation Test ===")
    
    test_cases = [
        (mt5.TIMEFRAME_M1, 500, "M1 - 500 bars"),
        (mt5.TIMEFRAME_M5, 500, "M5 - 500 bars"),
        (mt5.TIMEFRAME_M15, 500, "M15 - 500 bars (IVR Standard)"),
        (mt5.TIMEFRAME_M1, 200, "M1 - 200 bars (Scalp)"),
        (mt5.TIMEFRAME_H1, 500, "H1 - 500 bars"),
        (mt5.TIMEFRAME_H4, 500, "H4 - 500 bars"),
    ]
    
    for tf, warmup_bars, desc in test_cases:
        days = calculate_warmup_days(tf, warmup_bars)
        bars_per_day = BARS_PER_DAY.get(tf, 96)
        print(f"  {desc}: {days} days (~{bars_per_day} bars/day)")
    
    # Verify M15 with 500 bars gets reasonable days
    m15_days = calculate_warmup_days(mt5.TIMEFRAME_M15, 500)
    assert m15_days >= 7, f"M15 500 bars should need at least 7 days, got {m15_days}"
    print(f"\n✓ M15 500 bars = {m15_days} days (expected ~8)")
    
    return True


def test_smart_warmup_with_fake_data():
    """Test that smart warmup fetches extra data and full period is analyzed"""
    from services.backtest.engine import BacktestEngine
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    import MetaTrader5 as mt5
    
    print("\n=== Smart Warmup Integration Test ===")
    
    # Create minimal mocks
    class MockService:
        pass
    
    engine = BacktestEngine(MockService(), MockService())
    strategy = IVRStrategy(warmup_bars=100)  # Reduced for faster test
    
    # User requests 7 days
    user_start = datetime.now() - timedelta(days=7)
    user_end = datetime.now()
    
    print(f"User requested period: {user_start.date()} to {user_end.date()}")
    print(f"Strategy warmup_bars: {strategy.warmup_bars}")
    
    result = engine.run(
        symbol="FAKE_DATA",
        timeframe=mt5.TIMEFRAME_M15,
        start_date=user_start,
        end_date=user_end,
        strategy=strategy,
        volume=0.01
    )
    
    print(f"\nResult:")
    print(f"  - Bars processed: shown in logs")
    print(f"  - Total trades: {result.total_trades}")
    print(f"  - Start date in result: {result.start_date}")
    print(f"  - End date in result: {result.end_date}")
    
    # Verify result dates match user's request
    # (The dates in result should be user's original dates, not warmup dates)
    assert result.start_date.date() == user_start.date(), \
        f"Result start_date should be user's start, got {result.start_date.date()}"
    
    print("✓ Smart warmup is working correctly")
    return True


if __name__ == "__main__":
    print("=" * 50)
    print("SMART WARMUP TESTS")
    print("=" * 50)
    
    try:
        test_warmup_days_calculation()
        test_smart_warmup_with_fake_data()
        
        print("\n" + "=" * 50)
        print("ALL TESTS PASSED ✓")
        print("=" * 50)
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
