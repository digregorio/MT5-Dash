"""Tests for Hybrid SL Calculation Logic

Tests the get_optimal_stop_loss() function with various scenarios:
1. SMC structure available and within limits → uses structure
2. SMC structure too far → falls back to ATR
3. SL too tight → applies Min Clamp
4. Different asset classes get different configs
"""
import sys
sys.path.insert(0, '.')

import pandas as pd
import numpy as np


def create_mock_df(lows, highs, closes, lookback=20):
    """Create a mock DataFrame for testing."""
    n = max(len(lows), len(highs), len(closes), lookback)
    
    # Pad lists if needed
    while len(lows) < n:
        lows.insert(0, lows[0] if lows else 100)
    while len(highs) < n:
        highs.insert(0, highs[0] if highs else 100)
    while len(closes) < n:
        closes.insert(0, closes[0] if closes else 100)
    
    df = pd.DataFrame({
        'low': lows,
        'high': highs,
        'close': closes,
        'open': closes,  # Simplified
    })
    return df


class TestSLConfig:
    """Test sl_config.py asset classification and configs."""
    
    def test_forex_classification(self):
        from services.smart_money_automation.sl_config import classify_asset_type, get_sl_tp_config
        
        assert classify_asset_type("EURUSD") == "Forex"
        assert classify_asset_type("GBPJPY") == "Forex"
        assert classify_asset_type("AUDUSD") == "Forex"
        
        config = get_sl_tp_config("EURUSD")
        assert config['min_sl_pct'] == 0.002  # 0.2%
        assert config['sl_atr_mult'] == 1.5
        print("✓ Forex classification and config correct")
        
    def test_commodities_classification(self):
        from services.smart_money_automation.sl_config import classify_asset_type, get_sl_tp_config
        
        assert classify_asset_type("XAUUSD") == "Commodities"
        assert classify_asset_type("GOLD") == "Commodities"
        assert classify_asset_type("XAGUSD") == "Commodities"
        assert classify_asset_type("OILCASH") == "Commodities"
        
        config = get_sl_tp_config("XAUUSD")
        assert config['min_sl_pct'] == 0.003  # 0.3%
        assert config['sl_atr_mult'] == 2.0
        print("✓ Commodities classification and config correct")
        
    def test_crypto_classification(self):
        from services.smart_money_automation.sl_config import classify_asset_type, get_sl_tp_config
        
        assert classify_asset_type("BTCUSD") == "Crypto"
        assert classify_asset_type("ETHUSD") == "Crypto"
        assert classify_asset_type("BTCJPY") == "Crypto"
        
        config = get_sl_tp_config("BTCUSD")
        assert config['min_sl_pct'] == 0.005  # 0.5%
        assert config['sl_atr_mult'] == 2.5
        print("✓ Crypto classification and config correct")
        
    def test_indices_classification(self):
        from services.smart_money_automation.sl_config import classify_asset_type, get_sl_tp_config
        
        assert classify_asset_type("US100CASH") == "Indices"
        assert classify_asset_type("US30") == "Indices"
        assert classify_asset_type("NAS100") == "Indices"
        
        config = get_sl_tp_config("US100CASH")
        assert config['min_sl_pct'] == 0.003  # 0.3%
        print("✓ Indices classification and config correct")
        
    def test_min_sl_distance(self):
        from services.smart_money_automation.sl_config import get_min_sl_distance
        
        # GOLD @ $2620 → min SL = 0.3% = $7.86
        gold_min = get_min_sl_distance("XAUUSD", 2620.0)
        assert 7.8 < gold_min < 7.9, f"Expected ~$7.86, got {gold_min}"
        
        # EURUSD @ 1.1000 → min SL = 0.2% = 0.0022
        eur_min = get_min_sl_distance("EURUSD", 1.1000)
        assert 0.0021 < eur_min < 0.0023, f"Expected ~0.0022, got {eur_min}"
        
        # BTC @ $95000 → min SL = 0.5% = $475
        btc_min = get_min_sl_distance("BTCUSD", 95000.0)
        assert 474 < btc_min < 476, f"Expected ~$475, got {btc_min}"
        
        print("✓ Min SL distances calculated correctly for all asset classes")


class TestHybridSL:
    """Test the get_optimal_stop_loss() hybrid logic."""
    
    def setup_method(self):
        """Create a mock RiskCalculator for testing."""
        class MockSmartMoneyService:
            pass
        
        from services.smart_money_automation.risk import RiskCalculator
        self.risk_calc = RiskCalculator(MockSmartMoneyService())
    
    def test_smc_structure_used_when_within_limits(self):
        """When SMC structure is within max risk, it should be used."""
        # GOLD scenario: Entry $2620, swing low at $2610 (within 5% max)
        # ATR = $8, so ATR SL would be 2620 - (8 * 2.0) = $2604
        # SMC SL = $2610 - (8 * 0.3) = $2607.60 (closer, preferred)
        
        lows = [2610, 2615, 2618, 2619, 2620] * 4  # 20 bars
        highs = [2625] * 20
        closes = [2620] * 20
        df = create_mock_df(lows, highs, closes)
        
        sl, method = self.risk_calc.get_optimal_stop_loss(
            symbol="XAUUSD",
            action="BUY",
            entry_price=2620.0,
            df=df,
            atr=8.0
        )
        
        # Should use SMC structure (swing low at 2610 - buffer)
        assert method == "SMC_Structure", f"Expected SMC_Structure, got {method}"
        assert 2607 < sl < 2610, f"Expected SL around $2607-2610, got {sl}"
        print(f"✓ SMC Structure used: SL=${sl:.2f} ({method})")
    
    def test_atr_fallback_when_structure_too_far(self):
        """When SMC structure is too far, ATR should be used."""
        # GOLD scenario: Entry $2620, swing low at $2500 (4.6% - too far for 5% max)
        # But actually $2500 is within 5%, so let's make it $2400 (~8.4% away)
        
        lows = [2400] * 20  # Very old swing low, too far
        highs = [2625] * 20
        closes = [2620] * 20
        df = create_mock_df(lows, highs, closes)
        
        sl, method = self.risk_calc.get_optimal_stop_loss(
            symbol="XAUUSD",
            action="BUY",
            entry_price=2620.0,
            df=df,
            atr=8.0
        )
        
        # Structure at 2400 - 2.4 buffer = $2397.6 → distance = $222.4 = 8.5%
        # Max for GOLD is 5% = $131, so SMC rejected → ATR used
        # ATR SL = 2620 - (8 * 2.0) = $2604
        assert method == "ATR_Volatility", f"Expected ATR_Volatility, got {method}"
        assert 2600 < sl < 2610, f"Expected SL around $2604, got {sl}"
        print(f"✓ ATR Fallback used: SL=${sl:.2f} ({method})")
    
    def test_min_clamp_applied_when_too_tight(self):
        """When calculated SL is too close, Min Clamp should be applied."""
        # GOLD scenario: Entry $2620, swing low at $2619 (too tight!)
        # Min for GOLD is 0.3% = $7.86
        
        lows = [2619] * 20  # Very recent swing low, too close
        highs = [2625] * 20
        closes = [2620] * 20
        df = create_mock_df(lows, highs, closes)
        
        sl, method = self.risk_calc.get_optimal_stop_loss(
            symbol="XAUUSD",
            action="BUY",
            entry_price=2620.0,
            df=df,
            atr=1.0  # Very low ATR to force tight SL
        )
        
        # Both SMC ($2618.7) and ATR ($2618) would be too tight
        # Min clamp should force SL to $2620 - $7.86 = $2612.14
        assert method == "Min_Clamp", f"Expected Min_Clamp, got {method}"
        min_expected = 2620.0 * 0.997  # 0.3% below = ~2612.14
        assert sl < min_expected + 1, f"Expected SL around ${min_expected:.2f}, got {sl}"
        print(f"✓ Min Clamp applied: SL=${sl:.2f} ({method})")
    
    def test_sell_action_uses_highs(self):
        """For SELL, should use swing highs not lows."""
        # EURUSD scenario: Entry 1.1000, swing high at 1.1020
        
        lows = [1.0980] * 20
        highs = [1.1010, 1.1015, 1.1020, 1.1015, 1.1010] * 4
        closes = [1.1000] * 20
        df = create_mock_df(lows, highs, closes)
        
        sl, method = self.risk_calc.get_optimal_stop_loss(
            symbol="EURUSD",
            action="SELL",
            entry_price=1.1000,
            df=df,
            atr=0.0010
        )
        
        # For SELL, SL should be above entry at swing high + buffer
        assert sl > 1.1000, f"SELL SL should be above entry, got {sl}"
        assert sl < 1.1200, f"SL should be reasonable, got {sl}"
        print(f"✓ SELL uses highs: SL={sl:.5f} ({method})")
    
    def test_different_assets_get_different_multipliers(self):
        """Different asset classes should use different ATR multipliers."""
        # GOLD - swing low at 2400, entry 2620, dist = 220 = 8.4% > 5% max → ATR used
        # ATR=8, mult=2.0 → SL dist = $16 = 0.6% (above 0.3% min) → pure ATR
        gold_lows = [2400] * 20  # Force ATR fallback (too far)
        gold_highs = [2625] * 20
        gold_closes = [2620] * 20
        gold_df = create_mock_df(gold_lows, gold_highs, gold_closes)
        
        sl_gold, method_gold = self.risk_calc.get_optimal_stop_loss(
            symbol="XAUUSD", action="BUY", entry_price=2620.0, df=gold_df, atr=8.0
        )
        assert method_gold == "ATR_Volatility", f"GOLD should use ATR, got {method_gold}"
        
        # EURUSD - need ATR large enough that 1.5x > 0.2% min (0.0022)
        # ATR = 0.0020 → 1.5x = 0.0030 = 0.27% (above 0.2% min) → pure ATR
        forex_lows = [1.0500] * 20  # Too far for 3% max
        forex_highs = [1.1020] * 20
        forex_closes = [1.1000] * 20
        forex_df = create_mock_df(forex_lows, forex_highs, forex_closes)
        
        sl_forex, method_forex = self.risk_calc.get_optimal_stop_loss(
            symbol="EURUSD", action="BUY", entry_price=1.1000, df=forex_df, atr=0.0020
        )
        assert method_forex == "ATR_Volatility", f"Forex should use ATR, got {method_forex}"
        
        # GOLD ATR distance: 8 * 2.0 = $16
        # Forex ATR distance: 0.002 * 1.5 = 0.003
        gold_dist = 2620.0 - sl_gold
        forex_dist = 1.1000 - sl_forex
        
        # Proportional check: GOLD should use 2.0x, Forex 1.5x
        gold_mult = gold_dist / 8.0
        forex_mult = forex_dist / 0.0020
        
        assert 1.9 < gold_mult < 2.1, f"GOLD multiplier should be ~2.0, got {gold_mult}"
        assert 1.4 < forex_mult < 1.6, f"Forex multiplier should be ~1.5, got {forex_mult}"
        print(f"✓ Different multipliers: GOLD={gold_mult:.2f}x, Forex={forex_mult:.2f}x")


def run_all_tests():
    """Run all tests with nice output."""
    print("=" * 60)
    print("HYBRID SL CALCULATION TESTS")
    print("=" * 60)
    
    print("\n📋 SL Config Tests:")
    config_tests = TestSLConfig()
    config_tests.test_forex_classification()
    config_tests.test_commodities_classification()
    config_tests.test_crypto_classification()
    config_tests.test_indices_classification()
    config_tests.test_min_sl_distance()
    
    print("\n📊 Hybrid SL Logic Tests:")
    sl_tests = TestHybridSL()
    sl_tests.setup_method()
    sl_tests.test_smc_structure_used_when_within_limits()
    sl_tests.test_atr_fallback_when_structure_too_far()
    sl_tests.test_min_clamp_applied_when_too_tight()
    sl_tests.test_sell_action_uses_highs()
    sl_tests.test_different_assets_get_different_multipliers()
    
    print("\n" + "=" * 60)
    print("✅ ALL TESTS PASSED!")
    print("=" * 60)


if __name__ == "__main__":
    run_all_tests()
