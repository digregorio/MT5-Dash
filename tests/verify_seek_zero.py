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
        
        # Configure default mock behavior
        self.mt5_service.close_all_positions.return_value = {'closed': 0, 'errors': []}
        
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
        self.automation.set_seek_zero(True) # Re-enable as it auto-disables
        
        # Check: Negative -> Trigger!
        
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
        self.automation.set_seek_zero(True) # Re-enable as it auto-disables
        
        # Check: Positive -> Trigger!
        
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
        self.assertTrue(result['triggered'])
        self.mt5_service.close_all_positions.assert_called_once()
        self.alert_service.alert_all_positions_closed.assert_called()
        self.assertFalse(self.automation.seek_zero_enabled) # Should auto-disable

    def test_trigger_positive_value(self):
        """Test trigger activates Zero Seeker when profit >= positive trigger"""
        self.automation.set_seek_zero_trigger(True, 50.0)
        
        # Below threshold - no activation
        result = self.automation.check_seek_zero_trigger(40.0)
        self.assertFalse(result['activated'])
        self.assertFalse(self.automation.seek_zero_enabled)
        
        # At threshold - activate
        result = self.automation.check_seek_zero_trigger(50.0)
        self.assertTrue(result['activated'])
        self.assertTrue(self.automation.seek_zero_enabled)

    def test_trigger_negative_value(self):
        """Test trigger activates Zero Seeker when profit <= negative trigger"""
        self.automation.set_seek_zero_trigger(True, -50.0)
        
        # Above threshold - no activation
        # Note: -40 is GREATER than -50 (closer to zero/positive)
        result = self.automation.check_seek_zero_trigger(-40.0)
        self.assertFalse(result['activated'])
        
        # At threshold - activate
        result = self.automation.check_seek_zero_trigger(-50.0)
        self.assertTrue(result['activated'])
        self.assertTrue(self.automation.seek_zero_enabled)

    def test_trigger_fires_once(self):
        """Test trigger only fires once per session"""
        self.automation.set_seek_zero_trigger(True, 50.0)
        
        # First trigger
        result1 = self.automation.check_seek_zero_trigger(50.0)
        self.assertTrue(result1['activated'])
        
        # Second check - should not re-activate
        self.automation.set_seek_zero(False)  # Simulate manual disable
        result2 = self.automation.check_seek_zero_trigger(60.0)
        self.assertFalse(result2['activated'])

if __name__ == '__main__':
    unittest.main()
