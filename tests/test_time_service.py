
import unittest
from datetime import datetime
import pytz
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.time_service import TimeService

class TestTimeService(unittest.TestCase):
    def test_get_ny_time(self):
        # Create a known UTC time
        utc_dt = datetime(2025, 1, 1, 12, 0, 0, tzinfo=pytz.utc) # 12:00 UTC
        
        # Convert to NY
        ny_dt = TimeService.get_ny_time(utc_dt)
        
        # In Winter (Standard Time), NY is UTC-5
        # So 12:00 UTC should be 07:00 NY
        self.assertEqual(ny_dt.hour, 7)
        self.assertEqual(ny_dt.tzinfo.zone, 'America/New_York')

    def test_is_time_between_simple(self):
        # 10:00 inside 09:00-11:00
        self.assertTrue(TimeService.is_time_between(9, 11, current_ny_hour=10))
        # 08:00 outside 09:00-11:00
        self.assertFalse(TimeService.is_time_between(9, 11, current_ny_hour=8))
        # 11:00 outside 09:00-11:00 (exclusive end)
        self.assertFalse(TimeService.is_time_between(9, 11, current_ny_hour=11))

    def test_is_time_between_midnight(self):
        # Range 22:00 to 02:00 (Next day)
        
        # 23:00 is inside
        self.assertTrue(TimeService.is_time_between(22, 2, current_ny_hour=23))
        # 01:00 is inside
        self.assertTrue(TimeService.is_time_between(22, 2, current_ny_hour=1))
        # 21:00 is outside
        self.assertFalse(TimeService.is_time_between(22, 2, current_ny_hour=21))
        # 02:00 is outside (exclusive end)
        self.assertFalse(TimeService.is_time_between(22, 2, current_ny_hour=2))

    
    def test_get_iso_now(self):
        """Test ISO string generation"""
        iso_str = TimeService.get_iso_now()
        self.assertIsInstance(iso_str, str)
        # Should be parseable back to datetime
        dt = datetime.fromisoformat(iso_str)
        self.assertIsNotNone(dt.tzinfo) # Should be aware

    def test_parse_to_utc(self):
        """Test timestamp parsing and normalization"""
        # 1. Test None
        dt_none = TimeService.parse_to_utc(None)
        self.assertEqual(dt_none, datetime.min.replace(tzinfo=pytz.utc))
        
        # 2. Test Naive (Legacy) -> Should become UTC
        naive_now = datetime.now()
        dt_naive = TimeService.parse_to_utc(naive_now.isoformat())
        self.assertIsNotNone(dt_naive.tzinfo)
        self.assertEqual(dt_naive.tzinfo, pytz.utc)
        
        # 3. Test Aware (Already UTC)
        aware_now = datetime.now(pytz.utc)
        dt_aware = TimeService.parse_to_utc(aware_now.isoformat())
        self.assertEqual(dt_aware.tzinfo, pytz.utc)
        # Should match (approx)
        self.assertAlmostEqual(dt_aware.timestamp(), aware_now.timestamp(), places=1)

if __name__ == '__main__':
    unittest.main()
