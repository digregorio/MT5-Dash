"""Motor limite ``limit_fill_v1`` (X1) — cenário primário e sensibilidades.

Módulo puro/offline: simula uma ordem limite derivada de FVG/CE sobre barras
M1 em memória, com a política X1 aprovada em 2026-12-26. Nenhuma variante
S1/S2/I1/J1/T1, CLI, runtime, MT5 ou dado real vive aqui.

Precedência obrigatória na barra de fill em todos os cenários:
``SL -> violação estrita do extremo adverso bruto -> tratamento do alvo``.
As sensibilidades ``fill_bar_tp_first`` e ``fill_bar_target_first`` apenas
alteram o tratamento do alvo; nunca removem SL ou invalidação estrutural e
nunca sobrescrevem o registro primário.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from types import MappingProxyType

from services.orb_research.contracts import OrbBar
from services.orb_research.g4_microedges import (
    LIMIT_VALIDITY_BARS,
    Number,
    evaluate_limit_validity,
)
from services.research.contracts import ResearchError

__all__ = [
    "PRIMARY_SCENARIO",
    "SCENARIOS",
    "ENGINE_VERSION",
    "LAST_MINUTE",
    "FLAG_KEYS",
    "LimitFillRecord",
    "ScenarioCounts",
    "ScenarioReconciliation",
    "LimitFillLedger",
    "simulate_limit_order",
    "run_limit_scenarios",
    "reconcile_scenarios",
]

PRIMARY_SCENARIO = "limit_fill_v1"
SCENARIOS = ("limit_fill_v1", "fill_bar_tp_first", "fill_bar_target_first")
ENGINE_VERSION = "limit_fill_v1"
LAST_MINUTE = 959  # 15:59 NY

FLAG_KEYS = (
    "sl_first",
    "same_bar_sl_tp",
    "fill_bar_target_not_credited",
    "exit_on_fill_bar",
    "position_open_after_fill_bar",
)


@dataclass(frozen=True)
class LimitFillRecord:
    order_id: str
    scenario: str
    status: str
    filled: bool
    direction: str | None = None
    ce: Decimal | None = None
    stop: Decimal | None = None
    target: Decimal | None = None
    adverse_extreme: Decimal | None = None
    completion_minute: int | None = None
    fill_minute: int | None = None
    exit_minute: int | None = None
    fill_price: Decimal | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None
    gross_r: Decimal | None = None
    flags: Mapping[str, bool] = field(default_factory=dict)
    mtm_points: tuple[Decimal, ...] = ()
    engine_version: str = ENGINE_VERSION
    primary_overwritten: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "flags", MappingProxyType(dict(self.flags)))
        object.__setattr__(self, "mtm_points", tuple(self.mtm_points))


@dataclass(frozen=True)
class ScenarioCounts:
    scenario: str
    orders: int
    filled: int
    cancelled: int
    expired: int
    invalid: int
    open_or_censored: int
    flags: Mapping[str, int]
    status_counts: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "flags", MappingProxyType(dict(self.flags)))
        object.__setattr__(
            self, "status_counts", MappingProxyType(dict(self.status_counts))
        )


@dataclass(frozen=True)
class ScenarioReconciliation:
    counts: Mapping[str, ScenarioCounts]
    order_sets_match: bool
    primary_present_for_all_orders: bool
    primary_overwritten: bool
    totals_reconcile: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "counts", MappingProxyType(dict(self.counts)))


def _count_scenario(
    scenario: str, records: Iterable[LimitFillRecord]
) -> ScenarioCounts:
    items = list(records)
    status_counts: dict[str, int] = {}
    for record in items:
        status_counts[record.status] = status_counts.get(record.status, 0) + 1
    flags = {
        key: sum(1 for record in items if record.flags.get(key, False))
        for key in FLAG_KEYS
    }
    filled = sum(1 for record in items if record.filled)
    cancelled = sum(
        1 for record in items if record.status.startswith("cancelled/")
    )
    expired = sum(1 for record in items if record.status.startswith("expired/"))
    invalid = sum(1 for record in items if record.status.startswith("invalid/"))
    open_or_censored = sum(
        1
        for record in items
        if record.filled and record.exit_reason in (None, "end")
    )
    return ScenarioCounts(
        scenario=scenario,
        orders=len(items),
        filled=filled,
        cancelled=cancelled,
        expired=expired,
        invalid=invalid,
        open_or_censored=open_or_censored,
        flags=flags,
        status_counts=status_counts,
    )


def reconcile_scenarios(
    records: Iterable[LimitFillRecord],
) -> ScenarioReconciliation:
    items = list(records)
    scenario_names = list(SCENARIOS)
    for record in items:
        if record.scenario not in scenario_names:
            scenario_names.append(record.scenario)

    by_scenario: dict[str, list[LimitFillRecord]] = {
        scenario: [] for scenario in scenario_names
    }
    for record in items:
        by_scenario[record.scenario].append(record)

    counts = {
        scenario: _count_scenario(scenario, by_scenario[scenario])
        for scenario in scenario_names
    }

    primary_orders = {
        record.order_id
        for record in by_scenario[PRIMARY_SCENARIO]
    }
    order_sets_match = all(
        {record.order_id for record in by_scenario[scenario]}
        == primary_orders
        for scenario in scenario_names
    )
    all_orders = {record.order_id for record in items}
    primary_present_for_all_orders = all_orders <= primary_orders
    primary_overwritten = any(
        record.scenario != PRIMARY_SCENARIO and record.primary_overwritten
        for record in items
    )
    totals_reconcile = all(
        counts[scenario].orders
        == counts[scenario].filled
        + counts[scenario].cancelled
        + counts[scenario].expired
        + counts[scenario].invalid
        for scenario in scenario_names
    )
    return ScenarioReconciliation(
        counts=counts,
        order_sets_match=order_sets_match,
        primary_present_for_all_orders=primary_present_for_all_orders,
        primary_overwritten=primary_overwritten,
        totals_reconcile=totals_reconcile,
    )


class LimitFillLedger:
    """Ledger determinístico em memória para registros de cenário X1."""

    def __init__(self) -> None:
        self._records: list[LimitFillRecord] = []
        self._keys: set[tuple[str, str]] = set()

    def add(self, record: LimitFillRecord) -> None:
        key = (record.order_id, record.scenario)
        if key in self._keys:
            raise ResearchError(
                "duplicate_limit_ledger_record",
                f"duplicate record for order_id={record.order_id!r} "
                f"scenario={record.scenario!r}",
            )
        self._keys.add(key)
        self._records.append(record)

    def add_scenarios(self, records: Iterable[LimitFillRecord]) -> None:
        for record in records:
            self.add(record)

    @property
    def records(self) -> tuple[LimitFillRecord, ...]:
        return tuple(self._records)

    def for_order(self, order_id: str) -> tuple[LimitFillRecord, ...]:
        return tuple(
            record for record in self._records if record.order_id == order_id
        )

    def primary_records(self) -> tuple[LimitFillRecord, ...]:
        return tuple(
            record
            for record in self._records
            if record.scenario == PRIMARY_SCENARIO
        )

    def reconcile(self) -> ScenarioReconciliation:
        return reconcile_scenarios(self._records)


def _base_flags() -> dict[str, bool]:
    return {key: False for key in FLAG_KEYS}


def _finite_or_none(value: Number) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _price(bar: OrbBar, name: str) -> Decimal:
    return Decimal(str(getattr(bar, name)))


def _make_record(
    *,
    order_id: str,
    scenario: str,
    status: str,
    filled: bool,
    direction: str | None = None,
    ce: Decimal | None = None,
    stop: Decimal | None = None,
    target: Decimal | None = None,
    adverse_extreme: Decimal | None = None,
    completion_minute: int | None = None,
    fill_minute: int | None = None,
    exit_minute: int | None = None,
    fill_price: Decimal | None = None,
    exit_price: Decimal | None = None,
    exit_reason: str | None = None,
    gross_r: Decimal | None = None,
    flags: dict[str, bool] | None = None,
    mtm_points: tuple[Decimal, ...] = (),
) -> LimitFillRecord:
    return LimitFillRecord(
        order_id=order_id,
        scenario=scenario,
        status=status,
        filled=filled,
        direction=direction,
        ce=ce,
        stop=stop,
        target=target,
        adverse_extreme=adverse_extreme,
        completion_minute=completion_minute,
        fill_minute=fill_minute,
        exit_minute=exit_minute,
        fill_price=fill_price,
        exit_price=exit_price,
        exit_reason=exit_reason,
        gross_r=gross_r,
        flags=flags if flags is not None else _base_flags(),
        mtm_points=mtm_points,
    )


def simulate_limit_order(
    *,
    order_id: str,
    direction: str,
    ce: Number,
    stop: Number,
    target: Number,
    adverse_extreme: Number,
    completion_minute: int,
    bars_by_minute: Mapping[int, OrbBar],
    scenario: str = PRIMARY_SCENARIO,
    monitor_from_minute: int | None = None,
) -> LimitFillRecord:
    if scenario not in SCENARIOS:
        return _make_record(
            order_id=order_id,
            scenario=scenario,
            status="invalid/scenario",
            filled=False,
            direction=direction if direction in ("long", "short") else None,
            completion_minute=completion_minute,
        )
    if direction not in ("long", "short"):
        return _make_record(
            order_id=order_id,
            scenario=scenario,
            status="invalid/direction",
            filled=False,
            completion_minute=completion_minute,
        )

    ce_d = _finite_or_none(ce)
    stop_d = _finite_or_none(stop)
    target_d = _finite_or_none(target)
    adverse_d = _finite_or_none(adverse_extreme)
    if ce_d is None or stop_d is None or target_d is None or adverse_d is None:
        return _make_record(
            order_id=order_id,
            scenario=scenario,
            status="invalid/nonfinite",
            filled=False,
            direction=direction,
            completion_minute=completion_minute,
        )

    geometry_valid = (
        stop_d > ce_d > target_d if direction == "short" else stop_d < ce_d < target_d
    )
    if not geometry_valid:
        return _make_record(
            order_id=order_id,
            scenario=scenario,
            status="invalid/limit_geometry",
            filled=False,
            direction=direction,
            ce=ce_d,
            stop=stop_d,
            target=target_d,
            adverse_extreme=adverse_d,
            completion_minute=completion_minute,
        )

    base_fields = {
        "order_id": order_id,
        "scenario": scenario,
        "direction": direction,
        "ce": ce_d,
        "stop": stop_d,
        "target": target_d,
        "adverse_extreme": adverse_d,
        "completion_minute": completion_minute,
    }

    window = tuple(
        range(
            completion_minute + 1,
            completion_minute + 1 + LIMIT_VALIDITY_BARS,
        )
    )
    validity = evaluate_limit_validity(
        completion_minute=completion_minute, first_touch_minute=None
    )
    eligible_minutes = validity.eligible_minutes
    if not eligible_minutes:
        return _make_record(
            status="expired/cutoff", filled=False, **base_fields
        )

    monitor_start = (
        completion_minute if monitor_from_minute is None else monitor_from_minute
    )

    def _touches_target(bar: OrbBar) -> bool:
        if direction == "short":
            return _price(bar, "low") <= target_d
        return _price(bar, "high") >= target_d

    def _violates_adverse(bar: OrbBar) -> bool:
        if direction == "short":
            return _price(bar, "high") > adverse_d
        return _price(bar, "low") < adverse_d

    def _touches_limit(bar: OrbBar) -> bool:
        if direction == "short":
            return _price(bar, "high") >= ce_d
        return _price(bar, "low") <= ce_d

    # Contiguidade até o primeiro toque elegível (ou até o fim da janela se
    # não houver toque). Minutos ausentes depois do fill não invalidam a
    # ordem: os dados podem terminar antes de 15:59 (saída ``end`` censurada).
    first_touch = next(
        (
            minute
            for minute in eligible_minutes
            if minute in bars_by_minute
            and _touches_limit(bars_by_minute[minute])
        ),
        None,
    )
    required_contiguous = (
        tuple(range(completion_minute + 1, first_touch + 1))
        if first_touch is not None
        else window
    )
    if any(minute not in bars_by_minute for minute in required_contiguous):
        return _make_record(
            status="invalid/limit_coverage_gap", filled=False, **base_fields
        )
    if first_touch is None:
        expiry = evaluate_limit_validity(
            completion_minute=completion_minute,
            first_touch_minute=None,
            present_minutes=window,
            contiguous=True,
        )
        return _make_record(status=expiry.status, filled=False, **base_fields)

    # Barra(s) estritamente antes da janela elegível (por padrão inclui a
    # barra de conclusão c, que não pode preencher porque o FVG só é
    # conhecido no seu close).
    for minute in sorted(
        m
        for m in bars_by_minute
        if monitor_start <= m <= completion_minute
    ):
        bar = bars_by_minute[minute]
        if _touches_target(bar):
            return _make_record(
                status="cancelled/target_prefill", filled=False, **base_fields
            )
        if _violates_adverse(bar):
            return _make_record(
                status="cancelled/adverse_extreme_prefill",
                filled=False,
                **base_fields,
            )

    fill_minute: int | None = None
    fill_bar: OrbBar | None = None
    for minute in eligible_minutes:
        bar = bars_by_minute[minute]
        if _touches_limit(bar):
            fill_minute = minute
            fill_bar = bar
            break
        if minute >= monitor_start:
            if _touches_target(bar):
                return _make_record(
                    status="cancelled/target_prefill",
                    filled=False,
                    **base_fields,
                )
            if _violates_adverse(bar):
                return _make_record(
                    status="cancelled/adverse_extreme_prefill",
                    filled=False,
                    **base_fields,
                )

    if fill_bar is None or fill_minute is None:
        return _make_record(
            status="expired/limit_validity",
            filled=False,
            **base_fields,
        )

    risk = abs(ce_d - stop_d)
    sign = Decimal(-1) if direction == "short" else Decimal(1)

    def _r(price: Decimal) -> Decimal:
        return sign * (price - ce_d) / risk

    bar_high = _price(fill_bar, "high")
    bar_low = _price(fill_bar, "low")
    bar_close = _price(fill_bar, "close")

    if direction == "short":
        sl_touched = bar_high >= stop_d
        target_touched = bar_low <= target_d
        adverse_violated = bar_high > adverse_d
    else:
        sl_touched = bar_low <= stop_d
        target_touched = bar_high >= target_d
        adverse_violated = bar_low < adverse_d

    # Precedência X1 na barra de fill: SL -> adverso estrito -> alvo.
    if sl_touched:
        flags = _base_flags()
        flags["sl_first"] = target_touched
        flags["same_bar_sl_tp"] = target_touched
        flags["exit_on_fill_bar"] = True
        flags["position_open_after_fill_bar"] = False
        gross_r = _r(stop_d)
        return _make_record(
            status="filled",
            filled=True,
            fill_minute=fill_minute,
            exit_minute=fill_minute,
            fill_price=ce_d,
            exit_price=stop_d,
            exit_reason="sl",
            gross_r=gross_r,
            flags=flags,
            mtm_points=(Decimal(0), gross_r),
            **base_fields,
        )

    if adverse_violated:
        return _make_record(
            status="cancelled/fill_bar_adverse_extreme_ambiguous",
            filled=False,
            **base_fields,
        )

    if target_touched:
        if scenario == "fill_bar_target_first":
            return _make_record(
                status="cancelled/target_before_fill",
                filled=False,
                **base_fields,
            )
        if scenario == "fill_bar_tp_first":
            flags = _base_flags()
            flags["exit_on_fill_bar"] = True
            flags["position_open_after_fill_bar"] = False
            gross_r = _r(target_d)
            return _make_record(
                status="filled",
                filled=True,
                fill_minute=fill_minute,
                exit_minute=fill_minute,
                fill_price=ce_d,
                exit_price=target_d,
                exit_reason="tp",
                gross_r=gross_r,
                flags=flags,
                mtm_points=(Decimal(0), gross_r),
                **base_fields,
            )
        flags = _base_flags()
        flags["fill_bar_target_not_credited"] = True
        flags["position_open_after_fill_bar"] = True
        mtm: list[Decimal] = [Decimal(0), _r(bar_close)]
    else:
        flags = _base_flags()
        flags["position_open_after_fill_bar"] = True
        mtm = [Decimal(0), _r(bar_close)]

    exit_minute: int | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None

    present_after = sorted(
        m for m in bars_by_minute if fill_minute < m <= LAST_MINUTE
    )
    for minute in present_after:
        bar = bars_by_minute[minute]
        open_p = _price(bar, "open")
        high_p = _price(bar, "high")
        low_p = _price(bar, "low")
        close_p = _price(bar, "close")

        gap_sl: bool | None
        if direction == "long":
            if open_p < stop_d:
                gap_sl = True
            elif open_p > target_d:
                gap_sl = False
            else:
                gap_sl = None
        else:
            if open_p > stop_d:
                gap_sl = True
            elif open_p < target_d:
                gap_sl = False
            else:
                gap_sl = None
        if gap_sl is not None:
            exit_price = open_p if gap_sl else target_d
            exit_reason = "gap_sl" if gap_sl else "gap_tp"
            exit_minute = minute
            mtm.append(_r(exit_price))
            break

        if direction == "long":
            sl_touch = low_p <= stop_d
            tp_touch = high_p >= target_d
        else:
            sl_touch = high_p >= stop_d
            tp_touch = low_p <= target_d
        if sl_touch or tp_touch:
            if sl_touch:
                exit_price = stop_d
                exit_reason = "sl"
                if tp_touch:
                    flags["sl_first"] = True
                    flags["same_bar_sl_tp"] = True
            else:
                exit_price = target_d
                exit_reason = "tp"
            exit_minute = minute
            mtm.append(_r(exit_price))
            break

        mtm.append(_r(close_p))
        if minute == LAST_MINUTE:
            exit_price = close_p
            exit_reason = "session_close"
            exit_minute = LAST_MINUTE
            break

    if exit_reason is None or exit_price is None or exit_minute is None:
        if present_after:
            last_minute = present_after[-1]
            last_bar = bars_by_minute[last_minute]
        else:
            last_minute = fill_minute
            last_bar = fill_bar
        exit_price = _price(last_bar, "close")
        exit_reason = "end"
        exit_minute = last_minute

    gross_r = _r(exit_price)
    return _make_record(
        status="filled",
        filled=True,
        fill_minute=fill_minute,
        exit_minute=exit_minute,
        fill_price=ce_d,
        exit_price=exit_price,
        exit_reason=exit_reason,
        gross_r=gross_r,
        flags=flags,
        mtm_points=tuple(mtm),
        **base_fields,
    )


def run_limit_scenarios(
    *,
    order_id: str,
    direction: str,
    ce: Number,
    stop: Number,
    target: Number,
    adverse_extreme: Number,
    completion_minute: int,
    bars_by_minute: Mapping[int, OrbBar],
    monitor_from_minute: int | None = None,
) -> tuple[LimitFillRecord, LimitFillRecord, LimitFillRecord]:
    records = tuple(
        simulate_limit_order(
            order_id=order_id,
            direction=direction,
            ce=ce,
            stop=stop,
            target=target,
            adverse_extreme=adverse_extreme,
            completion_minute=completion_minute,
            bars_by_minute=bars_by_minute,
            scenario=scenario,
            monitor_from_minute=monitor_from_minute,
        )
        for scenario in SCENARIOS
    )
    return records  # type: ignore[return-value]
