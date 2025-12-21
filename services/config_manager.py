"""Config Manager - Helper for managing nested configuration updates"""
import logging
from typing import Dict, Any, Optional
from services.data_storage import DataStorage

logger = logging.getLogger(__name__)


class ConfigManager:
    """Helper for managing nested configuration updates without code duplication"""
    
    def __init__(self, data_storage: DataStorage, config_type: str = 'alerts'):
        """Initialize ConfigManager
        
        Args:
            data_storage: DataStorage instance
            config_type: Type of config ('alerts', 'smart_money', etc.)
        """
        self.data_storage = data_storage
        self.config_type = config_type
        
        # Map config types to load/save methods
        self._load_method = getattr(data_storage, f'load_{config_type}_config')
        self._save_method = getattr(data_storage, f'save_{config_type}_config')
    
    def get(self, *keys, default=None):
        """Get nested config value using dot notation
        
        Args:
            *keys: Nested keys to navigate (e.g., 'automation', 'take_profit_enabled')
            default: Default value if key doesn't exist
            
        Returns:
            Config value or default
        """
        config = self._load_method()
        value = config
        
        for key in keys:
            if isinstance(value, dict):
                value = value.get(key, {})
            else:
                return default
        
        return value if value != {} else default
    
    def set(self, *keys, value: Any):
        """Set nested config value using dot notation
        
        Args:
            *keys: Nested keys (e.g., 'automation', 'take_profit_value')
            value: Value to set
        """
        config = self._load_method()
        
        # Navigate/create nested structure
        current = config
        for key in keys[:-1]:
            if key not in current or not isinstance(current[key], dict):
                current[key] = {}
            current = current[key]
        
        # Set value
        current[keys[-1]] = value
        self._save_method(config)
    
    def update(self, *keys, **updates: Dict[str, Any]):
        """Update multiple values in nested section
        
        Args:
            *keys: Nested keys to navigate to section (e.g., 'automation')
            **updates: Key-value pairs to update
        """
        config = self._load_method()
        
        # Navigate/create nested structure
        current = config
        for key in keys:
            if key not in current:
                current[key] = {}
            elif not isinstance(current[key], dict):
                current[key] = {}
            current = current[key]
        
        # Update values
        current.update(updates)
        self._save_method(config)
    
    def get_section(self, *keys) -> Dict:
        """Get entire nested section as dictionary
        
        Args:
            *keys: Nested keys to navigate to section
            
        Returns:
            Dictionary with section contents
        """
        config = self._load_method()
        current = config
        
        for key in keys:
            if isinstance(current, dict):
                current = current.get(key, {})
            else:
                return {}
        
        return current if isinstance(current, dict) else {}

