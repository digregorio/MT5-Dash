"""Dynamic pairlist: filter the mapped universe by liquidity quality.

Four individually toggleable filters over data the worker already caches
(closed M15 bars, last tick): average volume, volatility band (ATR%), spread,
and range stability. Pure functions — no MT5, no store access; the caller feeds
bars and ticks. Fail-open by design: unscored symbols are kept, and the worker
falls back to the previous universe on any error.
"""
from __future__ import annotations

import statistics
from typing import Any, Optional

from services.ict.engine import atr as engine_atr


def metrics(symbol: str, bars: list[dict[str, Any]], tick: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Quality metrics for one symbol. Unknown values are None (never fabricated)."""
    out: dict[str, Any] = {"symbol": symbol, "bars": len(bars), "avg_volume": None,
                           "atr_pct": None, "spread_pct": None, "range_stability": None}
    if bars:
        volumes = [float(b["volume"]) for b in bars if b.get("volume") is not None]
        out["avg_volume"] = sum(volumes) / len(volumes) if volumes else None
        try:
            close = float(bars[-1]["close"])
            atr_value = engine_atr(bars)
            if close > 0 and atr_value > 0:
                out["atr_pct"] = atr_value / close * 100.0
        except (KeyError, TypeError, ValueError):
            pass
        ranges = [float(b["high"]) - float(b["low"]) for b in bars
                  if b.get("high") is not None and b.get("low") is not None]
        if ranges:
            mean_range = sum(ranges) / len(ranges)
            if mean_range > 0:
                cv = statistics.pstdev(ranges) / mean_range
                out["range_stability"] = max(0.0, min(1.0, 1.0 - cv))
    if tick:
        try:
            bid, ask = float(tick["bid"]), float(tick["ask"])
            mid = (bid + ask) / 2
            if mid > 0:
                out["spread_pct"] = (ask - bid) / mid * 100.0
        except (KeyError, TypeError, ValueError):
            pass
    return out


def _passes(m: dict[str, Any], *, min_avg_volume: float, atr_pct_band: tuple[float, float],
            max_spread_pct: float, min_range_stability: float) -> bool:
    """Only a KNOWN bad value drops a symbol: an unknown metric (None) passes —
    fail-open, so a cleared tick cache or a missing volume column never prunes."""
    avg_volume = m.get("avg_volume")
    if min_avg_volume > 0 and avg_volume is not None and avg_volume < min_avg_volume:
        return False
    atr_pct = m.get("atr_pct")
    if atr_pct is not None and not (atr_pct_band[0] <= atr_pct <= atr_pct_band[1]):
        return False
    spread_pct = m.get("spread_pct")
    if spread_pct is not None and spread_pct > max_spread_pct:
        return False
    stability = m.get("range_stability")
    if stability is not None and stability < min_range_stability:
        return False
    return True


def _quality_key(m: dict[str, Any]) -> tuple:
    """Best-first ranking: stable ranges, tight spread, deep volume, then symbol."""
    stability = m.get("range_stability")
    spread = m.get("spread_pct")
    volume = m.get("avg_volume")
    return (-(stability if stability is not None else -1.0),
            spread if spread is not None else float("inf"),
            -(volume if volume is not None else -1.0),
            m["symbol"])


def select(candidates: list[str], metrics_by_symbol: dict[str, dict[str, Any]], *,
           enabled: bool, max_symbols: int, watchlist: set[str],
           min_avg_volume: float, atr_pct_band: tuple[float, float],
           max_spread_pct: float, min_range_stability: float) -> list[str]:
    """The filtered, ranked, capped universe.

    Disabled → the candidates unchanged (the old hand-mapped slice; note the cap
    and filters do NOT apply with the pairlist off).
    Enabled → symbols that pass all thresholds, ranked best-first; the cap is
    applied to the ranked set only, so watchlist symbols and symbols without
    cached data keep their slot (fail-open). ``max_symbols=0`` means unlimited.
    """
    if not enabled:
        return list(candidates)
    scored: list[dict[str, Any]] = []
    kept: list[str] = []
    for symbol in candidates:
        m = metrics_by_symbol.get(symbol)
        if m is None or not m.get("bars"):
            kept.append(symbol)                    # cold start: cannot score, never drop
        elif _passes(m, min_avg_volume=min_avg_volume, atr_pct_band=atr_pct_band,
                     max_spread_pct=max_spread_pct, min_range_stability=min_range_stability):
            scored.append(m)
        elif symbol in watchlist:
            kept.append(symbol)                    # operator's explicit choice
    scored.sort(key=_quality_key)
    if not max_symbols:
        return [m["symbol"] for m in scored] + kept          # 0 = unlimited
    room = max(0, max_symbols - len(kept))                   # reserve slots for kept
    return [m["symbol"] for m in scored[:room]] + kept
