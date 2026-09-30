"""Core Mode Configurations"""
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, Optional
try:
    import MetaTrader5 as mt5
    _TF_H1 = mt5.TIMEFRAME_H1; _TF_H4 = mt5.TIMEFRAME_H4; _TF_M1 = mt5.TIMEFRAME_M1; _TF_M15 = mt5.TIMEFRAME_M15
except ImportError:
    mt5 = None  # type: ignore[assignment]
    # MT5 timeframe constants as plain ints — stable across broker builds
    _TF_H1 = 16385; _TF_H4 = 16386; _TF_M1 = 16388; _TF_M15 = 15

@dataclass
class ModeConfig:
    """Configuration for Strategy Modes"""
    name: str
    context_timeframe: int
    context_tf_label: str  # "H4", "M15"
    entry_timeframe: int
    entry_tf_label: str    # "M15", "M1"
    
    # Common Strategy Params
    swing_length: int = 20
    rsi_length: int = 14
    rsi_overbought: int = 70
    rsi_oversold: int = 30
    ema_length: int = 50
    warmup_bars: int = 500
    
    # Risk Management
    risk_reward_ratio: float = 3.0
    sl_tp_mode: str = "ATR-based"  # "Fixed R:R" or "ATR-based"
    atr_sl_mult: float = 1.5
    atr_tp_mult: float = 3.0
    atr_period: int = 14
    
    # Volatility Filter (Minimum ATR % of price to trade)
    # Default 0.15% (0.0015) is good for Swing, but too high for Scalping
    min_volatility_pct: float = 0.0015  
    
    # Metadata
    description: str = ""
    is_scalping: bool = False
    
    # Signal Generation Mode
    # True = Use idx=-2 (closed bar only, prevents repainting for breakout strategies)
    # False = Use idx=-1 (live bar, suitable for mean reversion catching wicks)
    requires_confirmed_close: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
        
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ModeConfig':
        # Filter keys that exist in the dataclass
        valid_keys = cls.__annotations__.keys()
        filtered_data = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered_data)

# --- Standard Presets ---


STANDARD_IVR_MODE = ModeConfig(
    name="Standard (H4/M15)",
    context_timeframe=_TF_H4,
    context_tf_label="H4",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=20,
    rsi_length=14,
    ema_length=50,
    warmup_bars=500,
    risk_reward_ratio=3.0,
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    min_volatility_pct=0.0015,
    description="Classic IVR strategy using H4 market structure context and M15 entry triggers.",
    is_scalping=False,
    requires_confirmed_close=True
)

SCALPING_IVR_MODE = ModeConfig(
    name="Scalping (M15/M1)",
    context_timeframe=_TF_M15,
    context_tf_label="M15",
    entry_timeframe=_TF_M1,
    entry_tf_label="M1",
    swing_length=10,
    rsi_length=7,
    ema_length=20,
    warmup_bars=200,
    risk_reward_ratio=2.0,
    atr_sl_mult=1.0,  # Tighter SL for scalping
    atr_tp_mult=2.0,
    min_volatility_pct=0.0002,  # 0.02% (2 pips) allows scalping in normal sessions
    description="Fast-paced IVR variant using M15 structure context and M1 rapid entries.",
    is_scalping=True,
    requires_confirmed_close=True
)

SMC_LIQUIDITY_MODE = ModeConfig(
    name="SMC Liquidity Raids (4H/M15)",
    context_timeframe=_TF_H4,
    context_tf_label="H4",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=50,          # Major swing (matches LuxAlgo)
    rsi_length=14,            # Not used
    ema_length=50,            # 4H EMA for macro bias
    warmup_bars=1700,         # Calculated: 4H EMA stabilization + swing lookback
    risk_reward_ratio=3.0,
    sl_tp_mode="Fixed R:R",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    description="Liquidity Raids: Asia sweeps + BOS/ChoCH entries (LuxAlgo-compatible).",
    is_scalping=False,
    requires_confirmed_close=True
)

# BTC Liquidation Raid Mode (Crypto-specific)
# Warmup: 200 H4 bars × 16 M15/H4 × 3 (convergence) = 9600 ≈ 10000
BTC_LIQUIDATION_RAID_MODE = ModeConfig(
    name="BTC Liquidation Raids (Crypto)",
    context_timeframe=_TF_H4,
    context_tf_label="H4",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=5,           # Fast local structure (5-bar rolling)
    rsi_length=14,            # Not used
    ema_length=200,           # 4H EMA 200 for macro trend
    warmup_bars=10000,        # Critical: 200 H4 × 16 × 3 for EMA convergence
    risk_reward_ratio=3.0,
    sl_tp_mode="Fixed R:R",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    description="BTC Liquidation Raids: PDH/PDL sweeps with ATR-based expansion filter (24/7 crypto markets).",
    is_scalping=False,
    requires_confirmed_close=True
)

# LMV Protocol Mode (Hybrid Mean-Reversion + Trend-Following)
# Uses 4H EMA 200 for macro bias (calculated internally from M15 data)
LMV_PROTOCOL_MODE = ModeConfig(
    name="LMV Protocol (4H/M15)",
    context_timeframe=_TF_H4,  # Internal resampling
    context_tf_label="4H",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=10,           # 10-bar swing for SL
    rsi_length=14,             # RSI divergence detection
    ema_length=200,            # 4H EMA 200 for macro trend
    warmup_bars=2000,          # EMA 200 convergence
    risk_reward_ratio=3.0,
    sl_tp_mode="ATR-based",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    description="LMV Protocol: PDL/PDH raids + RSI divergence entry + AVWAP exit (hybrid mean-reversion/trend-following).",
    is_scalping=False,
    requires_confirmed_close=True
)

# ORB Institutional Mode (Opening Range Breakout with Institutional Filters)
# Uses NY Open Range (09:30-09:45 EST) instead of Asia session
ORB_INSTITUTIONAL_MODE = ModeConfig(
    name="ORB Institutional (4H/M15)",
    context_timeframe=_TF_H4,
    context_tf_label="H4",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=5,            # Fast swing for rapid entries
    rsi_length=14,             # Not used
    ema_length=50,             # 4H EMA for macro bias
    warmup_bars=500,           # Reduced: no Asia session aggregation needed
    risk_reward_ratio=3.0,
    sl_tp_mode="Fixed R:R",
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    description="ORB Institutional: NY Open Range (09:30-09:45) breakout with RVOL + ATR filters.",
    is_scalping=False,
    requires_confirmed_close=True
)

# Mean Reversion Mode (Rubber Band Protocol)
# Counter-trend strategy for ranging markets
MEAN_REVERSION_MODE = ModeConfig(
    name="Mean Reversion (M15)",
    context_timeframe=_TF_M15,  # Single TF
    context_tf_label="M15",
    entry_timeframe=_TF_M15,
    entry_tf_label="M15",
    swing_length=20,            # BB period
    rsi_length=2,               # Connors RSI
    ema_length=20,              # SMA for exit target
    warmup_bars=100,            # ADX + BB warmup
    risk_reward_ratio=1.5,      # Lower R:R typical for MR
    sl_tp_mode="Dynamic",       # Exit at SMA touch
    atr_sl_mult=3.0,            # Emergency stop
    atr_tp_mult=1.0,            # Not used (dynamic exit)
    description="Mean Reversion: Bollinger + RSI(2) in ranging markets (ADX < 25).",
    is_scalping=False
)

# Volatility Breakout Mode (Kinetic Expansion Protocol)
# Momentum strategy that exploits compression-expansion cycles
VOLATILITY_BREAKOUT_MODE = ModeConfig(
    name="Volatility Breakout (H1)",
    context_timeframe=_TF_H1,
    context_tf_label="H1",
    entry_timeframe=_TF_H1,
    entry_tf_label="H1",
    swing_length=20,            # BB/KC period
    rsi_length=12,              # Momentum period
    ema_length=20,              # KC EMA
    warmup_bars=100,            # BB + KC warmup
    risk_reward_ratio=2.0,      # Trend-following R:R
    sl_tp_mode="Chandelier",    # ATR trailing
    atr_sl_mult=3.0,            # Chandelier multiplier
    atr_tp_mult=0,              # No fixed TP (trailing)
    description="Volatility Breakout: TTM Squeeze + Momentum Breakout with Chandelier Exit.",
    is_scalping=False,
    requires_confirmed_close=True  # Breakout strategies must use closed bars to avoid wick fakeouts
)

AVAILABLE_MODES = {
    "Standard (H4/M15)": STANDARD_IVR_MODE,
    "Scalping (M15/M1)": SCALPING_IVR_MODE,
    "SMC Liquidity Raids (4H/M15)": SMC_LIQUIDITY_MODE,
    "BTC Liquidation Raids (Crypto)": BTC_LIQUIDATION_RAID_MODE,
    "LMV Protocol (4H/M15)": LMV_PROTOCOL_MODE,
    "ORB Institutional (4H/M15)": ORB_INSTITUTIONAL_MODE,
    "Mean Reversion (M15)": MEAN_REVERSION_MODE,
    "Volatility Breakout (H1)": VOLATILITY_BREAKOUT_MODE
}

