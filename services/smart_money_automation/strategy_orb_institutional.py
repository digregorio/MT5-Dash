"""ORB Institutional Strategy - Opening Range Breakout with Institutional Filters

This strategy extends SMCLiquidityRaidsStrategy with NY Open Range (09:30-09:45 EST)
instead of Asia session for liquidity range detection.

Key Features:
- Uses first M15 candle of NY session (09:30) as the Opening Range
- Time-of-Day RVOL filter (volume vs average @ same time)
- ATR Amplitude veto (exhaustion if range > 1.5×ATR, noise if < 0.2×ATR)
- Reuses all SMC logic: macro bias, MSS trigger, FVG confirmation

Author: AI Quant Developer
Strategy Version: 1.0
"""

from typing import Optional
from core.modes import ModeConfig
from services.smart_money_automation.strategy_smc_liquidity import (
    SMCLiquidityRaidsStrategy,
    SMCLiquiditySignal
)


# Default configuration for ORB Institutional Strategy
ORB_INSTITUTIONAL_CONFIG = ModeConfig(
    name="ORB Institutional (4H/M15)",
    context_timeframe=16388,  # mt5.TIMEFRAME_H4
    context_tf_label="H4",
    entry_timeframe=16385,    # mt5.TIMEFRAME_M15
    entry_tf_label="M15",
    swing_length=5,           # Fast swing for rapid entries
    rsi_length=14,            # Not used
    ema_length=50,            # 4H EMA for macro bias
    warmup_bars=500,          # Reduced: no Asia session aggregation needed
    risk_reward_ratio=3.0,
    sl_tp_mode="Fixed R:R",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    description="ORB Institutional: NY Open Range (09:30-09:45) breakout with RVOL + ATR filters.",
    is_scalping=False,
    requires_confirmed_close=True
)


class ORBInstitutionalStrategy(SMCLiquidityRaidsStrategy):
    """ORB Strategy extending SMC Liquidity with NY Open Range.
    
    Uses inheritance to reuse all SMC logic while forcing range_mode="NY_OPEN".
    This enables:
    - Separate alerts and signals from SMC Liquidity
    - Independent strategy registration in UI
    - Dedicated diagnostics with ORB-specific filter reasons
    """
    
    def __init__(self, config: ModeConfig = None, **overrides):
        """Initialize ORB strategy with NY_OPEN range mode.
        
        Args:
            config: ModeConfig object (defaults to ORB_INSTITUTIONAL_CONFIG)
            **overrides: Override any config values
        """
        base_config = config or ORB_INSTITUTIONAL_CONFIG
        
        # Force ORB-specific settings:
        # - range_mode="NY_OPEN": Use 09:30-09:45 Opening Range instead of Asia
        # - use_simple_swing=True: Use 5-bar swing for faster entries
        super().__init__(
            config=base_config,
            range_mode="NY_OPEN",
            use_simple_swing=True,
            use_fvg_confirmation=True,  # Keep FVG filter
            **overrides
        )
    
    @property
    def name(self) -> str:
        return f"ORB Institutional ({self.config.name})"
    
    @property
    def description(self) -> str:
        return "Opening Range Breakout: NY Open (09:30-09:45 EST) with RVOL + ATR filters"
    
    def diagnose_entry(self, df_entry, idx: int = -1):
        """Diagnose entry with ORB-specific filter reasons.
        
        Overrides parent to provide ORB-specific diagnostic messages.
        """
        from services.smart_money_automation.models import DiagnosticResult
        import pandas as pd
        import numpy as np
        
        # Track passed conditions for complete diagnostics
        passed = []
        
        if df_entry is None or idx >= len(df_entry):
            return DiagnosticResult(False, "Data", "No data available", passed_conditions=passed)
            
        if idx < 0:
            idx = len(df_entry) + idx
            
        bar = df_entry.iloc[idx]
        ts = pd.to_datetime(bar['time'])
        
        context_values = {
            "time": ts.strftime("%Y-%m-%d %H:%M"),
            "range_mode": "NY_OPEN (ORB)",
            "close": bar['close']
        }
        
        # 1. Check ORB formed
        orb_high = bar.get('orb_high', np.nan)
        orb_low = bar.get('orb_low', np.nan)
        context_values['orb_high'] = orb_high
        context_values['orb_low'] = orb_low
        
        if pd.isna(orb_high) or pd.isna(orb_low):
            return DiagnosticResult(
                False, "ORB Range",
                "Waiting for NY Open Range (09:30-09:45 EST) to form",
                details=context_values,
                passed_conditions=passed
            )
        passed.append(f"ORB Range: H={orb_high:.5f} L={orb_low:.5f}")
        
        # 2. Check ORB Killzone (09:45-16:00 NY)
        in_orb_killzone = bar.get('in_orb_killzone', False)
        ny_hour = bar.get('ny_hour', 0)
        ny_minute = bar.get('ny_minute', 0)
        context_values['in_orb_killzone'] = in_orb_killzone
        context_values['ny_time'] = f"{ny_hour:02d}:{ny_minute:02d}"
        
        if not in_orb_killzone:
            return DiagnosticResult(
                False, "ORB Killzone",
                f"Outside ORB Killzone (09:45-16:00 NY). Current: {ny_hour:02d}:{ny_minute:02d}",
                details=context_values,
                passed_conditions=passed
            )
        passed.append(f"ORB Killzone: {ny_hour:02d}:{ny_minute:02d} NY")
        
        # 3. Check ATR Amplitude Veto
        orb_range = bar.get('orb_range', 0)
        atr = bar.get('atr', 0)
        orb_exhaustion = bar.get('orb_exhaustion_veto', False)
        orb_noise = bar.get('orb_noise_veto', False)
        
        context_values['orb_range'] = round(orb_range, 5) if orb_range else None
        context_values['atr'] = round(atr, 5) if atr else None
        
        if orb_exhaustion:
            return DiagnosticResult(
                False, "ATR Amplitude",
                f"ORB Range {orb_range:.5f} > 1.5×ATR {atr*1.5:.5f} (Exhaustion - move already happened)",
                details=context_values,
                passed_conditions=passed
            )
        
        if orb_noise:
            return DiagnosticResult(
                False, "ATR Amplitude",
                f"ORB Range {orb_range:.5f} < 0.2×ATR {atr*0.2:.5f} (Noise - no direction)",
                details=context_values,
                passed_conditions=passed
            )
        passed.append(f"ATR Amplitude OK: Range {orb_range:.5f}")
        
        # 4. Check RVOL
        rvol_tod = bar.get('rvol_tod', 1.0)
        orb_rvol_valid = bar.get('orb_rvol_valid', True)
        context_values['rvol_tod'] = round(rvol_tod, 2)
        
        if not orb_rvol_valid:
            return DiagnosticResult(
                False, "RVOL",
                f"Time-of-Day RVOL {rvol_tod:.2f} < 1.5 threshold (Low volume for this time)",
                details=context_values,
                passed_conditions=passed
            )
        passed.append(f"RVOL OK: {rvol_tod:.2f}")
        
        # 5. Check ORB Breakout
        orb_break_long = bar.get('orb_break_long', False)
        orb_break_short = bar.get('orb_break_short', False)
        current_close = bar['close']
        
        context_values['orb_break_long'] = orb_break_long
        context_values['orb_break_short'] = orb_break_short
        
        if not orb_break_long and not orb_break_short:
            if current_close <= orb_high and current_close >= orb_low:
                return DiagnosticResult(
                    False, "ORB Breakout",
                    f"Price {current_close:.5f} inside ORB range [{orb_low:.5f}, {orb_high:.5f}]",
                    details=context_values,
                    passed_conditions=passed
                )
            else:
                return DiagnosticResult(
                    False, "ORB Breakout",
                    "Breakout detected but filters not passed (RVOL or ATR veto)",
                    details=context_values,
                    passed_conditions=passed
                )
        
        # Breakout confirmed
        direction = "Long" if orb_break_long else "Short"
        passed.append(f"ORB Breakout {direction}")
        
        # 6. Delegate to parent for MSS/FVG checks
        # Parent's diagnose_entry will add its own passed conditions
        parent_result = super().diagnose_entry(df_entry, idx)
        
        # Merge our passed conditions with parent's
        if hasattr(parent_result, 'passed_conditions') and parent_result.passed_conditions:
            combined_passed = passed + parent_result.passed_conditions
        else:
            combined_passed = passed
        
        # Return result with combined passed conditions
        return DiagnosticResult(
            success=parent_result.success,
            stage=parent_result.stage,
            message=parent_result.message,
            details={**context_values, **(parent_result.details or {})},
            passed_conditions=combined_passed
        )
