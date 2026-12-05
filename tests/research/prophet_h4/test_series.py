from __future__ import annotations

from datetime import datetime, timedelta, timezone

from services.research.prophet_h4.contracts import Bar, Coverage, Partition, SeriesKey, Slot, Split
from services.research.prophet_h4.series import build_origins


UTC = timezone.utc
BASE = datetime(2025, 1, 6, tzinfo=UTC)


def _part(name: str, first: int, end: int, *, missing: set[int] | None = None,
          delayed: set[int] | None = None) -> Partition:
    missing = missing or set()
    delayed = delayed or set()
    slots = tuple(Slot(BASE + timedelta(hours=4 * n), BASE + timedelta(hours=4 * (n + 1)))
                  for n in range(first, end))
    bars = []
    for n, slot in zip(range(first, end), slots):
        if n in missing:
            continue
        available = slot.close_at + (timedelta(hours=168) if n in delayed else timedelta(0))
        bars.append(Bar(slot.open_at, slot.close_at, available, 100.0, 113.0, 109.0, 100.0))
    return Partition(SeriesKey("broker-a", "XAUUSD", "H4"),
                     Split(name, slots[0].open_at, slots[-1].close_at), slots, tuple(bars),
                     Coverage(len(slots), len(bars), len(bars), len(bars) / len(slots)))


def test_target_uses_previous_close_without_gap() -> None:
    part = _part("development", 0, 24)
    ledger = build_origins((part,), "development")
    assert ledger.outcomes[part.slots[1].open_at].value == 4.0


def test_scheduled_closure_does_not_turn_into_missing() -> None:
    slots = list(_part("development", 0, 24).slots)
    slots[21] = Slot(slots[21].open_at + timedelta(hours=48), slots[21].close_at + timedelta(hours=48))
    bars = tuple(Bar(slot.open_at, slot.close_at, slot.close_at, 100, 113, 109, 100) for slot in slots)
    part = Partition(SeriesKey("broker-a", "XAUUSD", "H4"),
                     Split("development", slots[0].open_at, slots[-1].close_at),
                     tuple(slots), bars, Coverage(24, 24, 24, 1.0))
    ledger = build_origins((part,), "development")
    assert ledger.outcomes[slots[21].open_at].value == 4.0


def test_missing_expected_target_is_not_replaced() -> None:
    part = _part("development", 0, 25, missing={22})
    ledger = build_origins((part,), "development")
    target = part.slots[22]
    assert target.open_at in {origin.target.open_at for origin in ledger.origins}
    assert ledger.outcomes[target.open_at] is None
    assert part.slots[23].open_at not in ledger.outcomes or ledger.outcomes[part.slots[23].open_at] is None


def test_label_after_as_of_is_not_in_training() -> None:
    part = _part("development", 0, 45, delayed={10})
    ledger = build_origins((part,), "development")
    origin = next(item for item in ledger.origins if item.source.open_at == part.slots[40].open_at)
    assert all(label.available_at <= origin.as_of for label in origin.training)
    assert part.slots[11].open_at not in {label.target.open_at for label in origin.training}


def test_late_origin_and_phase_crossing_are_logged() -> None:
    warmup = _part("warmup", 0, 24)
    development = _part("development", 24, 48, delayed={30})
    ledger = build_origins((warmup, development), "development")
    assert any("late_origin" in item for item in ledger.exclusions)
    assert all(origin.phase == "development" for origin in ledger.origins)
    assert all(origin.source.open_at >= development.split.start for origin in ledger.origins)
    assert all(origin.target.close_at <= development.split.end for origin in ledger.origins)


def test_gap_resets_contiguous_history() -> None:
    warmup = _part("warmup", 0, 40, missing={35})
    development = _part("development", 40, 50)
    ledger = build_origins((warmup, development), "development")
    assert ledger.origins == ()
    assert any("insufficient_contiguous_history" in item for item in ledger.exclusions)
