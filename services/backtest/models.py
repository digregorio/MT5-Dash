"""Backtest Models - Data structures for backtesting"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional, Tuple, Any

from services.backtest_contract import METRICS_VERSION, SHARPE_BASIS

@dataclass
class Trade:
    """Represents a simulated trade"""
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_time: datetime
    entry_price: float
    exit_time: Optional[datetime]
    exit_price: Optional[float]
    stop_loss: float
    take_profit: float
    volume: float
    profit: Optional[float] = None
    profit_pct: Optional[float] = None
    exit_reason: Optional[str] = None  # "TP", "SL", "END"
    duration: Optional[timedelta] = None
    # Contract v1: explicit exit kind and forced-end flag.
    exit_kind: Optional[str] = None  # "price", "signal", "end"
    forced_end: bool = False
    gap: bool = False


@dataclass
class BacktestResult:
    """Backtest results for a symbol"""
    symbol: str
    timeframe: str
    start_date: datetime
    end_date: datetime
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_profit: float
    total_profit_pct: float
    avg_profit: float
    avg_loss: float
    profit_factor: Optional[float]
    max_drawdown: float
    max_drawdown_pct: float
    trades: List[Trade]
    equity_curve: List[Tuple[datetime, float]]
    breakeven_trades: int = 0
    pf_state: Optional[str] = None
    # Legacy mirror of risk_stats["sharpe"], never an independent formula.
    sharpe_ratio: Optional[float] = None
    sharpe_basis: str = SHARPE_BASIS
    metrics_version: str = METRICS_VERSION
    sharpe_sample_days: int = 0
    risk_stats: Optional[dict[str, Any]] = None
    # Intrabar adverse excursion; never presented as observed close drawdown.
    max_ohlc_adverse_drawdown: Optional[float] = None
    # Additive execution/economics envelope; absent metadata is not verification.
    status: str = "succeeded"
    error: Optional[str] = None
    error_code: Optional[str] = None
    economics_version: Optional[str] = None
    economics_basis: Optional[str] = None
    economics_reason: Optional[str] = None
    evidence: Optional[str] = None
    evidence_scope: Optional[str] = None
    directional: Optional[bool] = None
    costs: str = "gross"
    spread_points: Optional[float] = None
    account_currency: Optional[str] = None
    symbol_info_snapshot: Optional[dict[str, Any]] = None
