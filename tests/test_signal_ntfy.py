
import unittest
from unittest.mock import MagicMock
import sys
import os
from datetime import datetime

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.smart_money_automation.facade import SmartMoneyAutomation
from services.smart_money_automation.models import TradingSignal

class TestSignalNtfy(unittest.TestCase):
    def test_ntfy_alert_called(self):
        """Test that send_ntfy_notification is called when alerting a signal"""
        print("\nTesting Signal Ntfy Alert...")
        
        # Mocks
        mock_sm_service = MagicMock()
        mock_mt5 = MagicMock()
        mock_alert_service = MagicMock()
        
        automation = SmartMoneyAutomation(mock_sm_service, mock_mt5, mock_alert_service)
        
        # Create dummy signal
        signal = TradingSignal(
            symbol="EURUSD",
            action="BUY",
            entry_price=1.1000,
            stop_loss=1.0950,
            take_profit=1.1100,
            timeframe=60,
            confluences=["Trend", "Support"],
            confluence_score=85,
            timestamp=datetime.now(),
            reasoning="Test signal"
        )
        
        # Trigger alert
        automation.alert_new_signal(signal)
        
        # Verify ntfy called
        mock_alert_service.send_ntfy_notification.assert_called_once()
        
        # Check args
        args, kwargs = mock_alert_service.send_ntfy_notification.call_args
        print(f"✅ send_ntfy_notification called with kwargs: {kwargs}")
        self.assertEqual(kwargs['priority'], 'high')
        self.assertIn('chart_with_upwards_trend', kwargs['tags'])

if __name__ == '__main__':
    unittest.main()
