import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import shutil
import tempfile
import json
from pathlib import Path
from unittest.mock import patch

# Point to the actual module
import services.data_storage
from services.data_storage import DataStorage

class TestDataStorageRefactor(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory
        self.test_dir = tempfile.mkdtemp()
        self.data_dir = Path(self.test_dir)
        
        # Patch the constants in the module
        self.patchers = []
        self._patch_path('DATA_DIR', self.data_dir)
        self._patch_path('HISTORY_FILE', self.data_dir / "test_history.json")
        self._patch_path('ALERTS_FILE', self.data_dir / "test_alerts.json")
        self._patch_path('WATCHLIST_FILE', self.data_dir / "test_watchlist.json")
        self._patch_path('PRICE_ALERTS_FILE', self.data_dir / "test_price_alerts.json")
        self._patch_path('SMART_MONEY_SIGNALS_FILE', self.data_dir / "test_sm_signals.json")
        self._patch_path('ARCHIVED_SIGNALS_FILE', self.data_dir / "test_archived_sm_signals.json")
        
        # Initialize
        self.storage = DataStorage()

    def _patch_path(self, name, path):
        if name == 'ARCHIVED_SIGNALS_FILE':
            target = services.data_storage.DataStorage
        else:
            target = services.data_storage
            
        patcher = patch.object(target, name, path)
        patcher.start()
        self.patchers.append(patcher)

    def tearDown(self):
        for patcher in self.patchers:
            patcher.stop()
        shutil.rmtree(self.test_dir)

    def test_save_trade_snapshot(self):
        # Should append
        self.storage.save_trade_snapshot({'equity': 100}, [], 10.0)
        self.storage.save_trade_snapshot({'equity': 110}, [], 20.0)
        
        history = self.storage.get_trade_history()
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]['profit'], 20.0) # get_trade_history sorts reverse
        self.assertEqual(history[1]['profit'], 10.0)

    def test_financial_alerts_crud(self):
        # Add
        alert_id = self.storage.add_financial_alert("PROFIT", 100.0, {})
        config = self.storage.load_alerts_config()
        self.assertEqual(len(config['financial_alerts']), 1)
        self.assertEqual(config['financial_alerts'][0]['id'], alert_id)
        
        # Update
        self.storage.update_financial_alert(alert_id, {'value': 200.0})
        config = self.storage.load_alerts_config()
        self.assertEqual(config['financial_alerts'][0]['value'], 200.0)
        
        # Remove
        self.storage.remove_financial_alert(alert_id)
        config = self.storage.load_alerts_config()
        self.assertEqual(len(config['financial_alerts']), 0)

    def test_price_alerts_crud(self):
        # Add
        alert = {'symbol': 'EURUSD', 'price': 1.05}
        aid = self.storage.add_price_alert(alert)
        alerts = self.storage.load_price_alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]['id'], aid)
        
        # Update
        self.storage.update_price_alert(aid, {'price': 1.06})
        alerts = self.storage.load_price_alerts()
        self.assertEqual(alerts[0]['price'], 1.06)
        
        # Remove
        self.storage.remove_price_alert(aid)
        alerts = self.storage.load_price_alerts()
        self.assertEqual(len(alerts), 0)
        
    def test_smart_money_signals_archive(self):
        # Create signal
        signal = {'id': 'sig1', 'symbol': 'BTCUSD', 'timestamp': '2023-01-01'}
        self.storage.save_smart_money_signal(signal)
        
        active = self.storage.get_smart_money_signals()
        self.assertEqual(len(active), 1)
        
        # Archive
        self.storage.archive_smart_money_signal(signal)
        
        # Verify moved
        active = self.storage.get_smart_money_signals()
        archived = self.storage.get_archived_smart_money_signals()
        
        self.assertEqual(len(active), 0)
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0]['id'], 'sig1')

if __name__ == '__main__':
    unittest.main()
