"""Indicator Registry - Centralized configuration for alert indicators

This module provides a registry pattern that allows adding new indicators
without modifying the IndicatorScanner. Each indicator configuration defines:
- Default timeframe
- Lookback requirements  
- Scan interval for throttling
- Enabled state
"""
import logging
from typing import Dict, Optional, List, Type, TYPE_CHECKING
from dataclasses import dataclass, field
from datetime import timedelta

if TYPE_CHECKING:
    from core.protocols import Indicator

logger = logging.getLogger(__name__)


@dataclass
class IndicatorConfig:
    """Configuration for an indicator"""
    indicator_type: str               # 'divergence', 'pattern', 'level', etc.
    default_timeframe: int            # MT5 timeframe constant (e.g., mt5.TIMEFRAME_H1)
    lookback: timedelta               # How far back to fetch data
    scan_interval_s: float = 60.0     # Seconds between scans per symbol
    enabled_by_default: bool = True   # Whether enabled on first load
    description: str = ""             # Human-readable description
    alert_types: List[str] = field(default_factory=list)  # Possible alert types


# Registry of all supported indicators
# Key: class name, Value: IndicatorConfig
INDICATOR_REGISTRY: Dict[str, IndicatorConfig] = {}


def register_indicator(class_name: str, config: IndicatorConfig) -> None:
    """
    Register a new indicator configuration.
    
    Args:
        class_name: The indicator class name (e.g., 'DivergenceIndicator')
        config: IndicatorConfig instance with all required metadata
    """
    INDICATOR_REGISTRY[class_name] = config
    logger.info(f"Registered indicator: {class_name} ({config.indicator_type})")


def get_indicator_config(indicator: "Indicator") -> Optional[IndicatorConfig]:
    """
    Get configuration for an indicator instance by its class name.
    
    Args:
        indicator: Indicator instance
        
    Returns:
        IndicatorConfig if found, None otherwise
    """
    if indicator is None:
        return None
    class_name = type(indicator).__name__
    return INDICATOR_REGISTRY.get(class_name)


def get_all_indicators() -> Dict[str, IndicatorConfig]:
    """
    Get all registered indicator configurations.
    
    Returns:
        Dictionary of class_name -> IndicatorConfig
    """
    return INDICATOR_REGISTRY.copy()


def is_registered_indicator(indicator: "Indicator") -> bool:
    """Check if an indicator is registered in the registry."""
    return get_indicator_config(indicator) is not None
