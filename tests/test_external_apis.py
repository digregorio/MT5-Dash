"""Test script for External Data Service (FRED API)"""
import sys
sys.path.insert(0, '.')

from services.external_data_service import ExternalDataService

# API Key
FRED_KEY = "72596cf6dd2612ef6ba6a3405d9aab2e"

print("=" * 50)
print("Testing External Data Service (FRED API)")
print("=" * 50)

service = ExternalDataService(fred_api_key=FRED_KEY)

# Test FRED (US10Y)
print("\n[1] Testing FRED API (US10Y Treasury Yield)...")
try:
    us10y = service.get_us10y_daily_bias()
    if us10y:
        print(f"  ✅ SUCCESS!")
        print(f"  Value: {us10y.value}%")
        print(f"  Trend: {us10y.trend}")
        print(f"  Date: {us10y.date}")
        print(f"  Stale: {us10y.is_stale}")
    else:
        print("  ❌ No data returned")
except Exception as e:
    print(f"  ❌ Error: {e}")

# Stats
print("\n[2] API Stats:")
stats = service.get_stats()
print(f"  FRED calls: {stats['api_calls']['fred']}")
print(f"  FRED errors: {stats['api_errors']['fred']}")
print(f"  US10Y cached: {stats['us10y_cached']}")

print("\n" + "=" * 50)
print("Test completed!")
print("=" * 50)
