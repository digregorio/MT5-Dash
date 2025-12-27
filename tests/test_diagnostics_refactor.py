import unittest
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.smart_money_automation.strategy_ivr import IVRStrategy
from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy, SMC_LIQUIDITY_CONFIG
from services.smart_money_automation.models import DiagnosticResult as StrategyDiagnostic
from services.signal_diagnostics_service import SignalDiagnosticsService, DiagnosticResult as ServiceDiagnostic
from core.modes import STANDARD_IVR_MODE

class TestIVRDiagnostics(unittest.TestCase):
    def setUp(self):
        self.strategy = IVRStrategy(config=STANDARD_IVR_MODE)
        
    def _create_mock_data(self, length=100):
        dates = [datetime.now() - timedelta(minutes=15 * (length - i)) for i in range(length)]
        data = {
            'time': dates,
            'open': np.random.randn(length) + 100,
            'high': np.random.randn(length) + 101,
            'low': np.random.randn(length) + 99,
            'close': np.random.randn(length) + 100,
            'tick_volume': np.random.randint(100, 1000, length),
            'real_volume': np.random.randint(100, 1000, length),
            'spread': [0] * length
        }
        return pd.DataFrame(data)

    def test_diagnose_entry_structure(self):
        """Test that diagnose_entry returns a DiagnosticResult with correct structure"""
        df_entry = self._create_mock_data(100)
        df_context = self._create_mock_data(100)
        
        # Mock calculation to ensure columns exist
        df_entry['rsi'] = 50
        df_entry['ema'] = 100
        df_entry['local_high'] = 105
        df_entry['local_low'] = 95
        df_entry['sufficient_volatility'] = True
        df_entry['volume_confirmed'] = True
        
        df_context['trend'] = 1
        df_context['equilibrium'] = 100
        df_context['trend_strength'] = 1
        
        result = self.strategy.diagnose_entry(
            df_entry=df_entry,
            df_context=df_context,
            symbol="TEST",
            idx=-1
        )
        
        self.assertIsInstance(result, StrategyDiagnostic)
        self.assertFalse(result.success) # Expected failures likely, but structure is key
        self.assertIsNotNone(result.stage)
        self.assertIsNotNone(result.message)
        self.assertIsInstance(result.details, dict)

class TestSMCDiagnostics(unittest.TestCase):
    def setUp(self):
        # Override warmup to 10 bars for testing
        self.strategy = SMCLiquidityRaidsStrategy(config=SMC_LIQUIDITY_CONFIG, warmup_bars=10)
        
    def test_state_replay_sweep(self):
        """Test that diagnose_entry successfully replays state to detect an active sweep"""
        # Create a sequence where a sweep happens 10 bars ago, then MSS happens now
        
        # 1. Setup Data
        idx_sweep = 50
        idx_entry = 60
        length = 100
        
        dates = [datetime.now() - timedelta(minutes=15 * (length - i)) for i in range(length)]
        df = pd.DataFrame({
            'time': dates,
            'open': [100.0] * length,
            'high': [101.0] * length,
            'low': [99.0] * length,
            'close': [100.0] * length,
            'tick_volume': [500] * length
        })
        
        # Add required columns
        df['ny_hour'] = 10 # Killzone
        df['in_killzone'] = True
        df['is_asia'] = False
        df['asia_high'] = 102.0
        df['asia_low'] = 98.0
        df['ctx_bias'] = 1 # Bullish bias
        df['ctx_trend_strength'] = 1
        df['swing_high'] = 100.5
        
        # 2. Simulate Sweep at idx_sweep (Low dipping below asia_low)
        df.loc[idx_sweep, 'low'] = 97.0 # Sweep!
        # Reset others to avoid confusion? No need.
        
        # 3. Simulate Entry at idx_entry (Close above swing_high)
        df.loc[idx_entry, 'close'] = 101.0
        
        # 4. Mock FVG for entry
        df['fvg_bull'] = False
        df.loc[idx_entry, 'fvg_bull'] = True
        
        # Run Diagnose at entry
        result = self.strategy.diagnose_entry(df, idx=idx_entry)
        
        # Verification
        # Should be SUCCESS because replay should catch the sweep at idx_sweep
        self.assertTrue(result.success, f"Failed: {result.message} / {result.details}")
        self.assertEqual(result.stage, "Signal Generation")
        self.assertTrue(result.details['sweep_active_long'])

class TestSignalDiagnosticsService(unittest.TestCase):
    def setUp(self):
        self.mock_sm_service = MagicMock()
        self.mock_storage = MagicMock()
        self.service = SignalDiagnosticsService(self.mock_sm_service, self.mock_storage)
        
    @patch('services.smart_money_automation.strategy_ivr.IVRStrategy.calculate_entry_indicators')
    @patch('services.smart_money_automation.strategy_ivr.IVRStrategy.calculate_context_indicators')
    @patch('services.smart_money_automation.strategy_ivr.IVRStrategy.diagnose_entry')
    def test_diagnose_ivr_integration(self, mock_diagnose, mock_ctx_calc, mock_entry_calc):
        """Test that _diagnose_ivr delegates correctly to strategy.diagnose_entry"""
        
        # Setup Mocks
        symbol = "EURUSD"
        timeframe = 16385 # M15
        df = pd.DataFrame({'time': [datetime.now()] * 100, 'close': [1.0] * 100}) # Dummy
        
        # Mock Strategy methods
        mock_entry_calc.return_value = df # Pass through
        mock_ctx_calc.return_value = df # Pass through
        
        # Mock strategy diagnostic result
        expected_diag = StrategyDiagnostic(
            success=False, 
            stage="Bias Check", 
            message="No bias identified",
            details={"debug": 123}
        )
        mock_diagnose.return_value = expected_diag
        
        # Mock Context Data Fetch
        self.mock_sm_service.get_all_data.return_value = {'data': df}
        
        # Call Service
        result = self.service._diagnose_ivr(symbol, timeframe, df)
        
        # Verify
        self.assertIsInstance(result, ServiceDiagnostic)
        self.assertEqual(result.status, "FILTERED")
        self.assertEqual(result.filter_stage, "bias_check")
        self.assertEqual(result.filter_reason, "No bias identified")
        self.assertEqual(result.context_values['debug'], 123)
        self.assertEqual(result.symbol, symbol)
        
        # Verify Strategy Called
        self.mock_sm_service.get_all_data.assert_called()
        mock_diagnose.assert_called()

if __name__ == '__main__':
    unittest.main()
