"""Strategy Factory Service"""
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from core.modes import AVAILABLE_MODES, ModeConfig
from services.smart_money_automation.strategy_ivr import IVRStrategy


@dataclass
class StrategyMeta:
    """
    Centralized metadata for a trading strategy.

    ADD NEW STRATEGIES HERE - This is the ONLY place you need to update!
    The UI (sidebar checkboxes, diagnostics panel) will automatically pick up new strategies.
    """
    class_name: str       # e.g., "IVRStrategy"
    display_name: str     # e.g., "Institutional Value Reversal (IVR)"
    short_name: str       # e.g., "IVR" (for sidebar checkbox)
    icon: str             # e.g., "📊" (for diagnostics panel)
    session_key: str      # e.g., "strat_ivr" (for session state)
    # N7/ADR-6: certification for backtest. False until the causality gate
    # and strategy tests pass; only certified strategies appear in the UI.
    certified: bool = False
    deprecated: bool = False


# =============================================================================
# STRATEGY REGISTRY - Add new strategies here!
# =============================================================================
STRATEGY_REGISTRY: List[StrategyMeta] = [
    StrategyMeta(
        class_name="IVRStrategy",
        display_name="Institutional Value Reversal (IVR)",
        short_name="IVR",
        icon="📊",
        session_key="strat_ivr"
    ),
    StrategyMeta(
        class_name="IVRScalpStrategy",
        display_name="IVR Scalping (M15/M1)",
        short_name="IVR Scalp",
        icon="⚡",
        session_key="strat_ivr_scalp",
        deprecated=True,
    ),
    StrategyMeta(
        class_name="SMCLiquidityRaidsStrategy",
        display_name="SMC Liquidity Raids (4H/M15)",
        short_name="SMC Liquidity",
        icon="🏦",
        session_key="strat_smc"
    ),
    StrategyMeta(
        class_name="BTCLiquidationRaidStrategy",
        display_name="BTC Liquidation Raids (Crypto)",
        short_name="BTC Liquidation",
        icon="₿",
        session_key="strat_btc"
    ),
    StrategyMeta(
        class_name="LMVProtocolStrategy",
        display_name="LMV Protocol (Liquidity-Momentum-Value)",
        short_name="LMV Protocol",
        icon="🔺",
        session_key="strat_lmv"
    ),
    StrategyMeta(
        class_name="ORBInstitutionalStrategy",
        display_name="ORB Institutional (NY Open Breakout)",
        short_name="ORB",
        icon="🎯",
        session_key="strat_orb"
    ),
    StrategyMeta(
        class_name="MeanReversionStrategy",
        display_name="Mean Reversion (Rubber Band)",
        short_name="Mean Rev",
        icon="🔄",
        session_key="strat_mr"
    ),
    StrategyMeta(
        class_name="VolatilityBreakoutStrategy",
        display_name="Volatility Breakout (Squeeze)",
        short_name="Vol Break",
        icon="💥",
        session_key="strat_vb"
    ),
    StrategyMeta(
        class_name="SMTDivergenceStrategy",
        display_name="SMT Divergence (XAU/DXY)",
        short_name="SMT Div",
        icon="⚖️",
        session_key="strat_smt_div"
    ),
]


class StrategyFactory:
    """Factory for creating strategy instances with proper configuration"""
    
    @staticmethod
    def get_registry() -> List[StrategyMeta]:
        """Get the full strategy registry with all metadata."""
        return STRATEGY_REGISTRY

    @staticmethod
    def get_certified_strategies() -> Dict[str, str]:
        """Only certified strategies may run in backtest (ADR-6)."""
        return {m.class_name: m.display_name for m in STRATEGY_REGISTRY if m.certified and not m.deprecated}
    
    @staticmethod
    def get_available_strategies() -> Dict[str, str]:
        """Get list of available strategies (name -> display name)"""
        return {s.class_name: s.display_name for s in STRATEGY_REGISTRY}
    
    @staticmethod
    def get_ui_map() -> Dict[str, tuple]:
        """Get mapping for sidebar UI: class_name -> (short_name, session_key)"""
        return {s.class_name: (s.short_name, s.session_key) for s in STRATEGY_REGISTRY}
    
    @staticmethod
    def get_icons() -> Dict[str, str]:
        """Get icon mapping: class_name -> icon"""
        return {s.class_name: s.icon for s in STRATEGY_REGISTRY}
    
    @staticmethod
    def get_short_names() -> Dict[str, str]:
        """Get short name mapping: class_name -> short_name"""
        return {s.class_name: s.short_name for s in STRATEGY_REGISTRY}

    @staticmethod
    def create_strategy(strategy_name: str, mode_name: str = None, **overrides) -> Any:
        """
        Create a strategy instance.
        
        Args:
            strategy_name: Name of the strategy class (e.g. "IVRStrategy")
            mode_name: Name of the mode (e.g. "Standard (H4/M15)")
            **overrides: Configuration overrides
        
        Returns:
            Strategy instance
        """
        
        # LMV Protocol Strategy (Liquidity-Momentum-Value)
        if "LMVProtocol" in strategy_name or "LMV" in strategy_name:
            from services.smart_money_automation.strategy_lmv_protocol import LMVProtocolStrategy
            from core.modes import LMV_PROTOCOL_MODE
            
            config = LMV_PROTOCOL_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            return LMVProtocolStrategy(config, **overrides)
        
        # BTC Liquidation Raid Strategy (Crypto)
        if "BTCLiquidation" in strategy_name:
            from services.smart_money_automation.strategy_btc_liquidation_raid import BTCLiquidationRaidStrategy
            from core.modes import BTC_LIQUIDATION_RAID_MODE
            
            config = BTC_LIQUIDATION_RAID_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            # Handle expansion_mode override
            expansion_mode = overrides.pop('expansion_mode', 'ATR')
            return BTCLiquidationRaidStrategy(config, expansion_mode=expansion_mode, **overrides)
        
        # ORB Institutional Strategy (NY Open Range Breakout)
        if "ORB" in strategy_name or "ORBInstitutional" in strategy_name:
            from services.smart_money_automation.strategy_orb_institutional import ORBInstitutionalStrategy
            from core.modes import ORB_INSTITUTIONAL_MODE
            
            config = ORB_INSTITUTIONAL_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            return ORBInstitutionalStrategy(config, **overrides)
        
        # Mean Reversion Strategy (Rubber Band Protocol)
        if "MeanReversion" in strategy_name or "Mean Rev" in strategy_name:
            from services.smart_money_automation.strategy_mean_reversion import MeanReversionStrategy
            from core.modes import MEAN_REVERSION_MODE
            
            config = MEAN_REVERSION_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            return MeanReversionStrategy(config, **overrides)
        
        # Volatility Breakout Strategy (Kinetic Expansion Protocol)
        if "VolatilityBreakout" in strategy_name or "Vol Break" in strategy_name:
            from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy
            from core.modes import VOLATILITY_BREAKOUT_MODE
            
            config = VOLATILITY_BREAKOUT_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            return VolatilityBreakoutStrategy(config, **overrides)
        
        # SMT Divergence Strategy (XAU/DXY Correlation)
        if "SMTDivergence" in strategy_name or "SMT Div" in strategy_name:
            from services.smart_money_automation.strategy_smt_divergence import SMTDivergenceStrategy, SMT_DIVERGENCE_CONFIG
            
            config = SMT_DIVERGENCE_CONFIG
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            # Extract special parameters
            import config as project_config
            dxy_symbol = overrides.pop('dxy_symbol', project_config.DXY_SYMBOL)
            external_data_service = overrides.pop('external_data_service', None)
            
            return SMTDivergenceStrategy(
                config, 
                dxy_symbol=dxy_symbol,
                external_data_service=external_data_service,
                **overrides
            )
        
        # SMC Liquidity Raids Strategy
        if "SMCLiquidity" in strategy_name:
            from services.smart_money_automation.strategy_smc_liquidity import SMCLiquidityRaidsStrategy
            from core.modes import SMC_LIQUIDITY_MODE
            
            config = SMC_LIQUIDITY_MODE
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
                
            return SMCLiquidityRaidsStrategy(config, **overrides)
        
        # IVR Strategy
        if "IVR" in strategy_name:
            config = None
            if mode_name and mode_name in AVAILABLE_MODES:
                config = AVAILABLE_MODES[mode_name]
            
            # If no specific mode requested, try to infer or default
            if config is None:
                # Default to Standard if not specified
                from core.modes import STANDARD_IVR_MODE
                config = STANDARD_IVR_MODE
                
            return IVRStrategy(config, **overrides)
            
        # Support for other strategies can be added here
        
        return None


    @staticmethod
    def get_available_modes() -> Dict[str, ModeConfig]:
        return AVAILABLE_MODES

