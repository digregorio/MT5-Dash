"""Canonical backtest contract (F0').

Pure module: no MetaTrader5 import, no I/O. It owns timeframe normalization,
trade classification, canonical statistics and structured run envelopes.
The engine MT5 package imports MetaTrader5 through ``services/backtest/__init__``,
so this module deliberately lives outside it.

Semantics (contract v1, plan section 5):
* rates are fractions; WIN > 0, LOSS < 0, BE == 0;
* UNRATED (no stop) and OPEN stay outside W/L/BE;
* END/forced_end stays outside canonical stats;
* profit_factor is None when there are no losses (never gross_loss = 1).
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

CONTRACT_VERSION = "1"
SHARPE_BASIS = "observed_daily_close_252_rf0"
METRICS_VERSION = "2"
SHARPE_MIN_RETURNS = 30
SHARPE_MIN_TRADES = 10

_TIMEFRAME_MINUTES = {
    1: "M1", 5: "M5", 15: "M15", 30: "M30",
    60: "H1", 240: "H4", 1440: "D1",
    10080: "W1", 43200: "MN1",
}


def _daily_points(equity_curve: List[Tuple[datetime, float]]) -> List[Tuple[datetime, float]]:
    if not equity_curve:
        return []
    first_ts, first_equity = equity_curve[0]
    last = {}
    for ts, equity in equity_curve:
        day = ts.date()
        if day not in last or ts >= last[day][0]:
            last[day] = (ts, equity)
    points = [last[day] for day in sorted(last)]
    # S1: preserve the initial balance as E0 instead of letting the first
    # day's close replace it. E0 is the anchor of the first return, not a
    # standalone return observation.
    if points and first_ts.date() == points[0][0].date() and first_ts < points[0][0]:
        return [(first_ts, first_equity)] + points
    return points


def _sharpe_value(returns: List[float], rf_annual: float) -> Optional[float]:
    """Shared formula: excess mean / sample stdev * sqrt(252)."""
    if len(returns) < 2:
        return None
    rf_daily = rf_annual / 252.0
    excess = [value - rf_daily for value in returns]
    deviation = statistics.stdev(excess)
    if deviation == 0.0:
        return None
    return statistics.fmean(excess) / deviation * math.sqrt(252)


def daily_sharpe(equity_curve: List[Tuple[datetime, float]]) -> Optional[float]:
    """Pure daily-close Sharpe math (rf=0, ddof=1, sqrt(252))."""
    points = _daily_points(equity_curve)
    if any(not math.isfinite(equity) or equity <= 0 for _, equity in points):
        return None
    returns = [b[1] / a[1] - 1 for a, b in zip(points, points[1:])]
    return _sharpe_value(returns, 0.0)


def sharpe_v1(equity_points: List[Tuple[datetime, float]], *, unit: str = "money",
              closed_trades: int = 0, rf_annual: float = 0.0) -> Optional[Dict[str, Any]]:
    """Return the S7 risk_stats envelope, or None outside the money unit.

    Null values always carry an explicit state; only ``ok`` is ranking-eligible.
    The helper never raises on empty, short or invalid input.
    """
    if unit != "money":
        return None

    points = _daily_points(equity_points)
    valid_equity = all(math.isfinite(equity) and equity > 0 for _, equity in points)
    returns = ([b[1] / a[1] - 1 for a, b in zip(points, points[1:])]
               if valid_equity else [])
    flat_fraction = (sum(1 for value in returns if value == 0.0) / len(returns)
                     if returns else 0.0)
    value: Optional[float] = None

    if not valid_equity:
        state = "non_positive_equity"
    elif closed_trades == 0:
        state = "no_trades"
    elif len(returns) < 2:
        state = "zero_variance"
    elif len(returns) < SHARPE_MIN_RETURNS or closed_trades < SHARPE_MIN_TRADES:
        state = "insufficient_sample"
    else:
        value = _sharpe_value(returns, float(rf_annual))
        if value is None:
            state = "zero_variance"
        elif flat_fraction > 0.5:
            state = "degenerate_flat"
        else:
            state = "ok"

    if value is not None:
        value = round(value, 3)
        if value == 0:
            value = 0.0

    return {
        "sharpe": value if state in {"ok", "degenerate_flat"} else None,
        "sharpe_state": state,
        "n_returns": len(returns),
        "rf_annual": float(rf_annual),
        "flat_fraction": flat_fraction,
        "annualisation_days": 252,
        "stdev_ddof": 1,
        "equity_basis": "money",
        "sampling": "daily_last_bar",
    }


def normalize_timeframe(value: Any) -> str:
    """Normalize MT5/int/string timeframes to a canonical label (M15, H1...)."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minutes = int(value)
        return _TIMEFRAME_MINUTES.get(minutes, str(minutes))
    text = str(value).strip().upper()
    if not text:
        return ""
    if text.isdigit():
        return _TIMEFRAME_MINUTES.get(int(text), text)
    return text


def _result_value(trade: Dict[str, Any], unit: str) -> Optional[float]:
    """Read the trade result in the declared unit; None means UNRATED.

    For R, a trade without stop must say so via ``r_reason``; a zero R without
    that reason is a legitimate breakeven. For currency, ``profit`` is used.
    """
    if unit == "R":
        if trade.get("r_reason") == "no_stop":
            return None
        value = trade.get("r_multiple", trade.get("profit_r"))
        if value is None and trade.get("r_reason"):
            return None
        return None if value is None else float(value)
    value = trade.get("profit", trade.get("profit_money"))
    return None if value is None else float(value)


def _is_forced_end(trade: Dict[str, Any]) -> bool:
    return (
        trade.get("exit_reason") == "END"
        or trade.get("exit_kind") == "end"
        or bool(trade.get("forced_end"))
        or trade.get("status") == "cancelled"
    )


def _is_open(trade: Dict[str, Any]) -> bool:
    return trade.get("status") == "open" or (
        trade.get("exit_price") is None and trade.get("status") not in {"closed", "cancelled", "invalid"}
    )


def classify_trades(trades: Iterable[Dict[str, Any]], *, unit: str = "R") -> Dict[str, Any]:
    """Classify trades and compute canonical statistics.

    Returns a JSON-serializable dict with ``unit``. Counts of every category are
    always published. ``win_rate`` is None when the W/L denominator is zero;
    ``profit_factor`` is None whenever gross loss is zero, with ``pf_state``.
    """
    unit = str(unit or "R")
    wins = losses = breakeven = unrated = forced_end = open_trades = 0
    gross_win = gross_loss = total = 0.0

    for trade in trades:
        if not isinstance(trade, dict):
            continue
        if _is_forced_end(trade):
            forced_end += 1
            continue
        if _is_open(trade) or trade.get("status") in {"invalid", "cancelled"}:
            open_trades += 1 if _is_open(trade) else 0
            continue
        value = _result_value(trade, unit)
        if value is None:
            unrated += 1
            continue
        total += value
        if value > 0:
            wins += 1
            gross_win += value
        elif value < 0:
            losses += 1
            gross_loss += abs(value)
        else:
            breakeven += 1

    closed_trades = wins + losses + breakeven
    rated = wins + losses
    win_rate = wins / rated if rated else None
    if rated == 0:
        pf_state = "no_trades" if (closed_trades == 0 and unrated == 0) else "all_breakeven"
    elif losses == 0:
        pf_state = "no_losses"
    else:
        pf_state = "ok"
    profit_factor = gross_win / gross_loss if gross_loss > 0 else None

    stats = {
        "unit": unit,
        "closed_trades": closed_trades,
        "open_trades": open_trades,
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "unrated": unrated,
        "forced_end": forced_end,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "pf_state": pf_state,
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "total": total,
    }
    if unit == "R":
        stats["total_r"] = total
    return stats


def _base_envelope(*, status: str, symbol: str, timeframe: Any, strategy: str,
                   unit: str, error: Optional[Dict[str, str]]) -> Dict[str, Any]:
    return {
        "run_id": None,
        "status": status,
        "error": error,
        "strategy": strategy,
        "symbol": symbol,
        "timeframe": normalize_timeframe(timeframe),
        "unit": unit,
        "progress": 100 if status in {"succeeded", "failed"} else 0,
        "canonical_stats": classify_trades([], unit=unit),
        "native_stats": {},
        "versions": {},
        "params": {},
        "warnings": [],
    }


def failed_run(code: str, message: str, *, symbol: str = "", timeframe: Any = "",
               strategy: str = "", unit: str = "R") -> Dict[str, Any]:
    """A failed run envelope. Never a line of zeros pretending success."""
    return _base_envelope(
        status="failed", symbol=symbol, timeframe=timeframe, strategy=strategy,
        unit=unit, error={"code": str(code), "message": str(message)},
    )


def empty_run(*, symbol: str = "", timeframe: Any = "", strategy: str = "",
              unit: str = "R") -> Dict[str, Any]:
    """Legitimate zero-trade run."""
    return _base_envelope(
        status="succeeded", symbol=symbol, timeframe=timeframe,
        strategy=strategy, unit=unit, error=None,
    )


def ranking_key(*, strategy: str, symbol: str, timeframe: Any, direction: str) -> str:
    return "|".join([str(strategy), str(symbol), normalize_timeframe(timeframe), str(direction)])


def adhesion_key(*, symbol: str, timeframe: Any, direction: str) -> str:
    """Canonical adhesion key (session/killzone only when populated)."""
    tf = normalize_timeframe(timeframe)
    return "|".join([str(symbol), tf, str(direction)]) if tf else f"{symbol}|{direction}"