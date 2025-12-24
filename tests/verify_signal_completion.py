import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.signals_service import SignalsService, SignalStatus
from services.smart_money_automation.facade import SmartMoneyAutomation
from services.smart_money_automation.models import TradingSignal

class TestSignalCompletion(unittest.TestCase):
    def setUp(self):
        self.mock_storage = MagicMock()
        self.mock_asset_service = MagicMock()
        self.mock_alert_service = MagicMock()
        
        # Signals Service
        self.signals_service = SignalsService(self.mock_storage, self.mock_asset_service)
        
        # Facade
        self.mock_sm_service = MagicMock()
        self.automation = SmartMoneyAutomation(self.mock_sm_service, None, self.mock_alert_service)
        self.automation.live_adapter = MagicMock()

    def test_signals_service_persists_completion(self):
        """Test that SignalsService saves 'completed' status to storage when TP is hit"""
        # Setup active signal
        signal = {
            'id': 'sig_1',
            'symbol': 'EURUSD',
            'action': 'BUY',
            'entry_price': 1.0500,
            'stop_loss': 1.0400,
            'take_profit': 1.0600, # TP at 1.06
            'status': 'active', # Currently active
            'timestamp': datetime.now().isoformat()
        }
        
        # Mock storage returning this signal
        self.mock_storage.get_smart_money_signals.return_value = [signal]
        
        # Mock price at 1.0650 (TP Hit)
        self.mock_asset_service.get_batch_prices.return_value = {
            'EURUSD': {'ask': 1.0650, 'bid': 1.0640, 'last': 1.0645}
        }
        
        # Run build_view_model
        vm = self.signals_service.build_view_model()
        
        # Check if update_smart_money_signal was called
        self.mock_storage.update_smart_money_signal.assert_called_once()
        args = self.mock_storage.update_smart_money_signal.call_args
        signal_id, updates = args[0]
        
        self.assertEqual(signal_id, 'sig_1')
        self.assertEqual(updates['status'], 'completed')
        self.assertEqual(updates['outcome'], 'tp')
        print("Success: SignalsService successfully persisted completion state.")

    def test_automation_skips_duplicate_save(self):
        """Test that SmartMoneyAutomation does NOT save duplicate signals"""
        # Create a signal
        signal = TradingSignal(
            symbol='EURUSD',
            action='BUY',
            entry_price=1.0500,
            stop_loss=1.0400,
            take_profit=1.0600,
            timeframe=15,
            timestamp=datetime.now(),
            confluence_score=80,
            confluences=['Trend'],
            volume=0.1,
            reasoning="Test"
        )
        
        # Mock adapter returning this signal
        self.automation.live_adapter.process_live_candle.return_value = signal
        
        # 1. First Pass: Should Save
        self.automation.generate_signal('EURUSD', 15, {'data': 'df'}, self.mock_storage)
        self.mock_storage.save_smart_money_signal.assert_called_once()
        self.mock_storage.reset_mock()
        
        # Verify cache is updated
        cache_key = "EURUSD_15"
        self.assertIn(cache_key, self.automation.alerted_signals)
        
        # 2. Second Pass: Same Signal -> Becomes Duplicate
        # Reuse same signal object logic (adapter returns same values)
        signal_dupe = TradingSignal(
            symbol='EURUSD',
            action='BUY',
            entry_price=1.0500, # Same
            stop_loss=1.0400,   # Same
            take_profit=1.0600, # Same
            timeframe=15,
            timestamp=datetime.now(), # Timestamp might differ slightly, but logic ignores timestamp in signature!
            confluence_score=80,
            confluences=['Trend'],
            volume=0.1,
            reasoning="Test"
        )
        self.automation.live_adapter.process_live_candle.return_value = signal_dupe
        
        self.automation.generate_signal('EURUSD', 15, {'data': 'df'}, self.mock_storage)
        
        # Should NOT save again
        self.mock_storage.save_smart_money_signal.assert_not_called()
        print("Success: SmartMoneyAutomation successfully skipped saving duplicate signal.")

if __name__ == '__main__':
    unittest.main()
