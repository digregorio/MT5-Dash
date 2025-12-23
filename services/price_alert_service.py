"""Price Alert Service - Manages price-based alerts for assets"""
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime
from services.data_storage import DataStorage
from services.alert_service import AlertService
from utils.alerts_state import AlertStateManager

logger = logging.getLogger(__name__)


class PriceAlertService:
    """Manages price alerts for assets"""
    
    def __init__(self, alert_service: AlertService, data_storage: Optional[DataStorage] = None):
        """Initialize PriceAlertService
        
        Args:
            alert_service: AlertService instance for sending notifications
            data_storage: DataStorage instance (uses alert_service's if not provided)
        """
        self.data_storage = data_storage if data_storage is not None else alert_service.data_storage
        self.alert_service = alert_service
        # Alert state manager for persistence
        self.alert_state_manager = AlertStateManager(self.data_storage)
        # Track triggered alerts to prevent loops (in-memory cache)
        self._triggered_alerts = set()
        # Track last price for each alert (for "cross" condition)
        # Key: alert_id, Value: last_price
        self._last_prices: Dict[str, float] = {}

    def add_price_alert(self, symbol: str, price: float, condition: str, 
                       enabled: bool = True) -> str:
        """Add a price alert
        
        Args:
            symbol: Symbol name (e.g., 'EURUSD')
            price: Price threshold
            condition: 'above', 'below', or 'equals'
            enabled: Whether alert is enabled
            
        Returns:
            Alert ID
        """
        if condition not in ['above', 'below', 'equals', 'cross']:
            raise ValueError(f"Invalid condition: {condition}. Must be 'above', 'below', 'equals', or 'cross'")
        
        alert = {
            'id': f"price_{symbol}_{datetime.now().timestamp()}",
            'symbol': symbol.upper(),
            'price': float(price),
            'condition': condition.lower(),
            'enabled': enabled,
            'created_at': datetime.now().isoformat(),
            'triggered': False,
            'triggered_at': None
        }
        
        alert_id = self.data_storage.add_price_alert(alert)
        logger.info(f"Added price alert: {symbol} {condition} {price}")
        return alert_id
    
    def remove_price_alert(self, alert_id: str):
        """Remove a price alert
        
        Args:
            alert_id: Alert ID to remove
        """
        self.data_storage.remove_price_alert(alert_id)
        # Remove from triggered set if present
        self._triggered_alerts.discard(alert_id)
        # Remove from last prices tracking
        self._last_prices.pop(alert_id, None)
        logger.info(f"Removed price alert: {alert_id}")
    
    def get_price_alerts(self, symbol: Optional[str] = None, 
                        enabled_only: bool = False) -> List[Dict]:
        """Get price alerts
        
        Args:
            symbol: Filter by symbol (optional)
            enabled_only: Return only enabled alerts
            
        Returns:
            List of alert dictionaries
        """
        alerts = self.data_storage.load_price_alerts()
        
        # Filter by symbol if provided
        if symbol:
            alerts = [a for a in alerts if a.get('symbol', '').upper() == symbol.upper()]
        
        # Filter by enabled status if requested
        if enabled_only:
            alerts = [a for a in alerts if a.get('enabled', False)]
        
        return alerts
    
    def check_price_alerts(self, symbol: str, current_price: float) -> List[Dict]:
        """Check price alerts for a symbol and trigger if conditions are met
        
        Args:
            symbol: Symbol name
            current_price: Current price (typically bid or last)
            
        Returns:
            List of triggered alerts
        """
        triggered = []
        alerts = self.get_price_alerts(symbol=symbol, enabled_only=True)
        
        for alert in alerts:
            alert_id = alert.get('id')
            alert_price = alert.get('price')
            condition = alert.get('condition')
            already_triggered = alert.get('triggered', False)
            
            # Persistent check: if already triggered in file, and we are just loading, don't re-alert.
            # We use the alert_id as the key for persistent triggered state.
            persistent_key = f"price_alert_{alert_id}"
            if already_triggered and not self.alert_state_manager.should_trigger(persistent_key, "triggered"):
                # Also ensure in-memory set is synced
                self._triggered_alerts.add(alert_id)
                continue
            
            # Skip if already triggered in this session
            if alert_id in self._triggered_alerts:
                continue
            
            # Check condition
            should_trigger = False
            if condition == 'above' and current_price >= alert_price:
                should_trigger = True
            elif condition == 'below' and current_price <= alert_price:
                should_trigger = True
            elif condition == 'equals':
                # For equals, use a small tolerance (0.1% or 10 pips)
                tolerance = max(alert_price * 0.001, 0.0001)
                if abs(current_price - alert_price) <= tolerance:
                    should_trigger = True
            elif condition == 'cross':
                # For cross, check if price crossed the threshold (from above or below)
                last_price = self._last_prices.get(alert_id)
                if last_price is not None:
                    # Check if price crossed from below to above OR from above to below
                    if (last_price < alert_price and current_price >= alert_price) or \
                       (last_price > alert_price and current_price <= alert_price):
                        should_trigger = True
                else:
                    # If no previous price, just store current (don't trigger yet)
                    should_trigger = False
                
                # Always store current price for next check
                self._last_prices[alert_id] = current_price
            
            if should_trigger:
                # Mark as triggered in storage
                alert['triggered'] = True
                alert['triggered_at'] = datetime.now().isoformat()
                self.data_storage.update_price_alert(alert_id, {
                    'triggered': True,
                    'triggered_at': alert['triggered_at']
                })
                
                # Persist the alert state so it doesn't re-fire on restart
                self.alert_state_manager.set_last_alert_id(persistent_key, "triggered")
                
                # Add to triggered set (in-memory)
                self._triggered_alerts.add(alert_id)
                
                # Send notification
                self._send_alert_notification(alert, current_price)
                
                triggered.append(alert)
                logger.info(f"Price alert triggered: {symbol} {condition} {alert_price} (current: {current_price})")
        
        return triggered
    
    def _send_alert_notification(self, alert: Dict, current_price: float):
        """Send notification for triggered alert
        
        Args:
            alert: Alert dictionary
            current_price: Current price that triggered the alert
        """
        symbol = alert.get('symbol', 'Unknown')
        condition = alert.get('condition', '')
        alert_price = alert.get('price', 0)
        
        # Create message
        condition_text = {
            'above': 'acima de',
            'below': 'abaixo de',
            'equals': 'igual a',
            'cross': 'cruzou'
        }.get(condition, condition)
        
        title = f"Alerta de Preço: {symbol}"
        message = f"Preço {condition_text} {alert_price:.5f}\nPreço atual: {current_price:.5f}"
        
        # Send desktop notification
        self.alert_service.send_desktop_notification(title, message)
        
        # Send sound alert
        self.alert_service.send_sound_alert(frequency=1500, duration=800)
        
        # Add to alert history
        self.alert_service._add_to_history({
            'type': 'price_alert',
            'symbol': symbol,
            'price': alert_price,
            'current_price': current_price,
            'condition': condition,
            'timestamp': datetime.now().isoformat(),
            'message': message
        })
    
    def reset_alert(self, alert_id: str):
        """Reset a triggered alert so it can trigger again
        
        Args:
            alert_id: Alert ID to reset
        """
        self.data_storage.update_price_alert(alert_id, {
            'triggered': False,
            'triggered_at': None
        })
        self._triggered_alerts.discard(alert_id)
        
        # Clear persistent state
        persistent_key = f"price_alert_{alert_id}"
        self.alert_state_manager.set_last_alert_id(persistent_key, "reset")
        
        logger.info(f"Reset price alert: {alert_id}")
    
    def reset_all_alerts(self, symbol: Optional[str] = None):
        """Reset all triggered alerts (optionally for a specific symbol)
        
        Args:
            symbol: Optional symbol filter
        """
        alerts = self.get_price_alerts(symbol=symbol)
        for alert in alerts:
            if alert.get('triggered', False):
                self.reset_alert(alert.get('id'))
        logger.info(f"Reset all price alerts" + (f" for {symbol}" if symbol else ""))

