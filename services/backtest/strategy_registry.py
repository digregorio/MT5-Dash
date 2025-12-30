"""Strategy Registry - Centralized configuration for backtest strategies

This module provides a registry pattern that allows adding new strategies
without modifying the BacktestEngine. Each strategy configuration defines:
- Timeframe requirements (context and entry)
- Indicator calculation methods
- Entry check method signature mapping
"""
import logging
import MetaTrader5 as mt5
from typing import Dict, Any, Optional, Callable
from datetime import timedelta

logger = logging.getLogger(__name__)


class StrategyConfig:
    """Configuration for a backtest-compatible strategy"""
    
    def __init__(
        self,
        strategy_type: str,
        context_timeframe: Optional[int],
        context_lookback: timedelta,
        context_indicator_method: Optional[str],
        entry_indicator_method: str,
        entry_df_name: str,
        context_df_name: Optional[str],
    ):
        """
        Args:
            strategy_type: 'mtf' (multi-timeframe) or 'single' (single timeframe)
            context_timeframe: MT5 timeframe constant for context data (None for single TF)
            context_lookback: How far back to fetch context data
            context_indicator_method: Method name on strategy to calculate context indicators
            entry_indicator_method: Method name on strategy to calculate entry indicators
            entry_df_name: Kwarg name for entry dataframe in check_entry()
            context_df_name: Kwarg name for context dataframe in check_entry()
        """
        self.strategy_type = strategy_type
        self.context_timeframe = context_timeframe
        self.context_lookback = context_lookback
        self.context_indicator_method = context_indicator_method
        self.entry_indicator_method = entry_indicator_method
        self.entry_df_name = entry_df_name
        self.context_df_name = context_df_name


# Registry of all supported strategies
STRATEGY_REGISTRY: Dict[str, StrategyConfig] = {
    'IVRStrategy': StrategyConfig(
        strategy_type='mtf',
        context_timeframe=mt5.TIMEFRAME_H4, # Default, overridden by instance config
        context_lookback=timedelta(days=20),
        context_indicator_method='calculate_context_indicators',
        entry_indicator_method='calculate_entry_indicators',
        entry_df_name='df_entry',
        context_df_name='df_context',
    ),
    'IVRScalpStrategy': StrategyConfig(
        strategy_type='mtf',
        context_timeframe=mt5.TIMEFRAME_M15,
        context_lookback=timedelta(days=5),
        context_indicator_method='calculate_context_indicators',
        entry_indicator_method='calculate_entry_indicators',
        entry_df_name='df_entry',
        context_df_name='df_context',
    ),
    'SMCLiquidityRaidsStrategy': StrategyConfig(
        strategy_type='mtf',
        context_timeframe=mt5.TIMEFRAME_H4,
        context_lookback=timedelta(days=35),  # 25 days warmup + buffer for 4H EMA stability
        context_indicator_method='calculate_context_indicators',
        entry_indicator_method='calculate_entry_indicators',
        entry_df_name='df_entry',
        context_df_name='df_context',
    ),
    'BTCLiquidationRaidStrategy': StrategyConfig(
        strategy_type='single',  # No external context - computes 4H internally from M15
        context_timeframe=None,
        context_lookback=timedelta(days=0),
        context_indicator_method=None,  # No external context indicators
        entry_indicator_method=None,    # Uses prepare_data() protocol instead
        entry_df_name='df_entry',
        context_df_name=None,
    ),
    'LMVProtocolStrategy': StrategyConfig(
        strategy_type='single',  # No external context - computes 4H internally from M15
        context_timeframe=None,
        context_lookback=timedelta(days=0),
        context_indicator_method=None,  # Vectorized in prepare_data()
        entry_indicator_method=None,    # Uses prepare_data() protocol
        entry_df_name='df_entry',
        context_df_name=None,
    ),
    'ORBInstitutionalStrategy': StrategyConfig(
        strategy_type='mtf',
        context_timeframe=mt5.TIMEFRAME_H4,
        context_lookback=timedelta(days=10),  # Less lookback needed than SMC
        context_indicator_method='calculate_context_indicators',
        entry_indicator_method='calculate_entry_indicators',
        entry_df_name='df_entry',
        context_df_name='df_context',
    ),
    'MeanReversionStrategy': StrategyConfig(
        strategy_type='single',  # No external context - single timeframe
        context_timeframe=None,
        context_lookback=timedelta(days=0),
        context_indicator_method=None,
        entry_indicator_method=None,  # Uses prepare_data() protocol
        entry_df_name='df_entry',
        context_df_name=None,
    ),
    'VolatilityBreakoutStrategy': StrategyConfig(
        strategy_type='single',  # No external context - single timeframe (H1)
        context_timeframe=None,
        context_lookback=timedelta(days=0),
        context_indicator_method=None,
        entry_indicator_method=None,  # Uses prepare_data() protocol
        entry_df_name='df_entry',
        context_df_name=None,
    ),
    'SMTDivergenceStrategy': StrategyConfig(
        strategy_type='single',  # DXY data handled internally via external_data_service
        context_timeframe=None,
        context_lookback=timedelta(days=0),
        context_indicator_method=None,
        entry_indicator_method=None,  # Uses prepare_data() protocol
        entry_df_name='df_entry',
        context_df_name=None,
    ),
}


def get_strategy_config(strategy) -> Optional[StrategyConfig]:
    """Get configuration for a strategy instance by its class name.
    
    Args:
        strategy: Strategy instance
        
    Returns:
        StrategyConfig if found, None otherwise
    """
    if strategy is None:
        return None
    class_name = type(strategy).__name__
    return STRATEGY_REGISTRY.get(class_name)


def is_registered_strategy(strategy) -> bool:
    """Check if a strategy is registered in the registry."""
    return get_strategy_config(strategy) is not None


def register_strategy(class_name: str, config: StrategyConfig):
    """Register a new strategy configuration.
    
    Args:
        class_name: The strategy class name (e.g., 'MyNewStrategy')
        config: StrategyConfig instance with all required metadata
    """
    STRATEGY_REGISTRY[class_name] = config
    logger.info(f"Registered strategy: {class_name}")
