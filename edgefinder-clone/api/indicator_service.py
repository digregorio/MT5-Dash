"""Top Setups Indicator data: daily OHLC, stored score snapshots and SMAs.

The reference page is an OHLC chart with the EdgeFinder score underneath and
two signal thresholds (±4).  This module assembles exactly those pieces from
the durable stores the rest of the app already trusts:

* daily bars come from ``data/store/daily_bars`` (oldest -> newest);
* the score line comes from ``data/store/score_history`` — snapshots that were
  persisted when they were calculated, never recomputed retroactively;
* moving averages are plain SMAs over the same close series, so a displayed MA
  can always be reproduced from the bars in the payload.

No provider call happens here and no score is invented for a day that was not
snapshotted.  The page labels that coverage instead of drawing a synthetic line.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from data import history as history_store

UTC = timezone.utc

RANGE_DAYS: dict[str, int | None] = {
    "1M": 31,
    "3M": 92,
    "6M": 183,
    "1Y": 366,
    "ALL": None,
}
DEFAULT_RANGE = "1Y"
MOVING_AVERAGE_WINDOWS: tuple[int, ...] = (3, 14, 20, 50, 100, 200)
FLIP_THRESHOLD = 4.0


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
        values.append(round(running / window, 8) if index >= window - 1 else None)
    return values


def _bar_date(bar: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(bar["date"])[:10])
    except (KeyError, TypeError, ValueError):
        return None


def _snapshot_date(point: dict[str, Any]) -> date | None:
    raw = point.get("calculated_at")
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.astimezone(UTC).date()


def _initial_bias(score: float) -> str:
    """Five-level verdict on the reference gauge (|score| ≤ 3 Neutral).

    Mirrors ``scorecard_service._reference_verdict``: ±4…±6 Bullish/Bearish,
    ±7 and beyond Very Bullish/Very Bearish.  The adjacent page labels must not
    disagree with the scorecard's own chip for the same stored score.
    """
    if score >= 7:
        return "Very Bullish"
    if score >= 4:
        return "Bullish"
    if score > -4:
        return "Neutral"
    if score > -7:
        return "Bearish"
    return "Very Bearish"


def _score_points(symbol: str, cutoff: date | None) -> list[dict[str, Any]]:
    """Stored score snapshots, deduplicated by day (latest write wins)."""
    by_day: dict[date, dict[str, Any]] = {}
    for point in history_store.read_score_history(symbol, limit=5000):
        day = _snapshot_date(point)
        value = point.get("score")
        if day is None or value is None or (cutoff is not None and day < cutoff):
            continue
        try:
            score = round(max(-10.0, min(10.0, float(value))), 2)
        except (TypeError, ValueError):
            continue
        reference = point.get("reference_score")
        reference_score = None
        if reference is not None:
            try:
                reference_score = round(max(-10.0, min(10.0, float(reference))), 2)
            except (TypeError, ValueError):
                reference_score = None
        # The Top Setups table's Score is the reference model (the sum of its
        # eighteen marks), so the chart under the candle must plot the same
        # number when the snapshot stored it. The composite score is the
        # fallback for snapshots written before that column existed.
        displayed = reference_score if reference_score is not None else score
        by_day[day] = {
            "date": day.isoformat(),
            "score": displayed,
            "bias": _initial_bias(displayed),
            "reference_score": reference_score,
            "score_source": "reference" if reference_score is not None else "composite",
        }
    return [by_day[day] for day in sorted(by_day)]


def _flips(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Regime changes across the reference's ±4 score thresholds."""
    flips: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for point in points:
        if previous is not None:
            before = previous["score"]
            after = point["score"]
            threshold: float | None = None
            if before < FLIP_THRESHOLD <= after or before >= FLIP_THRESHOLD > after:
                threshold = FLIP_THRESHOLD
            elif before > -FLIP_THRESHOLD >= after or before <= -FLIP_THRESHOLD < after:
                threshold = -FLIP_THRESHOLD
            if threshold is not None:
                flips.append({
                    "date": point["date"],
                    "threshold": threshold,
                    "direction": "bullish" if after > before else "bearish",
                    "previous_score": before,
                    "score": after,
                })
        previous = point
    return flips


def _asset_precision(symbol: str, close: float) -> int:
    if symbol.endswith("JPY"):
        return 3
    if close >= 1000:
        return 2
    if close >= 100:
        return 3
    if close >= 10:
        return 4
    return 5


def get_indicator(
    symbol: str,
    range_key: str = DEFAULT_RANGE,
    moving_average_windows: list[int] | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Return the indicator page payload for one catalog symbol.

    Raises ``KeyError`` for an unknown symbol or a symbol without enough stored
    daily bars, and ``ValueError`` for an unknown range/window.
    """
    asset = _asset(symbol)
    if asset is None:
        raise KeyError(symbol)
    canonical = asset["symbol"]
    selected_range = (range_key or DEFAULT_RANGE).upper()
    if selected_range not in RANGE_DAYS:
        raise ValueError(f"unknown range '{range_key}'")
    windows = list(moving_average_windows or MOVING_AVERAGE_WINDOWS)
    if not windows or any(window not in MOVING_AVERAGE_WINDOWS for window in windows):
        raise ValueError("moving averages must be drawn from 3, 14, 20, 50, 100, 200")

    raw_bars = history_store.load_daily_bars(canonical)
    if len(raw_bars) < 2:
        raise KeyError(f"no_daily_bars:{canonical}")

    dated_bars = [(day, bar) for bar in raw_bars if (day := _bar_date(bar)) is not None]
    if len(dated_bars) < 2:
        raise KeyError(f"no_daily_bars:{canonical}")

    closes = [float(bar["close"]) for _, bar in dated_bars]
    averages = {window: _sma(closes, window) for window in MOVING_AVERAGE_WINDOWS}
    last_day = dated_bars[-1][0]
    days = RANGE_DAYS[selected_range]
    cutoff = last_day - timedelta(days=days) if days is not None else None

    visible: list[tuple[int, date, dict[str, Any]]] = [
        (index, day, bar)
        for index, (day, bar) in enumerate(dated_bars)
        if cutoff is None or day >= cutoff
    ]
    if len(visible) < 2:
        raise KeyError(f"no_daily_bars_in_range:{canonical}")

    points = _score_points(canonical, cutoff)
    score_by_day = {point["date"]: point["score"] for point in points}
    precision = _asset_precision(canonical, closes[-1])
    bars: list[dict[str, Any]] = []
    for index, day, bar in visible:
        bars.append({
            "date": day.isoformat(),
            "open": round(float(bar["open"]), precision + 2),
            "high": round(float(bar["high"]), precision + 2),
            "low": round(float(bar["low"]), precision + 2),
            "close": round(float(bar["close"]), precision + 2),
            "volume": float(bar["volume"]) if bar.get("volume") is not None else None,
            "score": score_by_day.get(day.isoformat()),
            "moving_averages": {
                str(window): (round(value, precision + 2) if value is not None else None)
                for window in windows
                for value in [averages[window][index]]
            },
        })

    latest_point = points[-1] if points else None
    latest_score = latest_point["score"] if latest_point else None
    state = history_store.stored_daily_bar_state(canonical)
    source = str(state.get("source") or "unknown")
    status = "fixture" if source == "fixture_seed" else "live"

    first_point = points[0]["date"] if points else None
    coverage_note = (
        f"{len(points)} stored score snapshot(s) in this range"
        + (f" ({first_point} to {points[-1]['date']})" if points else "")
        + ". Days without a stored snapshot are left blank, never interpolated."
    )

    return {
        "symbol": canonical,
        "name": asset["name"],
        "range": selected_range,
        "bars": bars,
        "moving_averages": windows,
        "score_series": points,
        "flips": _flips(points),
        "latest_score": latest_score,
        "latest_bias": _initial_bias(latest_score) if latest_score is not None else None,
        "score_source": latest_point.get("score_source") if latest_point else None,
        # Same display precision as Trade Ideas reads from the same close, so the
        # two pages cannot publish two different "latest close" values.
        "latest_close": round(closes[-1], precision),
        "updated_at": f"{last_day.isoformat()}T00:00:00+00:00",
        "source": source,
        "status": status,
        "coverage": {
            "bars": len(bars),
            "score_snapshots": len(points),
            "first_bar": bars[0]["date"],
            "last_bar": bars[-1]["date"],
            "flip_threshold": FLIP_THRESHOLD,
            "note": coverage_note,
        },
        "method_note": (
            "Daily OHLC is stored provider history. SMAs are arithmetic means of those closes "
            "(the plotted value uses the warm-up bars before the visible window). The score line "
            "uses only persisted score snapshots; flips are crossings of the ±4 thresholds."
        ),
    }
