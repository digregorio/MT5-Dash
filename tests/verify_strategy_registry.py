"""Quick verification script for Strategy Registry refactoring"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

from datetime import datetime, timedelta
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def test_registry_import():
    """Test that the registry imports correctly"""
    from services.backtest.strategy_registry import (
        get_strategy_config, 
        is_registered_strategy,
        STRATEGY_REGISTRY
    )
    
    print("\n=== Registry Import Test ===")
    print(f"Registered strategies: {list(STRATEGY_REGISTRY.keys())}")
    
    # Test with IVRStrategy
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    ivr = IVRStrategy()
    config = get_strategy_config(ivr)
    
    print(f"\nIVRStrategy config:")
    print(f"  - Type: {config.strategy_type}")
    print(f"  - Context TF: {config.context_timeframe}")
    print(f"  - Entry DF name: {config.entry_df_name}")
    print(f"  - Context DF name: {config.context_df_name}")
    
    assert config is not None, "IVRStrategy should be registered"
    assert config.strategy_type == 'mtf', "Should be MTF type"
    print("✓ IVRStrategy config OK")
    
    # Test with IVRScalpStrategy
    from services.smart_money_automation.strategy_ivr_scalp import IVRScalpStrategy
    scalp = IVRScalpStrategy()
    config2 = get_strategy_config(scalp)
    
    print(f"\nIVRScalpStrategy config:")
    print(f"  - Type: {config2.strategy_type}")
    print(f"  - Context TF: {config2.context_timeframe}")
    print(f"  - Entry DF name: {config2.entry_df_name}")
    print(f"  - Context DF name: {config2.context_df_name}")
    
    assert config2 is not None, "IVRScalpStrategy should be registered"
    assert config2.entry_df_name == 'df_m1', "Entry should be M1"
    print("✓ IVRScalpStrategy config OK")
    
    # Test unregistered strategy
    class UnknownStrategy:
        pass
    
    unknown = UnknownStrategy()
    config3 = get_strategy_config(unknown)
    assert config3 is None, "Unknown strategy should return None"
    print("✓ Unknown strategy returns None (OK)")
    
    return True


def test_engine_with_fake_data():
    """Test engine runs with FAKE_DATA"""
    from services.backtest.engine import BacktestEngine
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    import MetaTrader5 as mt5
    
    print("\n=== Engine Test with FAKE_DATA ===")
    
    # Create minimal mocks
    class MockAssetService:
        pass
    
    class MockSmartMoneyService:
        pass
    
    engine = BacktestEngine(MockSmartMoneyService(), MockAssetService())
    strategy = IVRStrategy(warmup_bars=100)  # Reduced for test
    
    start = datetime.now() - timedelta(days=7)
    end = datetime.now()
    
    print(f"Running backtest: FAKE_DATA, M15, {start.date()} to {end.date()}")
    
    result = engine.run(
        symbol="FAKE_DATA",
        timeframe=mt5.TIMEFRAME_M15,
        start_date=start,
        end_date=end,
        strategy=strategy,
        volume=0.01
    )
    
    print(f"\nResult:")
    print(f"  - Total trades: {result.total_trades}")
    print(f"  - Win rate: {result.win_rate:.1f}%")
    print(f"  - Total profit: ${result.total_profit:.2f}")
    
    print("✓ Engine ran without errors")
    return True


if __name__ == "__main__":
    print("=" * 50)
    print("STRATEGY REGISTRY VERIFICATION")
    print("=" * 50)
    
    try:
        test_registry_import()
        test_engine_with_fake_data()
        print("\n" + "=" * 50)
        print("ALL TESTS PASSED ✓")
        print("=" * 50)
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
