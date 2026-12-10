"""Causal next-bar range labels and walk-forward origins."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .contracts import Bar, Partition, Slot

_MAX_EMISSION_DELAY = timedelta(seconds=120)
_MIN_HISTORY = 20


def is_observed_transition(previous_open: datetime, next_open: datetime) -> bool:
    """Whether two serialized MT5 bars are adjacent under the observed policy."""
    elapsed = next_open - previous_open
    return (timedelta(hours=3, minutes=45) <= elapsed <= timedelta(hours=4, minutes=15)
            or timedelta(hours=24) <= elapsed <= timedelta(hours=56))


@dataclass(frozen=True)
class Label:
    target: Slot
    available_at: datetime
    value: float


@dataclass(frozen=True)
class Origin:
    source: Slot
    target: Slot
    as_of: datetime
    phase: str
    training: tuple[Label, ...]
    recent_segment: tuple[Label, ...]


@dataclass(frozen=True)
class OriginLedger:
    origins: tuple[Origin, ...]
    outcomes: dict[datetime, Label | None]
    exclusions: tuple[str, ...]


def _bars_by_open(parts: tuple[Partition, ...]) -> dict[datetime, Bar]:
    bars: dict[datetime, Bar] = {}
    for part in parts:
        for bar in part.bars:
            prior = bars.get(bar.open_at)
            if prior is not None and prior != bar:
                raise ValueError("overlapping partitions contain conflicting bar values")
            bars[bar.open_at] = bar
    return bars


def _slot_index(parts: tuple[Partition, ...]) -> dict[datetime, tuple[Slot, str, datetime, datetime]]:
    result: dict[datetime, tuple[Slot, str, datetime, datetime]] = {}
    for part in parts:
        for slot in part.slots:
            previous = result.get(slot.open_at)
            if previous is not None and previous[0] != slot:
                raise ValueError("overlapping partitions contain conflicting calendar slots")
            result[slot.open_at] = (slot, part.split.name, part.split.start, part.split.end)
        for slot in part.boundary_slots:
            if slot.open_at in result and result[slot.open_at][0] != slot:
                raise ValueError("overlapping partitions contain conflicting calendar slots")
            result.setdefault(slot.open_at, (slot, "", part.split.start, part.split.end))
    return result


def build_origins(parts: tuple[Partition, ...], phase: str) -> OriginLedger:
    """Build one-step-ahead origins without exposing their future target values.

    A missing expected bar remains an outcome entry with value ``None``. Future
    outcome presence does not decide whether an origin is emitted.
    """
    ordered_slots = sorted(_slot_index(parts).values(), key=lambda row: row[0].open_at)
    metadata = {row[0].open_at: row for row in ordered_slots}
    bars = _bars_by_open(parts)
    observed_mode = any(part.sequence_mode == "observed" for part in parts)
    observed_gap_targets: set[datetime] = set()
    continuous_predecessor: dict[datetime, datetime] = {}
    if observed_mode:
        for previous, current in zip(ordered_slots, ordered_slots[1:]):
            if not is_observed_transition(previous[0].open_at, current[0].open_at):
                observed_gap_targets.add(current[0].open_at)
            else:
                continuous_predecessor[current[0].open_at] = previous[0].open_at
    labels: dict[datetime, Label | None] = {}
    for index, (source, _, _, _) in enumerate(ordered_slots[:-1]):
        target = ordered_slots[index + 1][0]
        source_bar = bars.get(source.open_at)
        target_bar = bars.get(target.open_at)
        label: Label | None = None
        if target.open_at in observed_gap_targets:
            continue
        if source_bar is not None and target_bar is not None and source_bar.close > 0:
            label = Label(target, max(source_bar.available_at, target_bar.available_at),
                          100.0 * (target_bar.high - target_bar.low) / source_bar.close)
        labels[target.open_at] = label
    if ordered_slots:
        labels.setdefault(ordered_slots[0][0].open_at, None)

    origins: list[Origin] = []
    exclusions: list[str] = []
    phase_slots = [row[0] for row in ordered_slots if row[1] == phase]
    for source in phase_slots:
        row = metadata[source.open_at]
        source_slot, _, split_start, split_end = row
        index = next((n for n, item in enumerate(ordered_slots) if item[0] == source_slot), None)
        if index is None or index + 1 >= len(ordered_slots):
            exclusions.append(f"no_scheduled_target:{source.open_at.isoformat()}")
            continue
        target, target_phase, _, target_split_end = ordered_slots[index + 1]
        if target.open_at in observed_gap_targets:
            exclusions.append(f"observed_gap:{source.open_at.isoformat()}->{target.open_at.isoformat()}")
            continue
        if source.open_at < split_start or source.open_at >= split_end or target.close_at > split_end or target_phase != phase:
            exclusions.append(f"phase_crossing:{source.open_at.isoformat()}")
            continue
        source_bar = bars.get(source.open_at)
        if source_bar is None:
            exclusions.append(f"missing_origin_bar:{source.open_at.isoformat()}")
            continue
        as_of = source_bar.available_at
        if as_of < source.close_at:
            exclusions.append(f"invalid_origin_availability:{source.open_at.isoformat()}")
            continue
        if as_of > source.close_at + _MAX_EMISSION_DELAY:
            exclusions.append(f"late_origin:{source.open_at.isoformat()}")
            continue
        if as_of >= target.close_at:
            exclusions.append(f"target_already_closed:{source.open_at.isoformat()}")
            continue
        known = [label for label in labels.values() if label is not None and label.target.close_at <= source.close_at
                 and label.available_at <= as_of]
        known.sort(key=lambda label: label.target.open_at)
        # A gap in observed labels resets the contiguous segment, while earlier
        # valid labels remain available to the expanding Prophet training set.
        recent: list[Label] = []
        expected_open = source.open_at
        source_by_target = (continuous_predecessor if observed_mode else {
            ordered_slots[n + 1][0].open_at: ordered_slots[n][0]
            for n in range(len(ordered_slots) - 1)
        })
        for label in reversed(known):
            if label.target.open_at != expected_open:
                break
            recent.append(label)
            source_label_slot = source_by_target.get(label.target.open_at)
            if source_label_slot is None:
                break
            expected_open = (source_label_slot if observed_mode else source_label_slot.open_at)
        recent.reverse()
        if len(recent) < _MIN_HISTORY:
            exclusions.append(f"insufficient_contiguous_history:{source.open_at.isoformat()}")
            continue
        origins.append(Origin(source, target, as_of, phase, tuple(known), tuple(recent)))

    return OriginLedger(tuple(origins), labels, tuple(exclusions))
