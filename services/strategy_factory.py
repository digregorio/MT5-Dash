"""Strategy Factory Service"""
from typing import Dict, Any, Optional
from core.modes import AVAILABLE_MODES, ModeConfig
from services.smart_money_automation.strategy_ivr import IVRStrategy

class StrategyFactory:
    """Factory for creating strategy instances with proper configuration"""
    
    @staticmethod
    def get_available_strategies() -> Dict[str, str]:
        """Get list of available strategies (name -> display name)"""
        return {
            "IVRStrategy": "Institutional Value Reversal (IVR)",
            "IVRScalpStrategy": "IVR Scalping (M15/M1)",
            "SMCLiquidityRaidsStrategy": "SMC Liquidity Raids (4H/M15)",
            "BTCLiquidationRaidStrategy": "BTC Liquidation Raids (Crypto)"
        }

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

