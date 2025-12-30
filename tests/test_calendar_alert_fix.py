
import unittest
from unittest.mock import MagicMock, patch
import pandas as pd
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.economic_calendar_service import EconomicCalendarService

class TestEconomicCalendarFix(unittest.TestCase):
    def setUp(self):
        self.service = EconomicCalendarService(countries=['US'])
        # Mock the lock to avoid threading issues in test
        self.service._lock = MagicMock()
        self.service._lock.__enter__ = MagicMock()
        self.service._lock.__exit__ = MagicMock()

    def test_1h_alert_generation(self):
        """Test that 1h alert is generated correctly and doesn't crash on missing ID"""
        print("\nTesting 1h Alert Generation...")
        
        # Setup fake event 60 mins from now
        now = datetime.now()
        event_time = now + timedelta(minutes=60)
        
        # Create DataFrame mimicking the cache structure
        # deliberately initializing WITHOUT 'id' first to test fallback, 
        # but creating a dict that MIGHT have it effectively.
        # However, pandas DF structure is rigid. Let's create a DF that matches expectations.
        
        data = {
            'id': ['12345'],  # The fix added this column expectation
            'date': [event_time.strftime('%d/%m/%Y')],
            'time': [event_time.strftime('%H:%M')],
            'currency': ['USD'],
            'importance': ['high'],
            'event': ['Test High Impact Event'],
            'actual': [''],
            'forecast': [''],
            'previous': ['']
        }
        self.service._cache = pd.DataFrame(data)
        
        # Test
        alerts = self.service.check_upcoming_events(has_open_positions=False)
        
        # Verification
        self.assertTrue(len(alerts) > 0, "Should have generated an alert")
        self.assertEqual(alerts[0]['type'], 'economic_event_1h')
        print(f"✅ Alert generated: {alerts[0]['message']}")

    def test_missing_id_fallback(self):
        """Test that code doesn't crash even if 'id' is missing (old cache simulation)"""
        print("\nTesting Missing ID Fallback...")
        
        now = datetime.now()
        event_time = now + timedelta(minutes=60)
        
        # DataFrame WITHOUT 'id' column
        data = {
            # 'id': MISSING
            'date': [event_time.strftime('%d/%m/%Y')],
            'time': [event_time.strftime('%H:%M')],
            'currency': ['USD'],
            'importance': ['high'],
            'event': ['Test Missing ID Event'],
            'actual': [''],
            'forecast': [''],
            'previous': ['']
        }
        self.service._cache = pd.DataFrame(data)
        
        # The code attempts to access event['id']. Dataframe to_dict('records') will produce
        # dicts with keys matching columns. If 'id' col missing, key missing.
        # The fix: evt_id = event.get('id') should handle this.
        
        try:
            alerts = self.service.check_upcoming_events(has_open_positions=False)
            self.assertTrue(len(alerts) > 0)
            print(f"✅ Fallback worked, alert generated: {alerts[0]['message']}")
        except KeyError as e:
            self.fail(f"Crashed with KeyError: {e}")
        except Exception as e:
            self.fail(f"Crashed with Exception: {e}")

if __name__ == '__main__':
    unittest.main()
