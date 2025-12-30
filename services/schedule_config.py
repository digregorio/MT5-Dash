"""Strategy Schedule Configuration

Defines killzone hours for each strategy. Signals generated outside
the killzone are automatically discarded (not persisted or alerted).

Killzone hours are in NEW YORK timezone.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Tuple, Optional


@dataclass
class StrategySchedule:
    """Killzone schedule for a trading strategy."""
    
    class_name: str
    # List of (start_hour, end_hour) tuples in NY time
    # Empty list = always active (24h)
    killzone_hours: List[Tuple[int, int]] = field(default_factory=list)
    # Human-readable description
    description: str = ""
    
    def is_active(self, ny_hour: int) -> bool:
        """Check if strategy is active at given NY hour."""
        if not self.killzone_hours:
            return True  # No killzone = always active
        
        from core.time_service import TimeService
        for start, end in self.killzone_hours:
            if TimeService.is_time_between(start, end, current_ny_hour=ny_hour):
                return True
        return False


# =============================================================================
# STRATEGY SCHEDULES - Define killzones here
# =============================================================================

STRATEGY_SCHEDULES = {
    # Always active (24h strategies)
    "IVRStrategy": StrategySchedule(
        class_name="IVRStrategy",
        killzone_hours=[],  # Empty = 24h
        description="IVR: Always active (multi-timeframe confluence)"
    ),
    "IVRScalpStrategy": StrategySchedule(
        class_name="IVRScalpStrategy",
        killzone_hours=[],
        description="IVR Scalp: Always active"
    ),
    "VolatilityBreakoutStrategy": StrategySchedule(
        class_name="VolatilityBreakoutStrategy",
        killzone_hours=[],  # 24h - crypto trades around the clock
        description="Volatility Breakout: Always active (supports crypto 24/7)"
    ),
    
    # BTC/Crypto strategies - 24h (crypto markets never close)
    "BTCLiquidationRaidStrategy": StrategySchedule(
        class_name="BTCLiquidationRaidStrategy",
        killzone_hours=[],  # 24h - crypto trades around the clock
        description="BTC Liquidation: Always active (crypto 24/7)"
    ),
    
    # NY Session strategies (08:00-16:00 NY) - Forex only
    "SMCLiquidityRaidsStrategy": StrategySchedule(
        class_name="SMCLiquidityRaidsStrategy",
        killzone_hours=[(8, 16)],
        description="SMC Liquidity: NY Session 08:00-16:00"
    ),
    "LMVProtocolStrategy": StrategySchedule(
        class_name="LMVProtocolStrategy",
        killzone_hours=[(8, 16)],
        description="LMV Protocol: NY Session 08:00-16:00"
    ),
    
    # ORB Post-Open (09:45-16:00 NY) - starts after ORB forms
    "ORBInstitutionalStrategy": StrategySchedule(
        class_name="ORBInstitutionalStrategy",
        killzone_hours=[(10, 16)],  # 10:00 to be safe (ORB forms 09:30-09:45)
        description="ORB: Post-Open 10:00-16:00 NY"
    ),
    
    # Asia/Range Session (00:00-08:00 NY) - Mean reversion works in quiet markets
    "MeanReversionStrategy": StrategySchedule(
        class_name="MeanReversionStrategy",
        killzone_hours=[(0, 8), (20, 24)],  # Asia + late session
        description="Mean Reversion: Asia/Range 00:00-08:00, 20:00-24:00 NY"
    ),
}


from core.time_service import TimeService

def get_current_ny_hour() -> int:
    """Get current hour in New York timezone.
    
    Delegates to TimeService (Single Source of Truth).
    """
    return TimeService.get_current_ny_hour()



def is_strategy_active(class_name: str, ny_hour: Optional[int] = None) -> bool:
    """
    Check if a strategy should generate signals at the given hour.
    
    Args:
        class_name: Strategy class name (e.g., "IVRStrategy")
        ny_hour: Hour in NY time (0-23). If None, uses current time.
    
    Returns:
        True if strategy is active and signals should be generated.
    """
    if ny_hour is None:
        ny_hour = get_current_ny_hour()
    
    schedule = STRATEGY_SCHEDULES.get(class_name)
    if schedule is None:
        # Unknown strategy - default to always active
        return True
    
    return schedule.is_active(ny_hour)


def get_active_strategies(ny_hour: Optional[int] = None) -> List[str]:
    """Get list of strategy class names that are currently active."""
    if ny_hour is None:
        ny_hour = get_current_ny_hour()
    
    return [
        name for name, schedule in STRATEGY_SCHEDULES.items()
        if schedule.is_active(ny_hour)
    ]


def get_inactive_strategies(ny_hour: Optional[int] = None) -> List[str]:
    """Get list of strategy class names that are currently inactive."""
    if ny_hour is None:
        ny_hour = get_current_ny_hour()
    
    return [
        name for name, schedule in STRATEGY_SCHEDULES.items()
        if not schedule.is_active(ny_hour)
    ]
