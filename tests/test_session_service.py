"""Unit tests for Session Service

Tests session detection, overlap/killzone identification, and transitions.
"""
import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock
import pytz

from services.session_service import (
    SessionService, 
    TradingSession, 
    SESSION_DEFINITIONS
)


class TestSessionDetection:
    """Test session detection at various times."""
    
    def _make_mt5_time(self, hour: int, minute: int = 0) -> datetime:
        """Create a mock MT5 time (EET/UTC+2)."""
        eet = pytz.timezone('EET')
        return datetime(2024, 1, 15, hour, minute, 0, tzinfo=eet)
    
    def test_asia_session_at_0300(self):
        """Asia session should be active at 03:00 MT5."""
        mt5_time = self._make_mt5_time(3, 0)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.ASIA in active
        assert TradingSession.LONDON not in active
        assert TradingSession.NEW_YORK not in active
    
    def test_london_session_at_1100(self):
        """London session should be active at 11:00 MT5."""
        mt5_time = self._make_mt5_time(11, 0)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.LONDON in active
        assert TradingSession.ASIA not in active
        assert TradingSession.NEW_YORK not in active
    
    def test_ny_session_at_1630(self):
        """NY session should be active at 16:30 MT5."""
        mt5_time = self._make_mt5_time(16, 30)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.NEW_YORK in active
        assert TradingSession.LONDON in active  # Still open
    
    def test_overlap_killzone_at_1600(self):
        """Overlap (Killzone) should be active at 16:00 MT5."""
        mt5_time = self._make_mt5_time(16, 0)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.OVERLAP in active
        assert TradingSession.LONDON in active
        assert TradingSession.NEW_YORK in active
    
    def test_overlap_starts_at_1530(self):
        """Overlap should start at 15:30 MT5 (NY open)."""
        mt5_time = self._make_mt5_time(15, 30)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.OVERLAP in active
    
    def test_overlap_not_active_at_1830(self):
        """Overlap should NOT be active at 18:30 MT5 (London closed)."""
        mt5_time = self._make_mt5_time(18, 30)
        active = SessionService.get_active_sessions(mt5_time)
        
        assert TradingSession.OVERLAP not in active
        assert TradingSession.NEW_YORK in active
    
    def test_no_sessions_at_2300(self):
        """No major sessions at 23:00 MT5."""
        mt5_time = self._make_mt5_time(23, 0)
        active = SessionService.get_active_sessions(mt5_time)
        
        # Should be empty or only contain after-hours
        assert TradingSession.ASIA not in active
        assert TradingSession.LONDON not in active
        assert TradingSession.NEW_YORK not in active


class TestSessionStatus:
    """Test session status for UI display."""
    
    def _make_mt5_time(self, hour: int, minute: int = 0) -> datetime:
        eet = pytz.timezone('EET')
        return datetime(2024, 1, 15, hour, minute, 0, tzinfo=eet)
    
    def test_status_during_overlap(self):
        """Status should highlight killzone during overlap."""
        mt5_time = self._make_mt5_time(16, 0)
        status = SessionService.get_session_status(mt5_time)
        
        assert status['is_overlap'] is True
        assert 'KILLZONE' in status['market_status'].upper()
    
    def test_status_during_asia(self):
        """Status should mention range trading during Asia."""
        mt5_time = self._make_mt5_time(3, 0)
        status = SessionService.get_session_status(mt5_time)
        
        assert status['is_overlap'] is False
        assert 'Asia' in status['market_status']


class TestUpcomingTransitions:
    """Test session transition detection for notifications."""
    
    def _make_mt5_time(self, hour: int, minute: int = 0) -> datetime:
        eet = pytz.timezone('EET')
        return datetime(2024, 1, 15, hour, minute, 0, tzinfo=eet)
    
    def test_london_start_detected_15min_before(self):
        """Should detect London start at 08:45 MT5 (15 min before 09:00)."""
        mt5_time = self._make_mt5_time(8, 45)
        transitions = SessionService.get_upcoming_transitions(
            minutes_ahead=20, 
            mt5_time=mt5_time
        )
        
        london_starts = [t for t in transitions 
                        if t['session'] == 'london' and t['type'] == 'start']
        assert len(london_starts) == 1
        assert 10 <= london_starts[0]['minutes_until'] <= 20
    
    def test_overlap_end_detected_30min_before(self):
        """Should detect Overlap end at 17:30 MT5 (30 min before 18:00)."""
        mt5_time = self._make_mt5_time(17, 30)
        transitions = SessionService.get_upcoming_transitions(
            minutes_ahead=35, 
            mt5_time=mt5_time
        )
        
        overlap_ends = [t for t in transitions 
                       if t['session'] == 'overlap' and t['type'] == 'end']
        assert len(overlap_ends) == 1
        assert 25 <= overlap_ends[0]['minutes_until'] <= 35


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
