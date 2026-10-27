"""PO3 / AMD phase classifier (Accumulation → Manipulation → Distribution).

Labels the classic ICT "Power of Three" sequence on top of the elements the
engine already detects — no new market data, pure classification:

* **Accumulation** — a compression window before the sweep: N consecutive bars
  whose total range is small relative to ATR. The sweep must break OUT of this
  window (that is what makes it manipulation instead of noise).
* **Manipulation** — the liquidity raid itself: wick beyond the pool, close
  back inside (the engine's sweep definition).
* **Distribution** — the expansion leg: displacement + FVG + MSS away from the
  pool, in the opposite direction of the sweep.

``sequence_ok`` answers "did this setup actually follow the theory": full
accumulation → manipulation → distribution. Ideas that skip accumulation still
trade, but carry a weaker PO3 label — the shadow comparison (ai_reviewer /
calibration) can later validate whether the sequence adds E[R].

Killzone awareness: the theory expects the manipulation inside a killzone and
the distribution right after; the classifier only reports, never gates.
"""
from __future__ import annotations

from typing import Any, Optional


def _f(value: Any) -> Optional[float]:
    try:
        number = float(value)
        return number if number == number else None  # NaN guard
    except (TypeError, ValueError):
        return None


def _accumulation_window(bars: list[dict[str, Any]], sweep_index: int, atr: float,
                         *, min_bars: int = 6, max_bars: int = 16, max_range_atr: float = 2.8) -> dict[str, Any]:
    """Tightest consolidation window immediately before the sweep."""
    if sweep_index <= 0 or not atr or atr <= 0:
        return {"present": False, "bars": 0, "range_atr": None, "start_time": None}
    best: dict[str, Any] = {"present": False, "bars": 0, "range_atr": None, "start_time": None}
    for size in range(min_bars, max_bars + 1):
        start = sweep_index - size
        if start < 0:
            break
        window = bars[start:sweep_index]
        highs = [_f(b.get("high")) for b in window]
        lows = [_f(b.get("low")) for b in window]
        if not highs or any(h is None for h in highs) or any(l is None for l in lows):
            continue
        range_atr = (max(highs) - min(lows)) / atr
        if range_atr <= max_range_atr and (best["range_atr"] is None or range_atr < best["range_atr"]):
            best = {"present": True, "bars": size, "range_atr": round(range_atr, 2),
                    "start_time": window[0].get("time")}
    return best


def classify_po3(bars: list[dict[str, Any]], sweep: Optional[dict[str, Any]],
                 mss: Optional[dict[str, Any]], disp: Optional[dict[str, Any]],
                 atr: Optional[float], *, killzone: Optional[str] = None,
                 direction: Optional[str] = None) -> dict[str, Any]:
    """PO3 label for one setup. Never raises; always returns a dict."""
    out: dict[str, Any] = {
        "phase": "indefinido", "sequence_ok": False, "killzone": killzone,
        "accumulation": {"present": False, "bars": 0, "range_atr": None, "start_time": None},
        "manipulation": {"present": False, "wick_atr": None, "raid_bars": None},
        "distribution": {"present": False, "disp_atr": None, "fvg": False, "bars_sweep_to_mss": None},
    }
    try:
        sweep_index = int(sweep.get("index")) if sweep else None
        mss_index = int(mss.get("index")) if mss else None
        if sweep_index is None or mss_index is None:
            return out

        # Manipulation = the raid itself.
        wick_atr = _f(sweep.get("wick"))
        wick_atr = round(wick_atr / atr, 3) if (wick_atr and atr) else None
        raid_bars = int(sweep.get("raid_bars", 1))
        out["manipulation"] = {"present": True, "wick_atr": wick_atr, "raid_bars": raid_bars}

        # Distribution = confirmed expansion (displacement + FVG + MSS distance).
        disp_atr = _f(disp.get("atr_multiple")) if disp else None
        disp_fvg = bool(disp) if disp else False
        gap = int(mss_index - sweep_index)
        out["distribution"] = {"present": bool(disp), "disp_atr": disp_atr, "fvg": disp_fvg,
                               "bars_sweep_to_mss": gap}

        # Accumulation = compression window right before the sweep.
        acc = _accumulation_window(bars, sweep_index, atr) if bars else out["accumulation"]
        out["accumulation"] = acc

        # Current phase at detection time.
        if disp:
            out["phase"] = "distribution"
        elif mss_index > sweep_index:
            out["phase"] = "manipulation"

        # Full theory: compression → raid → expansion, in that order.
        out["sequence_ok"] = bool(acc["present"] and out["manipulation"]["present"] and disp)
        # Quality grades for the shadow comparison to validate per phase.
        out["quality"] = ("full" if out["sequence_ok"]
                          else "md" if (out["manipulation"]["present"] and disp)  # manipulation→distribution only
                          else "m" if out["manipulation"]["present"] else "none")
    except (KeyError, TypeError, ValueError):
        return out
    return out
