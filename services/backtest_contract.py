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

from typing import Any, Dict, Iterable, List, Optional

CONTRACT_VERSION = "1"

_TIMEFRAME_MINUTES = {
    1: "M1", 5: "M5", 15: "M15", 30: "M30",
    60: "H1", 240: "H4", 1440: "D1",
    10080: "W1", 43200: "MN1",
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