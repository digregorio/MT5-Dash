"""Sweep Reversal Map [Herman] — faithful Python port of the Pine v6 engine.

Detection per side (bearish/bullish) over CLOSED bars, mirroring the Pine
state machine:

* confirmed swing pivots (``swing_length`` bars on BOTH sides; the pivot bar
  is ``i - swing_length``);
* sweep of the latest pivot level (high/low beyond it by
  ``min_penetration_atr`` x ATR — penetration uses ``nz(atr)``, so a sweep
  can fire before the ATR warms up when the filter is 0);
* reclaim: the sweep bar (or any later bar) closes back on the safe side;
* confirmation: reclaimed AND close beyond the structure level captured from
  the PREVIOUS bars at sweep time (``lowest/highest`` over the
  ``structure_length`` bars before the sweep — no lookahead) AND a
  displacement body (|close-open| >= ``min_displacement_atr`` x ATR);
* expiry: more than ``max_confirmation_bars`` since the sweep drops the
  setup silently.

Only closed bars are evaluated, so nothing repaints. Pure functions: no
MT5, no I/O — the chart route recomputes from the cached bars on every
fetch.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from services.dema_supertrend_indicators import wilder_atr


def _f(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # drop NaN


def _zone(side: str, state: Dict[str, Any], confirmed: bool,
          confirmed_time: Optional[str]) -> Dict[str, Any]:
    return {
        "side": side,
        "start_time": state["start_time"],
        "pivot_time": state["pivot_time"],
        "level": state["level"],
        "extreme": state["extreme"],
        "confirmed": confirmed,
        "confirmed_time": confirmed_time,
    }


def detect_sweep_reversals(bars: List[Dict[str, Any]], *, swing_length: int = 5,
                           atr_length: int = 14, min_penetration_atr: float = 0.0,
                           structure_length: int = 3, max_confirmation_bars: int = 12,
                           min_displacement_atr: float = 0.2,
                           history_limit: int = 80) -> Dict[str, Any]:
    """Detect sweep/reclaim/structure-break reversal zones over closed bars."""
    n = len(bars)
    highs = [_f(b.get("high")) for b in bars]
    lows = [_f(b.get("low")) for b in bars]
    opens = [_f(b.get("open")) for b in bars]
    closes = [_f(b.get("close")) for b in bars]
    times = [str(b.get("time") or "") for b in bars]
    atr = wilder_atr(bars, atr_length) if bars else []

    # Structure levels from PREVIOUS bars only (Pine: ta.lowest(low, n)[1]).
    prior_low: List[Optional[float]] = [None] * n
    prior_high: List[Optional[float]] = [None] * n
    for i in range(structure_length, n):
        wl = lows[i - structure_length:i]
        wh = highs[i - structure_length:i]
        if all(v is not None for v in wl):
            prior_low[i] = min(wl)
        if all(v is not None for v in wh):
            prior_high[i] = max(wh)

    def fresh_state() -> Dict[str, Any]:
        return {"active": False, "reclaimed": False, "start_i": -1, "start_time": "",
                "pivot_time": "", "level": None, "extreme": None, "confirm_level": None}

    bear = fresh_state()
    bull = fresh_state()
    confirmed: List[Dict[str, Any]] = []

    latest_swing_high: Optional[float] = None
    latest_swing_high_time = ""
    swing_high_available = False
    latest_swing_low: Optional[float] = None
    latest_swing_low_time = ""
    swing_low_available = False

    for i in range(n):
        h, l, o, c = highs[i], lows[i], opens[i], closes[i]
        if h is None or l is None or o is None or c is None:
            continue
        a = atr[i] if i < len(atr) else None
        pen = (a or 0.0) * min_penetration_atr
        displacement = a is not None and abs(c - o) >= a * min_displacement_atr

        # -- confirmed pivots: candidate sits swing_length bars back
        ci = i - swing_length
        if ci >= swing_length:
            wh = highs[ci - swing_length:ci + swing_length + 1]
            if None not in wh and highs[ci] >= max(wh):
                latest_swing_high, latest_swing_high_time = highs[ci], times[ci]
                swing_high_available = True
            wl = lows[ci - swing_length:ci + swing_length + 1]
            if None not in wl and lows[ci] <= min(wl):
                latest_swing_low, latest_swing_low_time = lows[ci], times[ci]
                swing_low_available = True

        # -- bearish: sweep of the swing high -> reclaim -> close below structure
        if not bear["active"] and swing_high_available and latest_swing_high is not None \
                and prior_low[i] is not None and h >= latest_swing_high + pen:
            bear.update(active=True, reclaimed=c < latest_swing_high, start_i=i,
                        start_time=times[i], pivot_time=latest_swing_high_time,
                        level=latest_swing_high, extreme=h, confirm_level=prior_low[i])
            swing_high_available = False
        if bear["active"]:
            bear["extreme"] = max(bear["extreme"], h)
            bear["reclaimed"] = bear["reclaimed"] or c < bear["level"]
            if bear["reclaimed"] and c < bear["confirm_level"] and displacement:
                confirmed.append(_zone("bearish", bear, True, times[i]))
                bear = fresh_state()
            elif i - bear["start_i"] > max_confirmation_bars:
                bear = fresh_state()

        # -- bullish: sweep of the swing low -> reclaim -> close above structure
        if not bull["active"] and swing_low_available and latest_swing_low is not None \
                and prior_high[i] is not None and l <= latest_swing_low - pen:
            bull.update(active=True, reclaimed=c > latest_swing_low, start_i=i,
                        start_time=times[i], pivot_time=latest_swing_low_time,
                        level=latest_swing_low, extreme=l, confirm_level=prior_high[i])
            swing_low_available = False
        if bull["active"]:
            bull["extreme"] = min(bull["extreme"], l)
            bull["reclaimed"] = bull["reclaimed"] or c > bull["level"]
            if bull["reclaimed"] and c > bull["confirm_level"] and displacement:
                confirmed.append(_zone("bullish", bull, True, times[i]))
                bull = fresh_state()
            elif i - bull["start_i"] > max_confirmation_bars:
                bull = fresh_state()

    developing = {
        "bearish": _zone("bearish", bear, False, None) if bear["active"] else None,
        "bullish": _zone("bullish", bull, False, None) if bull["active"] else None,
    }
    return {"developing": developing, "confirmed": confirmed[-history_limit:]}
