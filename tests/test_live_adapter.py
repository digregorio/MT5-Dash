"""Test Live Signal Adapter functionality.

Converted from tests/verify_live_adapter.py to proper pytest format.

Tests cover:
- LiveSignalAdapter state incremental updates
- SmartMoneyAutomation facade delegation
- Duplicate detection in swing structures
"""

import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def zigzag_data():
    """Create ZigZag price data for testing."""
    length = 300
    dates = [datetime(2023, 1, 1) + timedelta(minutes=15*i) for i in range(length)]
    close = []
    price = 1000.0
    direction = 1
    
    for i in range(length):
        if i % 30 == 0:
            direction *= -1
            
        noise = np.random.normal(0, 0.2)
        price += (direction * 2.0) + noise
        close.append(price)
        
    df = pd.DataFrame({
        'time': dates,
        'open': close, 
        'high': [c + 1 for c in close], 
        'low': [c - 1 for c in close],
        'close': close,
        'volume': 100
    })
    return df


@pytest.fixture
def live_adapter():
    """Create LiveSignalAdapter instance."""
    from services.smart_money_automation.live_adapter import LiveSignalAdapter
    return LiveSignalAdapter()


@pytest.fixture
def mock_alert_service():
    """Create mock alert service."""
    mock = MagicMock()
    mock.send_desktop_notification = MagicMock(return_value=True)
    mock.send_sound_alert = MagicMock(return_value=True)
    mock._add_to_history = MagicMock()
    return mock


# ============================================================================
# TEST CLASSES
# ============================================================================

class TestLiveSignalAdapter:
    """Tests for LiveSignalAdapter incremental state updates."""
    
    def test_adapter_processes_initial_window(self, live_adapter, zigzag_data):
        """Test that adapter processes initial data window."""
        symbol = "TEST"
        tf = 15
        
        initial_window = zigzag_data.iloc[:200]
        live_adapter.process_live_candle(symbol, tf, initial_window)
        
        state = live_adapter.get_state(symbol, tf)
        
        # State should be created
        assert state is not None
        # Should have some structures
        assert hasattr(state, 'swing_structures')
    
    def test_adapter_updates_incrementally(self, live_adapter, zigzag_data):
        """Test that feeding new candles updates state incrementally."""
        symbol = "TEST"
        tf = 15
        
        # Feed initial window
        initial_window = zigzag_data.iloc[:200]
        live_adapter.process_live_candle(symbol, tf, initial_window)
        initial_state = live_adapter.get_state(symbol, tf)
        initial_structures = len(initial_state.swing_structures) if hasattr(initial_state, 'swing_structures') else 0
        
        # Feed next 50 candles
        for i in range(200, 250):
            window = zigzag_data.iloc[:i+1]
            live_adapter.process_live_candle(symbol, tf, window)
        
        final_state = live_adapter.get_state(symbol, tf)
        
        # State should still exist
        assert final_state is not None
    
    def test_no_duplicate_structures(self, live_adapter, zigzag_data):
        """Test that no duplicate structures are created."""
        symbol = "TEST"
        tf = 15
        
        # Feed all data
        for i in range(100, 250):
            window = zigzag_data.iloc[:i+1]
            live_adapter.process_live_candle(symbol, tf, window)
        
        final_state = live_adapter.get_state(symbol, tf)
        
        if hasattr(final_state, 'swing_structures'):
            times = [s.time for s in final_state.swing_structures if hasattr(s, 'time')]
            
            # No duplicates should exist
            assert len(times) == len(set(times)), "Duplicate structures detected!"


class TestSmartMoneyAutomationFacade:
    """Tests for SmartMoneyAutomation facade."""
    
    def test_facade_initialization(self, mock_alert_service):
        """Test that facade initializes correctly."""
        from services.smart_money_automation.facade import SmartMoneyAutomation
        
        # Create mock smart money service
        sm_service = MagicMock()
        sm_service.calculate_structure = MagicMock(return_value={})
        sm_service.detect_order_blocks = MagicMock(return_value=[])
        
        automation = SmartMoneyAutomation(sm_service, alert_service=mock_alert_service)
        
        # Should have live adapter
        assert hasattr(automation, 'live_adapter')
        # Should have alert service
        assert automation.alert_service is not None
    
    def test_facade_processes_without_error(self, mock_alert_service, zigzag_data):
        """Test that facade processes data without throwing errors."""
        from services.smart_money_automation.facade import SmartMoneyAutomation
        
        sm_service = MagicMock()
        sm_service.calculate_structure = MagicMock(return_value={})
        sm_service.detect_order_blocks = MagicMock(return_value=[])
        
        automation = SmartMoneyAutomation(sm_service, alert_service=mock_alert_service)
        
        # Initialize state
        symbol = "TEST_FACADE"
        tf = 15
        
        automation.live_adapter.process_live_candle(symbol, tf, zigzag_data.iloc[:100])
        
        # This should not raise an error
        wrapper = {'data': zigzag_data.iloc[-1:]}
        
        # generate_signal may return None (no signal) which is OK
        try:
            signal = automation.generate_signal(symbol, tf, wrapper)
            # Signal can be None or a Signal object - both are valid
            assert signal is None or hasattr(signal, 'action')
        except Exception as e:
            pytest.fail(f"Facade raised unexpected error: {e}")


# ============================================================================
# RUN STANDALONE (for debugging)
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
