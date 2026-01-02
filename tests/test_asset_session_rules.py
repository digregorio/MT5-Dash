"""Unit tests for Asset-Session Rules

Tests asset suitability in different sessions (BLOCK, WARN, ALLOW).
"""
import pytest
from unittest.mock import patch

from services.asset_session_rules import (
    get_session_action,
    SessionAction,
    is_asset_blocked,
    get_session_warning
)
from services.session_service import TradingSession


class TestUSIndicesBlocking:
    """Test hard blocking of US Indices outside NY session."""
    
    def test_nas100_blocked_in_asia(self):
        """NAS100 should be BLOCKED in Asia session."""
        action, reason = get_session_action(
            'NAS100', 
            [TradingSession.ASIA]
        )
        
        assert action == SessionAction.BLOCK
        assert 'blocked' in reason.lower()
    
    def test_us30_blocked_in_london_only(self):
        """US30 should be BLOCKED when only London is active."""
        action, reason = get_session_action(
            'US30', 
            [TradingSession.LONDON]
        )
        
        assert action == SessionAction.BLOCK
    
    def test_nas100_allowed_in_ny(self):
        """NAS100 should be ALLOWED when NY is active."""
        action, reason = get_session_action(
            'NAS100', 
            [TradingSession.NEW_YORK, TradingSession.OVERLAP]
        )
        
        assert action == SessionAction.ALLOW
    
    def test_spx500_blocked_in_asia(self):
        """SPX500 should also be BLOCKED in Asia."""
        action, reason = get_session_action(
            'SPX500', 
            [TradingSession.ASIA]
        )
        
        assert action == SessionAction.BLOCK


class TestGoldWarnings:
    """Test soft warnings for Gold in Asia."""
    
    def test_gold_warning_in_asia(self):
        """Gold should get WARNING in Asia session."""
        action, reason = get_session_action(
            'XAUUSD', 
            [TradingSession.ASIA]
        )
        
        assert action == SessionAction.WARN
        assert '⚠️' in reason
        assert 'breakout' in reason.lower() or 'trap' in reason.lower()
    
    def test_gold_allowed_in_london(self):
        """Gold should be ALLOWED in London session."""
        action, reason = get_session_action(
            'XAUUSD', 
            [TradingSession.LONDON]
        )
        
        assert action == SessionAction.ALLOW
    
    def test_gold_allowed_in_overlap(self):
        """Gold should be ALLOWED during Overlap/Killzone."""
        action, reason = get_session_action(
            'GOLD', 
            [TradingSession.LONDON, TradingSession.NEW_YORK, TradingSession.OVERLAP]
        )
        
        assert action == SessionAction.ALLOW


class TestForexWarnings:
    """Test soft warnings for Forex in Asia."""
    
    def test_eurusd_warning_in_asia(self):
        """EURUSD should get WARNING in Asia (spreads)."""
        action, reason = get_session_action(
            'EURUSD', 
            [TradingSession.ASIA]
        )
        
        assert action == SessionAction.WARN
        assert 'spread' in reason.lower()
    
    def test_gbpusd_allowed_in_london(self):
        """GBPUSD should be ALLOWED in London."""
        action, reason = get_session_action(
            'GBPUSD', 
            [TradingSession.LONDON]
        )
        
        assert action == SessionAction.ALLOW


class TestCryptoNoRestrictions:
    """Test that crypto has no session restrictions."""
    
    def test_btcusd_allowed_in_asia(self):
        """BTCUSD should be ALLOWED at any time (24/7 market)."""
        action, reason = get_session_action(
            'BTCUSD', 
            [TradingSession.ASIA]
        )
        
        assert action == SessionAction.ALLOW
    
    def test_ethusd_allowed_anytime(self):
        """ETHUSD should be ALLOWED at any time."""
        action, reason = get_session_action(
            'ETHUSD', 
            [TradingSession.LONDON, TradingSession.NEW_YORK]
        )
        
        assert action == SessionAction.ALLOW


class TestHelperFunctions:
    """Test convenience helper functions."""
    
    def test_is_asset_blocked(self):
        """is_asset_blocked should return True for blocked assets."""
        assert is_asset_blocked('NAS100', [TradingSession.ASIA]) is True
        assert is_asset_blocked('EURUSD', [TradingSession.ASIA]) is False
    
    def test_get_session_warning(self):
        """get_session_warning should return warning message or None."""
        warning = get_session_warning('XAUUSD', [TradingSession.ASIA])
        assert warning is not None
        assert '⚠️' in warning
        
        no_warning = get_session_warning('BTCUSD', [TradingSession.ASIA])
        assert no_warning is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
