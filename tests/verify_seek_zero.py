import unittest
from unittest.mock import MagicMock
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.trade_automation import TradeAutomation

class TestSeekZero(unittest.TestCase):
    def setUp(self):
        self.mt5_service = MagicMock()
        self.position_manager = MagicMock()
        self.alert_service = MagicMock()
        self.data_storage = MagicMock()
        
        # Setup mock config
        self.mock_config = {}
        self.data_storage.load_config.return_value = self.mock_config
        
        self.automation = TradeAutomation(
            mt5_service=self.mt5_service,
            position_manager=self.position_manager,
            alert_service=self.alert_service,
            data_storage=self.data_storage
        )
        
    def test_seek_zero_initialization(self):
        """Test that seek_zero_side is initialized correctly"""
        self.automation.set_seek_zero(True)
        
        # Scenario 1: Start Positive -> Protection Mode
        self.automation.seek_zero_side = None # Reset
        self.automation.check_seek_zero(1000, 50.0) # Profit +50
        self.assertEqual(self.automation.seek_zero_side, 'positive')
        
        # Scenario 2: Start Negative -> Recovery Mode
        self.automation.seek_zero_side = None # Reset
        self.automation.check_seek_zero(1000, -50.0) # Profit -50
        self.assertEqual(self.automation.seek_zero_side, 'negative')

    def test_protection_mode(self):
        """Test Protection Mode (Positive Start)"""
        self.automation.set_seek_zero(True)
        
        # Initialize as Positive
        self.automation.check_seek_zero(1000, 100.0)
        self.assertEqual(self.automation.seek_zero_side, 'positive')
        
        # Check: Still positive -> No trigger
        result = self.automation.check_seek_zero(1000, 10.0)
        self.assertFalse(result['triggered'])
        
        # Check: Zero -> Trigger!
        result = self.automation.check_seek_zero(1000, 0.0)
        self.assertTrue(result['triggered'])
        
        # Reset triggered for next test
        self.automation.seek_zero_triggered = False
        
        # Check: Negative -> Trigger!
        result = self.automation.check_seek_zero(1000, -10.0)
        self.assertTrue(result['triggered'])
        
    def test_recovery_mode(self):
        """Test Recovery Mode (Negative Start)"""
        self.automation.set_seek_zero(True)
        
        # Initialize as Negative
        self.automation.check_seek_zero(1000, -100.0)
        self.assertEqual(self.automation.seek_zero_side, 'negative')
        
        # Check: Still negative -> No trigger
        result = self.automation.check_seek_zero(1000, -10.0)
        self.assertFalse(result['triggered'])
        
        # Check: Zero -> Trigger!
        result = self.automation.check_seek_zero(1000, 0.0)
        self.assertTrue(result['triggered'])
        
        # Reset triggered
        self.automation.seek_zero_triggered = False
        
        # Check: Positive -> Trigger!
        result = self.automation.check_seek_zero(1000, 10.0)
        self.assertTrue(result['triggered'])

    def test_execution(self):
        """Test that MT5 execution is called on trigger"""
        self.automation.set_seek_zero(True)
        self.mt5_service.close_all_positions.return_value = {'closed': 2}
        
        # Initialize negative
        self.automation.check_seek_zero(1000, -50.0)
        
        # Trigger
        result = self.automation.check_seek_zero(1000, 10.0)
        
        self.assertTrue(result['triggered'])
        self.mt5_service.close_all_positions.assert_called_once()
        self.alert_service.alert_all_positions_closed.assert_called()
        self.assertFalse(self.automation.seek_zero_enabled) # Should auto-disable

if __name__ == '__main__':
    unittest.main()
