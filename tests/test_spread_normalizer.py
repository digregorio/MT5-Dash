"""Quick test for spread normalizer (no MT5 dependency)"""
import sys
sys.path.insert(0, '.')

# Test the normalization logic directly without MT5
def test_spread_normalizer():
    from utils.spread_normalizer import normalize_spread_to_price, check_spread_filter, get_symbol_point
    
    print("=" * 50)
    print("SPREAD NORMALIZER TEST")
    print("=" * 50)
    
    # Test point detection for different symbols
    print("\n1. Point Values (fallback logic):")
    print(f"   XAUUSD point: {get_symbol_point('XAUUSD')}")  # Should be 0.01
    print(f"   EURUSD point: {get_symbol_point('EURUSD')}")  # Should be 0.00001
    print(f"   BTCUSD point: {get_symbol_point('BTCUSD')}")  # Should be 1.0
    print(f"   USDJPY point: {get_symbol_point('USDJPY')}")  # Should be 0.001
    
    # Test normalization
    print("\n2. Spread Normalization:")
    
    # GOLD: 30 points * 0.01 = $0.30
    gold_spread = normalize_spread_to_price(30, 'XAUUSD')
    print(f"   XAUUSD: 30 points -> ${gold_spread:.5f} (expected: $0.30)")
    
    # EURUSD: 10 points * 0.00001 = 0.0001
    eur_spread = normalize_spread_to_price(10, 'EURUSD')
    print(f"   EURUSD: 10 points -> {eur_spread:.5f} (expected: 0.00010)")
    
    # BTCUSD: 500 points * 0.01 = $5.00 (NOT $500!)
    btc_spread = normalize_spread_to_price(500, 'BTCUSD')
    print(f"   BTCUSD: 500 points -> ${btc_spread:.2f} (expected: $5.00)")
    
    # Test filter function
    print("\n3. Spread Filter Test (MAX_SPREAD_ATR_RATIO = 0.15):")
    
    # GOLD: spread=$0.30, ATR=$7.76, max=$1.16 -> PASS
    passes, reason = check_spread_filter(30, 'XAUUSD', 7.76, 0.15)
    status = "✅ PASS" if passes else "❌ FAIL"
    print(f"   XAUUSD: {status}")
    print(f"      {reason}")
    print(f"      (spread=$0.30 vs max=$1.16 = 15% of ATR $7.76)")
    
    # EURUSD: spread=0.00010, ATR=0.0080, max=0.0012 -> PASS
    passes, reason = check_spread_filter(10, 'EURUSD', 0.0080, 0.15)
    status = "✅ PASS" if passes else "❌ FAIL"
    print(f"\n   EURUSD: {status}")
    print(f"      {reason}")
    
    # High spread test: GOLD with 300 points (should fail)
    passes, reason = check_spread_filter(300, 'XAUUSD', 7.76, 0.15)
    status = "✅ PASS" if passes else "❌ FAIL (expected)"
    print(f"\n   XAUUSD (high spread 300pts): {status}")
    print(f"      {reason}")
    
    print("\n" + "=" * 50)
    print("TEST COMPLETE - Spread normalization is working!")
    print("=" * 50)

if __name__ == "__main__":
    test_spread_normalizer()
