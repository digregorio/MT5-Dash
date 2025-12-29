"""Verify Confirmed Close Mechanism

This test verifies that:
1. VolatilityBreakoutStrategy has requires_confirmed_close=True
2. MeanReversionStrategy has requires_confirmed_close=False (or unset)
3. The scanner logic correctly selects idx=-2 for breakout and idx=-1 for mean reversion
"""
import sys
sys.path.insert(0, '.')

from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy, VOLATILITY_BREAKOUT_CONFIG
from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy, MEAN_REVERSION_CONFIG

def test_confirmed_close_flags():
    print("=== Testing requires_confirmed_close Flags ===\n")
    
    # Test 1: Volatility Breakout should require confirmed close
    vb_strategy = VolatilityBreakoutStrategy()
    vb_flag = getattr(vb_strategy.config, 'requires_confirmed_close', False)
    print(f"[Volatility Breakout] requires_confirmed_close = {vb_flag}")
    assert vb_flag == True, "FAIL: VolatilityBreakout should have requires_confirmed_close=True"
    print("  [OK] PASSED\n")
    
    # Test 2: Mean Reversion should NOT require confirmed close  
    mr_strategy = MeanReversionStrategy()
    mr_flag = getattr(mr_strategy.config, 'requires_confirmed_close', False)
    print(f"[Mean Reversion] requires_confirmed_close = {mr_flag}")
    assert mr_flag == False, "FAIL: MeanReversion should have requires_confirmed_close=False"
    print("  [OK] PASSED\n")
    
    # Test 3: Simulate scanner logic
    print("=== Testing Scanner Index Selection ===\n")
    
    for strategy in [vb_strategy, mr_strategy]:
        requires_confirmed = getattr(
            getattr(strategy, 'config', None), 
            'requires_confirmed_close', 
            False
        )
        signal_idx = -2 if requires_confirmed else -1
        
        strategy_name = strategy.config.name
        print(f"[{strategy_name}]")
        print(f"  requires_confirmed_close = {requires_confirmed}")
        print(f"  signal_idx = {signal_idx}")
        
        if "Volatility" in strategy_name:
            assert signal_idx == -2, f"FAIL: {strategy_name} should use idx=-2"
            print("  [OK] Correctly uses idx=-2 (closed bar)\n")
        else:
            assert signal_idx == -1, f"FAIL: {strategy_name} should use idx=-1"
            print("  [OK] Correctly uses idx=-1 (live bar)\n")
    
    print("=" * 50)
    print("ALL TESTS PASSED")
    print("=" * 50)

if __name__ == "__main__":
    test_confirmed_close_flags()
