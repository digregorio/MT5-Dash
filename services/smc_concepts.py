"""Single source of truth for SMC/ICT market-structure concepts (§5 / #11).

Two structure engines used to coexist with divergent primitives (swing windows,
ATR flavour, BOS rules): ``services.ict.engine`` (pure, closed-bar, tested,
causal replay) and ``services.smart_money_automation`` (pandas, stateful).
This module re-exports the canonical primitives backed by the ICT engine so
every consumer — alert worker, meta-filter, strategies, analytics — shares one
contract:

* swings: confirmed pivots (``n`` bars each side, no lookahead);
* structure: close beyond the last *confirmed* swing (BOS/CHoCH);
* ATR: Wilder's RMA of true range (per-bar series available);
* dealing range: equilibrium = 50 %, premium above, discount below, OTE 62–79 %.

New code must import from here, never re-implement swing/ATR/BOS locally.
"""
from __future__ import annotations

from typing import Any, Optional

from services.ict import engine as _ict

Bar = dict[str, Any]

OTE_LOW = 0.62
OTE_HIGH = 0.79


def bars_from_df(df) -> list[Bar]:
    """DataFrame with ``time, open, high, low, close`` (+optional ``volume``) → closed-bar dicts.

    Callers must pass closed bars only; the converter never invents timestamps
    (audit D-03) and drops rows without a time.
    """
    bars: list[Bar] = []
    if df is None or getattr(df, "empty", False):
        return bars
    get = df.get if hasattr(df, "get") else None
    for row in df.itertuples(index=False):
        rec = row._asdict() if hasattr(row, "_asdict") else {}
        time = rec.get("time")
        if time is None:
            continue
        try:
            bar_time = time.isoformat(timespec="seconds") if hasattr(time, "isoformat") else str(time)
        except Exception:
            continue
        bar: Bar = {"time": bar_time, "open": float(rec.get("open", 0) or 0),
                    "high": float(rec.get("high", 0) or 0), "low": float(rec.get("low", 0) or 0),
                    "close": float(rec.get("close", 0) or 0)}
        if get is not None and "volume" in (df.columns if hasattr(df, "columns") else []):
            try:
                bar["volume"] = float(rec.get("volume") or 0)
            except (TypeError, ValueError):
                pass
        bars.append(bar)
    return bars


def atr_wilder(bars: list[Bar], period: int = 14) -> float:
    """Canonical ATR (Wilder RMA). Replaces every local SMA-of-TR copy."""
    return _ict.atr(bars, period)


def atr_series(bars: list[Bar], period: int = 14) -> list[float]:
    """Per-bar Wilder ATR (regime-aware thresholds for FVG/displacement)."""
    return _ict.atr_series(bars, period)


def swings(bars: list[Bar], left: int = 3, right: int = 3) -> list[dict[str, Any]]:
    """Confirmed swing pivots (adopted only after ``right`` closed bars)."""
    return _ict.find_swings(bars, left, right)


def last_swing_levels(bars: list[Bar], left: int = 3, right: int = 3) -> dict[str, Any]:
    """Last confirmed swing high/low levels (pandas-filter friendly)."""
    out: dict[str, Any] = {"high": None, "low": None, "high_time": None, "low_time": None}
    for s in _ict.find_swings(bars, left, right):
        if s["kind"] == "high":
            out.update(high=s["price"], high_time=s["time"])
        else:
            out.update(low=s["price"], low_time=s["time"])
    return out


def structure_trend(bars: list[Bar], left: int = 3, right: int = 3) -> Optional[str]:
    """Current structure bias: ``bullish`` / ``bearish`` / None."""
    return _ict.market_structure(bars, _ict.find_swings(bars, left, right))["trend"]


def bias_from_df(df, left: int = 3, right: int = 3) -> Optional[str]:
    """Pandas entry point: trend of a closed-bar OHLC DataFrame."""
    return structure_trend(bars_from_df(df), left, right)


def equilibrium_bands(top: float, bottom: float,
                      ote_low: float = OTE_LOW, ote_high: float = OTE_HIGH) -> dict[str, Any]:
    """ICT dealing-range bands: equilibrium 50 %, premium above, discount below.

    Both OTE pockets are reported (long = discount pocket of an up-leg
    retracement, short = premium pocket of a down-leg) because trailing
    extremes carry no leg direction. Prefer ``ict.engine.dealing_range`` when
    the leg is known. Replaces the legacy 5 % premium/discount bands (D-05).
    """
    size = float(top) - float(bottom)
    if size <= 0:
        return {}
    eq = float(bottom) + size / 2
    return {
        "top": float(top), "bottom": float(bottom), "size": size,
        "equilibrium": eq,
        "premium": {"top": float(top), "bottom": eq},
        "discount": {"top": eq, "bottom": float(bottom)},
        "equilibrium_band": {"top": eq, "bottom": eq},
        "ote_long": {"top": float(top) - size * ote_low, "bottom": float(top) - size * ote_high},
        "ote_short": {"top": float(bottom) + size * ote_high, "bottom": float(bottom) + size * ote_low},
        "ote_low": ote_low, "ote_high": ote_high,
    }
