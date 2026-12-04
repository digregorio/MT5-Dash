"""Pure previous-session value profiles from closed bars.

``previous_value_session`` accepts the ICT server's naive detection-close time and
converts it with the caller's historical offset rule. ``build_session_profile``
accepts aware UTC bar opens (or naive opens already normalized to UTC); callers
with server-naive bars must normalize each open with that same historical rule.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
import math
from typing import Any, Callable
from zoneinfo import ZoneInfo


ALGORITHM_VERSION = "range_uniform_v1"
SCHEMA_VERSION = 1
UTC = timezone.utc
NY = ZoneInfo("America/New_York")
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}


class ValueProfileError(ValueError):
    """A stable, machine-readable reason why a profile cannot be built."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class SymbolProfileConfig:
    price_step: float
    expected_m15_bars: int = 96


def _datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("datetime must be a datetime or ISO timestamp")


def _as_utc(value: Any, offset_for: Callable[[datetime], float] | None = None) -> datetime:
    dt = _datetime(value)
    if dt.tzinfo is not None:
        return dt.astimezone(UTC)
    if offset_for is None:
        return dt.replace(tzinfo=UTC)
    offset = float(offset_for(dt))
    if not math.isfinite(offset):
        raise ValueError("server UTC offset must be finite")
    return (dt - timedelta(hours=offset)).replace(tzinfo=UTC)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _minutes(timeframe: str) -> tuple[str, int]:
    normalized = str(timeframe or "").upper()
    if normalized not in TF_MINUTES:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    return normalized, TF_MINUTES[normalized]


def previous_value_session(
    detected_at: datetime,
    timeframe: str,
    offset_for: Callable[[datetime], float],
) -> dict:
    """Return the latest fully closed 17:00 New York session and its validity."""
    _minutes(timeframe)
    detected_utc = _as_utc(detected_at, offset_for)
    detected_ny = detected_utc.astimezone(NY)
    close_day = detected_ny.date()
    close_today = datetime.combine(close_day, time(17, 0), tzinfo=NY)
    if detected_ny < close_today:
        close_day -= timedelta(days=1)

    session_end = datetime.combine(close_day, time(17, 0), tzinfo=NY)
    session_start = datetime.combine(close_day - timedelta(days=1), time(17, 0), tzinfo=NY)
    valid_until = datetime.combine(close_day + timedelta(days=1), time(17, 0), tzinfo=NY)
    return {
        "session_start_utc": _iso_utc(session_start),
        "session_end_utc": _iso_utc(session_end),
        "valid_from_utc": _iso_utc(session_end),
        "valid_until_utc": _iso_utc(valid_until),
    }


def validate_symbol_config(config: SymbolProfileConfig) -> tuple[float, int]:
    """Return normalized profile inputs or the stable config exclusion."""
    try:
        raw_step = config.price_step
        expected = config.expected_m15_bars
        step = float(raw_step)
    except (AttributeError, TypeError, ValueError, OverflowError):
        raise ValueProfileError("invalid_symbol_config") from None
    if (
        isinstance(raw_step, bool)
        or not math.isfinite(step)
        or step <= 0
        or isinstance(expected, bool)
        or not isinstance(expected, int)
        or expected <= 0
    ):
        raise ValueProfileError("invalid_symbol_config")
    return step, expected


def _number(value: Any, reason: str) -> float:
    if isinstance(value, bool):
        raise ValueProfileError(reason)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueProfileError(reason) from None
    if not math.isfinite(number):
        raise ValueProfileError(reason)
    return number


def _bin_position(price: float, step: float) -> tuple[int, bool]:
    ratio = Decimal(str(price)) / Decimal(str(step))
    index = int(ratio.to_integral_value(rounding=ROUND_FLOOR))
    return index, ratio == Decimal(index)


def _bar_bins(low: float, high: float, close: float, step: float) -> tuple[int, int]:
    if high == low:
        index, _ = _bin_position(close, step)
        return index, index
    first, _ = _bin_position(low, step)
    last, high_is_boundary = _bin_position(high, step)
    if high_is_boundary:
        last -= 1
    return first, last


def build_session_profile(
    bars: list[dict],
    *,
    session: dict,
    timeframe: str,
    symbol_config: SymbolProfileConfig,
    min_coverage: float = 0.90,
    max_bins: int = 512,
) -> dict:
    """Build a deterministic range-uniform profile, or raise ``ValueProfileError``."""
    step, expected = validate_symbol_config(symbol_config)
    normalized_tf, minutes = _minutes(timeframe)
    coverage_floor = float(min_coverage)
    if not math.isfinite(coverage_floor) or not 0.0 <= coverage_floor <= 1.0:
        raise ValueError("min_coverage must be between 0 and 1")
    if isinstance(max_bins, bool) or not isinstance(max_bins, int) or max_bins <= 0:
        raise ValueError("max_bins must be a positive integer")

    session_start = _as_utc(session["session_start_utc"])
    session_end = _as_utc(session["session_end_utc"])
    valid_from = _as_utc(session["valid_from_utc"])
    valid_until = _as_utc(session["valid_until_utc"])
    if session_end <= session_start or valid_until < valid_from:
        raise ValueError("invalid session bounds")

    # Last duplicate wins, as in the ICT bar series. Counting and allocation both
    # use unique UTC opens so duplicate rows cannot manufacture coverage/volume.
    unique: dict[datetime, dict] = {}
    duration = timedelta(minutes=minutes)
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        try:
            open_utc = _as_utc(bar.get("time_utc", bar.get("time")))
        except (TypeError, ValueError, OverflowError):
            continue
        if open_utc >= session_start and open_utc + duration <= session_end:
            unique[open_utc] = bar
    if not unique:
        raise ValueProfileError("no_profile_bars")

    prepared = []
    for open_utc, bar in sorted(unique.items()):
        low = _number(bar.get("low"), "invalid_price")
        high = _number(bar.get("high"), "invalid_price")
        close = _number(bar.get("close"), "invalid_price")
        if high < low or not low <= close <= high:
            raise ValueProfileError("invalid_price")
        raw_volume = bar.get("volume")
        if raw_volume is None:
            raw_volume = bar.get("tick_volume")
        volume = _number(raw_volume, "invalid_volume")
        if volume < 0:
            raise ValueProfileError("invalid_volume")
        first, last = _bar_bins(low, high, close, step)
        prepared.append((open_utc, low, high, close, volume, first, last))

    observed = len(prepared)
    coverage = min(1.0, observed / expected)
    if coverage < coverage_floor:
        raise ValueProfileError("insufficient_coverage")
    total_volume = math.fsum(item[4] for item in prepared)
    if total_volume <= 0:
        raise ValueProfileError("invalid_volume")

    first_index = min(item[5] for item in prepared)
    last_index = max(item[6] for item in prepared)
    if last_index - first_index + 1 > max_bins:
        raise ValueProfileError("too_many_bins")

    volumes = {index: 0.0 for index in range(first_index, last_index + 1)}
    for _, low, high, close, volume, first, last in prepared:
        if high == low:
            volumes[first] += volume
            continue
        price_range = high - low
        for index in range(first, last + 1):
            bin_low = index * step
            bin_high = (index + 1) * step
            overlap = min(high, bin_high) - max(low, bin_low)
            if overlap > 0:
                volumes[index] += volume * overlap / price_range

    poc_index = min(volumes, key=lambda index: (-volumes[index], index))
    value_low = value_high = poc_index
    value_volume = volumes[poc_index]
    target_volume = total_volume * 0.70
    while value_volume < target_volume:
        lower = value_low - 1 if value_low > first_index else None
        upper = value_high + 1 if value_high < last_index else None
        if lower is None and upper is None:
            break
        if lower is None:
            chosen = upper
        elif upper is None:
            chosen = lower
        else:
            # ``>=`` resolves a neighbor tie toward the lower-price bin.
            chosen = lower if volumes[lower] >= volumes[upper] else upper
        if chosen == value_low - 1:
            value_low = chosen
        else:
            value_high = chosen
        value_volume += volumes[chosen]

    bins = []
    for index in range(first_index, last_index + 1):
        low = index * step
        high = (index + 1) * step
        bins.append({
            "index": index,
            "low": low,
            "high": high,
            "price": (index + 0.5) * step,
            "volume": volumes[index],
            "in_value": value_low <= index <= value_high,
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "session_start_utc": _iso_utc(session_start),
        "session_end_utc": _iso_utc(session_end),
        "valid_from_utc": _iso_utc(valid_from),
        "valid_until_utc": _iso_utc(valid_until),
        "timeframe": normalized_tf,
        "price_step": step,
        "expected_bars": expected,
        "observed_bars": observed,
        "coverage": coverage,
        "total_volume": total_volume,
        "poc": (poc_index + 0.5) * step,
        "vah": (value_high + 1) * step,
        "val": value_low * step,
        "bins": bins,
    }
