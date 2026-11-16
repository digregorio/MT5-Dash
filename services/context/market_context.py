"""Pure market-context primitives (Fase 1.1 / Task 4) plus the
``market_context()`` envelope, ``classify_regime()`` and ``state_code()``
(Task 5).

Six pure functions over closed bars: candle anatomy, EMA stack, RSI, MACD
histogram, ADX/DI (Wilder) and the ATR percentile. No MT5, no pandas, no I/O;
the caller feeds bars/closes. Mirrors the fail-open ``None`` style of
``services/ict/pairlist.py``: an unmeasurable field is ``None``, never forged.

``market_context()``, ``classify_regime()`` and ``state_code()`` are added by
Task 5. The module stays dependency-free except stdlib and
``services.dema_supertrend_indicators``.
"""
from __future__ import annotations

import math
from datetime import datetime as _datetime, timedelta as _timedelta

from services.dema_supertrend_indicators import ema, wilder_atr


# ------------------------------------------------------------------ anatomy
def candle_anatomy(bar: dict, prev: dict | None, atr: float | None) -> dict:
    """Single-candle anatomy plus pattern classification.

    ``atr`` is the ATR of THIS candle's own prefix (not the last bar's ATR):
    ``range_atr`` therefore describes the candle in its own volatility units.
    Percentages are integers 0-100; ratios round to 2 decimals. Zero range
    yields a DOJI with all percentage fields ``None``.
    """
    open_ = float(bar.get("open") or 0.0)
    high = float(bar.get("high") or 0.0)
    low = float(bar.get("low") or 0.0)
    close = float(bar.get("close") or 0.0)

    rng = high - low
    body = abs(close - open_)

    body_pct: int | None = None
    upper_pct: int | None = None
    lower_pct: int | None = None
    close_pos: int | None = None
    if rng > 0:
        body_pct = int(round(body / rng * 100.0))
        upper_pct = int(round((high - max(open_, close)) / rng * 100.0))
        lower_pct = int(round((min(open_, close) - low) / rng * 100.0))
        close_pos = int(round((close - low) / rng * 100.0))

    range_atr = round(rng / atr, 2) if (atr is not None and atr > 0) else None

    gap_pct: float | None = None
    closed_above: bool | None = None
    closed_below: bool | None = None
    if prev is not None:
        pc = float(prev.get("close") or 0.0)
        if pc:
            gap_pct = round((open_ - pc) / pc * 100.0, 2)
        closed_above = close > float(prev.get("high") or 0.0)
        closed_below = close < float(prev.get("low") or 0.0)

    if close > open_:
        direction = "bull"
    elif close < open_:
        direction = "bear"
    else:
        direction = "doji"

    pattern = _classify_pattern(open_, high, low, close, prev, rng, body)

    exhaustion_risk = range_atr > 2.5 if range_atr is not None else None

    return {
        "dir": direction,
        "body_pct": body_pct,
        "upper_wick_pct": upper_pct,
        "lower_wick_pct": lower_pct,
        "close_position_pct": close_pos,
        "range_atr": range_atr,
        "gap_pct": gap_pct,
        "closed_above_prev_high": closed_above,
        "closed_below_prev_low": closed_below,
        "pattern": pattern,
        "exhaustion_risk": exhaustion_risk,
    }


def _classify_pattern(open_: float, high: float, low: float, close: float,
                      prev: dict | None, rng: float, body: float) -> str:
    """Closed enum with fixed precedence: DOJI > engulf > INSIDE > PIN > NONE."""
    if rng <= 0 or body <= 0.10 * rng:
        return "DOJI"

    if prev is not None:
        po = float(prev.get("open") or 0.0)
        ph = float(prev.get("high") or 0.0)
        pl = float(prev.get("low") or 0.0)
        pc = float(prev.get("close") or 0.0)
        prev_bull = pc > po
        prev_bear = pc < po

        top, bottom = max(open_, close), min(open_, close)
        prev_top, prev_bottom = max(po, pc), min(po, pc)

        # Engulf: contains the previous body, at least one strict edge, opposite colours.
        contains = top >= prev_top and bottom <= prev_bottom
        strict = top > prev_top or bottom < prev_bottom
        if close > open_ and prev_bear and contains and strict:
            return "BULL_ENGULF"
        if close < open_ and prev_bull and contains and strict:
            return "BEAR_ENGULF"

        if high <= ph and low >= pl:
            return "INSIDE"

    # PIN is self-contained (wick dominance), no previous bar required.
    top, bottom = max(open_, close), min(open_, close)
    upper_wick = high - top
    lower_wick = bottom - low
    if (lower_wick >= 2 * body and lower_wick >= 0.60 * rng
            and close >= low + 2.0 / 3.0 * rng):
        return "PIN_BULL"
    if (upper_wick >= 2 * body and upper_wick >= 0.60 * rng
            and close <= low + rng / 3.0):
        return "PIN_BEAR"
    return "NONE"


# ------------------------------------------------------------------ ema stack
def ema_stack(closes: list[float], fast: int = 20, mid: int = 50,
              slow: int = 200) -> dict:
    """EMA(20/50/200) values, their ordering and the 5-bar slow slope.

    ``stack`` is ``None`` unless all three EMAs exist; ``slow_slope`` compares
    ``ema_slow[-1]`` against ``ema_slow[-6]`` (needs >= 205 closes).
    """
    e_fast, e_mid, e_slow = ema(closes, fast), ema(closes, mid), ema(closes, slow)
    f = e_fast[-1] if e_fast else None
    m = e_mid[-1] if e_mid else None
    s = e_slow[-1] if e_slow else None

    if f is None or m is None or s is None:
        stack = None
    elif f > m > s:
        stack = "BULLISH"
    elif f < m < s:
        stack = "BEARISH"
    else:
        stack = "MIXED"

    slope = None
    if len(e_slow) >= 6 and e_slow[-1] is not None and e_slow[-6] is not None:
        last, prev5 = e_slow[-1], e_slow[-6]
        if math.isclose(last, prev5, rel_tol=1e-9):
            slope = "FLAT"
        elif last > prev5:
            slope = "RISING"
        else:
            slope = "FALLING"

    return {"ema_fast": f, "ema_mid": m, "ema_slow": s, "stack": stack,
            "slow_slope": slope}


# ------------------------------------------------------------------ RSI
def rsi(closes: list[float], period: int = 14) -> int | None:
    """Wilder RSI (14 deltas = 15 closes at the default). Integer 0-100.

    Flat series -> 50 (no gain, no loss); only gains -> 100; only losses -> 0.
    ``None`` while there are fewer than ``period + 1`` closes.
    """
    if period < 1 or len(closes) < period + 1:
        return None

    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gains += d
        elif d < 0:
            losses -= d
    avg_gain, avg_loss = gains / period, losses / period

    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + (d if d > 0 else 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + (-d if d < 0 else 0.0)) / period

    if avg_loss == 0:
        return 100 if avg_gain > 0 else 50
    return int(round(100.0 - 100.0 / (1.0 + avg_gain / avg_loss)))


# ------------------------------------------------------------------ MACD
def macd_hist(closes: list[float]) -> tuple[float | None, bool | None]:
    """MACD histogram and whether it rose versus the previous bar.

    MACD = EMA12 - EMA26; signal = EMA9 of the valid MACD series; histogram in
    price units (unrounded). The first histogram appears at 34 closes, the first
    comparison at 35. Zero is a valid histogram; ``None`` only when unavailable.
    Does not depend on ``tick`` (absent from the signature).
    """
    if not closes:
        return None, None
    e12, e26 = ema(closes, 12), ema(closes, 26)
    macd = [a - b for a, b in zip(e12, e26) if a is not None and b is not None]
    if len(macd) < 9:
        return None, None

    signal = [v for v in ema(macd, 9) if v is not None]
    if not signal:
        return None, None

    hist = macd[-1] - signal[-1]
    rising: bool | None = None
    if len(signal) >= 2:
        rising = hist > (macd[-2] - signal[-2])
    return hist, rising


# ------------------------------------------------------------------ ADX / DI
def _wilder_smooth(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period < 1 or not values:
        return out
    seed = 0.0
    for i, v in enumerate(values):
        if i + 1 < period:
            seed += v
        elif i + 1 == period:
            out[i] = (seed + v) / period
        else:
            prev = out[i - 1]
            out[i] = (prev * (period - 1) + v) / period if prev is not None else v
    return out


def adx_di(bars: list[dict], period: int = 14) -> tuple[int | None, int | None, int | None]:
    """(ADX, DI+, DI-) as integers, Wilder-smoothed.

    The denominator (ATR) zeroing after warmup yields DI/ADX of zero rather
    than a division error; ``None`` per value while the corresponding window is
    still warming up.
    """
    if period < 1 or len(bars) < period:
        return None, None, None

    plus_dm: list[float] = []
    minus_dm: list[float] = []
    prev_high: float | None = None
    prev_low: float | None = None
    for b in bars:
        h = float(b.get("high") or 0.0)
        l = float(b.get("low") or 0.0)
        if prev_high is None:
            plus_dm.append(0.0)
            minus_dm.append(0.0)
        else:
            up, down = h - prev_high, prev_low - l
            plus_dm.append(up if (up > down and up > 0) else 0.0)
            minus_dm.append(down if (down > up and down > 0) else 0.0)
        prev_high, prev_low = h, l

    atr_series = wilder_atr(bars, period)
    smooth_plus = _wilder_smooth(plus_dm, period)
    smooth_minus = _wilder_smooth(minus_dm, period)

    dx: list[float] = []
    di_plus_last = di_minus_last = None
    for i in range(len(bars)):
        a, p, m = atr_series[i], smooth_plus[i], smooth_minus[i]
        if a is None or p is None or m is None:
            continue
        if a > 0:
            dp, dm = 100.0 * p / a, 100.0 * m / a
        else:
            dp = dm = 0.0
        di_plus_last, di_minus_last = dp, dm
        denom = dp + dm
        dx.append(100.0 * abs(dp - dm) / denom if denom > 0 else 0.0)

    adx = None
    if len(dx) >= period:
        adx = _wilder_smooth(dx, period)[-1]

    return (
        int(round(adx)) if adx is not None else None,
        int(round(di_plus_last)) if di_plus_last is not None else None,
        int(round(di_minus_last)) if di_minus_last is not None else None,
    )


# ------------------------------------------------------------------ ATR pct
def atr_percentile(bars: list[dict], period: int = 14, lookback: int = 100) -> int | None:
    """Percent rank of the latest ATR over the last ``lookback`` valid ATRs.

    Percentile = ``round(100 * count(x <= current) / lookback)`` including the
    current value; ties count, so a constant ATR series is 100. ``None`` when
    fewer than ``lookback`` non-``None`` ``wilder_atr`` values exist.
    """
    if period < 1 or lookback < 1:
        return None
    valid = [v for v in wilder_atr(bars, period) if v is not None]
    if len(valid) < lookback:
        return None
    window = valid[-lookback:]
    current = window[-1]
    count = sum(1 for v in window if v <= current)
    return int(round(100.0 * count / lookback))


# ------------------------------------------------------------------ regime
def classify_regime(close: float, ema_slow: float | None, ema_slow_prev5: float | None,
                    adx: int | None, atr_pct: int | None) -> str:
    """Deterministic regime tree with fixed precedence.

    ATR percentile available and >= 90 → ``HIGH_VOLATILITY`` (overrides trend
    evidence, even with the EMAs missing). Otherwise, with EMA slow current and
    5-bars-ago values plus ADX all available: ``close > ema_slow and
    ema_slow > ema_slow_prev5 and adx >= 20`` → ``TREND_UP``; the exact mirror
    → ``TREND_DOWN``. Anything else (including any field missing, which blocks
    only the branch that depends on it) → ``RANGE``.
    """
    if atr_pct is not None and atr_pct >= 90:
        return "HIGH_VOLATILITY"
    if ema_slow is not None and ema_slow_prev5 is not None and adx is not None:
        if close > ema_slow and ema_slow > ema_slow_prev5 and adx >= 20:
            return "TREND_UP"
        if close < ema_slow and ema_slow < ema_slow_prev5 and adx >= 20:
            return "TREND_DOWN"
    return "RANGE"


def _volatility_state(atr_pct: int | None) -> int | None:
    """Percentile band: <50 → 0, [50,75) → 1, [75,90) → 2, >=90 → 3; None → None."""
    if atr_pct is None:
        return None
    if atr_pct < 50:
        return 0
    if atr_pct < 75:
        return 1
    if atr_pct < 90:
        return 2
    return 3


# ------------------------------------------------------------- envelope bits
SCHEMA = "market-context/v1"

# Local copy mirroring ideas.TF_MINUTES / engine._TF_MINUTES (importing either
# would couple this module to the engine/ideas layer; it must stay stdlib-only
# besides services.dema_supertrend_indicators).
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}

_STRUCTURE_DEFAULTS = {"bias": None, "event": None, "last_swing_high": None,
                       "last_swing_low": None, "bars_since_sweep": None,
                       "bars_since_mss": None}


def _parse_time(value) -> _datetime | None:
    """Naive server-clock datetime from an ISO bar time (local parse_time copy)."""
    if value is None or value == "":
        return None
    if isinstance(value, _datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    try:
        dt = _datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def _validate_bars(bars: list[dict]) -> None:
    """Reject what the primitives cannot measure honestly: non-finite OHLC,
    missing/unparseable times and duplicate/out-of-order timestamps."""
    prev_t: _datetime | None = None
    for i, bar in enumerate(bars):
        for key in ("open", "high", "low", "close"):
            v = bar.get(key)
            if v is None:
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"bar {i}: non-numeric {key}: {v!r}") from None
            if not math.isfinite(f):
                raise ValueError(f"bar {i}: non-finite {key}: {v!r}")
        t = _parse_time(bar.get("time"))
        if t is None:
            raise ValueError(f"bar {i}: missing or unparseable time: {bar.get('time')!r}")
        if prev_t is not None:
            if t == prev_t:
                raise ValueError(f"bar {i}: duplicate timestamp {t.isoformat()}")
            if t < prev_t:
                raise ValueError(f"bar {i}: out-of-order timestamp {t.isoformat()}")
        prev_t = t


def _volume_ratio(bars: list[dict]) -> float | None:
    """Volume of the evaluated bar ÷ SMA20 of the preceding volumes.

    Mirrors engine.py:1008-1010 (up to 20 preceding bars, ``None`` when the
    preceding sum is 0); reads ``tick_volume`` falling back to ``volume``.
    """
    if not bars:
        return None
    last = bars[-1]
    v = last.get("tick_volume")
    if v is None:
        v = last.get("volume")
    disp = float(v) if v is not None else 0.0
    preceding: list[float] = []
    for b in bars[max(0, len(bars) - 21):len(bars) - 1]:
        pv = b.get("tick_volume")
        if pv is None:
            pv = b.get("volume")
        preceding.append(float(pv) if pv is not None else 0.0)
    total = sum(preceding)
    if not preceding or total <= 0:
        return None
    return round(disp / (total / len(preceding)), 2)


def _levels_block(levels: dict | None, bars: list[dict]) -> dict:
    """PDH/PDL from the canonical engine snapshot when provided.

    ``levels`` mirrors ``engine.reference_levels`` output (``{"PDH": {"price":
    ...}, "PDL": {"price": ...}}``); Tasks 7/8 pass it with the broker-calendar
    values. Without it, a simple UTC-calendar-day grouping of the given bars
    derives the previous day's extremes (approximation only — the canonical
    broker calendar needs the HTF prefix snapshot).
    """
    if levels:
        pdh = (levels.get("PDH") or {}).get("price")
        pdl = (levels.get("PDL") or {}).get("price")
        return {"prev_day_high": pdh, "prev_day_low": pdl}

    by_day: dict[object, list[int]] = {}
    for i, bar in enumerate(bars):
        t = _parse_time(bar.get("time"))
        by_day.setdefault(t.date(), []).append(i)
    days = sorted(by_day)
    if len(days) < 2:
        return {"prev_day_high": None, "prev_day_low": None}
    prev_idx = by_day[days[-2]]
    hi = max(prev_idx, key=lambda k: float(bars[k].get("high") or 0.0))
    lo = min(prev_idx, key=lambda k: float(bars[k].get("low") or 0.0))
    return {"prev_day_high": float(bars[hi]["high"]), "prev_day_low": float(bars[lo]["low"])}


def _ohlc(bar: dict) -> tuple[float, float, float, float]:
    return (float(bar.get("open") or 0.0), float(bar.get("high") or 0.0),
            float(bar.get("low") or 0.0), float(bar.get("close") or 0.0))


# ---------------------------------------------------------------- envelope
def market_context(symbol: str, timeframe: str, bars: list[dict], *,
                   htf: str | None = None, htf_bias: str | None = None,
                   atr: float | None = None, structure: dict | None = None,
                   levels: dict | None = None, candle_count: int = 5,
                   atr_lookback: int = 100) -> dict:
    """Versioned ``market-context/v1`` envelope over closed bars (pure, deterministic).

    Same input → same dict; the ``bars`` list and its dicts are never mutated.
    ``time`` is the bar CLOSE in the server clock (open + TF duration), ISO,
    no ``Z``. ``atr`` (optional) affects only the current candle's anatomy;
    the percentile always comes from the Wilder series. ``structure`` and
    ``levels`` are canonical snapshots passed by the caller (Tasks 7/8); with
    ``None``, structure falls back to all-``None`` and levels to a UTC-day
    grouping of the given bars. ``htf == timeframe`` → ``htf_bias=None`` with
    ``htf_note="htf==tf"`` (never echo local bias as external confirmation).
    """
    tf = (timeframe or "").upper()
    if tf not in TF_MINUTES:
        raise ValueError(f"unknown timeframe: {timeframe!r}")
    if not bars:
        raise ValueError("market_context: empty bars")
    bars = list(bars)
    _validate_bars(bars)

    closes = [float(b.get("close") or 0.0) for b in bars]
    stack = ema_stack(closes)
    rsi_v = rsi(closes)
    hist, hist_rising = macd_hist(closes)
    adx, di_plus, di_minus = adx_di(bars)
    atr_pct = atr_percentile(bars, 14, atr_lookback)

    last = bars[-1] if bars else None
    prev = bars[-2] if len(bars) >= 2 else None
    o, h, l, c = _ohlc(last) if last else (0.0, 0.0, 0.0, 0.0)
    atr_series = wilder_atr(bars, 14) if bars else []
    atr_current = atr_series[-1] if bars else None
    # The optional ``atr`` affects only the current candle's anatomy; without
    # it the current candle falls back to its own Wilder-prefix ATR (the
    # percentile, below, always comes from the Wilder series).
    anatomy = candle_anatomy(last, prev, atr if atr is not None else atr_current) if last else None

    # Per-candle ATR from each candle's own prefix (never the last bar's ATR).
    n = len(bars)
    candles = []
    for ago in range(candle_count):
        i = n - 1 - ago
        if i < 0:
            break
        b = bars[i]
        own_atr = atr if ago == 0 and atr is not None else (atr_series[i] if i < len(atr_series) else None)
        prev_b = bars[i - 1] if i >= 1 else None
        bo, bh, bl, bc = _ohlc(b)
        a = candle_anatomy(b, prev_b, own_atr)
        candles.append({
            "bars_ago": ago, "o": bo, "h": bh, "l": bl, "c": bc,
            "dir": a["dir"], "body_pct": a["body_pct"], "range_atr": a["range_atr"],
            "pattern": a["pattern"],
        })

    ema_slow_prev5 = None
    e_slow = ema(closes, 200)
    if len(e_slow) >= 6 and e_slow[-6] is not None:
        ema_slow_prev5 = e_slow[-6]

    regime = classify_regime(c, stack["ema_slow"], ema_slow_prev5, adx, atr_pct)

    if htf and tf and htf.upper() == tf:
        htf_bias_out, htf_note = None, "htf==tf"
    else:
        htf_bias_out, htf_note = (htf_bias.upper() if htf_bias else None), None

    t_open = _parse_time(last.get("time")) if last else None
    close_iso = (t_open + _timedelta(minutes=TF_MINUTES[tf])).isoformat() if t_open else None

    struct = dict(_STRUCTURE_DEFAULTS)
    if structure is not None:
        struct = {k: structure.get(k) for k in struct}

    vol_ratio = _volume_ratio(bars)

    ctx = {
        "schema": SCHEMA,
        "schema_version": 1,
        "symbol": symbol,
        "timeframe": tf,
        "time": close_iso,
        "time_basis": "server",
        "candle": {
            "o": o, "h": h, "l": l, "c": c,
            "dir": anatomy["dir"] if anatomy else None,
            "body_pct": anatomy["body_pct"] if anatomy else None,
            "upper_wick_pct": anatomy["upper_wick_pct"] if anatomy else None,
            "lower_wick_pct": anatomy["lower_wick_pct"] if anatomy else None,
            "close_position_pct": anatomy["close_position_pct"] if anatomy else None,
            "range_atr": anatomy["range_atr"] if anatomy else None,
            "exhaustion_risk": anatomy["exhaustion_risk"] if anatomy else None,
            "gap_pct": anatomy["gap_pct"] if anatomy else None,
            "pattern": anatomy["pattern"] if anatomy else None,
        },
        "candles": candles,
        "regime": regime,
        "trend": {
            "ema_fast": stack["ema_fast"], "ema_mid": stack["ema_mid"],
            "ema_slow": stack["ema_slow"], "stack": stack["stack"],
            "slow_slope": stack["slow_slope"],
            "htf_bias": htf_bias_out, "htf_note": htf_note,
        },
        "momentum": {"rsi": rsi_v, "macd_hist": hist, "macd_hist_rising": hist_rising},
        "strength": {"adx": adx, "di_plus": di_plus, "di_minus": di_minus},
        "volatility": {"atr": atr if atr is not None else atr_current,
                       "atr_percentile": atr_pct,
                       "volatility_state": _volatility_state(atr_pct)},
        "volume": {"source": "tick_volume", "relative": vol_ratio},
        "structure": struct,
        "levels": _levels_block(levels, bars),
    }
    return ctx


# --------------------------------------------------------------- state_code
def state_code(ctx: dict) -> str:
    """``CTX|SYMBOL|TF|REGIME|RSInn|ADXnn|Ax.x|Pnn`` — derived only at
    serialization time; never stored inside the frozen context dict."""
    if not isinstance(ctx, dict) or not ctx.get("schema") == SCHEMA:
        raise ValueError("state_code expects a market-context/v1 dict")
    regime = ctx.get("regime") or "NA"
    mom = ctx.get("momentum") or {}
    rsi_v = mom.get("rsi")
    rsi_s = f"RSI{rsi_v}" if rsi_v is not None else "RSINA"
    st = ctx.get("strength") or {}
    adx_v = st.get("adx")
    adx_s = f"ADX{adx_v}" if adx_v is not None else "ADXNA"
    rng = (ctx.get("candle") or {}).get("range_atr")
    a_s = f"A{rng}" if rng is not None else "ANA"
    pct = (ctx.get("volatility") or {}).get("atr_percentile")
    p_s = f"P{pct}" if pct is not None else "PNA"
    return f"CTX|{ctx.get('symbol')}|{ctx.get('timeframe')}|{regime}|{rsi_s}|{adx_s}|{a_s}|{p_s}"
