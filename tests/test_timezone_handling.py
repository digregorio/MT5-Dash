
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
import pandas as pd
import pytz

# Import modules to test
from services.asset_service import AssetService
from services.schedule_config import get_current_ny_hour, is_strategy_active, StrategySchedule
from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy

import sys

class TestTimezoneHandling:
    
    @pytest.fixture(autouse=True)
    def mock_mt5_global(self):
        """Globally mock MetaTrader5 to handle local imports inside functions"""
        mock = MagicMock()
        with patch.dict(sys.modules, {'MetaTrader5': mock}):
            yield mock

    def test_asset_service_market_hours_uses_server_time(self, mock_mt5_global):
        """Verify _is_in_trading_session uses MT5 server time"""
        # We must re-import AssetService inside the patched context or ensure it picks up the mock
        # Since AssetService is already imported at top level, its global 'mt5' is the real one or prev mock.
        # But the METHOD does local import: 'import MetaTrader5 as mt5'.
        # This execution of 'import' will look in sys.modules and find our mock.
        
        service = AssetService(mt5_service=MagicMock())
        
        # Mock symbol info success
        mock_info = MagicMock()
        mock_info.trade_mode = 4
        mock_info.visible = True
        mock_info.session_trade = True 
        mock_info.name = "EURUSD"
        
        # Use return_value for symbol_info calls
        mock_mt5_global.symbol_info.return_value = mock_info
        
        # Mock tick for server time
        mock_tick = MagicMock()
        mock_tick.time = 1704099600 # 2024-01-01 09:00:00 UTC
        mock_mt5_global.symbol_info_tick.return_value = mock_tick
        
        # Mock sessions
        mock_mt5_global.symbol_info_sessiontrade.return_value = [(0, 86400)]
        mock_mt5_global.symbol_select.return_value = True
        
        # Run test
        is_open = service.is_market_open("EURUSD")
        
        assert is_open is True
        # Verify tick was called (it's called inside _is_in_trading_session)
        mock_mt5_global.symbol_info_tick.assert_called()

    def test_schedule_config_ny_hour(self, mock_mt5_global):
        """Verify get_current_ny_hour handles timezone conversion correctly"""
        # Need to reload or re-import schedule_config if it uses top-level import?
        # schedule_config uses local import in get_current_ny_hour: import MetaTrader5 as mt5
        
        mock_tick = MagicMock()
        mock_tick.time = 1704121200 # 15:00 UTC
        mock_mt5_global.symbol_info_tick.return_value = mock_tick
        
        hour = get_current_ny_hour()
        assert hour == 10
        
    def test_smc_liquidity_killzone_logic(self, mock_mt5_global):
        """Verify SMC Liquidity killzone flags are correctly set"""
        strategy = SMCLiquidityRaidsStrategy()
        
        # Use naive times for input DF
        now_utc = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        start_of_day = now_utc.replace(hour=0).replace(tzinfo=None) # NAIVE
        
        dates = [start_of_day + timedelta(hours=i) for i in range(24)]
        df = pd.DataFrame({'time': dates})
        
        df['open'] = 1.0
        df['high'] = 1.1
        df['low'] = 0.9
        df['close'] = 1.0
        df['tick_volume'] = 100
        
        # Mock MT5 tick time (server time = UTC)
        mock_tick = MagicMock()
        mock_tick.time = now_utc.timestamp()
        mock_mt5_global.symbol_info_tick.return_value = mock_tick
            
        # Run prepare_data
        df_result, _ = strategy.prepare_data(df)
            
        # Determine expected NY hour
        ny_tz = pytz.timezone('America/New_York')
        time_13_naive = dates[13] # 13:00 naive
        time_13_aware = time_13_naive.replace(tzinfo=timezone.utc)
        ny_13 = time_13_aware.astimezone(ny_tz)
        expected_ny_hour_13 = ny_13.hour
            
        row_13 = df_result.iloc[13]
        assert row_13['ny_hour'] == expected_ny_hour_13
        
        # Killzone logic: 08:00 to 16:00 NY
        expected_killzone = 8 <= expected_ny_hour_13 < 16
        assert row_13['in_killzone'] == expected_killzone

if __name__ == "__main__":
    pytest.main([__file__])
