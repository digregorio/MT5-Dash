"""Deprecated - Use IVRStrategy with SCALPING_IVR_MODE

This file is maintained for backward compatibility during refactoring.
It redirects all calls to the unified IVRStrategy class.
"""
from typing import Optional
from .strategy_ivr import IVRStrategy, IVRLiveAdapter, IVRSignal
from core.modes import SCALPING_IVR_MODE, ModeConfig
import logging

logger = logging.getLogger(__name__)

# Alias Signal for compatibility
IVRScalpSignal = IVRSignal

class IVRScalpStrategy(IVRStrategy):
    """Shim for backward compatibility"""
    def __init__(self, **kwargs):
        # Filter kwargs to remove legacy arguments that might not match
        # But for now, rely on ModeConfig to handle extra keys safely (it filters)
        super().__init__(config=SCALPING_IVR_MODE, **kwargs)
        logger.warning("IVRScalpStrategy is deprecated. Use IVRStrategy(config=SCALPING_IVR_MODE) instead.")

class IVRScalpLiveAdapter(IVRLiveAdapter):
    """Shim for backward compatibility"""
    def __init__(self, smart_money_service=None, **strategy_kwargs):
        super().__init__(smart_money_service, **strategy_kwargs)
        logger.warning("IVRScalpLiveAdapter is deprecated. Use IVRLiveAdapter instead.")
    
    def get_or_create_strategy(self, symbol: str, timeframe: int) -> IVRStrategy:
        """Force creation of Scalping Mode strategy regardless of timeframe"""
        key = f"{symbol}_{timeframe}"
        if key not in self.strategies:
            # Force config to be scalping mode
            # Merge kwargs with scalping defaults
            config = ModeConfig(**{**SCALPING_IVR_MODE.to_dict(), **self.strategy_kwargs})
            self.strategies[key] = IVRStrategy(config)
            logger.info(f"Created IVR strategy (SCALP FORCE) for {key}")
        return self.strategies[key]
