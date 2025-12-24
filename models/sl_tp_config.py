"""Stop Loss / Take Profit Configuration Models

Provides data models for configurable TP/SL settings in backtesting and live trading.
Supports Fixed R:R and ATR-based modes.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SLTPConfig:
    """
    Stop Loss / Take Profit Configuration.
    
    Modes:
        - fixed_rr: Use fixed risk:reward ratio. SL from structure, TP = SL * ratio.
        - atr_based: Use ATR multipliers. SL = ATR * sl_mult, TP = ATR * tp_mult.
    """
    mode: str = "fixed_rr"  # "fixed_rr" | "atr_based"
    
    # Fixed R:R mode settings
    risk_reward_ratio: float = 3.0
    
    # ATR mode settings
    atr_period: int = 14
    sl_atr_multiplier: float = 1.5  # SL = ATR * 1.5
    tp_atr_multiplier: float = 4.5  # TP = ATR * 4.5 (maintains ~3:1 R:R)
    
    @classmethod
    def from_dict(cls, data: dict) -> 'SLTPConfig':
        """Create config from dictionary (e.g., from UI params)"""
        mode = data.get('sl_tp_mode', 'fixed_rr')
        
        return cls(
            mode=mode,
            risk_reward_ratio=data.get('risk_reward', 3.0),
            atr_period=data.get('atr_period', 14),
            sl_atr_multiplier=data.get('sl_atr_mult', 1.5),
            tp_atr_multiplier=data.get('tp_atr_mult', 4.5)
        )
    
    def to_dict(self) -> dict:
        """Convert to dictionary for serialization"""
        return {
            'mode': self.mode,
            'risk_reward_ratio': self.risk_reward_ratio,
            'atr_period': self.atr_period,
            'sl_atr_multiplier': self.sl_atr_multiplier,
            'tp_atr_multiplier': self.tp_atr_multiplier
        }


@dataclass 
class TradeRecord:
    """
    Detailed trade record for persistent backtest reports.
    
    Includes all information needed to reconstruct the trade:
    - Entry/exit prices and times
    - TP/SL levels
    - PnL in USD (calculated with lot size and leverage)
    """
    entry_time: str  # ISO format string
    exit_time: str   # ISO format string
    action: str      # "BUY" | "SELL"
    entry_price: float
    exit_price: float
    stop_loss: float
    take_profit: float
    exit_reason: str  # "TP" | "SL" | "EOD" (end of data)
    pnl_pips: float
    pnl_usd: float
    duration_minutes: int = 0
    
    @classmethod
    def from_trade(cls, trade, lot_size: float = 0.01, 
                   pip_value: float = 0.10) -> 'TradeRecord':
        """
        Create TradeRecord from BacktestTrade.
        
        Args:
            trade: BacktestTrade object
            lot_size: Trading lot size (default 0.01 = mini lot)
            pip_value: Value per pip for lot size (default $0.10 for mini lot)
        """
        entry_price = trade.entry_price
        exit_price = trade.exit_price or entry_price
        
        # Calculate pips (assuming standard pairs, not JPY)
        if trade.action == "BUY":
            pnl_pips = (exit_price - entry_price) * 10000
        else:
            pnl_pips = (entry_price - exit_price) * 10000
        
        # Scale pip value by lot size ratio (0.01 lot = 0.10/pip)
        actual_pip_value = pip_value * (lot_size / 0.01)
        pnl_usd = pnl_pips * actual_pip_value
        
        # Calculate duration
        duration = 0
        if trade.duration:
            duration = int(trade.duration.total_seconds() / 60)
        
        return cls(
            entry_time=trade.entry_time.isoformat() if trade.entry_time else "",
            exit_time=trade.exit_time.isoformat() if trade.exit_time else "",
            action=trade.action,
            entry_price=entry_price,
            exit_price=exit_price,
            stop_loss=trade.stop_loss,
            take_profit=trade.take_profit,
            exit_reason=trade.exit_reason or "EOD",
            pnl_pips=round(pnl_pips, 1),
            pnl_usd=round(pnl_usd, 2),
            duration_minutes=duration
        )
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization"""
        return {
            'entry_time': self.entry_time,
            'exit_time': self.exit_time,
            'action': self.action,
            'entry_price': self.entry_price,
            'exit_price': self.exit_price,
            'stop_loss': self.stop_loss,
            'take_profit': self.take_profit,
            'exit_reason': self.exit_reason,
            'pnl_pips': self.pnl_pips,
            'pnl_usd': self.pnl_usd,
            'duration_minutes': self.duration_minutes
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> 'TradeRecord':
        """Create from dictionary"""
        return cls(**data)
