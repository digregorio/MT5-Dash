"""Indicator Alert System - Registry and Scanner Services

This package provides infrastructure for indicator-based alerts that differ
from trading strategies. Indicators detect conditions and trigger notifications
without suggesting trade parameters (no SL/TP/Volume).

Components:
- indicator_registry: Registry pattern for indicator configurations
- indicator_scanner: Background scanner service
- divergence_indicator: Divergence detection indicator
"""

from .indicator_registry import (
    IndicatorConfig,
    INDICATOR_REGISTRY,
    register_indicator,
    get_indicator_config,
    get_all_indicators,
)
from .indicator_scanner import IndicatorScanner
from .divergence_indicator import (
    DivergenceIndicator,
    DivergenceConfig,
    DivergenceType,
)

__all__ = [
    # Registry
    'IndicatorConfig',
    'INDICATOR_REGISTRY', 
    'register_indicator',
    'get_indicator_config',
    'get_all_indicators',
    # Scanner
    'IndicatorScanner',
    # Divergence Indicator
    'DivergenceIndicator',
    'DivergenceConfig',
    'DivergenceType',
]

