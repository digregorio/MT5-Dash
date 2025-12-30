
import unittest
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.realtime_scanner import RealtimeScanner
from core.time_service import TimeService, UTC_TZ

class TestRealtimeScannerPipeline(unittest.TestCase):
    
    def setUp(self):
        # Mock dependencies
        self.mock_sm_service = MagicMock()
        self.mock_data_storage = MagicMock()
        self.mock_sm_automation = MagicMock()
        self.mock_asset_service = MagicMock()
        
        self.mock_price_alert = MagicMock()
        self.mock_mt5_service = MagicMock()
        
        # Setup Scanner
        self.scanner = RealtimeScanner(
            smart_money_service=self.mock_sm_service,
            data_storage=self.mock_data_storage,
            smart_money_automation=self.mock_sm_automation,
            asset_service=self.mock_asset_service,
            price_alert_service=self.mock_price_alert,
            mt5_service=self.mock_mt5_service
        )
        
        # Setup common data
        self.symbol = "EURUSD"
        self.timeframe = 16385 # M15
        self.scanner.strategies_cache = {} # Reset strategy cache
        
        # Mock strategy config
        self.mock_data_storage.load_smart_money_config.return_value = {
            'strategies': ['IVRStrategy'],
            'default_timeframe': 'M15',
            'analysis_window': 200
        }
        
    def create_mock_df(self, length=200):
        """Create a mock DataFrame with enough data for indicators"""
        dates = [datetime.now(UTC_TZ) - timedelta(minutes=15 * (length - i)) for i in range(length)]
        
        df = pd.DataFrame({
            'time': dates,
            'open': np.random.randn(length) + 1.1000,
            'high': np.random.randn(length) + 1.1050,
            'low': np.random.randn(length) + 1.0950,
            'close': np.random.randn(length) + 1.1000,
            'tick_volume': np.random.randint(100, 1000, length)
        })
        
        # Ensure 'timestamp' alias if needed (though TimeService uses time usually? No, standardize columns)
        # RealtimeScanner/Strategies usually use 'time'.
        return df

    @patch('services.realtime_scanner.TimeService')
    def test_new_candle_logic(self, mock_time_service):
        """Test is_new_candle_closed logic"""
        
        # Current time: 10:05 UTC (Candle 10:00 still forming? No, 15m candle closes at 10:00?)
        # 15m candles: 09:45, 10:00, 10:15
        # If now is 10:05. Last closed candle is 10:00 (opened 09:45? No, MT5 candles usually timestamped at Open).
        # Dataframe row 'time' = 09:45. This candle closed at 10:00.
        
        # Setup DF with last candle open time 09:45
        last_candle_time = datetime(2025, 1, 1, 9, 45, tzinfo=UTC_TZ)
        mock_df = self.create_mock_df(10)
        mock_df.iloc[-1, mock_df.columns.get_loc('time')] = last_candle_time
        
        # Case 1: First scan (No cache) -> Should process
        self.scanner.last_processed_candles = {}
        processed = self.scanner.is_new_candle_closed(self.symbol, self.timeframe, last_candle_time)
        self.assertTrue(processed, "First scan should process")
        
        # Case 2: Second scan, same candle -> Should SKIP
        processed = self.scanner.is_new_candle_closed(self.symbol, self.timeframe, last_candle_time)
        self.assertFalse(processed, "Duplicate scan should skip")
        
        # Case 3: New candle arrived (10:00 open timestamp)
        new_candle_time = datetime(2025, 1, 1, 10, 0, tzinfo=UTC_TZ)
        mock_df.iloc[-1, mock_df.columns.get_loc('time')] = new_candle_time
        
        processed = self.scanner.is_new_candle_closed(self.symbol, self.timeframe, new_candle_time)
        self.assertTrue(processed, "New candle should process")

    def test_deduplication_logic(self):
        """Test signal deduplication in persist_and_alert_signal"""
        
        # Setup signal dict
        signal = {
            'symbol': 'EURUSD',
            'action': 'BUY',
            'entry_price': 1.1000,
            'stop_loss': 1.0900,
            'take_profit': 1.1300,
            'timeframe': 16385,
            'confluence_score': 100
        }
        strategy_name = "TestStrategy"
        
        # Mock storage calls
        self.mock_data_storage.get_smart_money_signals.return_value = []
        
        # Case 1: New Signal -> Should Save & Alert
        self.scanner._persist_and_alert_signal(signal, strategy_name)
        self.mock_data_storage.save_smart_money_signal.assert_called()
        self.mock_sm_automation.alert_new_signal.assert_called()
        
        # Reset mocks
        self.mock_data_storage.save_smart_money_signal.reset_mock()
        self.mock_sm_automation.alert_new_signal.reset_mock()
        
        # Case 2: Existing Active Signal -> Should SKIP
        # Return existing signal in same direction
        self.mock_data_storage.get_smart_money_signals.return_value = [
            {'symbol': 'EURUSD', 'action': 'BUY', 'status': 'active', 'timestamp': TimeService.get_iso_now(), 'strategy_name': strategy_name}
        ]
        
        self.scanner._persist_and_alert_signal(signal, strategy_name)
        self.mock_data_storage.save_smart_money_signal.assert_not_called()
        self.mock_sm_automation.alert_new_signal.assert_not_called()

        # Case 3: Completed Signal (Long ago) -> Should Re-Alert
        old_time = (datetime.now(UTC_TZ) - timedelta(hours=5)).isoformat()
        self.mock_data_storage.get_smart_money_signals.return_value = [
            {'symbol': 'EURUSD', 'action': 'BUY', 'status': 'completed', 'completed_at': old_time, 'strategy_name': strategy_name}
        ]
        
        self.scanner._persist_and_alert_signal(signal, strategy_name)
        self.mock_data_storage.save_smart_money_signal.assert_called()
        
        # Reset
        self.mock_data_storage.save_smart_money_signal.reset_mock()
        
        # Case 4: Recent Completed Signal (<1h) -> Should SKIP
        recent_time = (datetime.now(UTC_TZ) - timedelta(minutes=10)).isoformat()
        self.mock_data_storage.get_smart_money_signals.return_value = [
            {'symbol': 'EURUSD', 'action': 'BUY', 'status': 'completed', 'completed_at': recent_time, 'strategy_name': strategy_name}
        ]
        
        self.scanner._persist_and_alert_signal(signal, strategy_name)
        self.mock_data_storage.save_smart_money_signal.assert_not_called()

if __name__ == '__main__':
    unittest.main()
