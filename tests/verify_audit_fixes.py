"""Verify All Strategy Confirmed Close Flags

This test verifies that all strategies identified in the audit report
have requires_confirmed_close=True in their final configuration.
"""
import sys
sys.path.insert(0, '.')

from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
from services.smart_money_automation.strategy_btc_liquidation_raid import BTCLiquidationRaidStrategy
from services.smart_money_automation.strategy_orb_institutional import ORBInstitutionalStrategy
from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_automation.strategy_lmv_protocol import LMVProtocolStrategy
from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy

def test_strategy_flags():
    print("=== Testing Confirmed Close Flags for All Strategies ===\n")
    
    strategies_to_check = [
        ("SMC Liquidity", SMCLiquidityRaidsStrategy(), True),
        ("BTC Liquidation", BTCLiquidationRaidStrategy(), True),
        ("ORB Institutional", ORBInstitutionalStrategy(), True),
        ("IVR Strategy", IVRStrategy(), True),
        ("LMV Protocol", LMVProtocolStrategy(), True),
        ("Volatility Breakout", VolatilityBreakoutStrategy(), True),
        ("Mean Reversion", MeanReversionStrategy(), False), # Should be False
    ]
    
    passed_count = 0
    
    for name, instance, expected_flag in strategies_to_check:
        actual_flag = False
        
        # Strategies typically store config in self.config or self._default_config
        if hasattr(instance, 'config'):
            actual_flag = getattr(instance.config, 'requires_confirmed_close', False)
        elif hasattr(instance, '_default_config'):
             actual_flag = instance._default_config.get('requires_confirmed_close', False)
             
        status_symbol = "[OK]" if actual_flag == expected_flag else "[FAIL]"
        print(f"{status_symbol} {name}")
        print(f"     Expected: {expected_flag} | Actual: {actual_flag}")
        
        if actual_flag == expected_flag:
            passed_count += 1
        else:
            print(f"     !!! FAIL: {name} flag mismatch")
            
        print("-" * 40)
        
    print(f"\nSummary: {passed_count}/{len(strategies_to_check)} Passed")
    
    if passed_count == len(strategies_to_check):
        print("ALL AUDIT FIXES VERIFIED SUCCESSFULLY")
    else:
        print("SOME CHECKS FAILED")
        exit(1)

if __name__ == "__main__":
    test_strategy_flags()
