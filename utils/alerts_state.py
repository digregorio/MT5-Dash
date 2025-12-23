"""Alert state management for persistent edge-triggering."""

from typing import Dict, Any, Optional
import hashlib
import logging

logger = logging.getLogger(__name__)

class AlertStateManager:
    """Manages persistent state for alerts to prevent duplicate firing."""
    
    def __init__(self, data_storage):
        self.data_storage = data_storage
        self._cache = {} # Optional local cache to avoid disk reads on every tick

    def get_last_alert_id(self, key: str) -> Optional[str]:
        """Get the last alerted ID for a specific category/symbol."""
        try:
            config = self.data_storage.load_alerts_config()
            alert_states = config.get('alert_states', {})
            return alert_states.get(key)
        except Exception as e:
            logger.exception("Error reading persistent alert state for %s: %s", key, e)
            return None

    def set_last_alert_id(self, key: str, alert_id: str):
        """Set the last alerted ID for a specific category/symbol."""
        config = self.data_storage.load_alerts_config()
        if 'alert_states' not in config:
            config['alert_states'] = {}
        config['alert_states'][key] = alert_id
        self.data_storage.save_alerts_config(config)

    def should_trigger(self, key: str, current_id: str) -> bool:
        """Check if an alert should trigger based on persistent state."""
        try:
            last_id = self.get_last_alert_id(key)
            return last_id != current_id
        except Exception as e:
            # Fail-open: never block alerting due to state persistence errors.
            logger.exception("Error computing should_trigger for %s: %s", key, e)
            return True

    @staticmethod
    def generate_bar_id(symbol: str, timeframe: str, timestamp: Any) -> str:
        """Generate a unique ID for a bar/event."""
        # Ensure timestamp is string for hashing
        ts_str = str(timestamp)
        raw = f"{symbol}_{timeframe}_{ts_str}"
        return hashlib.md5(raw.encode()).hexdigest()
