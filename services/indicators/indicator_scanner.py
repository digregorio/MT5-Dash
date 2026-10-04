"""Indicator Scanner Service - Runs indicator checks in background

This service scans registered indicators for watchlist symbols and triggers
alerts via AlertService. It integrates with RealtimeScanner for throttled
background execution during UI refreshes.

Features:
- Throttled scanning per indicator/symbol
- Deduplication to prevent alert spam
- Integration with AlertService for notifications
- Persistence of alerts to data storage
"""
from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Any, TYPE_CHECKING
from datetime import datetime
import hashlib

from core.protocols import Indicator, IndicatorAlert
from .indicator_registry import get_indicator_config, IndicatorConfig

if TYPE_CHECKING:
    from services.data_storage import DataStorage
    from services.asset_service import AssetService
    from services.alert_service import AlertService
    from services.mt5_service import MT5Service

logger = logging.getLogger(__name__)


class IndicatorScanner:
    """
    Scans registered indicators and triggers alerts.
    
    This service is designed to be called from RealtimeScanner during
    UI refresh cycles. It handles throttling and deduplication internally.
    """
    
    # Cooldown between same alert type for same symbol (seconds)
    ALERT_COOLDOWN_S = 300.0  # 5 minutes
    
    def __init__(
        self,
        data_storage: "DataStorage",
        asset_service: "AssetService",
        alert_service: "AlertService",
        mt5_service: "MT5Service",
    ):
        """
        Initialize IndicatorScanner.
        
        Args:
            data_storage: DataStorage instance for persistence
            asset_service: AssetService for fetching OHLCV data
            alert_service: AlertService for sending notifications
            mt5_service: MT5Service for connection status
        """
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.alert_service = alert_service
        self.mt5_service = mt5_service
        
        # Registered indicators: name -> Indicator instance
        self._indicators: Dict[str, Indicator] = {}
        
        # Last scan time per indicator: name -> timestamp
        self._last_scan_times: Dict[str, float] = {}
        
        # Last alert per symbol+indicator: key -> (alert_type, timestamp)
        self._last_alerts: Dict[str, tuple[str, float]] = {}
        
        # Statistics
        self._scan_count = 0
        self._alert_count = 0
    
    def register(self, indicator: Indicator) -> None:
        """
        Register an indicator for scanning.
        
        Args:
            indicator: Indicator instance conforming to Indicator protocol
        """
        self._indicators[indicator.name] = indicator
        logger.info(f"Registered indicator for scanning: {indicator.name}")
    
    def unregister(self, indicator_name: str) -> bool:
        """
        Unregister an indicator by name.
        
        Args:
            indicator_name: Name of the indicator to remove
            
        Returns:
            True if removed, False if not found
        """
        if indicator_name in self._indicators:
            del self._indicators[indicator_name]
            logger.info(f"Unregistered indicator: {indicator_name}")
            return True
        return False
    
    def get_registered_indicators(self) -> List[str]:
        """Get list of registered indicator names."""
        return list(self._indicators.keys())
    
    def scan_all(self, watchlist: List[str]) -> List[IndicatorAlert]:
        """
        Scan all registered indicators for watchlist symbols.
        
        This is the main entry point called from RealtimeScanner.
        Handles throttling per indicator based on IndicatorConfig.
        
        Args:
            watchlist: List of symbol names to scan
            
        Returns:
            List of triggered alerts (for logging/debugging)
        """
        if not watchlist:
            return []
        
        triggered_alerts: List[IndicatorAlert] = []
        now = time.time()
        
        for name, indicator in self._indicators.items():
            config = get_indicator_config(indicator)
            
            # Use default config if not registered
            scan_interval = config.scan_interval_s if config else 60.0
            enabled = config.enabled_by_default if config else True
            
            if not enabled:
                continue
            
            # Throttle scans
            last_scan = self._last_scan_times.get(name, 0)
            if now - last_scan < scan_interval:
                continue
            
            self._last_scan_times[name] = now
            self._scan_count += 1
            
            # Scan each symbol
            for symbol in watchlist:
                alert = self._scan_symbol(indicator, symbol, config)
                if alert:
                    triggered_alerts.append(alert)
        
        return triggered_alerts
    
    def _scan_symbol(
        self, 
        indicator: Indicator, 
        symbol: str, 
        config: Optional[IndicatorConfig]
    ) -> Optional[IndicatorAlert]:
        """
        Scan a single symbol with an indicator.
        
        Args:
            indicator: Indicator instance
            symbol: Symbol name
            config: Indicator configuration (may be None)
            
        Returns:
            IndicatorAlert if triggered and not duplicate, None otherwise
        """
        try:
            # Determine timeframe - check indicator's own config first
            timeframe = None
            
            # Check if indicator has its own timeframe config (e.g., DivergenceIndicator)
            if hasattr(indicator, 'config') and hasattr(indicator.config, 'timeframe'):
                timeframe = indicator.config.timeframe
            
            # Fall back to registry config
            if timeframe is None and config:
                timeframe = config.default_timeframe
            
            # Final fallback to H1
            if timeframe is None:
                import MetaTrader5 as mt5
                timeframe = mt5.TIMEFRAME_H1
            
            bar_count = indicator.warmup_bars + 100
            
            # Fetch OHLCV data (get_historical_rates is the actual method on AssetService)
            df = self.asset_service.get_historical_rates(symbol, timeframe, count=bar_count)
            
            if df is None or len(df) < indicator.warmup_bars:
                logger.debug(f"Insufficient data for {symbol} with {indicator.name}")
                return None
            
            # Prepare data (calculate indicators)
            df = indicator.prepare_data(df)
            
            # Check condition at latest bar
            alert = indicator.check_condition(df, idx=-1, symbol=symbol)
            
            if alert is None:
                return None
            
            # Check for duplicate
            if self._is_duplicate(alert):
                logger.debug(f"Duplicate alert suppressed: {alert.alert_type} on {symbol}")
                return None
            
            # Trigger alert
            self._trigger_alert(alert)
            return alert
            
        except Exception as e:
            logger.debug(f"Error scanning {symbol} with {indicator.name}: {e}")
            return None
    
    def _is_duplicate(self, alert: IndicatorAlert) -> bool:
        """
        Check if alert is duplicate of recent one.
        
        Prevents alert spam by requiring cooldown between same alert types.
        
        Args:
            alert: The alert to check
            
        Returns:
            True if duplicate (should be suppressed), False otherwise
        """
        key = f"{alert.symbol}:{alert.indicator_name}"
        now = time.time()
        
        if key in self._last_alerts:
            last_type, last_time = self._last_alerts[key]
            
            # Same alert type within cooldown = duplicate
            if last_type == alert.alert_type and (now - last_time) < self.ALERT_COOLDOWN_S:
                return True
        
        # Update cache
        self._last_alerts[key] = (alert.alert_type, now)
        return False
    
    def _trigger_alert(self, alert: IndicatorAlert) -> None:
        """
        Trigger alert via AlertService and persist.
        
        Args:
            alert: The IndicatorAlert to trigger
        """
        self._alert_count += 1
        
        # Format notification
        severity_emoji = {
            "INFO": "📊",
            "WARNING": "⚠️",
            "CRITICAL": "🚨"
        }.get(alert.severity, "📊")
        
        title = f"{severity_emoji} {alert.indicator_name}"
        message = f"{alert.alert_type}\n{alert.symbol} - {alert.timeframe}"
        
        # Send notifications
        try:
            self.alert_service.send_desktop_notification(title, message)
            
            # Sound based on severity (typed: untyped requests are blocked by the guard)
            if alert.severity == "CRITICAL":
                self.alert_service.send_sound_alert(frequency=1500, duration=500, alert_type='indicator_critical')
            elif alert.severity == "WARNING":
                self.alert_service.send_sound_alert(frequency=1200, duration=300, alert_type='indicator_warning')
            else:
                self.alert_service.send_sound_alert(frequency=1000, duration=200, alert_type='indicator_info')
                
        except Exception as e:
            logger.warning(f"Failed to send alert notification: {e}")
        
        # Persist alert
        self._persist_alert(alert)
        
        logger.info(f"Indicator alert triggered: {alert.alert_type} on {alert.symbol}")
    
    def _persist_alert(self, alert: IndicatorAlert) -> None:
        """
        Persist alert to data storage.
        
        Args:
            alert: The IndicatorAlert to persist
        """
        try:
            # Convert to dict for storage
            alert_dict = {
                "id": self._generate_alert_id(alert),
                "symbol": alert.symbol,
                "timeframe": alert.timeframe,
                "alert_type": alert.alert_type,
                "indicator_name": alert.indicator_name,
                "timestamp": alert.timestamp.isoformat() if isinstance(alert.timestamp, datetime) else str(alert.timestamp),
                "message": alert.message,
                "severity": alert.severity,
                "metadata": alert.metadata or {},
            }
            
            # Load existing alerts
            indicator_alerts = self.data_storage.load_json("indicator_alerts.json") or []
            
            # Add new alert (limit to last 100)
            indicator_alerts.append(alert_dict)
            indicator_alerts = indicator_alerts[-100:]
            
            # Save
            self.data_storage.save_json("indicator_alerts.json", indicator_alerts)
            
        except Exception as e:
            logger.warning(f"Failed to persist indicator alert: {e}")
    
    def _generate_alert_id(self, alert: IndicatorAlert) -> str:
        """Generate unique ID for an alert."""
        content = f"{alert.symbol}:{alert.indicator_name}:{alert.alert_type}:{alert.timestamp}"
        return hashlib.md5(content.encode()).hexdigest()[:12]
    
    def get_stats(self) -> Dict[str, Any]:
        """Get scanner statistics."""
        return {
            "registered_indicators": len(self._indicators),
            "scan_count": self._scan_count,
            "alert_count": self._alert_count,
            "last_scan_times": {k: datetime.fromtimestamp(v).isoformat() 
                               for k, v in self._last_scan_times.items()},
        }
    
    def clear_alert_cache(self) -> None:
        """Clear the alert deduplication cache."""
        self._last_alerts.clear()
        logger.info("Indicator alert cache cleared")
    
    def load_alerts_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Load recent indicator alerts from storage.
        
        Args:
            limit: Maximum number of alerts to return
            
        Returns:
            List of alert dictionaries, newest first
        """
        try:
            alerts = self.data_storage.load_json("indicator_alerts.json") or []
            return list(reversed(alerts[-limit:]))
        except Exception as e:
            logger.warning(f"Failed to load indicator alerts: {e}")
            return []
