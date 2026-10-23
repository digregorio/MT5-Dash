"""Deterministic research levels for the Trade Ideas chart.

The reference page pairs a price chart with an entry zone, a stop idea and a
target idea.  This project has no execution surface and does not publish
recommendations, so the levels here are **transparent arithmetic on stored
daily bars**, labelled as research levels on the page:

* direction: the same SMA(3) vs SMA(14) technical trend the scorecard uses;
* volatility: ATR(14) from true ranges;
* entry zone: a pullback band one ATR fraction wide around the latest close;
* stop: the far side of the entry band plus a volatility buffer;
* target: a fixed multiple of ATR from the entry midpoint.

Every value in the response can be recomputed from the bars and inputs included
in that same response.  With a neutral technical trend no directional setup is
published (``setup_available`` is false and the level fields are null).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from data import history as history_store

CHART_SESSIONS = 32
ATR_WINDOW = 14
ENTRY_WIDTH_ATR = 0.40
STOP_BUFFER_ATR = 0.35
TARGET_ATR = 2.50
BAND_ATR = 0.75


def _asset(symbol: str) -> dict[str, Any] | None:
    from api.catalog import ASSETS

    wanted = symbol.upper()
    return next((item for item in ASSETS if item["symbol"].upper() == wanted), None)


def _sma(closes: list[float], window: int) -> list[float | None]:
    values: list[float | None] = []
    running = 0.0
    for index, close in enumerate(closes):
        running += close
        if index >= window:
            running -= closes[index - window]
        values.append(running / window if index >= window - 1 else None)
    return values


def _atr(bars: list[dict[str, Any]], window: int = ATR_WINDOW) -> list[float | None]:
    true_ranges: list[float] = []
    previous_close: float | None = None
    for bar in bars:
        high = float(bar["high"])
        low = float(bar["low"])
        if previous_close is None:
            true_ranges.append(high - low)
        else:
            true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
        previous_close = float(bar["close"])
    values: list[float | None] = []
    running = 0.0
    for index, value in enumerate(true_ranges):
        running += value
        if index >= window:
            running -= true_ranges[index - window]
        values.append(running / window if index >= window - 1 else None)
    return values


def _price_precision(symbol: str, close: float) -> int:
    if symbol.endswith("JPY"):
        return 3
    if close >= 1000:
        return 2
    if close >= 100:
        return 3
    if close >= 10:
        return 4
    return 5


def _round(value: float | None, precision: int) -> float | None:
    return round(value, precision) if value is not None else None


def _bar_date(bar: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(bar["date"])[:10])
    except (KeyError, TypeError, ValueError):
        return None


def get_trade_plan(symbol: str, sessions: int = CHART_SESSIONS) -> dict[str, Any]:
    """Return chart bars plus research levels for one symbol.

    Raises ``KeyError`` for an unknown symbol or missing history and
    ``ValueError`` for a session window outside 20…120.
    """
    asset = _asset(symbol)
    if asset is None:
        raise KeyError(symbol)
    canonical = asset["symbol"]
    if not 20 <= sessions <= 120:
        raise ValueError("sessions must be between 20 and 120")

    all_bars = [bar for bar in history_store.load_daily_bars(canonical) if _bar_date(bar)]
    if len(all_bars) < 30:
        raise KeyError(f"no_daily_bars:{canonical}")

    closes = [float(bar["close"]) for bar in all_bars]
    sma3 = _sma(closes, 3)
    sma14 = _sma(closes, 14)
    sma20 = _sma(closes, 20)
    atr = _atr(all_bars)
    latest_close = closes[-1]
    latest_atr = atr[-1]
    precision = _price_precision(canonical, latest_close)

    if sma3[-1] is not None and sma14[-1] is not None:
        if sma3[-1] > sma14[-1]:
            technical_bias = "Bullish"
        elif sma3[-1] < sma14[-1]:
            technical_bias = "Bearish"
        else:
            technical_bias = "Neutral"
    else:
        technical_bias = "Neutral"

    setup_available = (
        technical_bias in {"Bullish", "Bearish"}
        and latest_atr is not None
        and latest_atr > 0
    )
    entry_min = entry_max = stop = target = None
    reward_risk = None
    if setup_available:
        assert latest_atr is not None
        if technical_bias == "Bullish":
            entry_max = latest_close
            entry_min = latest_close - ENTRY_WIDTH_ATR * latest_atr
            stop = entry_min - STOP_BUFFER_ATR * latest_atr
            target = latest_close + TARGET_ATR * latest_atr
        else:
            entry_min = latest_close
            entry_max = latest_close + ENTRY_WIDTH_ATR * latest_atr
            stop = entry_max + STOP_BUFFER_ATR * latest_atr
            target = latest_close - TARGET_ATR * latest_atr
        midpoint = (entry_min + entry_max) / 2
        risk = abs(midpoint - stop)
        reward_risk = round(abs(target - midpoint) / risk, 2) if risk else None

    visible_start = max(0, len(all_bars) - sessions)
    chart_bars: list[dict[str, Any]] = []
    for index in range(visible_start, len(all_bars)):
        bar = all_bars[index]
        trend = sma20[index]
        deviation = atr[index]
        chart_bars.append({
            "date": _bar_date(bar).isoformat(),  # type: ignore[union-attr]
            "open": _round(float(bar["open"]), precision + 2),
            "high": _round(float(bar["high"]), precision + 2),
            "low": _round(float(bar["low"]), precision + 2),
            "close": _round(float(bar["close"]), precision + 2),
            "trend_close": _round(trend, precision + 2),
            "trend_plus": _round(trend + BAND_ATR * deviation, precision + 2)
            if trend is not None and deviation is not None else None,
            "trend_minus": _round(trend - BAND_ATR * deviation, precision + 2)
            if trend is not None and deviation is not None else None,
        })

    state = history_store.stored_daily_bar_state(canonical)
    source = str(state.get("source") or "unknown")
    status = "fixture" if source == "fixture_seed" else "live"
    entry_midpoint = (entry_min + entry_max) / 2 if entry_min is not None and entry_max is not None else None

    return {
        "symbol": canonical,
        "name": asset["name"],
        "technical_bias": technical_bias,
        "setup_available": setup_available,
        "entry_zone": {
            "min": _round(entry_min, precision),
            "max": _round(entry_max, precision),
            "midpoint": _round(entry_midpoint, precision),
        } if setup_available else None,
        "stop_idea": _round(stop, precision),
        "target_idea": _round(target, precision),
        "reward_risk": reward_risk,
        "atr": _round(latest_atr, precision),
        "latest_close": _round(latest_close, precision),
        "precision": precision,
        "sessions": len(chart_bars),
        "bars": chart_bars,
        "as_of": _bar_date(all_bars[-1]).isoformat(),  # type: ignore[union-attr]
        "source": source,
        "status": status,
        "inputs": {
            "direction": "SMA(3) vs SMA(14) on daily closes",
            "volatility": f"ATR({ATR_WINDOW}) from stored daily high/low/close",
            "entry_width_atr": ENTRY_WIDTH_ATR,
            "stop_buffer_atr": STOP_BUFFER_ATR,
            "target_atr": TARGET_ATR,
            "band_atr": BAND_ATR,
        },
        "method_note": (
            "Research levels, not an order or recommendation. The entry band sits one volatility "
            "fraction around the latest close in the technical-trend direction; the stop adds a "
            "buffer beyond the far side; the target is a fixed ATR multiple from the entry midpoint. "
            "No position size, execution, or forecast is produced."
        ),
        "not_advice_note": (
            "Derived from stored daily bars for research display only. Not financial advice and "
            "not a recommendation to trade; levels are arithmetic and can be wrong."
        ),
    }
