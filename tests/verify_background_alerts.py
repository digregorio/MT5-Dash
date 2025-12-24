import unittest
from unittest.mock import MagicMock, patch
import threading
import time
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.profit_background_service import ProfitBackgroundService

class TestBackgroundAlerts(unittest.TestCase):
    def setUp(self):
        self.mt5_service = MagicMock()
        self.profit_manager = MagicMock()
        self.trade_automation = MagicMock()
        self.alert_service = MagicMock()
        self.price_alert_service = MagicMock()
        self.data_storage = MagicMock()
        self.state_store = MagicMock()
        self.metrics_service = MagicMock()
        self.event_manager = MagicMock()
        self.circuit_breaker = MagicMock()
        
        # Reset singleton
        ProfitBackgroundService._instance = None
        
        self.service = ProfitBackgroundService(
            mt5_service=self.mt5_service,
            profit_manager=self.profit_manager,
            trade_automation=self.trade_automation,
            alert_service=self.alert_service,
            price_alert_service=self.price_alert_service,
            data_storage=self.data_storage,
            state_store=self.state_store,
            metrics_service=self.metrics_service,
            event_manager=self.event_manager,
            circuit_breaker=self.circuit_breaker,
            check_interval=0.1 # Fast interval for testing
        )
        # Reset initialized flag to ensure we can re-init if needed
        self.service._initialized = True 
        
    def tearDown(self):
        if self.service.is_running:
            self.service.stop()
            
    def test_check_price_alerts_logic(self):
        """Test that _check_price_alerts_safe calls service correctly"""
        # Setup
        self.data_storage.load_watchlist.return_value = ['EURUSD']
        mock_tick = MagicMock()
        mock_tick.bid = 1.0500
        self.mt5_service.get_symbol_tick.return_value = mock_tick
        
        # Reset check time to ensure it runs
        self.service._last_alert_check_time = 0 
        
        # Execute
        self.service._check_price_alerts_safe()
        
        # Verify
        self.data_storage.load_watchlist.assert_called_once()
        self.mt5_service.get_symbol_tick.assert_called_with('EURUSD')
        self.price_alert_service.check_price_alerts.assert_called_with('EURUSD', 1.0500)
        
    def test_throttling(self):
        """Test that alerts are throttled"""
        self.service._last_alert_check_time = time.time() # Just ran
        
        # Execute
        self.service._check_price_alerts_safe()
        
        # Verify NOT called again
        self.data_storage.load_watchlist.assert_not_called()

if __name__ == '__main__':
    unittest.main()
