from dataclasses import replace
from datetime import datetime, timezone

import pytest

from services.research.contracts import CalendarProfile, TimeRange, SeriesKey, WeeklyOpenInterval
from services.research.validation import audit_coverage
from .helpers import START, bar, descriptor, request


@pytest.mark.parametrize('spread', ['broken', True, False, {}, -1, -0.5, float('nan'), float('inf'), -float('inf')])
def test_invalid_spread_is_audited_without_certifying_bar(spread):
    report = audit([replace(bar(), spread_points=spread)], end=START + 300)
    assert report.status == 'error'
    assert report.bars == 0
    assert report.errors == ('invalid_bar:invalid_spread:1577836800',)
    assert [(gap.interval, gap.kind) for gap in report.gaps] == [(TimeRange(START, START + 300), 'unexpected')]


def audit(bars, *, calendar=None, start=START, end=START + 900, closed=None):
    req = request(start=start, end=end)
    return audit_coverage(req.series, bars, req.requested, calendar=calendar or descriptor().calendar,
                          closed_at_utc=closed if closed is not None else end)


def test_24x7_gap_is_unexpected_not_a_weekend_heuristic():
    report = audit([bar(), bar(START + 600)])
    assert report.status == 'partial' and report.bars == 2
    assert report.first_utc == START and report.last_utc == START + 600
    assert [(g.interval, g.kind) for g in report.gaps] == [(TimeRange(START + 300, START + 600), 'unexpected')]


def test_explicit_closed_saturday_is_complete_but_unknown_calendar_is_not():
    saturday = int(datetime(2020, 1, 4, tzinfo=timezone.utc).timestamp())
    known = CalendarProfile('weekdays', tuple(WeeklyOpenInterval(d, 0, 86400) for d in range(5)), 'UTC', (), ('declared weekdays',))
    closed = audit([], calendar=known, start=saturday, end=saturday + 86400)
    assert closed.status == 'complete'
    assert closed.gaps[0].kind == 'declared_closed'
    unknown = audit([], calendar=CalendarProfile('unknown', (), 'UTC', (), ()), start=saturday, end=saturday + 86400)
    assert unknown.status == 'unknown' and unknown.gaps[0].kind == 'unknown'


def test_dated_closure_is_frozen_and_requires_evidence():
    calendar = replace(descriptor().calendar, dated_closures=(TimeRange(START, START + 900),))
    assert audit([], calendar=calendar).status == 'complete'
    assert audit([], calendar=replace(calendar, evidence=())).status == 'unknown'


def test_unclosed_bar_never_proves_coverage_at_execution_time():
    report = audit([bar(), bar(START + 300), bar(START + 600)], closed=START + 650)
    assert report.status == 'partial'
    assert report.bars == 2 and report.last_utc == START + 300
    assert report.gaps[-1].kind == 'not_closed'


def test_invalid_bar_is_blocking_and_duplicates_are_not_extra_depth():
    report = audit([bar(), bar(), bar(close=101), replace(bar(START + 300), close=float('nan')), bar(START + 600)])
    assert report.status == 'error'
    assert report.bars == 2 and report.duplicates == 2 and report.revisions == 1
    assert any('nonfinite_price' in error for error in report.errors)


def test_unknown_calendar_cannot_certify_even_a_filled_grid():
    report = audit([bar(START + i * 300) for i in range(3)], calendar=CalendarProfile('unknown', (), 'UTC', (), ()))
    assert report.status == 'unknown'


def test_unsupported_calendar_timezone_is_unknown_not_machine_local():
    report = audit([], calendar=replace(descriptor().calendar, timezone='Fixture/Not_A_Zone'))
    assert report.status == 'unknown'
    assert 'calendar_timezone_unavailable' in report.reasons


def test_unaligned_bar_is_diagnostic_not_a_fabricated_utc_grid():
    report = audit([bar(START + 1)])
    assert report.status == 'error'
    assert any('unaligned_timestamp' in e for e in report.errors)
