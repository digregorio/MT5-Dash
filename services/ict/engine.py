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

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from services.trade_enrichment import killzone_label, parse_time, naive

Bar = dict[str, Any]

SCHEMA_VERSION = 1

DEFAULT_CONFIG: dict[str, Any] = {
    "swing_left": 3,
    "swing_right": 3,
    "atr_period": 14,
    "displacement_atr": 1.5,
    "displacement_close_frac": 2 / 3,   # displacement: fechamento no terço extremo da vela
    "fvg_min_atr": 0.15,
    "equal_level_atr": 0.15,
    "ob_lookback": 12,
    "range_lookback": 120,
    "setup_lookback": 80,
    "sweep_max_bars": 3,               # raid multi-barra: fechar de volta em até N barras
    "ote_low": 0.62,
    "ote_high": 0.79,
    "max_zones": 30,
    "weights": {
        "bias_aligned": 25,
        "sweep_major": 20,
        "sweep_minor": 10,
        "displacement_fvg": 20,
        "zone_ote": 15,
        "zone_discount": 8,
        "killzone": 10,
        "no_high_impact_event": 10,            "context_aligned": 10,

    },
}

MAJOR_POOLS = {"PDH", "PDL", "PWH", "PWL", "EQH", "EQL", "ASIA_H", "ASIA_L", "LONDON_H", "LONDON_L", "NY_H", "NY_L"}


# ---------------------------------------------------------------------- utils
def _cfg(config: Optional[dict[str, Any]]) -> dict[str, Any]:
    merged = {**DEFAULT_CONFIG, **(config or {})}
    merged["weights"] = {**DEFAULT_CONFIG["weights"], **((config or {}).get("weights") or {})}
    return merged


def _t(bar: Bar) -> Optional[datetime]:
    return naive(parse_time(bar.get("time")))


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
    """Confirmed pivots only: a swing needs ``right`` closed bars after it."""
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
def fair_value_gaps(bars: list[Bar], atr_value: float, min_atr: float = 0.15) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    local = _atr_series(bars)
    for i in range(2, len(bars)):
        ref = local[i] if i < len(local) and local[i] > 0 else atr_value
        threshold = ref * min_atr
        h2, l2 = _f(bars[i - 2]["high"]), _f(bars[i - 2]["low"])
        h0, l0 = _f(bars[i]["high"]), _f(bars[i]["low"])
        if l0 > h2 and (l0 - h2) >= threshold:
            gaps.append({"kind": "FVG", "bias": "bullish", "index": i - 1, "created_index": i, "time": bars[i - 1]["time"],
                         "top": l0, "bottom": h2, "ce": (l0 + h2) / 2, "status": "active"})
        elif h0 < l2 and (l2 - h0) >= threshold:
            gaps.append({"kind": "FVG", "bias": "bearish", "index": i - 1, "created_index": i, "time": bars[i - 1]["time"],
                         "top": l2, "bottom": h0, "ce": (l2 + h0) / 2, "status": "active"})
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
                  close_frac: float = 2 / 3) -> list[dict[str, Any]]:
    """Displacement candles: body >= k*ATR *and* close in the extreme third.

    The close-location gate (ICT: displacement must close near its extreme) is
    what separates real institutional expansion from a large two-way candle;
    ``close_frac=0`` disables it. Setups still grade displacement with/without
    FVG downstream.
    """
    fvg_middle = {g["index"]: g for g in gaps}
    out = []
    if atr_value <= 0:
        return out
    local = _atr_series(bars)
    for i, bar in enumerate(bars):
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
        gap = fvg_middle.get(i)
        out.append({"index": i, "time": bar["time"], "direction": "bullish" if c > o else "bearish",
                    "body": body, "atr_multiple": round(body / ref, 2) if ref else 0.0, "close_frac": round(frac, 3),
                    "with_fvg": gap is not None, "fvg_time": gap["time"] if gap else None})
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
    """Pool bucket for today's session highs/lows (server clock, naive)."""
    from services.trade_enrichment import SESSION_POOL_RANGES

    minutes = dt.hour * 60 + dt.minute
    for name, (start, end) in SESSION_POOL_RANGES.items():
        if start <= minutes < end:
            return name
    return None


def liquidity_pools(bars: list[Bar], swings: list[dict[str, Any]], atr_value: float, equal_atr: float = 0.15) -> list[dict[str, Any]]:
    pools: list[dict[str, Any]] = []
    if not bars:
        return pools
    tol = max(atr_value * equal_atr, 1e-12)
    # Equal highs / lows from confirmed swings
    highs = [s for s in swings if s["kind"] == "high"][-12:]
    lows = [s for s in swings if s["kind"] == "low"][-12:]
    for group, label, side in ((highs, "EQH", "buy_side"), (lows, "EQL", "sell_side")):
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                if abs(group[a]["price"] - group[b]["price"]) <= tol:
                    price = max(group[a]["price"], group[b]["price"]) if side == "buy_side" else min(group[a]["price"], group[b]["price"])
                    pools.append({"kind": label, "side": side, "price": price, "time": group[b]["time"], "index": group[b]["index"],
                                  "touches": 2, "source": "swings"})
    # Previous day / week / session extremes from the bars themselves
    times = [_t(b) for b in bars]
    last = times[-1]
    if last is not None:
        by_day: dict[Any, list[int]] = {}
        by_week: dict[Any, list[int]] = {}
        for i, t in enumerate(times):
            if t is None:
                continue
            by_day.setdefault(t.date(), []).append(i)
            iso = t.isocalendar()
            by_week.setdefault((iso[0], iso[1]), []).append(i)
        days = sorted(by_day)
        if len(days) >= 2:
            prev = by_day[days[-2]]
            pools.append({"kind": "PDH", "side": "buy_side", "price": max(_f(bars[i]["high"]) for i in prev), "time": bars[prev[-1]]["time"], "index": prev[-1], "source": "previous_day"})
            pools.append({"kind": "PDL", "side": "sell_side", "price": min(_f(bars[i]["low"]) for i in prev), "time": bars[prev[-1]]["time"], "index": prev[-1], "source": "previous_day"})
        weeks = sorted(by_week)
        if len(weeks) >= 2:
            prev = by_week[weeks[-2]]
            pools.append({"kind": "PWH", "side": "buy_side", "price": max(_f(bars[i]["high"]) for i in prev), "time": bars[prev[-1]]["time"], "index": prev[-1], "source": "previous_week"})
            pools.append({"kind": "PWL", "side": "sell_side", "price": min(_f(bars[i]["low"]) for i in prev), "time": bars[prev[-1]]["time"], "index": prev[-1], "source": "previous_week"})
        today = by_day.get(last.date(), [])
        sessions: dict[str, list[int]] = {}
        for i in today:
            label = _session_of(times[i]) if times[i] else None
            if label:
                sessions.setdefault(label, []).append(i)
        for label, idx in sessions.items():
            pools.append({"kind": f"{label}_H", "side": "buy_side", "price": max(_f(bars[i]["high"]) for i in idx), "time": bars[idx[-1]]["time"], "index": idx[-1], "source": "session"})
            pools.append({"kind": f"{label}_L", "side": "sell_side", "price": min(_f(bars[i]["low"]) for i in idx), "time": bars[idx[-1]]["time"], "index": idx[-1], "source": "session"})
    return pools


def liquidity_sweeps(bars: list[Bar], pools: list[dict[str, Any]], lookback: int = 80,
                     raid_max_bars: int = 3) -> list[dict[str, Any]]:
    """Sweep (raid) = wick beyond the pool with close back inside.

    A raid may span up to ``raid_max_bars`` bars: price pierces the level and
    only reclaims it one or two bars later. If the close stays beyond the level
    past the window it is a *break* (BOS), not a sweep, and the pool is retired
    without firing. One event per pool (liquidity taken).
    """
    sweeps = []
    start = max(1, len(bars) - lookback)
    for pool in pools:
        first = max(start, int(pool.get("index", 0)) + 1)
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
    return {"index": index, "time": bar["time"], "pool": pool["kind"], "pool_price": pool["price"],
            "side": side, "direction": direction, "wick": wick, "extreme": extreme,
            "raid_bars": raid_bars, "major": pool["kind"] in MAJOR_POOLS}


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


def build_setups(symbol: str, timeframe: str, bars: list[Bar], bias: Optional[str], structure: dict[str, Any], zones: list[dict[str, Any]],
                 sweeps: list[dict[str, Any]], disp: list[dict[str, Any]], rng: Optional[dict[str, Any]], config: dict[str, Any],
                 now: Optional[datetime] = None, context: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    """D2 sequencer with hard gates: sweep + MSS + aligned zone are mandatory.

    Displacement+FVG is required for Tier A (>=75); without it the setup is
    capped at 69 (watch). OTE/killzone act as multipliers, not free bonuses.
    High-impact <30min suppresses (no bonus, capped, flagged).
    Every setup carries score_breakdown, gates, entry/sl/tp + R-multiple + tier.
    """
    if bias not in {"bullish", "bearish"} or not bars:
        return []
    weights = config["weights"]
    lookback_start = max(0, len(bars) - config["setup_lookback"])
    want_side = "sell_side" if bias == "bullish" else "buy_side"
    candidate_sweeps = [s for s in sweeps if s["index"] >= lookback_start and s["side"] == want_side]
    if not candidate_sweeps:
        return []
    context = context or {}
    kz, kz_active = _killzone_now(now, context.get("server_utc_offset_hours"))
    setups: list[dict[str, Any]] = []
    for sweep in candidate_sweeps:
        mss = next((e for e in structure["events"] if e["index"] > sweep["index"] and e["direction"] == bias), None)
        if mss is None:
            continue
        # Displacement is part of the causal sequence. A large candle printed
        # after the MSS cannot be used to explain that MSS retrospectively.
        disp_bar = next((d for d in disp if sweep["index"] <= d["index"] <= mss["index"] and d["direction"] == bias), None)
        # A setup is only knowable at the MSS close. Zones created after that
        # bar are future information and must not qualify the historical setup.
        window_zones = [z for z in zones if z["bias"] == bias and z["status"] in {"active", "mitigated"}
                        and sweep["index"] <= z["created_index"] <= mss["index"]]
        if not window_zones:
            continue
        for zone in window_zones:
            loc = zone_location(zone, rng)
            aligned_side = loc["in_discount"] if bias == "bullish" else loc["in_premium"]
            if aligned_side is False:
                continue
            # --- base score with breakdown (no free killzone/no-event bonus) ---
            breakdown: list[dict[str, Any]] = []
            confluences: list[str] = []
            base = 0
            base += weights["bias_aligned"]; breakdown.append({"rule": "htf_bias_aligned", "points": weights["bias_aligned"], "max": weights["bias_aligned"]}); confluences.append(f"HTF bias {bias}")
            if sweep["major"]:
                base += weights["sweep_major"]; breakdown.append({"rule": "sweep_major", "points": weights["sweep_major"], "max": weights["sweep_major"]}); confluences.append(f"Sweep of {sweep['pool']} @ {sweep['pool_price']:.5g}")
            else:
                base += weights["sweep_minor"]; breakdown.append({"rule": "sweep_minor", "points": weights["sweep_minor"], "max": weights["sweep_minor"]}); confluences.append(f"Sweep of {sweep['pool']} (minor) @ {sweep['pool_price']:.5g}")
            confluences.append(f"{mss['type']} {bias} @ {mss['price']:.5g}")
            breakdown.append({"rule": "mss_confirmed", "points": 0, "max": 0})
            has_disp_fvg = bool(disp_bar and disp_bar.get("with_fvg"))
            has_disp = bool(disp_bar)
            if has_disp_fvg:
                base += weights["displacement_fvg"]; breakdown.append({"rule": "displacement_fvg", "points": weights["displacement_fvg"], "max": weights["displacement_fvg"]}); confluences.append(f"Displacement {disp_bar['atr_multiple']}x ATR with FVG")
            elif has_disp:
                half = weights["displacement_fvg"] // 2; base += half; breakdown.append({"rule": "displacement_no_fvg", "points": half, "max": weights["displacement_fvg"]}); confluences.append(f"Displacement {disp_bar['atr_multiple']}x ATR (no FVG)")
            else:
                breakdown.append({"rule": "displacement_missing", "points": 0, "max": weights["displacement_fvg"]}); confluences.append("No displacement in window (capped: watch only)")
            in_ote = bool(loc["in_ote"])
            if in_ote:
                base += weights["zone_ote"]; breakdown.append({"rule": "zone_ote", "points": weights["zone_ote"], "max": weights["zone_ote"]}); confluences.append("Zone inside OTE (62-79%)")
            elif aligned_side:
                base += weights["zone_discount"]; breakdown.append({"rule": "zone_discount_premium", "points": weights["zone_discount"], "max": weights["zone_ote"]}); confluences.append("Zone in discount" if bias == "bullish" else "Zone in premium")
            ef_direction = str(context.get("edgefinder_direction") or "").lower()
            ef_aligned = ef_direction and ((bias == "bullish" and ef_direction in {"bullish", "long", "buy"}) or (bias == "bearish" and ef_direction in {"bearish", "short", "sell"}))
            if ef_aligned:
                base += weights["context_aligned"]; breakdown.append({"rule": "edgefinder_aligned", "points": weights["context_aligned"], "max": weights["context_aligned"]}); confluences.append(f"EdgeFinder context {ef_direction}")
            # --- multipliers (OTE/killzone) ---
            mult = 1.0
            mult_notes: list[str] = []
            if in_ote:
                mult *= 1.10; mult_notes.append("OTE x1.10")
            if kz_active:
                mult *= 1.05; mult_notes.append(f"Killzone {kz} x1.05"); confluences.append(f"Killzone {kz}")
            else:
                mult *= 0.95; mult_notes.append("outside killzone x0.95")
            # --- high-impact gate ---
            minutes_to_event = context.get("minutes_to_high_impact_event")
            suppressed_by_news = minutes_to_event is not None and minutes_to_event <= 30
            if suppressed_by_news:
                confluences.append(f"High-impact event in {minutes_to_event} min: SUPPRESSED (no trade)")
            else:
                confluences.append("No high-impact event within 30 min")
            score = int(round(min(100, base * mult)))
            if suppressed_by_news:
                score = min(score, 54)
            # --- hard caps for missing displacement (D2 core rule) ---
            if not has_disp:
                score = min(score, 59)
            elif not has_disp_fvg:
                score = min(score, 69)
            gates = {
                "sweep": True, "mss": True, "zone_aligned": True,
                "displacement": has_disp, "displacement_fvg": has_disp_fvg,
                "ote": in_ote, "killzone_active": bool(kz_active),
                "htf_aligned": True, "news_clear": not suppressed_by_news,
            }
            tier = "A+" if score >= 80 and has_disp_fvg and in_ote and not suppressed_by_news else ("A" if score >= 70 else ("watch" if score >= 55 else "filtered"))
            # --- entry / SL / TP / R ---
            ce = zone.get("ce", (zone["top"] + zone["bottom"]) / 2)
            entry = float(ce)
            invalidation = float(zone["bottom"] if bias == "bullish" else zone["top"])
            risk = abs(entry - invalidation) or 1e-9
            if rng:
                tp1 = float(rng["high"] if bias == "bullish" else rng["low"])
            else:
                tp1 = entry + (2 * risk if bias == "bullish" else -2 * risk)
            tp2 = entry + (2 * (tp1 - entry) if bias == "bullish" else 2 * (tp1 - entry))
            r_multiple = abs(tp1 - entry) / risk if risk else 0.0
            setups.append({
                "schema_version": SCHEMA_VERSION,
                "setup_id": zone_id(symbol, timeframe, f"SETUP-{zone['kind']}", str(zone["time"]), zone["top"], zone["bottom"]),
                "symbol": symbol, "timeframe": timeframe, "bias": bias, "direction": "long" if bias == "bullish" else "short",
                "score": score, "score_breakdown": breakdown, "multiplier": round(mult, 3), "multiplier_notes": mult_notes,
                "gates": gates, "tier": tier, "suppressed": bool(suppressed_by_news),
                "suppressed_reason": f"high-impact in {minutes_to_event}min" if suppressed_by_news else None,
                "confluences": confluences,
                "zone_id": zone["zone_id"], "zone_kind": zone["kind"], "zone_top": zone["top"], "zone_bottom": zone["bottom"], "zone_ce": zone["ce"],
                "entry": entry, "sl": invalidation, "tp1": tp1, "tp2": tp2, "r_multiple": round(r_multiple, 2),
                "sweep": {"pool": sweep["pool"], "price": sweep["pool_price"], "time": sweep["time"], "major": bool(sweep.get("major"))},
                "mss": {"type": mss["type"], "price": mss["price"], "time": mss["time"]},
                "displacement": disp_bar,
                "dealing_range": {k: rng[k] for k in ("high", "low", "equilibrium", "ote_bottom", "ote_top", "position")} if rng else None,
                "killzone": kz, "killzone_active": bool(kz_active),
                "bars_ref": {"htf_time": context.get("htf_bar_time") or context.get("htf_close_time"), "ltf_time": bars[-1].get("time") if bars else None},
                "quality": str(context.get("quality") or "live"),
                "invalidation": invalidation,
                "targets": [tp1, tp2],
                "created_bar_time": mss["time"],
                "status": "active",
            })
    # best score per zone
    best: dict[str, dict[str, Any]] = {}
    for setup in setups:
        current = best.get(setup["zone_id"])
        if current is None or setup["score"] > current["score"]:
            best[setup["zone_id"]] = setup
    return sorted(best.values(), key=lambda s: s["score"], reverse=True)


# ----------------------------------------------------------------- analyze
def analyze_timeframe(symbol: str, timeframe: str, bars: list[Bar], *, bias: Optional[str] = None, config: Optional[dict[str, Any]] = None,
                      now: Optional[datetime] = None, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    cfg = _cfg(config)
    bars = [b for b in bars if b.get("time") is not None]
    if len(bars) < max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2):
        return {"schema_version": SCHEMA_VERSION, "symbol": symbol, "timeframe": timeframe, "status": "insufficient_bars", "bars_analyzed": len(bars),
                "zones": [], "setups": [], "liquidity": [], "sweeps": [], "structure": {"trend": None, "events": []}}
    atr_value = atr(bars, cfg["atr_period"])
    swings = find_swings(bars, cfg["swing_left"], cfg["swing_right"])
    structure = market_structure(bars, swings)
    gaps = fair_value_gaps(bars, atr_value, cfg["fvg_min_atr"])
    disp = displacements(bars, atr_value, gaps, cfg["displacement_atr"], cfg["displacement_close_frac"])
    blocks = order_blocks(bars, structure["events"], cfg["ob_lookback"])
    breakers = breaker_blocks(bars, blocks)
    pools = liquidity_pools(bars, swings, atr_value, cfg["equal_level_atr"])
    sweeps = liquidity_sweeps(bars, pools, cfg["setup_lookback"], cfg["sweep_max_bars"])
    rng = dealing_range(bars, swings, cfg["range_lookback"], cfg["ote_low"], cfg["ote_high"])
    effective_bias = bias or structure["trend"]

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
        if loc["in_ote"]:
            score += 10; notes.append("inside OTE")
        if item.get("created_index") in disp_with_fvg or (item["kind"] == "FVG" and item["index"] in {d["index"] for d in disp}):
            score += 10; notes.append("born from displacement")
        zone["score"] = min(100, score)
        zone["confluences"] = notes
        zones.append(zone)
    zones.sort(key=lambda z: (z["score"], z["created_index"]), reverse=True)
    zones = zones[: cfg["max_zones"]]

    setups = build_setups(symbol, timeframe, bars, effective_bias, structure, zones, sweeps, disp, rng, cfg, now=now, context=context)
    setup_scores = {s["zone_id"]: s["score"] for s in setups}
    for zone in zones:
        if zone["zone_id"] in setup_scores:
            zone["score"] = max(zone["score"], setup_scores[zone["zone_id"]])
            zone["setup"] = True

    last_time = _t(bars[-1])
    bias_state = "ok" if effective_bias in {"bullish", "bearish"} else "needs_htf"
    return {
        "schema_version": SCHEMA_VERSION,
        "symbol": symbol,
        "timeframe": timeframe,
        "status": "ok",
        "bias_state": bias_state,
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
        "killzone": killzone_label(last_time, (context or {}).get("server_utc_offset_hours")) if last_time else None,
        "zones": zones,
        "retired_zone_ids": retired,
        "setups": setups,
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
    htf_result = analyze_timeframe(symbol, htf, htf_bars, config=cfg, now=now, context=context) if htf in bars_by_timeframe else None
    bias = htf_result["bias"] if htf_result and htf_result.get("status") == "ok" else None

    # Build causal HTF series when requested: bias at each HTF close.
    htf_bias_series: list[tuple[datetime, Optional[str]]] = []
    if causal and htf_bars:
        min_bars = max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2)
        for end in range(min_bars, len(htf_bars) + 1):
            window = htf_bars[:end]
            res = analyze_timeframe(symbol, htf, window, config=cfg, now=now, context=context)
            close_t = _t(window[-1])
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
                ltf_close = _t(window[-1])
                causal_bias = _htf_bias_at_time(htf_bars, ltf_close, htf_bias_series)
                res = analyze_timeframe(symbol, tf, window, bias=causal_bias, config=cfg, now=now, context=context)
                if ltf_close is not None:
                    ltf_series.append((ltf_close, causal_bias))
                last_res = res
            if last_res is not None:
                last_res = {**last_res, "htf_bias_series": [{"close_time": t.isoformat(timespec="seconds"), "bias": b} for t, b in ltf_series]}
                # bars_ref for the final bar reflects the causal HTF close actually used.
                final_close = _t(bars[-1]) if bars else None
                causal_htf_close = None
                for ct, _ in reversed(htf_bias_series):
                    if final_close is not None and ct <= final_close:
                        causal_htf_close = ct
                        break
                for setup in last_res.get("setups", []):
                    setup["bars_ref"] = {**setup.get("bars_ref", {}), "htf_time": causal_htf_close.isoformat(timespec="seconds") if causal_htf_close else None}
                results[tf] = last_res
            else:
                results[tf] = analyze_timeframe(symbol, tf, bars, bias=bias, config=cfg, now=now, context=context)
        else:
            results[tf] = analyze_timeframe(symbol, tf, bars, bias=bias, config=cfg, now=now, context=context)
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
        driver_close = _t(driver_bars[end - 1])
        for tf, bars in bars_by_timeframe.items():
            if tf == driver_tf:
                window_by_tf[tf] = bars[:end]
            else:
                # Include only bars closed at or before driver_close.
                if driver_close is None:
                    window_by_tf[tf] = bars
                else:
                    window_by_tf[tf] = [b for b in bars if (_t(b) is not None and _t(b) <= driver_close)]
                    if not window_by_tf[tf]:
                        window_by_tf[tf] = bars[:1]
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
