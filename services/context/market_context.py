"""Pure market-context primitives (Fase 1.1 / Task 4).

Six pure functions over closed bars: candle anatomy, EMA stack, RSI, MACD
histogram, ADX/DI (Wilder) and the ATR percentile. No MT5, no pandas, no I/O;
the caller feeds bars/closes. Mirrors the fail-open ``None`` style of
``services/ict/pairlist.py``: an unmeasurable field is ``None``, never forged.

``market_context()`` (the envelope) is added by Task 5.
"""
from __future__ import annotations

import math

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
