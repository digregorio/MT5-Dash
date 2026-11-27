"""Pure ICT / SMC detection over closed bars.

Every function takes ``bars`` as a list of dicts with keys ``time`` (ISO server
time), ``open``, ``high``, ``low``, ``close`` and optional ``volume``, ordered
oldest -> newest and containing **closed bars only**. Timestamps in every
output come from the bar, never from the wall clock (audit finding D-03).

Concepts (§6.3 of the evolution plan):

* Swing High/Low — confirmed pivots (``n`` bars on both sides).
* BOS / CHoCH (MSS) — close beyond the last swing with / against the trend.
* Order Block — last opposite candle before the displacement that breaks
  structure; mitigated on touch, invalidated on **close** beyond.
* Breaker Block — an invalidated OB that flips bias.
* FVG / Imbalance — three-candle gap; CE = 50 % of the gap.
* Liquidity pools — EQH/EQL, PDH/PDL, PWH/PWL, session highs/lows.
* Sweep — wick beyond a pool with a close back inside.
* Displacement — body ≥ k×ATR (default 1.5) that leaves an FVG.
* Dealing range — last leg between confirmed swings; EQ = 50 %; premium above,
  discount below; OTE = 62–79 % retracement of the leg.
* Killzones — from ``services.trade_enrichment``.
* Setup — HTF bias + sweep against bias + displacement/MSS with bias + zone
  in discount/premium (OTE preferred), scored 0–100 transparently.
"""
from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Optional

from services.trade_enrichment import killzone_label, parse_time, naive
from services.ict import po3

Bar = dict[str, Any]

SCHEMA_VERSION = 1

DEFAULT_CONFIG: dict[str, Any] = {
    "swing_left": 3,
    "swing_right": 3,
    "atr_period": 14,
    "displacement_atr": 1.5,
    "displacement_close_frac": 2 / 3,   # displacement: fechamento no terço extremo da vela
    "fvg_min_atr": 0.15,
    "fvg_close_filter": True,           # vela do meio fecha além da borda do gap (descarta gap de pavio)
    "equal_level_atr": 0.15,
    "ob_lookback": 12,
    "range_lookback": 120,
    "setup_lookback": 80,
    "sweep_max_bars": 3,               # raid multi-barra: fechar de volta em até N barras
    "mss_pre_sweep_swing": True,       # MSS rompe o swing que antecedeu o sweep (não um pivô interno)
    "mss_max_bars": 30,                # MSS em até N barras depois do sweep
    "session_pool_days": 3,            # máximas/mínimas de killzone valem até serem tomadas (até N dias)
    "ote_low": 0.62,
    "ote_high": 0.79,
    "max_zones": 30,
    "min_zone_atr": 0.3,               # zona mais fina que isso gera stop irreal
    "stop_buffer_atr": 0.5,            # stop além da borda da zona (medição de 24/10: E[R] -0,49 -> +0,01)
    "min_rr": 1.5,                     # o alvo de liquidez precisa estar a pelo menos 1,5R
    "max_target_progress": 0.5,        # preço já fez mais da metade do caminho até o alvo: zona ficou para trás
    "weights": {
        "bias_aligned": 25,
        "sweep_htf_pool": 20,          # PDH/PDL/PWH/PWL
        "sweep_session_pool": 15,      # máximas/mínimas de killzone
        "sweep_equal_pool": 10,        # topos/fundos iguais
        "displacement_fvg": 20,
        "zone_ote": 15,
        "zone_discount": 8,
        "context_aligned": 10,
    },
}

HTF_POOLS = {"PDH", "PDL", "PWH", "PWL"}
EQUAL_POOLS = {"EQH", "EQL"}
SESSION_PREFIXES = ("ASIA", "LONDON", "NYAM", "NYPM", "NY")
# Kept for consumers of the old contract: every pool kind the engine emits.
MAJOR_POOLS = HTF_POOLS | EQUAL_POOLS | {f"{name}_{side}" for name in SESSION_PREFIXES for side in ("H", "L")}

ENGINE_VERSION = "2026-10-24.3"


def pool_class(kind: str) -> str:
    """htf | session | equal | external — the measured ranking of swept liquidity."""
    kind = str(kind or "").upper()
    if kind in HTF_POOLS:
        return "htf"
    if kind in EQUAL_POOLS:
        return "equal"
    if kind.startswith("EXT_"):
        return "external"
    return "session"


_BULLISH_WORDS = {"bullish", "long", "buy", "constructive", "strongly_constructive"}
_BEARISH_WORDS = {"bearish", "short", "sell", "unfavorable", "strongly_unfavorable"}


def normalize_direction(value: Any) -> Optional[str]:
    """EdgeFinder speaks constructive/unfavorable/mixed; the engine speaks bullish/bearish."""
    word = str(value or "").strip().lower()
    if word in _BULLISH_WORDS:
        return "bullish"
    if word in _BEARISH_WORDS:
        return "bearish"
    if word in {"mixed", "neutral"}:
        return "neutral"
    return None


# ---------------------------------------------------------------------- utils
def _cfg(config: Optional[dict[str, Any]]) -> dict[str, Any]:
    merged = {**DEFAULT_CONFIG, **(config or {})}
    merged["weights"] = {**DEFAULT_CONFIG["weights"], **((config or {}).get("weights") or {})}
    return merged


def _t(bar: Bar) -> Optional[datetime]:
    return naive(parse_time(bar.get("time")))


# Local copy of the timeframe->minutes map (ideas.py imports this module, so a
# circular import would occur if engine pulled it from ideas). Mirrors ideas.TF_MINUTES.
_TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}


def _close_time(bar: Bar, timeframe: str) -> Optional[datetime]:
    """Bar CLOSE time: MT5 ``bar['time']`` is the OPEN; add the TF duration.

    Causal comparisons must use this, never ``_t`` (open), or a bar sees the
    still-open HTF (E3). Unknown TFs fall back to the open.
    """
    open_t = _t(bar)
    if open_t is None:
        return None
    minutes = _TF_MINUTES.get(timeframe)
    return open_t + timedelta(minutes=minutes) if minutes is not None else open_t


def _f(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def zone_id(symbol: str, timeframe: str, kind: str, created: str, top: float, bottom: float) -> str:
    """Stable zone/setup id: 64-bit truncation of SHA-1 over canonical fields.

    64 bits is sufficient at this scale; collision risk is dominated by
    canonicalization (symbol/time normalization), not hash width.
    """
    # Canonicalize symbol/timeframe; time is already ISO from the closed bar.
    try:
        from services.instrument_identity import canonical_symbol as _canonical

        symbol = _canonical(symbol)
    except Exception:
        symbol = str(symbol).upper()
    timeframe = str(timeframe).upper()
    raw = f"{symbol}|{timeframe}|{kind}|{created}|{top:.8f}|{bottom:.8f}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def atr(bars: list[Bar], period: int = 14) -> float:
    """Wilder's ATR (RMA of true range) — the standard ICT/SMC volatility basis.

    Seeded with the mean of the first ``period`` true ranges and smoothed with
    alpha = 1/period afterwards, so a single violent bar keeps influencing the
    displacement/FVG thresholds with a controlled decay instead of either
    vanishing (plain last-N average) or dominating (last value).
    """
    if len(bars) < 2:
        return 0.0
    trs = []
    for i in range(1, len(bars)):
        h, l, pc = _f(bars[i]["high"]), _f(bars[i]["low"]), _f(bars[i - 1]["close"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    seed = min(period, len(trs))
    value = sum(trs[:seed]) / seed
    for tr in trs[seed:]:
        value = (value * (period - 1) + tr) / period
    return value


def _atr_series(bars: list[Bar], period: int = 14) -> list[float]:
    """F13: ATR local por barra (Wilder ate cada barra) — threshold adapta-se ao regime.

    ``atr()`` global segue existindo (volatilidade da janela, ranking, proximidade);
    FVG/displacement usam o valor local para nao super-detectar em calmaria nem
    sub-detectar em volatilidade.
    """
    n = len(bars)
    out = [0.0] * n
    if n < 2:
        return out
    trs = [0.0] * n
    for i in range(1, n):
        h, l, pc = _f(bars[i]["high"]), _f(bars[i]["low"]), _f(bars[i - 1]["close"])
        trs[i] = max(h - l, abs(h - pc), abs(l - pc))
    seed = min(period, n - 1)
    value = sum(trs[1:seed + 1]) / seed if seed else 0.0
    for i in range(1, n):
        if i <= seed:
            out[i] = sum(trs[1:i + 1]) / i
        else:
            value = (value * (period - 1) + trs[i]) / period
            out[i] = value
    out[0] = out[1]
    return out


def atr_series(bars: list[Bar], period: int = 14) -> list[float]:
    """Public alias for the per-bar Wilder ATR (shared via smc_concepts)."""
    return _atr_series(bars, period)


# --------------------------------------------------------------------- swings
def find_swings(bars: list[Bar], left: int = 3, right: int = 3) -> list[dict[str, Any]]:
    """Confirmed pivots only: a swing needs ``right`` closed bars after it.

    B-1 (re-assessed): equal highs/lows deduplicate naturally — the left side is
    strict (``hi >``), so of two equal pivots only the FIRST is confirmed; the
    right side tolerates equality (``hi >=``) so the first of the pair is not
    killed by its twin. Inverting both sides (strict right) would drop the
    pivot entirely.
    """
    swings: list[dict[str, Any]] = []
    n = len(bars)
    for i in range(left, n - right):
        hi, lo = _f(bars[i]["high"]), _f(bars[i]["low"])
        if all(hi > _f(bars[j]["high"]) for j in range(i - left, i)) and all(hi >= _f(bars[j]["high"]) for j in range(i + 1, i + right + 1)):
            swings.append({"index": i, "time": bars[i]["time"], "price": hi, "kind": "high", "confirmed_index": i + right})
        if all(lo < _f(bars[j]["low"]) for j in range(i - left, i)) and all(lo <= _f(bars[j]["low"]) for j in range(i + 1, i + right + 1)):
            swings.append({"index": i, "time": bars[i]["time"], "price": lo, "kind": "low", "confirmed_index": i + right})
    swings.sort(key=lambda s: s["index"])
    return swings


# ------------------------------------------------------------------ structure
def market_structure(bars: list[Bar], swings: list[dict[str, Any]]) -> dict[str, Any]:
    """BOS/CHoCH by close beyond the last *confirmed* swing."""
    events: list[dict[str, Any]] = []
    trend: Optional[str] = None
    ref_high: Optional[dict[str, Any]] = None
    ref_low: Optional[dict[str, Any]] = None
    swing_ptr = 0
    last_break_high = -1  # a swing formed before the break that consumed it can never be a new reference
    last_break_low = -1
    for i, bar in enumerate(bars):
        # adopt swings that became confirmed by this bar
        while swing_ptr < len(swings) and swings[swing_ptr]["confirmed_index"] <= i:
            s = swings[swing_ptr]
            if s["kind"] == "high":
                if s["index"] > last_break_high and (ref_high is None or s["index"] > ref_high["index"]):
                    ref_high = s
            else:
                if s["index"] > last_break_low and (ref_low is None or s["index"] > ref_low["index"]):
                    ref_low = s
            swing_ptr += 1
        close = _f(bar["close"])
        if ref_high is not None and close > ref_high["price"]:
            kind = "BOS" if trend == "bullish" else "CHOCH"
            events.append({"index": i, "time": bar["time"], "type": kind, "direction": "bullish", "price": ref_high["price"],
                           "swing_index": ref_high["index"], "swing_time": ref_high["time"]})
            trend = "bullish"
            ref_high = None
            last_break_high = i
        elif ref_low is not None and close < ref_low["price"]:
            kind = "BOS" if trend == "bearish" else "CHOCH"
            events.append({"index": i, "time": bar["time"], "type": kind, "direction": "bearish", "price": ref_low["price"],
                           "swing_index": ref_low["index"], "swing_time": ref_low["time"]})
            trend = "bearish"
            ref_low = None
            last_break_low = i
    return {"trend": trend, "events": events}


# --------------------------------------------------------------- imbalance
def fair_value_gaps(bars: list[Bar], atr_value: float, min_atr: float = 0.15, close_filter: bool = False, atr_period: int = 14) -> list[dict[str, Any]]:
    """Three-candle gaps; ``close_filter`` also requires the middle candle to close beyond the gap edge.

    The close filter (as in LuxAlgo's FVG indicator) drops gaps printed by a wick whose candle
    closed weakly, which is not displacement.
    """
    gaps: list[dict[str, Any]] = []
    local = _atr_series(bars, atr_period)
    for i in range(2, len(bars)):
        ref = local[i] if i < len(local) and local[i] > 0 else atr_value
        threshold = ref * min_atr
        h2, l2 = _f(bars[i - 2]["high"]), _f(bars[i - 2]["low"])
        h0, l0 = _f(bars[i]["high"]), _f(bars[i]["low"])
        mid_close = _f(bars[i - 1]["close"])
        if l0 > h2 and (l0 - h2) >= threshold and (not close_filter or mid_close > h2):
            gaps.append({"kind": "FVG", "bias": "bullish", "index": i - 1, "created_index": i, "time": bars[i - 1]["time"],
                         "top": l0, "bottom": h2, "ce": (l0 + h2) / 2, "status": "active",
                         "size_atr": round((l0 - h2) / ref, 3) if ref else None})
        elif h0 < l2 and (l2 - h0) >= threshold and (not close_filter or mid_close < l2):
            gaps.append({"kind": "FVG", "bias": "bearish", "index": i - 1, "created_index": i, "time": bars[i - 1]["time"],
                         "top": l2, "bottom": h0, "ce": (l2 + h0) / 2, "status": "active",
                         "size_atr": round((l2 - h0) / ref, 3) if ref else None})
    # status by later price action
    for gap in gaps:
        for j in range(gap["created_index"] + 1, len(bars)):
            hi, lo, close = _f(bars[j]["high"]), _f(bars[j]["low"]), _f(bars[j]["close"])
            if gap["bias"] == "bullish":
                if close < gap["bottom"]:
                    gap["status"] = "invalidated"; gap["status_time"] = bars[j]["time"]; break
                if lo <= gap["bottom"]:
                    gap["status"] = "filled"; gap["status_time"] = bars[j]["time"]; break
                if lo <= gap["ce"]:
                    gap["status"] = "partial"; gap["status_time"] = bars[j]["time"]
            else:
                if close > gap["top"]:
                    gap["status"] = "invalidated"; gap["status_time"] = bars[j]["time"]; break
                if hi >= gap["top"]:
                    gap["status"] = "filled"; gap["status_time"] = bars[j]["time"]; break
                if hi >= gap["ce"]:
                    gap["status"] = "partial"; gap["status_time"] = bars[j]["time"]
    return gaps


def displacements(bars: list[Bar], atr_value: float, gaps: list[dict[str, Any]], k: float = 1.5,
                  close_frac: float = 2 / 3, atr_period: int = 14) -> list[dict[str, Any]]:
    """Displacement candles (ICT strict): ONLY the middle candle of a 3-candle FVG
    that also meets body/close criteria. A strong candle without an FVG is just
    a strong candle — not displacement.
    """
    fvg_middle = {g["index"]: g for g in gaps}
    out = []
    if atr_value <= 0:
        return out
    local = _atr_series(bars, atr_period)
    for i, bar in enumerate(bars):
        # Only the middle candle of an FVG can be displacement
        gap = fvg_middle.get(i)
        if gap is None:
            continue
        o, c = _f(bar["open"]), _f(bar["close"])
        hi, lo = _f(bar["high"]), _f(bar["low"])
        body = abs(c - o)
        rng = hi - lo
        ref = local[i] if i < len(local) and local[i] > 0 else atr_value
        if body < k * ref or rng <= 0:
            continue
        frac = (c - lo) / rng if c >= o else (hi - c) / rng
        if close_frac > 0 and frac < close_frac:
            continue
        disp_dir = "bullish" if c > o else "bearish"
        if gap.get("bias") not in (disp_dir, None):
            continue  # P1-11: displacement opposite to its FVG is not the gap's displacement
        out.append({"index": i, "time": bar["time"], "direction": disp_dir,
                    "body": body, "atr_multiple": round(body / ref, 2) if ref else 0.0, "close_frac": round(frac, 3),
                    "with_fvg": True, "fvg_time": gap["time"]})
    return out


# ------------------------------------------------------------- order blocks
def order_blocks(bars: list[Bar], events: list[dict[str, Any]], lookback: int = 12) -> list[dict[str, Any]]:
    """Last opposite candle before the break, tracked to mitigated/invalidated/breaker."""
    blocks: list[dict[str, Any]] = []
    for event in events:
        i = event["index"]
        # ICT: the OB is the last opposite candle *immediately before* the
        # displacement — bounded by ``ob_lookback``, never arbitrarily far back
        # toward the swing that started the leg.
        start = max(0, i - lookback)
        swing_index = event.get("swing_index")
        if swing_index is not None:
            start = max(start, swing_index)
        candidate = None
        for j in range(i - 1, start - 1, -1):
            o, c = _f(bars[j]["open"]), _f(bars[j]["close"])
            if event["direction"] == "bullish" and c < o:
                candidate = j; break
            if event["direction"] == "bearish" and c > o:
                candidate = j; break
        if candidate is None:
            continue
        bar = bars[candidate]
        top, bottom = _f(bar["high"]), _f(bar["low"])
        body_top, body_bottom = max(_f(bar["open"]), _f(bar["close"])), min(_f(bar["open"]), _f(bar["close"]))
        block = {"kind": "OB", "bias": event["direction"], "index": candidate, "created_index": i, "time": bar["time"],
                 "top": top, "bottom": bottom, "ce": (top + bottom) / 2, "body_top": body_top, "body_bottom": body_bottom,
                 "origin": event["type"], "origin_time": event["time"], "status": "active", "detection_mode": "PRE_BREAK_OPPOSITE_CANDLE"}
        for j in range(i + 1, len(bars)):
            hi, lo, close = _f(bars[j]["high"]), _f(bars[j]["low"]), _f(bars[j]["close"])
            if block["bias"] == "bullish":
                if close < bottom:
                    block["status"] = "invalidated"; block["status_time"] = bars[j]["time"]; block["status_index"] = j; break
                if lo <= top and block["status"] == "active":
                    block["status"] = "mitigated"; block["status_time"] = bars[j]["time"]
            else:
                if close > top:
                    block["status"] = "invalidated"; block["status_time"] = bars[j]["time"]; block["status_index"] = j; break
                if hi >= bottom and block["status"] == "active":
                    block["status"] = "mitigated"; block["status_time"] = bars[j]["time"]
        blocks.append(block)
    return blocks


def breaker_blocks(bars: list[Bar], blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    breakers = []
    for block in blocks:
        if block.get("status") != "invalidated":
            continue
        bias = "bearish" if block["bias"] == "bullish" else "bullish"
        breaker = {"kind": "BREAKER", "bias": bias, "index": block["index"], "created_index": block.get("status_index", block["created_index"]),
                   "time": block["time"], "top": block["top"], "bottom": block["bottom"], "ce": block["ce"],
                   "origin": "OB_INVALIDATED", "origin_time": block.get("status_time"), "status": "active"}
        for j in range(breaker["created_index"] + 1, len(bars)):
            hi, lo, close = _f(bars[j]["high"]), _f(bars[j]["low"]), _f(bars[j]["close"])
            if bias == "bearish":
                if close > breaker["top"]:
                    breaker["status"] = "invalidated"; breaker["status_time"] = bars[j]["time"]; break
                if hi >= breaker["bottom"] and breaker["status"] == "active":
                    breaker["status"] = "mitigated"; breaker["status_time"] = bars[j]["time"]
            else:
                if close < breaker["bottom"]:
                    breaker["status"] = "invalidated"; breaker["status_time"] = bars[j]["time"]; break
                if lo <= breaker["top"] and breaker["status"] == "active":
                    breaker["status"] = "mitigated"; breaker["status_time"] = bars[j]["time"]
        breakers.append(breaker)
    return breakers


# ---------------------------------------------------------------- liquidity
def _session_of(dt: datetime) -> Optional[str]:
    """Legacy pool bucket for today's session highs/lows (server clock, naive)."""
    from services.trade_enrichment import SESSION_POOL_RANGES

    minutes = dt.hour * 60 + dt.minute
    for name, (start, end) in SESSION_POOL_RANGES.items():
        if start <= minutes < end:
            return name
    return None


_KILLZONE_POOL = {"asia_kz": "ASIA", "london_kz": "LONDON", "ny_am_kz": "NYAM", "ny_pm_kz": "NYPM"}


@lru_cache(maxsize=200_000)
def _killzone_cached(time_text: str, offset_hours: Optional[float]) -> Optional[str]:
    return killzone_label(naive(parse_time(time_text)), offset_hours)


def killzone_windows(bars: list[Bar], offset_hours: Optional[float]) -> list[dict[str, Any]]:
    """Consecutive bars inside one New York killzone -> one window with its high and low.

    Sessions follow ``trade_enrichment.KILLZONES_NY`` (one definition for the whole project).
    ``closed`` tells whether the session already ended inside ``bars``.
    """
    windows: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    for i, bar in enumerate(bars):
        label = _killzone_cached(str(bar.get("time")), offset_hours)
        hi, lo = _f(bar["high"]), _f(bar["low"])
        if label and current and current["name"] == label and current["end_index"] == i - 1:
            current["end_index"] = i
            current["end_time"] = bar["time"]
            if hi > current["high"]:
                current["high"], current["high_index"] = hi, i
            if lo < current["low"]:
                current["low"], current["low_index"] = lo, i
            continue
        if current:
            current["closed"] = True
            windows.append(current)
            current = None
        if label:
            current = {"name": label, "pool": _KILLZONE_POOL.get(label, label.upper()), "start_index": i, "end_index": i,
                       "start_time": bar["time"], "end_time": bar["time"], "high": hi, "low": lo,
                       "high_index": i, "low_index": i, "closed": False}
    if current:
        windows.append(current)
    return windows


def reference_levels(bars: list[Bar], offset_hours: Optional[float] = None) -> dict[str, dict[str, Any]]:
    """PDH/PDL/PWH/PWL from complete days and weeks only (server calendar).

    Meant to run on a higher timeframe (H4) so a short M15 window still knows the real
    previous week. A period that started before the window would give a partial extreme,
    so it is skipped instead.

    B-5/B-6 FIX: ``offset_hours`` shifts the server-time bar timestamps to the broker's
    calendar day/week. Without it, a broker at UTC+5:30 would have PDH/PDL day boundaries
    at midnight UTC instead of midnight broker time.
    """
    by_day: dict[Any, list[int]] = {}
    by_week: dict[Any, list[int]] = {}
    for i, bar in enumerate(bars):
        t = _t(bar)
        if t is None:
            continue
        # Apply broker offset to get the broker's local date/week
        if offset_hours is not None:
            t = t + timedelta(hours=offset_hours)
        by_day.setdefault(t.date(), []).append(i)
        iso = t.isocalendar()
        by_week.setdefault((iso[0], iso[1]), []).append(i)
    out: dict[str, dict[str, Any]] = {}
    for groups, high_kind, low_kind in ((by_day, "PDH", "PDL"), (by_week, "PWH", "PWL")):
        keys = sorted(groups)
        if len(keys) < 3:          # need a period before the previous one: the previous is complete
            continue
        prev, current = groups[keys[-2]], groups[keys[-1]]
        hi_i = max(prev, key=lambda k: _f(bars[k]["high"]))
        lo_i = min(prev, key=lambda k: _f(bars[k]["low"]))
        valid_from = bars[current[0]]["time"]
        out[high_kind] = {"price": _f(bars[hi_i]["high"]), "time": bars[hi_i]["time"], "valid_from": valid_from, "side": "buy_side"}
        out[low_kind] = {"price": _f(bars[lo_i]["low"]), "time": bars[lo_i]["time"], "valid_from": valid_from, "side": "sell_side"}
    return out


def _equal_clusters(bars: list[Bar], swings: list[dict[str, Any]], tol: float, kind: str) -> list[dict[str, Any]]:
    """Equal highs/lows as clusters of pivots within ``tol``.

    A cluster only grows while no intermediate pivot or bar traded beyond it (the level must
    still be resting liquidity). One pool per cluster, keyed by its first pivot. B-4
    (re-assessed): a level broken between members already terminates the cluster via the
    between-check, so a later equal level at the same price forms a new pool; pools stay
    listed after being swept so the sweep detector can find them.
    """
    high = kind == "EQH"
    group = [s for s in swings if s["kind"] == ("high" if high else "low")][-30:]
    clusters: dict[int, dict[str, Any]] = {}
    for idx, s in enumerate(group):
        members = [s]
        for prev in reversed(group[:idx]):
            beyond = prev["price"] > s["price"] + tol if high else prev["price"] < s["price"] - tol
            if beyond:
                break
            if abs(prev["price"] - s["price"]) <= tol:
                members.append(prev)
        if len(members) < 2:
            continue
        first = min(m["index"] for m in members)
        level = max(m["price"] for m in members) if high else min(m["price"] for m in members)
        between = bars[first + 1:s["index"]]
        if between:
            extreme = max(_f(b["high"]) for b in between) if high else min(_f(b["low"]) for b in between)
            if (high and extreme > level + tol) or ((not high) and extreme < level - tol):
                continue
        clusters[first] = {"kind": kind, "side": "buy_side" if high else "sell_side", "price": level, "time": s["time"],
                           "index": s["index"], "touches": len(members), "source": "swings", "first_time": bars[first]["time"]}
    return list(clusters.values())


def liquidity_pools(bars: list[Bar], swings: list[dict[str, Any]], atr_value: float, equal_atr: float = 0.15,
                    offset_hours: Optional[float] = None, session_days: int = 3,
                    ref_levels: Optional[dict[str, dict[str, Any]]] = None) -> list[dict[str, Any]]:
    pools: list[dict[str, Any]] = []
    if not bars:
        return pools
    tol = max(atr_value * equal_atr, 1e-12)
    pools.extend(_equal_clusters(bars, swings, tol, "EQH"))
    pools.extend(_equal_clusters(bars, swings, tol, "EQL"))
    times = [_t(b) for b in bars]
    last = times[-1]
    if last is None:
        return pools
    # Previous day / week: from the higher timeframe when supplied (complete periods), else from these bars.
    levels = ref_levels if ref_levels is not None else reference_levels(bars, offset_hours)
    stamps = [str(b.get("time")) for b in bars]
    for kind, level in levels.items():
        start = bisect.bisect_left(stamps, str(level["valid_from"]))
        if start >= len(bars):
            continue
        pools.append({"kind": kind, "side": level["side"], "price": float(level["price"]), "time": level["time"],
                      "index": max(0, start - 1), "source": "previous_day" if kind in {"PDH", "PDL"} else "previous_week"})
    # Killzone highs/lows (New York sessions) stay as liquidity until TAKEN OR BROKEN.
    # A session pool that price has CLOSED beyond (breakout) is no longer liquidity —
    # it has become structure. Calendar expiry (session_days) is a fallback only.
    if offset_hours is not None:
        horizon = last - timedelta(days=session_days)
        for window in killzone_windows(bars, offset_hours):
            end_t = times[window["end_index"]]
            if not window["closed"] or end_t is None or end_t < horizon:
                continue
            for side, price, extreme_index in (("buy_side", window["high"], window["high_index"]), ("sell_side", window["low"], window["low_index"])):
                # G-4: breakout check — has price CLOSED beyond this level since the session ended?
                # P1-11: a single closing bar beyond is a pending raid, not a break;
                # only a SUSTAINED close beyond (raid_max_bars window) retires the pool,
                # so multibar reclaims are evaluated by liquidity_sweeps, not pre-removed.
                session_end_idx = window["end_index"]
                segment = bars[session_end_idx + 1:] if session_end_idx + 1 < len(bars) else []
                broken = False
                if segment:
                    raid = 3  # sweep_max_bars default window
                    if side == "buy_side":
                        streak = 0
                        for b in segment:
                            if _f(b["close"]) > price:
                                streak += 1
                                if streak > raid:
                                    broken = True
                                    break
                            else:
                                streak = 0
                    else:
                        streak = 0
                        for b in segment:
                            if _f(b["close"]) < price:
                                streak += 1
                                if streak > raid:
                                    broken = True
                                    break
                            else:
                                streak = 0
                if broken:
                    continue  # breakout: no longer liquidity, now structure
                pools.append({"kind": f"{window['pool']}_{'H' if side == 'buy_side' else 'L'}", "side": side, "price": price,
                              "time": bars[extreme_index]["time"], "index": window["end_index"], "source": "killzone",
                              "session_start": window["start_time"], "session_end": window["end_time"]})
    else:
        today = [i for i, t in enumerate(times) if t is not None and t.date() == last.date()]
        sessions: dict[str, list[int]] = {}
        for i in today:
            label = _session_of(times[i]) if times[i] else None
            if label:
                sessions.setdefault(label, []).append(i)
        for label, idx in sessions.items():
            high_price = max(_f(bars[i]["high"]) for i in idx)
            low_price = min(_f(bars[i]["low"]) for i in idx)
            # G-4: breakout check for legacy session pools (no offset)
            session_end_idx = idx[-1]
            segment = bars[session_end_idx + 1:] if session_end_idx + 1 < len(bars) else []
            high_broken = any(_f(b["close"]) > high_price for b in segment)
            low_broken = any(_f(b["close"]) < low_price for b in segment)
            if not high_broken:
                pools.append({"kind": f"{label}_H", "side": "buy_side", "price": high_price, "time": bars[idx[-1]]["time"], "index": idx[-1], "source": "session"})
            if not low_broken:
                pools.append({"kind": f"{label}_L", "side": "sell_side", "price": low_price, "time": bars[idx[-1]]["time"], "index": idx[-1], "source": "session"})
    return pools


def intact_levels(bars: list[Bar], pools: list[dict[str, Any]], side: str, beyond: float, upto: int) -> list[dict[str, Any]]:
    """Liquidity still resting at ``upto``: no bar traded through it after it formed.

    ``side`` is the pool side wanted as a target (buy_side above for longs, sell_side below for shorts).
    The window extreme is added as external liquidity, the last-resort draw.
    """
    out: list[dict[str, Any]] = []
    for pool in pools:
        if pool["side"] != side:
            continue
        price = float(pool["price"])
        if (side == "buy_side" and price <= beyond) or (side == "sell_side" and price >= beyond):
            continue
        start = int(pool.get("index", 0)) + 1
        segment = bars[start:upto + 1]
        if segment:
            taken = max(_f(b["high"]) for b in segment) >= price if side == "buy_side" else min(_f(b["low"]) for b in segment) <= price
            if taken:
                continue
        out.append({"name": pool["kind"], "price": price, "class": pool_class(pool["kind"]), "time": pool.get("time")})
    window = bars[:upto + 1]
    if window:
        if side == "buy_side":
            i = max(range(len(window)), key=lambda k: _f(window[k]["high"]))
            price = _f(window[i]["high"])
            if price > beyond:
                out.append({"name": "EXT_H", "price": price, "class": "external", "time": window[i]["time"]})
        else:
            i = min(range(len(window)), key=lambda k: _f(window[k]["low"]))
            price = _f(window[i]["low"])
            if price < beyond:
                out.append({"name": "EXT_L", "price": price, "class": "external", "time": window[i]["time"]})
    out.sort(key=lambda p: p["price"], reverse=(side == "sell_side"))
    merged: list[dict[str, Any]] = []
    for level in out:          # one target per price (a PDH equal to the window high is one level)
        if merged and abs(merged[-1]["price"] - level["price"]) <= 1e-9:
            if merged[-1]["class"] == "external":
                merged[-1] = level
            continue
        merged.append(level)
    return merged


def liquidity_sweeps(bars: list[Bar], pools: list[dict[str, Any]], lookback: int = 80,
                     raid_max_bars: int = 3) -> list[dict[str, Any]]:
    """Sweep (raid) = wick beyond the pool with close back inside.

    A raid may span up to ``raid_max_bars`` bars: price pierces the level and
    only reclaims it one or two bars later. If the close stays beyond the level
    past the window it is a *break* (BOS), not a sweep, and the pool is retired
    without firing. One event per pool (liquidity taken).

    P1-11: scan from bar 0 (pool at index 0 with a sweep on bar 0 is valid).
    """
    sweeps = []
    start = max(0, len(bars) - lookback)  # P1-11: was max(1, ...) — bar-0 sweeps lost
    for pool in pools:
        pool_idx = int(pool.get("index", 0))
        first = max(start, pool_idx + 1) if pool_idx > 0 else max(start, 0)  # pre-existing pool may sweep on bar 0
        level = pool["price"]
        pierced: Optional[dict[str, Any]] = None   # {bar, ext} while the raid is open
        for j in range(first, len(bars)):
            hi, lo, close = _f(bars[j]["high"]), _f(bars[j]["low"]), _f(bars[j]["close"])
            if pool["side"] == "buy_side":
                if pierced is None:
                    if hi > level:
                        if close < level:
                            sweeps.append(_sweep_event(bars[j], j, pool, "buy_side", hi, 1))
                            break
                        pierced = {"bar": j, "ext": hi}
                else:
                    pierced["ext"] = max(pierced["ext"], hi)
                    if close < level:
                        if j - pierced["bar"] + 1 <= raid_max_bars:
                            sweeps.append(_sweep_event(bars[j], j, pool, "buy_side", pierced["ext"], j - pierced["bar"] + 1))
                        break
                    if j - pierced["bar"] + 1 > raid_max_bars:
                        break                       # rompimento (BOS), não sweep
            else:
                if pierced is None:
                    if lo < level:
                        if close > level:
                            sweeps.append(_sweep_event(bars[j], j, pool, "sell_side", lo, 1))
                            break
                        pierced = {"bar": j, "ext": lo}
                else:
                    pierced["ext"] = min(pierced["ext"], lo)
                    if close > level:
                        if j - pierced["bar"] + 1 <= raid_max_bars:
                            sweeps.append(_sweep_event(bars[j], j, pool, "sell_side", pierced["ext"], j - pierced["bar"] + 1))
                        break
                    if j - pierced["bar"] + 1 > raid_max_bars:
                        break
    sweeps.sort(key=lambda s: s["index"])
    return sweeps


def _sweep_event(bar: Bar, index: int, pool: dict[str, Any], side: str, extreme: float, raid_bars: int) -> dict[str, Any]:
    direction = "bearish" if side == "buy_side" else "bullish"
    wick = (extreme - pool["price"]) if side == "buy_side" else (pool["price"] - extreme)
    klass = pool_class(pool["kind"])
    return {"index": index, "time": bar["time"], "pool": pool["kind"], "pool_price": pool["price"],
            "side": side, "direction": direction, "wick": wick, "extreme": extreme,
            "raid_bars": raid_bars, "pool_class": klass, "major": klass in {"htf", "session"}}


# ------------------------------------------------------------ dealing range
def dealing_range(bars: list[Bar], swings: list[dict[str, Any]], lookback: int = 120, ote_low: float = 0.62, ote_high: float = 0.79) -> Optional[dict[str, Any]]:
    if not bars:
        return None
    start = max(0, len(bars) - lookback)
    window = [s for s in swings if s["index"] >= start]
    highs = [s for s in window if s["kind"] == "high"]
    lows = [s for s in window if s["kind"] == "low"]
    if not highs or not lows:
        return None
    hi = max(highs, key=lambda s: s["price"])
    lo = min(lows, key=lambda s: s["price"])
    size = hi["price"] - lo["price"]
    if size <= 0:
        return None
    leg = "up" if hi["index"] > lo["index"] else "down"
    eq = lo["price"] + size / 2
    if leg == "up":
        ote = (hi["price"] - size * ote_high, hi["price"] - size * ote_low)   # discount pocket for longs
    else:
        ote = (lo["price"] + size * ote_low, lo["price"] + size * ote_high)   # premium pocket for shorts
    close = _f(bars[-1]["close"])
    return {
        "high": hi["price"], "high_time": hi["time"], "low": lo["price"], "low_time": lo["time"], "size": size, "leg": leg,
        "equilibrium": eq, "ote_bottom": min(ote), "ote_top": max(ote),
        "position": "premium" if close > eq else "discount" if close < eq else "equilibrium",
        "retracement_pct": round(((hi["price"] - close) / size * 100) if leg == "up" else ((close - lo["price"]) / size * 100), 2),
        "current_close": close,
        "std_dev_targets": {"-1": (lo["price"] - size) if leg == "down" else (hi["price"] + size), "-2": (lo["price"] - 2 * size) if leg == "down" else (hi["price"] + 2 * size)},
    }


def zone_location(zone: dict[str, Any], rng: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not rng:
        return {"in_discount": None, "in_premium": None, "in_ote": None}
    mid = (zone["top"] + zone["bottom"]) / 2
    in_ote = zone["bottom"] <= rng["ote_top"] and zone["top"] >= rng["ote_bottom"]
    return {"in_discount": mid < rng["equilibrium"], "in_premium": mid > rng["equilibrium"], "in_ote": bool(in_ote)}


# ------------------------------------------------------------------ setups
def _killzone_now(now: Optional[datetime], offset_hours: Optional[float] = None) -> tuple[Optional[str], bool]:
    if now is None:
        return None, False
    current = killzone_label(now, offset_hours)
    if current:
        return current, True
    upcoming = killzone_label(now + timedelta(minutes=30), offset_hours)
    return upcoming, upcoming is not None


def _pre_sweep_swing(swings: list[dict[str, Any]], sweep_index: int, bias: str) -> Optional[dict[str, Any]]:
    """The swing that started the move into the sweep (latest swing high before a sell-side sweep)."""
    kind = "high" if bias == "bullish" else "low"
    candidates = [s for s in swings if s["kind"] == kind and s["index"] < sweep_index]
    return candidates[-1] if candidates else None


def _find_mss(bars: list[Bar], swings: Optional[list[dict[str, Any]]], structure: dict[str, Any], sweep: dict[str, Any],
              bias: str, config: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Market structure shift after the sweep.

    With ``mss_pre_sweep_swing`` (default) the close must break the swing that preceded the
    sweep, the ICT definition used by LuxAlgo's ICT Concepts zigzag. Breaking a pivot formed
    after the sweep is only an internal shift. A new extreme beyond the sweep before the shift
    means the raid failed and there is no setup.
    """
    if swings is None or not config.get("mss_pre_sweep_swing", True):
        return next((e for e in structure["events"] if e["index"] > sweep["index"] and e["direction"] == bias), None)
    ref = _pre_sweep_swing(swings, sweep["index"], bias)
    if ref is None:
        return None
    last = min(len(bars) - 1, sweep["index"] + int(config.get("mss_max_bars", 30)))
    extreme = float(sweep.get("extreme", sweep.get("pool_price", 0.0)))
    for j in range(sweep["index"] + 1, last + 1):
        hi, lo, close = _f(bars[j]["high"]), _f(bars[j]["low"]), _f(bars[j]["close"])
        if (bias == "bullish" and lo < extreme) or (bias == "bearish" and hi > extreme):
            return None
        if ref.get("confirmed_index", ref["index"]) > j:
            continue
        if (bias == "bullish" and close > ref["price"]) or (bias == "bearish" and close < ref["price"]):
            prior = [e for e in structure["events"] if e["index"] < sweep["index"]]
            kind = "BOS" if prior and prior[-1]["direction"] == bias else "CHOCH"
            return {"index": j, "time": bars[j]["time"], "type": kind, "direction": bias, "price": ref["price"],
                    "swing_index": ref["index"], "swing_time": ref["time"]}
    return None


def _setup_leg(bars: list[Bar], sweep: dict[str, Any], bias: str, upto: int, ote_low: float, ote_high: float) -> Optional[dict[str, Any]]:
    """Causal dealing range of one setup: from the sweep extreme to the furthest price since."""
    segment = bars[sweep["index"]:upto + 1]
    if not segment:
        return None
    extreme = float(sweep.get("extreme", sweep.get("pool_price", 0.0)))
    if bias == "bullish":
        low, high = extreme, max(_f(b["high"]) for b in segment)
    else:
        high, low = extreme, min(_f(b["low"]) for b in segment)
    size = high - low
    if size <= 0:
        return None
    if bias == "bullish":
        ote = (high - size * ote_high, high - size * ote_low)
    else:
        ote = (low + size * ote_low, low + size * ote_high)
    return {"high": high, "low": low, "size": size, "equilibrium": low + size / 2, "ote_bottom": min(ote), "ote_top": max(ote)}


def _edgefinder_alignment(context: dict[str, Any], bias: str) -> str:
    direction = normalize_direction(context.get("edgefinder_direction"))
    if direction is None:
        return "none"
    if direction == "neutral":
        return "neutral"
    return "aligned" if direction == bias else "against"


def _ny_hour(bar_time: Any, offset_hours: Optional[float]) -> Optional[int]:
    from services.trade_enrichment import _to_ny

    t = naive(parse_time(bar_time))
    if t is None or offset_hours is None:
        return None
    ny = _to_ny(t, float(offset_hours))
    return ny.hour if ny is not None else None


def build_setups(symbol: str, timeframe: str, bars: list[Bar], bias: Optional[str], structure: dict[str, Any], zones: list[dict[str, Any]],
                 sweeps: list[dict[str, Any]], disp: list[dict[str, Any]], rng: Optional[dict[str, Any]], config: dict[str, Any],
                 now: Optional[datetime] = None, context: Optional[dict[str, Any]] = None, *,
                 swings: Optional[list[dict[str, Any]]] = None, pools: Optional[list[dict[str, Any]]] = None,
                 bias_source: Optional[str] = "htf", rejections: Optional[dict[str, int]] = None) -> list[dict[str, Any]]:
    """Sequence: sweep against the bias -> MSS -> zone born in that move -> levels.

    Hard gates: sweep, MSS, a zone of the bias created between them, the zone on the right
    side of the setup's own leg, a minimum zone height and a liquidity target at least
    ``min_rr`` away. Entry is the zone's proximal edge, the stop sits beyond the zone extreme
    plus ``stop_buffer_atr`` ATR (measured on 24/10/2026: the bare zone edge stopped 74% of
    trades). The score stays a transparent confluence index; the probability comes from the
    measured outcomes (services.ict.calibration).
    """
    if bias not in {"bullish", "bearish"} or not bars:
        return []
    weights = config["weights"]
    rejections = rejections if rejections is not None else {}

    def reject(reason: str) -> None:
        rejections[reason] = rejections.get(reason, 0) + 1

    upto = len(bars) - 1
    lookback_start = max(0, len(bars) - config["setup_lookback"])
    want_side = "sell_side" if bias == "bullish" else "buy_side"
    candidate_sweeps = [s for s in sweeps if s["index"] >= lookback_start and s["side"] == want_side]
    if not candidate_sweeps:
        return []
    context = context or {}
    offset = context.get("server_utc_offset_hours")
    local_atr = _atr_series(bars, int(config.get("atr_period", 14)))
    positive = sorted(a for a in local_atr if a > 0)
    median_atr = positive[len(positive) // 2] if positive else 0.0
    minutes_to_event = context.get("minutes_to_high_impact_event")
    suppressed_by_news = minutes_to_event is not None and -30 <= minutes_to_event <= 30
    alignment = _edgefinder_alignment(context, bias)
    long_ = bias == "bullish"
    setups: list[dict[str, Any]] = []
    for sweep in candidate_sweeps:
        mss = _find_mss(bars, swings, structure, sweep, bias, config)
        if mss is None:
            reject("sem MSS após o sweep")
            continue
        disp_bar = next((d for d in disp if sweep["index"] <= d["index"] <= mss["index"] and d["direction"] == bias), None)
        window_zones = [z for z in zones if z["bias"] == bias and z["status"] in {"active", "mitigated", "partial"}
                        and sweep["index"] <= z["created_index"] <= mss["index"]]
        if not window_zones:
            reject("nenhuma zona criada entre sweep e MSS")
            continue
        leg = _setup_leg(bars, sweep, bias, upto, config["ote_low"], config["ote_high"])
        if leg is None:
            continue
        atr_here = local_atr[mss["index"]] if mss["index"] < len(local_atr) and local_atr[mss["index"]] > 0 else atr(bars)
        for zone in window_zones:
            top, bottom = float(zone["top"]), float(zone["bottom"])
            height = top - bottom
            if atr_here > 0 and height < float(config.get("min_zone_atr", 0.0)) * atr_here:
                reject("zona menor que o mínimo em ATR")
                continue
            mid = (top + bottom) / 2
            retracement = (leg["high"] - mid) / leg["size"] if long_ else (mid - leg["low"]) / leg["size"]
            aligned_side = mid < leg["equilibrium"] if long_ else mid > leg["equilibrium"]
            if not aligned_side:
                reject("zona fora do desconto/prêmio da perna")
                continue
            in_ote = bottom <= leg["ote_top"] and top >= leg["ote_bottom"]

            buffer = float(config.get("stop_buffer_atr", 0.0)) * atr_here
            entry = top if long_ else bottom
            stop = bottom - buffer if long_ else top + buffer
            risk = abs(entry - stop)
            if risk <= 0:
                continue
            if pools is None:
                levels = intact_levels(bars, [], "buy_side" if long_ else "sell_side", entry, upto)
            else:
                levels = intact_levels(bars, pools, "buy_side" if long_ else "sell_side", entry, upto)
            for level in levels:
                level["r_raw"] = abs(level["price"] - entry) / risk
                level["r"] = round(level["r_raw"], 2)
            min_rr = float(config.get("min_rr", 0.0))
            target_i = next((i for i, level in enumerate(levels) if level.get("r_raw", level["r"]) >= min_rr), None)  # P1-11: raw RR gate
            if target_i is None:
                reject(f"sem liquidez a {min_rr:g}R ou mais")
                continue
            target = levels[target_i]
            following = levels[target_i + 1] if target_i + 1 < len(levels) else None
            # Where price is now on the way from the entry to the target. A zone left far behind
            # (price already most of the way to the liquidity) needs a full-leg retrace: not a setup.
            last_close = _f(bars[upto]["close"])
            span = (target["price"] - entry) if long_ else (entry - target["price"])
            progress = ((last_close - entry) if long_ else (entry - last_close)) / span if span > 0 else 0.0
            if progress > float(config.get("max_target_progress", 1.0)):
                reject("preço já percorreu demais o caminho até o alvo")
                continue

            breakdown: list[dict[str, Any]] = []
            confluences: list[str] = []
            base = weights["bias_aligned"]
            breakdown.append({"rule": "htf_bias_aligned", "points": weights["bias_aligned"], "max": weights["bias_aligned"]})
            confluences.append(f"Viés {'HTF' if bias_source == 'htf' else 'do próprio timeframe'} {bias}")
            klass = sweep.get("pool_class") or pool_class(sweep["pool"])
            sweep_key = {"htf": "sweep_htf_pool", "session": "sweep_session_pool"}.get(klass, "sweep_equal_pool")
            base += weights[sweep_key]
            breakdown.append({"rule": sweep_key, "points": weights[sweep_key], "max": weights["sweep_htf_pool"]})
            confluences.append(f"Sweep de {sweep['pool']} @ {sweep['pool_price']:.5g}")
            confluences.append(f"{mss['type']} {bias} @ {mss['price']:.5g}")
            has_disp_fvg = bool(disp_bar and disp_bar.get("with_fvg"))
            if has_disp_fvg:
                base += weights["displacement_fvg"]
                breakdown.append({"rule": "displacement_fvg", "points": weights["displacement_fvg"], "max": weights["displacement_fvg"]})
                confluences.append(f"Displacement {disp_bar['atr_multiple']}x ATR com FVG")
            else:
                breakdown.append({"rule": "displacement_missing", "points": 0, "max": weights["displacement_fvg"]})
                confluences.append("Sem displacement (limitado a watch)")
            if in_ote:
                base += weights["zone_ote"]
                breakdown.append({"rule": "zone_ote", "points": weights["zone_ote"], "max": weights["zone_ote"]})
                confluences.append("Zona no OTE da perna (62-79%)")
            else:
                base += weights["zone_discount"]
                breakdown.append({"rule": "zone_discount_premium", "points": weights["zone_discount"], "max": weights["zone_ote"]})
                confluences.append("Zona no desconto da perna" if long_ else "Zona no prêmio da perna")
            if alignment == "aligned":
                base += weights["context_aligned"]
                breakdown.append({"rule": "edgefinder_aligned", "points": weights["context_aligned"], "max": weights["context_aligned"]})
                confluences.append("EdgeFinder a favor")
            elif alignment == "against":
                confluences.append("EdgeFinder contra")
            confluences.append(f"Alvo {target['name']} @ {target['price']:.5g} ({target['r']}R)")
            kz_at_mss = _killzone_cached(str(mss["time"]), offset) if offset is not None else killzone_label(naive(parse_time(mss["time"])))
            if kz_at_mss:
                confluences.append(f"MSS na killzone {kz_at_mss}")
            if suppressed_by_news:
                confluences.append(f"Notícia de alto impacto em {minutes_to_event} min: suprimido")

            score = int(round(min(100, base)))
            if suppressed_by_news:
                score = min(score, 54)
            if not has_disp_fvg:
                score = min(score, 59)
            # B2 (Fase 0.2): the scale is honest about its ceiling — the max
            # attainable confluence is 90 (25 bias + 20 best sweep + 20
            # displacement/FVG + 15 OTE + 10 context), not the nominal 100.
            # Published next to the score; the weights/caps themselves stay put.
            score_max_attainable = (
                weights["bias_aligned"]
                + max(weights["sweep_htf_pool"], weights["sweep_session_pool"], weights["sweep_equal_pool"])
                + weights["displacement_fvg"]
                + max(weights["zone_ote"], weights["zone_discount"])
                + weights["context_aligned"]
            )
            tier = ("A+" if score >= 80 and has_disp_fvg and in_ote and not suppressed_by_news
                    else "A" if score >= 70 else "watch" if score >= 55 else "filtered")
            gates = {
                "sweep": True, "mss": True, "zone_aligned": True,
                "displacement": has_disp_fvg, "displacement_fvg": has_disp_fvg,
                "ote": in_ote, "killzone_active": bool(kz_at_mss),
                "htf_aligned": bias_source == "htf", "news_clear": not suppressed_by_news,
            }
            volumes = [_f(b.get("volume")) for b in bars[max(0, (disp_bar or mss)["index"] - 20):(disp_bar or mss)["index"]]]
            disp_volume = _f(bars[disp_bar["index"]].get("volume")) if disp_bar else 0.0
            volume_ratio = (disp_volume / (sum(volumes) / len(volumes))) if disp_bar and volumes and sum(volumes) > 0 else None
            features = {
                "timeframe": timeframe, "direction": "long" if long_ else "short", "zone_kind": zone["kind"],
                "pool": sweep["pool"], "pool_class": klass, "mss_type": mss["type"],
                "bars_sweep_to_mss": int(mss["index"] - sweep["index"]),
                "sweep_wick_atr": round(float(sweep.get("wick", 0.0)) / atr_here, 3) if atr_here else None,
                "raid_bars": int(sweep.get("raid_bars", 1)),
                "disp": has_disp_fvg, "disp_fvg": has_disp_fvg,
                "disp_atr": float(disp_bar["atr_multiple"]) if disp_bar else 0.0,
                "disp_close_frac": float(disp_bar.get("close_frac", 0.0)) if disp_bar else 0.0,
                "volume_ratio": round(volume_ratio, 3) if volume_ratio is not None else None,
                "zone_height_atr": round(height / atr_here, 3) if atr_here else None,
                "fvg_size_atr": zone.get("size_atr"),
                "zone_retracement": round(retracement, 3), "in_ote": in_ote,
                "rr": float(target["r"]), "nearest_liquidity_r": float(levels[0]["r"]), "targets_before": int(target_i),
                "target_progress": round(progress, 3),
                "distance_atr": round(((last_close - entry) if long_ else (entry - last_close)) / atr_here, 3) if atr_here else None,
                "target_class": target["class"], "htf_bias_source": bias_source, "edgefinder": alignment,
                "htf_trend": (context or {}).get("htf_trend"),
                "news_minutes": minutes_to_event, "killzone_at_mss": kz_at_mss,
                "atr_ratio": round(atr_here / median_atr, 3) if median_atr else None,
                "hour_ny": _ny_hour(mss["time"], offset), "weekday": (naive(parse_time(mss["time"])) or datetime.min).weekday(),
            }
            # PO3 / AMD phase label (accumulation → manipulation → distribution),
            # classified from the same bars/elements — informational, never a gate.
            features["po3"] = po3.classify_po3(
                bars, sweep, mss, disp_bar, atr_here,
                killzone=kz_at_mss, direction="long" if long_ else "short",
            )
            setups.append({
                "schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION,
                "setup_id": zone_id(symbol, timeframe, f"SETUP-{zone['kind']}", str(zone["time"]), zone["top"], zone["bottom"]),
                "symbol": symbol, "timeframe": timeframe, "bias": bias, "direction": "long" if long_ else "short",
                "score": score, "score_max_attainable": score_max_attainable, "score_breakdown": breakdown, "multiplier": 1.0, "multiplier_notes": [],
                "gates": gates, "tier": tier, "suppressed": bool(suppressed_by_news),
                "suppressed_reason": f"alto impacto em {minutes_to_event} min" if suppressed_by_news else None,
                "confluences": confluences,
                "zone_id": zone["zone_id"], "zone_kind": zone["kind"], "zone_top": top, "zone_bottom": bottom, "zone_ce": zone["ce"],
                "zone_time": zone["time"],
                "entry": entry, "sl": stop, "tp1": target["price"], "tp2": following["price"] if following else target["price"],
                "r_multiple": float(target["r"]),
                "levels": {"entry_ref": entry, "stop": stop, "risk": risk, "atr": atr_here, "buffer": buffer,
                           "target": target["price"], "target_name": target["name"], "target_class": target["class"],
                           "targets": levels[:6]},
                "sweep": {"pool": sweep["pool"], "price": sweep["pool_price"], "time": sweep["time"], "extreme": sweep.get("extreme"),
                          "pool_class": klass, "major": klass in {"htf", "session"}, "raid_bars": int(sweep.get("raid_bars", 1))},
                "mss": {"type": mss["type"], "price": mss["price"], "time": mss["time"], "swing_time": mss.get("swing_time")},
                "displacement": disp_bar,
                "leg": {**leg, "zone_retracement": round(retracement, 3)},
                "dealing_range": {"high": leg["high"], "low": leg["low"], "equilibrium": leg["equilibrium"], "ote_bottom": leg["ote_bottom"],
                                  "ote_top": leg["ote_top"], "position": "discount" if long_ else "premium"},
                "killzone": kz_at_mss, "killzone_active": bool(kz_at_mss),
                "bars_ref": {"htf_time": context.get("htf_bar_time") or context.get("htf_close_time"), "ltf_time": bars[-1].get("time")},
                "quality": str(context.get("quality") or "live"),
                "invalidation": stop,
                "targets": [target["price"], following["price"] if following else target["price"]],
                "created_bar_time": mss["time"],
                "detected_bar_time": bars[upto]["time"],
                "status": "active",
                "features": features,
            })
    best: dict[str, dict[str, Any]] = {}
    for setup in setups:
        current = best.get(setup["zone_id"])
        if current is None or setup["score"] > current["score"]:
            best[setup["zone_id"]] = setup
    return sorted(best.values(), key=lambda s: s["score"], reverse=True)


# ----------------------------------------------------------------- analyze
def analyze_timeframe(symbol: str, timeframe: str, bars: list[Bar], *, bias: Optional[str] = None, config: Optional[dict[str, Any]] = None,
                      now: Optional[datetime] = None, context: Optional[dict[str, Any]] = None, self_bias: bool = False,
                      ref_levels: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, Any]:
    """Detect structure, zones, liquidity and setups on one timeframe.

    ``bias`` comes from the higher timeframe. ``self_bias=True`` lets the timeframe use its
    own structure trend (the HTF itself, or a single-timeframe chart). Without either, zones
    are still tracked but no setup is built: an LTF trend is never presented as HTF bias.
    ``ref_levels`` are previous day/week extremes computed on a higher timeframe.
    """
    cfg = _cfg(config)
    bars = [b for b in bars if b.get("time") is not None]
    if len(bars) < max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2):
        return {"schema_version": SCHEMA_VERSION, "symbol": symbol, "timeframe": timeframe, "status": "insufficient_bars", "bars_analyzed": len(bars),
                "zones": [], "setups": [], "liquidity": [], "sweeps": [], "structure": {"trend": None, "events": []}}
    offset = (context or {}).get("server_utc_offset_hours")
    atr_value = atr(bars, cfg["atr_period"])
    swings = find_swings(bars, cfg["swing_left"], cfg["swing_right"])
    structure = market_structure(bars, swings)
    gaps = fair_value_gaps(bars, atr_value, cfg["fvg_min_atr"], bool(cfg.get("fvg_close_filter", True)), atr_period=cfg["atr_period"])
    disp = displacements(bars, atr_value, gaps, cfg["displacement_atr"], cfg["displacement_close_frac"], atr_period=cfg["atr_period"])
    blocks = order_blocks(bars, structure["events"], cfg["ob_lookback"])
    breakers = breaker_blocks(bars, blocks)
    pools = liquidity_pools(bars, swings, atr_value, cfg["equal_level_atr"], offset_hours=offset,
                            session_days=int(cfg.get("session_pool_days", 3)), ref_levels=ref_levels)
    sweeps = liquidity_sweeps(bars, pools, cfg["setup_lookback"], cfg["sweep_max_bars"])
    rng = dealing_range(bars, swings, cfg["range_lookback"], cfg["ote_low"], cfg["ote_high"])
    if bias in {"bullish", "bearish"}:
        effective_bias, bias_source = bias, "htf"
    elif self_bias and structure["trend"] in {"bullish", "bearish"}:
        effective_bias, bias_source = structure["trend"], "self"
    else:
        effective_bias, bias_source = None, None

    zones: list[dict[str, Any]] = []
    retired: list[str] = []
    disp_with_fvg = {d["index"] for d in disp if d["with_fvg"]}
    for item in [*blocks, *breakers, *gaps]:
        if item["status"] not in {"active", "mitigated", "partial"}:
            # Closed through / fully filled: consumers may alert ZONE_INVALIDATED for these ids only.
            retired.append(zone_id(symbol, timeframe, item["kind"], str(item["time"]), item["top"], item["bottom"]))
            continue
        zone = {**item, "zone_id": zone_id(symbol, timeframe, item["kind"], str(item["time"]), item["top"], item["bottom"]),
                "symbol": symbol, "timeframe": timeframe, "schema_version": SCHEMA_VERSION}
        loc = zone_location(zone, rng)
        zone.update(loc)
        score = 20
        notes = [f"{item['kind']} {item['bias']}"]
        if effective_bias and item["bias"] == effective_bias:
            score += 15; notes.append(f"aligned with {effective_bias} bias")
        if (item["bias"] == "bullish" and loc["in_discount"]) or (item["bias"] == "bearish" and loc["in_premium"]):
            score += 15; notes.append("in discount" if item["bias"] == "bullish" else "in premium")
        # G-3: OTE is setup-specific (from sweep extreme to MSS), not a global dealing-range property.
        # Zone scoring does NOT include OTE; only setup scoring uses the setup's leg OTE.
        if item.get("created_index") in disp_with_fvg or (item["kind"] == "FVG" and item["index"] in {d["index"] for d in disp}):
            score += 10; notes.append("born from displacement")
        zone["score"] = min(100, score)
        zone["confluences"] = notes
        zones.append(zone)
    zones.sort(key=lambda z: (z["score"], z["created_index"]), reverse=True)
    zones = zones[: cfg["max_zones"]]

    rejections: dict[str, int] = {}
    setups = build_setups(symbol, timeframe, bars, effective_bias, structure, zones, sweeps, disp, rng, cfg, now=now, context=context,
                          swings=swings, pools=pools, bias_source=bias_source, rejections=rejections)
    setup_scores = {s["zone_id"]: s["score"] for s in setups}
    for zone in zones:
        if zone["zone_id"] in setup_scores:
            zone["score"] = max(zone["score"], setup_scores[zone["zone_id"]])
            zone["setup"] = True

    last_time = _t(bars[-1])
    bias_state = "ok" if effective_bias in {"bullish", "bearish"} else "needs_htf"
    return {
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "symbol": symbol,
        "timeframe": timeframe,
        "status": "ok",
        "bias_state": bias_state,
        "bias_source": bias_source,
        "bias_note": None if bias_state == "ok" else "HTF bias unavailable (<20 bars or no trend): setups paused, zones still tracked",
        "bars_analyzed": len(bars),
        "first_bar_time": bars[0]["time"],
        "last_bar_time": bars[-1]["time"],
        "last_close": _f(bars[-1]["close"]),
        "atr": atr_value,
        "bias": effective_bias,
        "structure": {"trend": structure["trend"], "events": structure["events"][-12:]},
        "swings": swings[-24:],
        "order_blocks": [b for b in blocks if b["status"] != "invalidated"][-12:],
        "breakers": [b for b in breakers if b["status"] != "invalidated"][-8:],
        "fvgs": [g for g in gaps if g["status"] in {"active", "partial"}][-16:],
        "liquidity": pools,
        "sweeps": sweeps[-12:],
        "displacements": disp[-12:],
        "dealing_range": rng,
        "killzone": killzone_label(last_time, offset) if last_time else None,
        "zones": zones,
        "retired_zone_ids": retired,
        "setups": setups,
        "setup_rejections": rejections,
    }


def _htf_bias_at_time(htf_bars: list[Bar], ltf_time: Optional[datetime], htf_results_by_close: list[tuple[datetime, Optional[str]]]) -> Optional[str]:  # noqa: ARG001
    """Causal HTF bias vigente em ``ltf_time``: último H4 fechado <= ltf_time."""
    if ltf_time is None or not htf_results_by_close:
        return None
    best: Optional[str] = None
    for close_time, bias in htf_results_by_close:
        if close_time <= ltf_time:
            best = bias
        else:
            break
    return best


def analyze_symbol(
    symbol: str,
    bars_by_timeframe: dict[str, list[Bar]],
    *,
    htf: str = "H4",
    config: Optional[dict[str, Any]] = None,
    now: Optional[datetime] = None,
    context: Optional[dict[str, Any]] = None,
    causal: bool = False,
) -> dict[str, Any]:
    """HTF defines bias; every timeframe is analyzed with that bias.

    ``causal=False`` preserves the current live-snapshot behavior (single HTF
    bias injected into all LTFs). ``causal=True`` aligns each LTF bar's HTF
    bias to the last HTF bar closed at or before that LTF time (merge_asof),
    suitable for replay / backtest / research. Callers that need per-bar
    causality should also use :func:`replay_symbol`.
    """
    cfg = _cfg(config)
    htf_bars = bars_by_timeframe.get(htf, [])
    # Previous day/week from the HTF: a 400-bar M15 window holds only ~4 days.
    offset = (context or {}).get("server_utc_offset_hours")
    ref = reference_levels(htf_bars, offset) if htf_bars else None
    htf_result = (analyze_timeframe(symbol, htf, htf_bars, config=cfg, now=now, context=context, self_bias=True, ref_levels=ref)
                  if htf in bars_by_timeframe else None)
    bias = htf_result["bias"] if htf_result and htf_result.get("status") == "ok" else None

    # Pass HTF trend to LTF setups so the AI payload has h4_trend (P2).
    htf_trend = htf_result.get("structure", {}).get("trend") if htf_result and htf_result.get("status") == "ok" else None
    ltf_context = {**(context or {}), "htf_trend": htf_trend}

    # Build causal HTF series when requested: bias at each HTF close.
    htf_bias_series: list[tuple[datetime, Optional[str]]] = []
    if causal and htf_bars:
        min_bars = max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2)
        for end in range(min_bars, len(htf_bars) + 1):
            window = htf_bars[:end]
            res = analyze_timeframe(symbol, htf, window, config=cfg, now=now, context=context, self_bias=True)
            close_t = _close_time(window[-1], htf)
            if close_t is not None:
                htf_bias_series.append((close_t, res.get("bias") if res.get("status") == "ok" else None))

    # Precompute htf close for live bars_ref population.
    htf_close = _t(htf_bars[-1]) if htf_bars else None
    # When computing causal HTF series, use htf_close_time helper to stay consistent.
    results: dict[str, Any] = {}
    for tf, bars in bars_by_timeframe.items():
        if tf == htf and htf_result is not None:
            # HTF itself is never re-biased by causal; expose causal series and bars_ref.
            if causal and htf_bias_series:
                htf_result = {**htf_result, "htf_bias_series": [{"close_time": t.isoformat(timespec="seconds"), "bias": b} for t, b in htf_bias_series]}
            # Ensure HTF setups also carry htf_time (self-reference).
            if htf_close is not None:
                for setup in htf_result.get("setups", []):
                    if not setup.get("bars_ref", {}).get("htf_time"):
                        setup["bars_ref"] = {**setup.get("bars_ref", {}), "htf_time": htf_close.isoformat(timespec="seconds")}
            results[tf] = htf_result
            continue
        if causal and htf_bias_series and bars:
            # For replay we evaluate each LTF prefix with the bias vigente at its close.
            # Keep the aggregated result as the last prefix (full window) plus series.
            ltf_series: list[tuple[datetime, Optional[str]]] = []
            min_ltf = max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2)
            last_res: Optional[dict[str, Any]] = None
            for end in range(min_ltf, len(bars) + 1):
                window = bars[:end]
                ltf_close = _close_time(window[-1], tf)
                causal_bias = _htf_bias_at_time(htf_bars, ltf_close, htf_bias_series)
                # Previous day/week from HTF bars closed by the LTF close, exactly as live does.
                if htf_bars and ltf_close is not None:
                    h_end = bisect.bisect_right([_close_time(b, htf) for b in htf_bars], ltf_close)
                    causal_ref = reference_levels(htf_bars[:h_end], offset) if h_end else None
                else:
                    causal_ref = None
                res = analyze_timeframe(symbol, tf, window, bias=causal_bias, config=cfg, now=now, context=ltf_context, ref_levels=causal_ref)
                if ltf_close is not None:
                    ltf_series.append((ltf_close, causal_bias))
                last_res = res
            if last_res is not None:
                last_res = {**last_res, "htf_bias_series": [{"close_time": t.isoformat(timespec="seconds"), "bias": b} for t, b in ltf_series]}
                # bars_ref for the final bar reflects the causal HTF close actually used.
                final_close = _close_time(bars[-1], tf) if bars else None
                causal_htf_close = None
                for ct, _ in reversed(htf_bias_series):
                    if final_close is not None and ct <= final_close:
                        causal_htf_close = ct
                        break
                for setup in last_res.get("setups", []):
                    setup["bars_ref"] = {**setup.get("bars_ref", {}), "htf_time": causal_htf_close.isoformat(timespec="seconds") if causal_htf_close else None}
                results[tf] = last_res
            else:
                # Causal with too little history for a series: the full-window
                # bias/ref would leak future bars (E3) — keep the LTF unknown.
                if causal:
                    results[tf] = analyze_timeframe(symbol, tf, bars, bias=None, config=cfg, now=now, context=ltf_context, ref_levels=None)
                else:
                    results[tf] = analyze_timeframe(symbol, tf, bars, bias=bias, config=cfg, now=now, context=ltf_context)
        else:
            results[tf] = analyze_timeframe(symbol, tf, bars, bias=bias, config=cfg, now=now, context=ltf_context, ref_levels=ref)
            # Live snapshot: populate htf_time for consumers that render bars_ref.
            if htf_close is not None:
                for setup in results[tf].get("setups", []):
                    if not setup.get("bars_ref", {}).get("htf_time"):
                        setup["bars_ref"] = {**setup.get("bars_ref", {}), "htf_time": htf_close.isoformat(timespec="seconds")}
    setups = sorted((s for r in results.values() for s in r.get("setups", [])), key=lambda s: s["score"], reverse=True)
    return {"schema_version": SCHEMA_VERSION, "symbol": symbol, "htf": htf, "bias": bias, "timeframes": results, "setups": setups,
            "best_score": setups[0]["score"] if setups else 0, "causal": bool(causal)}


def replay_symbol(
    symbol: str,
    bars_by_timeframe: dict[str, list[Bar]],
    *,
    htf: str = "H4",
    config: Optional[dict[str, Any]] = None,
    now: Optional[datetime] = None,
    context: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Bar-by-bar replay: snapshot causal após cada barra fechada do LTF.

    Retorna lista de snapshots no formato de :func:`analyze_symbol` com
    ``causal=True`` truncado barra a barra. Útil para invariante
    ``replay incremental == lote`` e para pesquisa sem contaminar o snapshot
    ao vivo.
    """
    cfg = _cfg(config)
    htf_bars_all = bars_by_timeframe.get(htf, [])
    # Identify the LTF with most bars as driver; otherwise first non-HTF.
    ltf_candidates = [tf for tf in bars_by_timeframe if tf != htf]
    driver_tf = max(ltf_candidates, key=lambda tf: len(bars_by_timeframe[tf])) if ltf_candidates else htf
    driver_bars = bars_by_timeframe.get(driver_tf, [])
    min_bars = max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2)
    snapshots: list[dict[str, Any]] = []
    for end in range(min_bars, len(driver_bars) + 1):
        window_by_tf: dict[str, list[Bar]] = {}
        driver_close = _close_time(driver_bars[end - 1], driver_tf)
        for tf, bars in bars_by_timeframe.items():
            if tf == driver_tf:
                window_by_tf[tf] = bars[:end]
            else:
                # Include only bars CLOSED at or before the driver bar's close.
                # (E3: comparing opens let a still-open HTF bar leak in.)
                if driver_close is None:
                    window_by_tf[tf] = bars
                else:
                    window_by_tf[tf] = [b for b in bars if (_close_time(b, tf) is not None and _close_time(b, tf) <= driver_close)]
                    # No closed bar yet → TF absent (bias unknown), never a
                    # partial/open bar (the old bars[:1] fallback leaked).
        snapshots.append(analyze_symbol(symbol, window_by_tf, htf=htf, config=cfg, now=now, context=context, causal=True))
    return snapshots


# -------------------------------------------------------------- proximity
def proximity_events(zones: list[dict[str, Any]], price: float, atr_value: float, proximity_atr: float = 0.5) -> list[dict[str, Any]]:
    """Which zones the current price is approaching / inside / at CE."""
    events = []
    threshold = max(atr_value * proximity_atr, 1e-12)
    ce_threshold = max(atr_value * 0.05, 1e-12)
    for zone in zones:
        if zone.get("status") not in {"active", "mitigated", "partial"}:
            continue
        top, bottom, ce = zone["top"], zone["bottom"], zone.get("ce", (zone["top"] + zone["bottom"]) / 2)
        if bottom <= price <= top:
            kind = "PRICE_AT_CE" if abs(price - ce) <= ce_threshold else "PRICE_IN_ZONE"
            distance = 0.0
        else:
            distance = bottom - price if price < bottom else price - top
            if distance > threshold:
                continue
            kind = "PRICE_APPROACHING"
        events.append({"type": kind, "zone_id": zone["zone_id"], "zone_kind": zone["kind"], "bias": zone["bias"], "distance": distance,
                       "distance_atr": round(distance / atr_value, 3) if atr_value else None, "price": price, "score": zone.get("score", 0)})
    return events
