"""Tests for Hybrid TP Calculation Logic

Tests the get_optimal_take_profit() function with various scenarios:
1. SMC fractal found and within R:R limits → uses SMC_Liquidity
2. SMC too far (R:R > max) → uses Pivot or ATR
3. Pivot found and valid → uses Pivot_Bank
4. No SMC/Pivot → falls back to ATR_Volatility
5. Different asset classes get different max_rr limits
"""
import sys
sys.path.insert(0, '.')

import pandas as pd
import numpy as np


def create_mock_df_with_fractals(base_price, action, lookback=50):
    """Create a mock DataFrame with fractal patterns.
    
    For BUY: Creates a clear fractal high above entry
    For SELL: Creates a clear fractal low below entry
    """
    n = lookback + 10
    
    # Base prices around entry
    closes = [base_price] * n
    
    if action == "BUY":
        # Create a fractal high at bar -10
        # Fractal: center > 2 left AND center > 2 right
        highs = [base_price + 5] * n  # Base highs
        highs[-10] = base_price + 20  # Fractal high (clear swing)
        highs[-11] = base_price + 15  # Left bar 1
        highs[-12] = base_price + 10  # Left bar 2
        highs[-9] = base_price + 15   # Right bar 1
        highs[-8] = base_price + 10   # Right bar 2
        lows = [base_price - 5] * n
    else:
        # Create a fractal low at bar -10
        highs = [base_price + 5] * n
        lows = [base_price - 5] * n
        lows[-10] = base_price - 20  # Fractal low (clear swing)
        lows[-11] = base_price - 15  # Left bar 1
        lows[-12] = base_price - 10  # Left bar 2
        lows[-9] = base_price - 15   # Right bar 1
        lows[-8] = base_price - 10   # Right bar 2
    
    df = pd.DataFrame({
        'open': closes,
        'high': highs,
        'low': lows,
        'close': closes
    })
    return df


def create_mock_pivots(pivot_price, range_d):
    """Create mock daily pivot points."""
    return {
        'pivot': pivot_price,
        'r1': pivot_price + range_d * 0.382,
        'r2': pivot_price + range_d * 0.618,
        'r3': pivot_price + range_d * 1.0,
        's1': pivot_price - range_d * 0.382,
        's2': pivot_price - range_d * 0.618,
        's3': pivot_price - range_d * 1.0
    }


class TestMaxRRConfig:
    """Test max_rr configuration per asset class."""
    
    def test_max_rr_exists_for_all_assets(self):
        from services.smart_money_automation.sl_config import SL_TP_CONFIG
        
        for asset_type, config in SL_TP_CONFIG.items():
            assert 'max_rr' in config, f"max_rr missing for {asset_type}"
            assert 3.0 <= config['max_rr'] <= 10.0, f"max_rr out of range for {asset_type}"
        
        print("✓ max_rr exists for all asset classes")
    
    def test_crypto_has_highest_max_rr(self):
        from services.smart_money_automation.sl_config import SL_TP_CONFIG
        
        crypto_rr = SL_TP_CONFIG['Crypto']['max_rr']
        forex_rr = SL_TP_CONFIG['Forex']['max_rr']
        
        assert crypto_rr > forex_rr, f"Crypto max_rr ({crypto_rr}) should be > Forex ({forex_rr})"
        print(f"✓ Crypto max_rr ({crypto_rr}) > Forex ({forex_rr})")


class TestFractalDetection:
    """Test the fractal liquidity target finder."""
    
    def setup_method(self):
        class MockSmartMoneyService:
            pass
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_buy_finds_fractal_high_above_entry(self):
        """For BUY, should find the fractal high above entry."""
        entry_price = 2620.0
        df = create_mock_df_with_fractals(entry_price, "BUY")
        
        target = self.risk_calc._find_liquidity_target_fractal(
            df=df,
            action="BUY",
            entry_price=entry_price
        )
        
        assert target is not None, "Should find a fractal high"
        assert target > entry_price, f"Target {target} should be above entry {entry_price}"
        print(f"✓ BUY fractal found: {target} (entry: {entry_price})")
    
    def test_sell_finds_fractal_low_below_entry(self):
        """For SELL, should find the fractal low below entry."""
        entry_price = 2620.0
        df = create_mock_df_with_fractals(entry_price, "SELL")
        
        target = self.risk_calc._find_liquidity_target_fractal(
            df=df,
            action="SELL",
            entry_price=entry_price
        )
        
        assert target is not None, "Should find a fractal low"
        assert target < entry_price, f"Target {target} should be below entry {entry_price}"
        print(f"✓ SELL fractal found: {target} (entry: {entry_price})")
    
    def test_no_fractal_returns_none(self):
        """If no valid fractal exists, return None."""
        # Create flat data - no fractals
        df = pd.DataFrame({
            'open': [100] * 60,
            'high': [105] * 60,  # All same
            'low': [95] * 60,    # All same
            'close': [100] * 60
        })
        
        target = self.risk_calc._find_liquidity_target_fractal(
            df=df,
            action="BUY",
            entry_price=100.0
        )
        
        assert target is None, "Should return None for flat data"
        print("✓ No fractal returns None correctly")


class TestPivotTargets:
    """Test pivot point target selection."""
    
    def setup_method(self):
        class MockSmartMoneyService:
            pass
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_buy_selects_r1_as_first_target(self):
        """For BUY, should select R1 if it's above entry."""
        entry_price = 2620.0
        pivots = create_mock_pivots(2625.0, 50.0)  # Pivot above entry
        
        target = self.risk_calc._find_pivot_target(
            pivots=pivots,
            action="BUY",
            entry_price=entry_price
        )
        
        expected_r1 = 2625.0 + 50.0 * 0.382  # ~2644.1
        assert target is not None, "Should find a pivot target"
        assert target == expected_r1, f"Expected R1 {expected_r1}, got {target}"
        print(f"✓ BUY pivot target: R1 = {target:.2f}")
    
    def test_sell_selects_s1_as_first_target(self):
        """For SELL, should select S1 if it's below entry."""
        entry_price = 2620.0
        pivots = create_mock_pivots(2625.0, 50.0)
        
        target = self.risk_calc._find_pivot_target(
            pivots=pivots,
            action="SELL",
            entry_price=entry_price
        )
        
        expected_s1 = 2625.0 - 50.0 * 0.382  # ~2605.9
        assert target is not None, "Should find a pivot target"
        assert target == expected_s1, f"Expected S1 {expected_s1}, got {target}"
        print(f"✓ SELL pivot target: S1 = {target:.2f}")
    
    def test_none_pivots_returns_none(self):
        """If pivots is None, return None."""
        target = self.risk_calc._find_pivot_target(
            pivots=None,
            action="BUY",
            entry_price=100.0
        )
        
        assert target is None, "Should return None for None pivots"
        print("✓ None pivots returns None correctly")


class TestHybridTP:
    """Test the full get_optimal_take_profit() hybrid logic."""
    
    def setup_method(self):
        class MockSmartMoneyService:
            pass
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_smc_used_when_rr_valid(self):
        """SMC should be used when R:R is between 1.5 and max_rr."""
        entry_price = 2620.0
        sl_price = 2610.0  # $10 risk
        atr = 8.0
        
        # Create fractal at 2640 → R:R = 2.0 (valid for GOLD max_rr=5.0)
        df = create_mock_df_with_fractals(entry_price, "BUY")
        
        tp, method, rr = self.risk_calc.get_optimal_take_profit(
            symbol="XAUUSD",
            action="BUY",
            entry_price=entry_price,
            sl_price=sl_price,
            df=df,
            atr=atr,
            pivots=None
        )
        
        assert method == "SMC_Liquidity", f"Expected SMC_Liquidity, got {method}"
        assert tp > entry_price, f"TP {tp} should be above entry"
        assert 1.5 <= rr <= 5.0, f"R:R {rr} should be between 1.5 and 5.0"
        print(f"✓ SMC used: TP=${tp:.2f}, R:R=1:{rr:.2f} ({method})")
    
    def test_atr_fallback_when_no_smc(self):
        """ATR should be used when no SMC fractal found."""
        entry_price = 2620.0
        sl_price = 2610.0
        atr = 8.0
        
        # Flat data - no fractals
        df = pd.DataFrame({
            'open': [entry_price] * 60,
            'high': [entry_price + 5] * 60,
            'low': [entry_price - 5] * 60,
            'close': [entry_price] * 60
        })
        
        tp, method, rr = self.risk_calc.get_optimal_take_profit(
            symbol="XAUUSD",
            action="BUY",
            entry_price=entry_price,
            sl_price=sl_price,
            df=df,
            atr=atr,
            pivots=None
        )
        
        assert method == "ATR_Volatility", f"Expected ATR_Volatility, got {method}"
        # GOLD tp_atr_mult = 4.0, so TP = 2620 + 8*4 = 2652
        expected_tp = entry_price + atr * 4.0
        assert abs(tp - expected_tp) < 0.1, f"Expected TP ~{expected_tp}, got {tp}"
        print(f"✓ ATR fallback: TP=${tp:.2f}, R:R=1:{rr:.2f} ({method})")
    
    def test_pivot_used_when_smc_unavailable(self):
        """Pivot should be used when SMC not available but pivot is valid."""
        entry_price = 2620.0
        sl_price = 2610.0  # $10 risk
        atr = 8.0
        
        # Flat data - no fractals
        df = pd.DataFrame({
            'open': [entry_price] * 60,
            'high': [entry_price + 5] * 60,
            'low': [entry_price - 5] * 60,
            'close': [entry_price] * 60
        })
        
        # Pivot R1 at 2640 → R:R = 2.0 (valid)
        pivots = create_mock_pivots(2615.0, 65.0)  # R1 ≈ 2640
        
        tp, method, rr = self.risk_calc.get_optimal_take_profit(
            symbol="XAUUSD",
            action="BUY",
            entry_price=entry_price,
            sl_price=sl_price,
            df=df,
            atr=atr,
            pivots=pivots
        )
        
        assert method == "Pivot_Bank", f"Expected Pivot_Bank, got {method}"
        print(f"✓ Pivot used: TP=${tp:.2f}, R:R=1:{rr:.2f} ({method})")
    
    def test_sell_works_correctly(self):
        """SELL should find targets below entry."""
        entry_price = 2620.0
        sl_price = 2630.0  # $10 risk (SL above for SELL)
        atr = 8.0
        
        df = create_mock_df_with_fractals(entry_price, "SELL")
        
        tp, method, rr = self.risk_calc.get_optimal_take_profit(
            symbol="XAUUSD",
            action="SELL",
            entry_price=entry_price,
            sl_price=sl_price,
            df=df,
            atr=atr,
            pivots=None
        )
        
        assert tp < entry_price, f"SELL TP {tp} should be below entry {entry_price}"
        print(f"✓ SELL works: TP=${tp:.2f}, R:R=1:{rr:.2f} ({method})")
    
    def test_rr_reported_correctly(self):
        """Actual R:R should be calculated and returned."""
        entry_price = 2620.0
        sl_price = 2610.0  # $10 risk
        atr = 8.0
        
        df = pd.DataFrame({
            'open': [entry_price] * 60,
            'high': [entry_price + 5] * 60,
            'low': [entry_price - 5] * 60,
            'close': [entry_price] * 60
        })
        
        tp, method, rr = self.risk_calc.get_optimal_take_profit(
            symbol="XAUUSD",
            action="BUY",
            entry_price=entry_price,
            sl_price=sl_price,
            df=df,
            atr=atr,
            pivots=None
        )
        
        # Verify R:R calculation
        risk = abs(entry_price - sl_price)  # $10
        reward = abs(tp - entry_price)
        expected_rr = reward / risk
        
        assert abs(rr - expected_rr) < 0.1, f"R:R mismatch: got {rr}, expected {expected_rr:.2f}"
        print(f"✓ R:R correctly reported: 1:{rr:.2f}")


class TestSlippageBuffer:
    """Test the slippage buffer estimation."""
    
    def setup_method(self):
        class MockSmartMoneyService:
            pass
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_buy_slippage_increases_entry(self):
        """BUY should fill higher (slippage adds to entry)."""
        entry = 2620.0
        atr = 8.0  # 5% of 8 = 0.4
        
        adjusted = self.risk_calc.estimate_entry_slippage(entry, atr, "BUY")
        
        assert adjusted > entry, f"BUY adjusted {adjusted} should be > entry {entry}"
        expected = entry + (atr * 0.05)  # 2620.4
        assert abs(adjusted - expected) < 0.01, f"Expected {expected}, got {adjusted}"
        print(f"✓ BUY slippage: {entry} → {adjusted} (+{adjusted - entry:.2f})")
    
    def test_sell_slippage_decreases_entry(self):
        """SELL should fill lower (slippage subtracts from entry)."""
        entry = 2620.0
        atr = 8.0
        
        adjusted = self.risk_calc.estimate_entry_slippage(entry, atr, "SELL")
        
        assert adjusted < entry, f"SELL adjusted {adjusted} should be < entry {entry}"
        expected = entry - (atr * 0.05)  # 2619.6
        assert abs(adjusted - expected) < 0.01, f"Expected {expected}, got {adjusted}"
        print(f"✓ SELL slippage: {entry} → {adjusted} ({adjusted - entry:.2f})")
    
    def test_slippage_proportional_to_atr(self):
        """Slippage should scale with ATR."""
        entry = 100.0
        
        atr_low = 1.0
        atr_high = 10.0
        
        slip_low = abs(self.risk_calc.estimate_entry_slippage(entry, atr_low, "BUY") - entry)
        slip_high = abs(self.risk_calc.estimate_entry_slippage(entry, atr_high, "BUY") - entry)
        
        assert slip_high > slip_low, f"Higher ATR should mean more slippage"
        assert abs(slip_high / slip_low - 10) < 0.1, "Slippage should be 10x for 10x ATR"
        print(f"✓ Slippage scales with ATR: low={slip_low:.3f}, high={slip_high:.3f}")


class TestUnifiedCalculator:
    """Test the calculate_optimal_sl_tp unified method."""
    
    def setup_method(self):
        class MockSmartMoneyService:
            pass
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_returns_all_fields(self):
        """Should return complete dict with all SL/TP data."""
        df = pd.DataFrame({
            'open': [2620] * 60,
            'high': [2625] * 60,
            'low': [2615] * 60,
            'close': [2620] * 60
        })
        
        result = self.risk_calc.calculate_optimal_sl_tp(
            symbol="XAUUSD",
            action="BUY",
            close_price=2620.0,
            df=df,
            atr=8.0,
            include_pivots=False,  # Skip MT5 call for test
            apply_slippage=True
        )
        
        required_keys = ['entry_price', 'stop_loss', 'take_profit', 
                        'sl_method', 'tp_method', 'rr_ratio', 'slippage_applied']
        
        for key in required_keys:
            assert key in result, f"Missing key: {key}"
        
        print(f"✓ All fields present: {list(result.keys())}")
    
    def test_slippage_applied_to_entry(self):
        """Entry price should be adjusted when slippage enabled."""
        df = pd.DataFrame({
            'open': [2620] * 60,
            'high': [2625] * 60,
            'low': [2615] * 60,
            'close': [2620] * 60
        })
        
        result = self.risk_calc.calculate_optimal_sl_tp(
            symbol="XAUUSD",
            action="BUY",
            close_price=2620.0,
            df=df,
            atr=8.0,
            include_pivots=False,
            apply_slippage=True
        )
        
        assert result['entry_price'] > 2620.0, "BUY entry should include slippage"
        assert result['slippage_applied'] > 0, "Slippage amount should be recorded"
        print(f"✓ Entry adjusted: 2620 → {result['entry_price']}, slippage={result['slippage_applied']}")
    
    def test_no_slippage_when_disabled(self):
        """Entry should equal close when slippage disabled."""
        df = pd.DataFrame({
            'open': [2620] * 60,
            'high': [2625] * 60,
            'low': [2615] * 60,
            'close': [2620] * 60
        })
        
        result = self.risk_calc.calculate_optimal_sl_tp(
            symbol="XAUUSD",
            action="BUY",
            close_price=2620.0,
            df=df,
            atr=8.0,
            include_pivots=False,
            apply_slippage=False
        )
        
        assert result['entry_price'] == 2620.0, f"Entry should be 2620, got {result['entry_price']}"
        assert result['slippage_applied'] == 0, "Slippage should be 0"
        print(f"✓ No slippage: entry={result['entry_price']}, slippage={result['slippage_applied']}")
    
    def test_sl_below_entry_for_buy(self):
        """For BUY, SL should be below entry."""
        df = pd.DataFrame({
            'open': [2620] * 60,
            'high': [2625] * 60,
            'low': [2615] * 60,
            'close': [2620] * 60
        })
        
        result = self.risk_calc.calculate_optimal_sl_tp(
            symbol="XAUUSD",
            action="BUY",
            close_price=2620.0,
            df=df,
            atr=8.0,
            include_pivots=False,
            apply_slippage=False
        )
        
        assert result['stop_loss'] < result['entry_price'], \
            f"SL {result['stop_loss']} should be < entry {result['entry_price']}"
        print(f"✓ BUY SL below entry: SL={result['stop_loss']}, entry={result['entry_price']}")
    
    def test_tp_above_entry_for_buy(self):
        """For BUY, TP should be above entry."""
        df = pd.DataFrame({
            'open': [2620] * 60,
            'high': [2625] * 60,
            'low': [2615] * 60,
            'close': [2620] * 60
        })
        
        result = self.risk_calc.calculate_optimal_sl_tp(
            symbol="XAUUSD",
            action="BUY",
            close_price=2620.0,
            df=df,
            atr=8.0,
            include_pivots=False,
            apply_slippage=False
        )
        
        assert result['take_profit'] > result['entry_price'], \
            f"TP {result['take_profit']} should be > entry {result['entry_price']}"
        print(f"✓ BUY TP above entry: TP={result['take_profit']}, entry={result['entry_price']}")


def run_all_tests():
    """Run all tests with nice output."""
    print("=" * 60)
    print("HYBRID TP CALCULATION TESTS")
    print("=" * 60)
    
    print("\n📋 Config Tests:")
    config_tests = TestMaxRRConfig()
    config_tests.test_max_rr_exists_for_all_assets()
    config_tests.test_crypto_has_highest_max_rr()
    
    print("\n📊 Fractal Detection Tests:")
    fractal_tests = TestFractalDetection()
    fractal_tests.setup_method()
    fractal_tests.test_buy_finds_fractal_high_above_entry()
    fractal_tests.test_sell_finds_fractal_low_below_entry()
    fractal_tests.test_no_fractal_returns_none()
    
    print("\n📈 Pivot Target Tests:")
    pivot_tests = TestPivotTargets()
    pivot_tests.setup_method()
    pivot_tests.test_buy_selects_r1_as_first_target()
    pivot_tests.test_sell_selects_s1_as_first_target()
    pivot_tests.test_none_pivots_returns_none()
    
    print("\n🎯 Hybrid TP Logic Tests:")
    tp_tests = TestHybridTP()
    tp_tests.setup_method()
    tp_tests.test_smc_used_when_rr_valid()
    tp_tests.test_atr_fallback_when_no_smc()
    tp_tests.test_pivot_used_when_smc_unavailable()
    tp_tests.test_sell_works_correctly()
    tp_tests.test_rr_reported_correctly()
    
    print("\n💰 Slippage Buffer Tests:")
    slip_tests = TestSlippageBuffer()
    slip_tests.setup_method()
    slip_tests.test_buy_slippage_increases_entry()
    slip_tests.test_sell_slippage_decreases_entry()
    slip_tests.test_slippage_proportional_to_atr()
    
    print("\n🔧 Unified Calculator Tests:")
    unified_tests = TestUnifiedCalculator()
    unified_tests.setup_method()
    unified_tests.test_returns_all_fields()
    unified_tests.test_slippage_applied_to_entry()
    unified_tests.test_no_slippage_when_disabled()
    unified_tests.test_sl_below_entry_for_buy()
    unified_tests.test_tp_above_entry_for_buy()
    
    print("\n" + "=" * 60)
    print("✅ ALL TESTS PASSED!")
    print("=" * 60)


if __name__ == "__main__":
    run_all_tests()

