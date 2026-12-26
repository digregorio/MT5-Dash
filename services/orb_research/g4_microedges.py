"""Microbordas G4 congeladas (P1/O1/A1/A2/D1/F1/C1/V1) — limit_fill_v1.

Módulo puro/offline sobre as regras aprovadas em 2026-12-26. Igualdades e
fronteiras usam ``Decimal(str(valor))``, sem epsilon ad hoc ou arredondamento
para tick não verificado. Não implementa variantes S1/S2/I1/J1/T1, CLI,
runtime ou leitura de dados reais.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from services.orb_research.contracts import OrbBar
from services.research.contracts import ResearchError

__all__ = [
    "Number",
    "SESSION_START_MINUTE",
    "ATR_PERIOD",
    "ATR_SEED_AVAILABLE_MINUTE",
    "ATR_FIRST_MIDDLE_MINUTE",
    "PIVOT_MIN_OFFSET",
    "PIVOT_MAX_OFFSET",
    "PIVOT_TOTAL_LOOKBACK",
    "OB_LOOKBACK",
    "LIMIT_VALIDITY_BARS",
    "LIMIT_CUTOFF_MINUTE",
    "DISPLACEMENT_BODY_MULTIPLIER",
    "FVG_MIN_GAP_FRACTION",
    "PivotResult",
    "OrderBlockResult",
    "AtrResult",
    "RangeResult",
    "DisplacementResult",
    "FvgResult",
    "FvgTiming",
    "LimitTouchResult",
    "LimitValidityResult",
    "pivot_required_interval",
    "select_opposite_pivot",
    "ob_search_interval",
    "select_order_block",
    "wilder_atr14_from_true_ranges",
    "compute_atr14_for_middle",
    "validate_atr_value",
    "validate_or15_range",
    "evaluate_displacement",
    "evaluate_fvg",
    "fvg_timing",
    "evaluate_limit_touch",
    "evaluate_limit_validity",
]

Number = int | float | Decimal | str

SESSION_START_MINUTE = 570          # 09:30 NY
ATR_PERIOD = 14
ATR_SEED_AVAILABLE_MINUTE = 584     # 09:44 NY
ATR_FIRST_MIDDLE_MINUTE = 585       # 09:45 NY
PIVOT_MIN_OFFSET = 30
PIVOT_MAX_OFFSET = 3
PIVOT_TOTAL_LOOKBACK = 32
OB_LOOKBACK = 10
LIMIT_VALIDITY_BARS = 5
LIMIT_CUTOFF_MINUTE = 630           # 10:30 NY, abertura < cutoff
DISPLACEMENT_BODY_MULTIPLIER = Decimal("1.5")
FVG_MIN_GAP_FRACTION = Decimal("0.10")


@dataclass(frozen=True)
class PivotResult:
    status: str
    selected_p: int | None = None
    level: Decimal | None = None
    reason: str | None = None


@dataclass(frozen=True)
class OrderBlockResult:
    status: str
    selected_i: int | None = None
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None
    midpoint: Decimal | None = None
    skipped_doji: tuple[int, ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class AtrResult:
    status: str
    atr_minute: int | None = None
    atr: Decimal | None = None
    reason: str | None = None
    uses_middle_bar_in_atr: bool = False


@dataclass(frozen=True)
class RangeResult:
    status: str
    width: Decimal | None = None
    trade_allowed: bool = False
    initial_risk: Decimal | None = None
    reason: str | None = None


@dataclass(frozen=True)
class DisplacementResult:
    displacement: bool
    status: str = "evaluated"
    reason: str | None = None
    body: Decimal | None = None
    minimum_body: Decimal | None = None
    quartile_boundary: Decimal | None = None


@dataclass(frozen=True)
class FvgResult:
    fvg: bool
    status: str = "evaluated"
    gap: Decimal | None = None
    minimum_gap: Decimal | None = None
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None
    ce: Decimal | None = None
    reason: str | None = None


@dataclass(frozen=True)
class FvgTiming:
    known_at_close: int
    first_activation_minute: int
    fill_on_completion_bar: bool = False


@dataclass(frozen=True)
class LimitTouchResult:
    status: str
    filled: bool
    fill_price: Decimal | None = None
    price_improvement: Decimal | None = None
    gap_through_level: bool = False
    geometry_valid: bool = False
    reason: str | None = None


@dataclass(frozen=True)
class LimitValidityResult:
    status: str
    eligible_minutes: tuple[int, ...] = ()
    fill_minute: int | None = None
    fill_ordinal: int | None = None
    eligible: bool = False
    postponed: bool = False
    reason: str | None = None


def _decimal(value: Number) -> Decimal:
    if isinstance(value, bool):
        raise ResearchError("invalid_number", f"bool is not a number: {value!r}")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ResearchError("invalid_number", f"invalid number: {value!r}") from exc


def _finite_decimal(value: Number) -> Decimal | None:
    dec = _decimal(value)
    return dec if dec.is_finite() else None


def _require_direction(direction: str) -> None:
    if direction not in ("long", "short"):
        raise ResearchError(
            "invalid_direction",
            f"direction must be 'long' or 'short', got {direction!r}",
        )


def pivot_required_interval(sweep_minute: int) -> tuple[int, int]:
    return (sweep_minute - PIVOT_TOTAL_LOOKBACK, sweep_minute - 1)


def select_opposite_pivot(
    *,
    sweep_minute: int,
    direction: str,
    bars_by_minute: Mapping[int, OrbBar],
) -> PivotResult:
    _require_direction(direction)
    first, last = pivot_required_interval(sweep_minute)
    for minute in range(first, last + 1):
        if minute not in bars_by_minute:
            return PivotResult(
                status="invalid/pivot_coverage_gap", reason="pivot_coverage_gap"
            )

    tie_seen = False
    for center in range(
        sweep_minute - PIVOT_MAX_OFFSET,
        sweep_minute - PIVOT_MIN_OFFSET - 1,
        -1,
    ):
        bar = bars_by_minute[center]
        if direction == "short":
            center_value = _finite_decimal(bar.low)
            neighbor_values = [
                _finite_decimal(bars_by_minute[j].low)
                for j in (center - 2, center - 1, center + 1, center + 2)
            ]
        else:
            center_value = _finite_decimal(bar.high)
            neighbor_values = [
                _finite_decimal(bars_by_minute[j].high)
                for j in (center - 2, center - 1, center + 1, center + 2)
            ]
        if center_value is None or any(value is None for value in neighbor_values):
            return PivotResult(status="invalid/nonfinite", reason="nonfinite")
        if direction == "short":
            worse = any(value < center_value for value in neighbor_values)
            tie = any(value == center_value for value in neighbor_values)
            qualifies = not worse and not tie
        else:
            worse = any(value > center_value for value in neighbor_values)
            tie = any(value == center_value for value in neighbor_values)
            qualifies = not worse and not tie
        if qualifies:
            return PivotResult(
                status="selected",
                selected_p=center,
                level=center_value,
            )
        if not worse and tie:
            tie_seen = True

    return PivotResult(
        status="no_structure/pivot_unavailable",
        reason="tie" if tie_seen else "pivot_unavailable",
    )


def ob_search_interval(sweep_minute: int, displacement_minute: int) -> tuple[int, int]:
    return (
        max(sweep_minute, displacement_minute - OB_LOOKBACK),
        displacement_minute - 1,
    )


def select_order_block(
    *,
    sweep_minute: int,
    displacement_minute: int,
    direction: str,
    bars_by_minute: Mapping[int, OrbBar],
) -> OrderBlockResult:
    _require_direction(direction)
    first, last = ob_search_interval(sweep_minute, displacement_minute)
    if first > last:
        return OrderBlockResult(
            status="no_structure/ob_unavailable", reason="ob_unavailable"
        )
    for index in range(first, last + 1):
        if index not in bars_by_minute:
            return OrderBlockResult(
                status="invalid/ob_coverage_gap", reason="ob_coverage_gap"
            )

    skipped: list[int] = []
    for index in range(last, first - 1, -1):
        bar = bars_by_minute[index]
        open_d = _finite_decimal(bar.open)
        close_d = _finite_decimal(bar.close)
        low_d = _finite_decimal(bar.low)
        high_d = _finite_decimal(bar.high)
        if open_d is None or close_d is None or low_d is None or high_d is None:
            return OrderBlockResult(status="invalid/nonfinite", reason="nonfinite")
        if open_d == close_d:
            skipped.append(index)
            continue
        opposite = (
            close_d > open_d if direction == "short" else close_d < open_d
        )
        if not opposite:
            continue
        return OrderBlockResult(
            status="selected",
            selected_i=index,
            zone_low=low_d,
            zone_high=high_d,
            midpoint=(low_d + high_d) / Decimal(2),
            skipped_doji=tuple(skipped),
        )
    return OrderBlockResult(
        status="no_structure/ob_unavailable",
        skipped_doji=tuple(skipped),
        reason="ob_unavailable",
    )


def wilder_atr14_from_true_ranges(true_ranges: Sequence[Number]) -> Decimal:
    if len(true_ranges) < ATR_PERIOD:
        raise ResearchError(
            "invalid_true_ranges",
            f"at least {ATR_PERIOD} true ranges required, got {len(true_ranges)}",
        )
    values: list[Decimal] = []
    for value in true_ranges:
        dec = _finite_decimal(value)
        if dec is None:
            raise ResearchError(
                "invalid_true_ranges", f"non-finite true range: {value!r}"
            )
        values.append(dec)
    atr = sum(values[:ATR_PERIOD], Decimal(0)) / Decimal(ATR_PERIOD)
    for tr in values[ATR_PERIOD:]:
        atr = (Decimal(ATR_PERIOD - 1) * atr + tr) / Decimal(ATR_PERIOD)
    return atr


def compute_atr14_for_middle(
    bars_by_minute: Mapping[int, OrbBar], middle_minute: int
) -> AtrResult:
    prior = middle_minute - 1
    if prior < ATR_SEED_AVAILABLE_MINUTE:
        return AtrResult(status="invalid/atr_warmup", reason="atr_warmup")
    for minute in range(SESSION_START_MINUTE, prior + 1):
        if minute not in bars_by_minute:
            return AtrResult(
                status="invalid/atr_coverage_gap", reason="atr_coverage_gap"
            )

    previous_close = _finite_decimal(bars_by_minute[SESSION_START_MINUTE].close)
    if previous_close is None:
        return AtrResult(status="invalid/nonfinite", reason="nonfinite")
    true_ranges: list[Decimal] = []
    for minute in range(SESSION_START_MINUTE + 1, prior + 1):
        bar = bars_by_minute[minute]
        high_d = _finite_decimal(bar.high)
        low_d = _finite_decimal(bar.low)
        close_d = _finite_decimal(bar.close)
        if high_d is None or low_d is None or close_d is None:
            return AtrResult(status="invalid/nonfinite", reason="nonfinite")
        true_range = max(
            high_d - low_d,
            abs(high_d - previous_close),
            abs(low_d - previous_close),
        )
        true_ranges.append(true_range)
        previous_close = close_d

    atr = wilder_atr14_from_true_ranges(true_ranges)
    if not atr.is_finite():
        return AtrResult(status="invalid/nonfinite", reason="nonfinite")
    if atr <= 0:
        return AtrResult(status="invalid/atr_nonpositive", reason="atr_nonpositive")
    return AtrResult(
        status="available",
        atr_minute=prior,
        atr=atr,
        uses_middle_bar_in_atr=False,
    )


def validate_atr_value(
    atr: Number, *, warmup_complete: bool = True, contiguous: bool = True
) -> AtrResult:
    if not warmup_complete:
        return AtrResult(status="invalid/atr_warmup", reason="atr_warmup")
    if not contiguous:
        return AtrResult(status="invalid/atr_coverage_gap", reason="atr_coverage_gap")
    value = _finite_decimal(atr)
    if value is None:
        return AtrResult(status="invalid/nonfinite", reason="nonfinite")
    if value <= 0:
        return AtrResult(status="invalid/atr_nonpositive", reason="atr_nonpositive")
    return AtrResult(status="available", atr=value, uses_middle_bar_in_atr=False)


def validate_or15_range(high: Number, low: Number) -> RangeResult:
    high_d = _finite_decimal(high)
    low_d = _finite_decimal(low)
    if high_d is None or low_d is None:
        return RangeResult(status="invalid/nonfinite", reason="nonfinite")
    if high_d < low_d:
        return RangeResult(status="invalid/range_invalid", reason="range_invalid")
    if high_d == low_d:
        return RangeResult(
            status="invalid/range_zero",
            width=Decimal(0),
            trade_allowed=False,
            initial_risk=None,
            reason="range_zero",
        )
    width = high_d - low_d
    return RangeResult(
        status="valid",
        width=width,
        trade_allowed=True,
        initial_risk=width,
    )


def evaluate_displacement(
    *,
    direction: str,
    open: Number,
    high: Number,
    low: Number,
    close: Number,
    atr: Number,
) -> DisplacementResult:
    _require_direction(direction)
    open_d = _finite_decimal(open)
    high_d = _finite_decimal(high)
    low_d = _finite_decimal(low)
    close_d = _finite_decimal(close)
    atr_d = _finite_decimal(atr)
    if (
        open_d is None
        or high_d is None
        or low_d is None
        or close_d is None
        or atr_d is None
    ):
        return DisplacementResult(
            displacement=False, status="invalid/nonfinite", reason="nonfinite"
        )
    if atr_d <= 0:
        return DisplacementResult(
            displacement=False,
            status="invalid/atr_nonpositive",
            reason="atr_nonpositive",
        )
    if high_d < low_d:
        return DisplacementResult(
            displacement=False, status="invalid/range_invalid", reason="range_invalid"
        )
    if high_d == low_d:
        return DisplacementResult(
            displacement=False, reason="zero_bar_range", quartile_boundary=None
        )

    bar_range = high_d - low_d
    if direction == "short":
        quartile_boundary = low_d + Decimal("0.25") * bar_range
        body = open_d - close_d
    else:
        quartile_boundary = low_d + Decimal("0.75") * bar_range
        body = close_d - open_d
    minimum_body = DISPLACEMENT_BODY_MULTIPLIER * atr_d

    if open_d == close_d:
        return DisplacementResult(
            displacement=False,
            reason="doji",
            body=Decimal(0),
            minimum_body=minimum_body,
            quartile_boundary=quartile_boundary,
        )
    if body <= 0:
        return DisplacementResult(
            displacement=False,
            reason="direction",
            body=body,
            minimum_body=minimum_body,
            quartile_boundary=quartile_boundary,
        )
    if body < minimum_body:
        return DisplacementResult(
            displacement=False,
            reason="body",
            body=body,
            minimum_body=minimum_body,
            quartile_boundary=quartile_boundary,
        )
    quartile_ok = (
        close_d <= quartile_boundary
        if direction == "short"
        else close_d >= quartile_boundary
    )
    if not quartile_ok:
        return DisplacementResult(
            displacement=False,
            reason="quartile",
            body=body,
            minimum_body=minimum_body,
            quartile_boundary=quartile_boundary,
        )
    return DisplacementResult(
        displacement=True,
        status="evaluated",
        body=body,
        minimum_body=minimum_body,
        quartile_boundary=quartile_boundary,
    )


def evaluate_fvg(
    *,
    direction: str,
    atr: Number,
    middle_displacement: bool,
    low_a: Number | None = None,
    high_c: Number | None = None,
    high_a: Number | None = None,
    low_c: Number | None = None,
) -> FvgResult:
    _require_direction(direction)
    atr_d = _finite_decimal(atr)
    if atr_d is None:
        return FvgResult(fvg=False, status="invalid/nonfinite", reason="nonfinite")
    if atr_d <= 0:
        return FvgResult(
            fvg=False, status="invalid/atr_nonpositive", reason="atr_nonpositive"
        )
    if not middle_displacement:
        return FvgResult(fvg=False, reason="middle_displacement_required")

    minimum_gap = FVG_MIN_GAP_FRACTION * atr_d
    if direction == "short":
        if low_a is None or high_c is None:
            raise ResearchError(
                "missing_fvg_bounds", "short FVG requires low_a and high_c"
            )
        low_a_d = _finite_decimal(low_a)
        high_c_d = _finite_decimal(high_c)
        if low_a_d is None or high_c_d is None:
            return FvgResult(fvg=False, status="invalid/nonfinite", reason="nonfinite")
        gap = low_a_d - high_c_d
        zone_low, zone_high = high_c_d, low_a_d
    else:
        if high_a is None or low_c is None:
            raise ResearchError(
                "missing_fvg_bounds", "long FVG requires high_a and low_c"
            )
        high_a_d = _finite_decimal(high_a)
        low_c_d = _finite_decimal(low_c)
        if high_a_d is None or low_c_d is None:
            return FvgResult(fvg=False, status="invalid/nonfinite", reason="nonfinite")
        gap = low_c_d - high_a_d
        zone_low, zone_high = high_a_d, low_c_d

    if gap == 0:
        return FvgResult(
            fvg=False,
            gap=Decimal(0),
            minimum_gap=minimum_gap,
            reason="strict_equality",
        )
    if gap < 0:
        return FvgResult(
            fvg=False,
            gap=gap,
            minimum_gap=minimum_gap,
            reason="strict_overlap",
        )
    if gap < minimum_gap:
        return FvgResult(
            fvg=False,
            gap=gap,
            minimum_gap=minimum_gap,
            reason="gap_below_minimum",
        )
    ce = (zone_low + zone_high) / Decimal(2)
    return FvgResult(
        fvg=True,
        status="evaluated",
        gap=gap,
        minimum_gap=minimum_gap,
        zone_low=zone_low,
        zone_high=zone_high,
        ce=ce,
    )


def fvg_timing(completion_minute: int) -> FvgTiming:
    return FvgTiming(
        known_at_close=completion_minute,
        first_activation_minute=completion_minute + 1,
        fill_on_completion_bar=False,
    )


def evaluate_limit_touch(
    *,
    direction: str,
    ce: Number,
    stop: Number,
    target: Number,
    bar_open: Number,
    bar_high: Number,
    bar_low: Number,
) -> LimitTouchResult:
    _require_direction(direction)
    ce_d = _finite_decimal(ce)
    stop_d = _finite_decimal(stop)
    target_d = _finite_decimal(target)
    open_d = _finite_decimal(bar_open)
    high_d = _finite_decimal(bar_high)
    low_d = _finite_decimal(bar_low)
    if (
        ce_d is None
        or stop_d is None
        or target_d is None
        or open_d is None
        or high_d is None
        or low_d is None
    ):
        return LimitTouchResult(
            status="invalid/nonfinite", filled=False, reason="nonfinite"
        )

    geometry_valid = (
        stop_d > ce_d > target_d if direction == "short" else stop_d < ce_d < target_d
    )
    if not geometry_valid:
        return LimitTouchResult(
            status="invalid/limit_geometry",
            filled=False,
            geometry_valid=False,
            reason="limit_geometry",
        )

    touched = high_d >= ce_d if direction == "short" else low_d <= ce_d
    if not touched:
        return LimitTouchResult(
            status="no_fill",
            filled=False,
            geometry_valid=True,
            reason="no_touch",
        )
    gap_through_level = (
        open_d > ce_d if direction == "short" else open_d < ce_d
    )
    return LimitTouchResult(
        status="filled",
        filled=True,
        fill_price=ce_d,
        price_improvement=Decimal(0),
        gap_through_level=gap_through_level,
        geometry_valid=True,
    )


def evaluate_limit_validity(
    *,
    completion_minute: int,
    first_touch_minute: int | None,
    present_minutes: Iterable[int] | None = None,
    contiguous: bool = True,
) -> LimitValidityResult:
    window = tuple(
        range(completion_minute + 1, completion_minute + 1 + LIMIT_VALIDITY_BARS)
    )
    eligible_minutes = tuple(
        minute for minute in window if minute < LIMIT_CUTOFF_MINUTE
    )
    if not eligible_minutes:
        return LimitValidityResult(
            status="expired/cutoff",
            eligible_minutes=(),
            eligible=False,
            reason="cutoff",
        )
    if not contiguous:
        return LimitValidityResult(
            status="invalid/limit_coverage_gap",
            eligible_minutes=eligible_minutes,
            postponed=False,
            reason="limit_coverage_gap",
        )
    if present_minutes is not None:
        present = set(present_minutes)
        if any(minute not in present for minute in window):
            return LimitValidityResult(
                status="invalid/limit_coverage_gap",
                eligible_minutes=eligible_minutes,
                postponed=False,
                reason="limit_coverage_gap",
            )

    if first_touch_minute is not None:
        if first_touch_minute in eligible_minutes:
            return LimitValidityResult(
                status="filled",
                eligible_minutes=eligible_minutes,
                fill_minute=first_touch_minute,
                fill_ordinal=first_touch_minute - completion_minute,
                eligible=True,
                postponed=False,
            )
        if first_touch_minute in window:
            return LimitValidityResult(
                status="expired/cutoff",
                eligible_minutes=eligible_minutes,
                eligible=False,
                postponed=False,
                reason="cutoff",
            )
        return LimitValidityResult(
            status="expired/limit_validity",
            eligible_minutes=eligible_minutes,
            eligible=False,
            postponed=False,
            reason="limit_validity",
        )

    truncated_by_cutoff = window[-1] >= LIMIT_CUTOFF_MINUTE
    return LimitValidityResult(
        status="expired/cutoff" if truncated_by_cutoff else "expired/limit_validity",
        eligible_minutes=eligible_minutes,
        eligible=False,
        postponed=False,
        reason="cutoff" if truncated_by_cutoff else "limit_validity",
    )
