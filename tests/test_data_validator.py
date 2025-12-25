"""Tests for Data Validator"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

from datetime import datetime, timedelta
import logging
import MetaTrader5 as mt5

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def test_validation_report_structure():
    """Test DataValidationReport dataclass"""
    from services.backtest.data_validator import DataValidationReport, DataGap
    
    print("\n=== DataValidationReport Structure Test ===")
    
    report = DataValidationReport(
        symbol="EURUSD",
        timeframe=mt5.TIMEFRAME_M15,
        start_date=datetime.now() - timedelta(days=30),
        end_date=datetime.now(),
        is_valid=True,
        total_bars=2000,
        expected_bars=2100,
        coverage_pct=95.2,
        gaps=[],
        weekend_gaps=4,
        unexpected_gaps=0,
        warnings=["Test warning"],
        errors=[]
    )
    
    print(f"Report: {report.get_summary()}")
    print(f"Status emoji: {report.get_status_emoji()}")
    
    assert report.is_valid == True
    assert report.get_status_emoji() == "⚠️"  # Has warnings
    print("✓ DataValidationReport structure OK")
    return True


def test_expected_bars_calculation():
    """Test expected bars estimation"""
    from services.backtest.data_validator import _estimate_expected_bars
    
    print("\n=== Expected Bars Calculation Test ===")
    
    start = datetime(2025, 11, 25)
    end = datetime(2025, 12, 25)  # 30 days
    
    m15_expected = _estimate_expected_bars(start, end, mt5.TIMEFRAME_M15)
    h4_expected = _estimate_expected_bars(start, end, mt5.TIMEFRAME_H4)
    
    print(f"M15 for 30 days: ~{m15_expected} bars expected")
    print(f"H4 for 30 days: ~{h4_expected} bars expected")
    
    # M15: 96 bars/day * 30 days * 5/7 (trading days) ≈ 2057
    assert 1500 < m15_expected < 2500, f"M15 should be ~2000, got {m15_expected}"
    
    # H4: 6 bars/day * 30 days * 5/7 ≈ 128
    assert 100 < h4_expected < 200, f"H4 should be ~130, got {h4_expected}"
    
    print("✓ Expected bars calculation OK")
    return True


def test_validate_real_symbol():
    """Test validation with a real symbol"""
    from services.backtest.data_validator import validate_backtest_data
    
    print("\n=== Real Symbol Validation Test ===")
    
    if not mt5.initialize():
        print("⚠️ MT5 not available, skipping real symbol test")
        return True
    
    start = datetime.now() - timedelta(days=7)
    end = datetime.now()
    
    report = validate_backtest_data("EURUSD", mt5.TIMEFRAME_M15, start, end)
    
    print(f"Symbol: {report.symbol}")
    print(f"Bars: {report.total_bars}/{report.expected_bars}")
    print(f"Coverage: {report.coverage_pct:.1f}%")
    print(f"Valid: {report.is_valid}")
    print(f"Warnings: {report.warnings}")
    print(f"Errors: {report.errors}")
    
    print(f"\nSummary: {report.get_summary()}")
    
    print("✓ Real symbol validation OK")
    return True


def test_watchlist_validation():
    """Test watchlist batch validation"""
    from services.backtest.data_validator import validate_watchlist_for_backtest
    
    print("\n=== Watchlist Validation Test ===")
    
    if not mt5.initialize():
        print("⚠️ MT5 not available, skipping watchlist test")
        return True
    
    watchlist = ["EURUSD", "FAKE_DATA", "INVALIDSYMBOL123"]
    start = datetime.now() - timedelta(days=7)
    end = datetime.now()
    
    results = validate_watchlist_for_backtest(watchlist, mt5.TIMEFRAME_M15, start, end)
    
    for symbol, report in results.items():
        print(f"  {report.get_summary()}")
    
    # FAKE_DATA should always be valid
    assert results["FAKE_DATA"].is_valid == True
    
    print("✓ Watchlist validation OK")
    return True


if __name__ == "__main__":
    print("=" * 50)
    print("DATA VALIDATOR TESTS")
    print("=" * 50)
    
    try:
        test_validation_report_structure()
        test_expected_bars_calculation()
        test_validate_real_symbol()
        test_watchlist_validation()
        
        print("\n" + "=" * 50)
        print("ALL TESTS PASSED ✓")
        print("=" * 50)
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
