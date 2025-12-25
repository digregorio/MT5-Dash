"""Tests for Symbol Validator"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import logging
logging.basicConfig(level=logging.INFO)

def test_cache_refresh():
    """Test that symbol cache can be refreshed"""
    from utils.symbol_validator import _refresh_symbol_cache, _symbol_cache
    
    result = _refresh_symbol_cache()
    print(f"\n=== Cache Refresh Test ===")
    print(f"Refresh successful: {result}")
    print(f"Symbols cached: {len(_symbol_cache)}")
    
    if _symbol_cache:
        # Show first 10 symbols
        sample = list(_symbol_cache.items())[:10]
        print(f"Sample symbols:")
        for lower, exact in sample:
            print(f"  '{lower}' -> '{exact}'")
    
    return result


def test_normalize_symbol():
    """Test case-insensitive symbol normalization"""
    from utils.symbol_validator import normalize_symbol, _symbol_cache
    
    print(f"\n=== Normalize Symbol Test ===")
    
    # Find a symbol with mixed case for testing
    mixed_case_symbols = [
        exact for lower, exact in _symbol_cache.items() 
        if exact != exact.upper() and exact != exact.lower()
    ]
    
    if mixed_case_symbols:
        test_symbol = mixed_case_symbols[0]
        wrong_case = test_symbol.upper()
        
        print(f"Testing: '{wrong_case}' (should normalize to '{test_symbol}')")
        result = normalize_symbol(wrong_case)
        print(f"Result: '{result}'")
        
        assert result == test_symbol, f"Expected '{test_symbol}', got '{result}'"
        print("✓ Normalization working correctly")
        return True
    else:
        print("No mixed-case symbols found to test")
        return True


def test_validate_symbol():
    """Test symbol validation with status messages"""
    from utils.symbol_validator import validate_symbol
    
    print(f"\n=== Validate Symbol Test ===")
    
    # Test valid symbol
    is_valid, msg, normalized = validate_symbol("EURUSD")
    print(f"EURUSD: valid={is_valid}, msg='{msg}', normalized='{normalized}'")
    
    # Test invalid symbol
    is_valid, msg, normalized = validate_symbol("INVALIDSYMBOL123")
    print(f"INVALIDSYMBOL123: valid={is_valid}, msg='{msg}', normalized='{normalized}'")
    
    return True


def test_validate_watchlist():
    """Test watchlist validation"""
    from utils.symbol_validator import validate_watchlist
    
    print(f"\n=== Validate Watchlist Test ===")
    
    watchlist = ["EURUSD", "us500cash", "INVALIDSYM", "xauusd"]
    results = validate_watchlist(watchlist)
    
    for symbol, info in results.items():
        print(f"{symbol}: {info['message']}")
    
    return True


def test_normalize_watchlist():
    """Test watchlist normalization"""
    from utils.symbol_validator import normalize_watchlist
    
    print(f"\n=== Normalize Watchlist Test ===")
    
    watchlist = ["EURUSD", "us500cash", "xauusd", "INVALIDSYM"]
    normalized, warnings = normalize_watchlist(watchlist)
    
    print(f"Original:   {watchlist}")
    print(f"Normalized: {normalized}")
    print(f"Warnings:")
    for w in warnings:
        print(f"  - {w}")
    
    return True


if __name__ == "__main__":
    print("=" * 50)
    print("SYMBOL VALIDATOR TESTS")
    print("=" * 50)
    
    try:
        if not test_cache_refresh():
            print("\n⚠️ MT5 not available - skipping remaining tests")
            sys.exit(0)
        
        test_normalize_symbol()
        test_validate_symbol()
        test_validate_watchlist()
        test_normalize_watchlist()
        
        print("\n" + "=" * 50)
        print("ALL TESTS PASSED ✓")
        print("=" * 50)
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
