"""Own nonempty ICT fixture; never imports operational worker fixtures."""
from datetime import datetime, timezone

import pytest

from services.research.contracts import (
    AdapterInput, Bar, CalendarProfile, ClockProfile, CoverageReport, InstrumentKey,
    InstrumentSpec, OffsetPeriod, SeriesData, SeriesKey, TimeRange, WeeklyOpenInterval,
)


@pytest.fixture
def ict_input():
    start = int(datetime(2026, 3, 2, tzinfo=timezone.utc).timestamp())
    wave = (0, .6, 1, .6, 0, -.6, -1, -.6)
    prices = []
    for i in range(64):
        o, c = 100 + wave[i % 8], 100 + wave[(i + 1) % 8]
        prices.append((o, max(o, c) + .15, min(o, c) - .15, c))
    prices.extend([(99.4, 99.5, 98.2, 99.3), (99.3, 99.9, 99.2, 99.8),
                   (99.8, 99.85, 99.5, 99.55), (99.55, 102.4, 99.5, 102.3),
                   (102.3, 103, 101.2, 102.8)])
    for k in range(12):
        o = 102.8 - k * .24
        prices.append((o, o + .1, o - .34, o - .24))
    bars = tuple(Bar(start + i * 900, *p, 100, None, 0, start + i * 900) for i, p in enumerate(prices))
    interval = TimeRange(start, start + len(bars) * 900)
    key = SeriesKey('fixture-source', 'TEST', 'M15')
    clock = ClockProfile('utc', 'UTC', (OffsetPeriod(TimeRange(start - 1000000, interval.end + 10000000), 0),),
                         'fixture-zone-resource', ('synthetic UTC epochs',))
    calendar = CalendarProfile('247', tuple(WeeklyOpenInterval(d, 0, 86400) for d in range(7)),
                               'UTC', (), ('synthetic 24/7',))
    instrument = InstrumentSpec(.01, .01, 2, 'bid', start, 'synthetic', clock.broker_offset_schedule[0].interval)
    series = SeriesData(key, bars, instrument, clock, calendar,
                        CoverageReport(key, interval, interval.end, 'complete', len(bars), start, bars[-1].open_time_utc))
    return AdapterInput(InstrumentKey('fixture-source', 'TEST'), 'TEST', 'base', {'M15': series},
                        TimeRange(start + 64 * 900, interval.end), interval.end,
                        aliases={'TEST': 'EXPLICIT-CANONICAL'})


@pytest.fixture
def ict_config():
    return dict(timeframes=['M15'], htf='M15', window=40, min_score=0,
                include_context=False, clock_mode='native_input_parity')
