"""Small deterministic offline records; never imports a terminal or runtime."""
from dataclasses import replace

from services.research.contracts import (
    AssetClassMap, Bar, CalendarProfile, ClockProfile, CoverageReport,
    ChunkRequest, InstrumentSpec, SeriesKey, SourceDescriptor, SourceIdentity,
    TimeRange, WeeklyOpenInterval,
)
from services.research.identity import source_uid

START = 1577836800


def bar(t=START, close=100):
    return Bar(t, 100, 110, 90, close, 1, None, 0, t)


def descriptor(server='Broker', feed='research', *, calendar=None):
    source = SourceIdentity(source_uid(server, feed), server, feed)
    return SourceDescriptor(
        source, InstrumentSpec(.01, .01, 2, 'bid', START, 'current metadata assumed',
                               TimeRange(0, 4102444800)),
        ClockProfile('utc-v1', 'UTC', (), 'fixture-tz', ('UTC documented',)),
        calendar or CalendarProfile('24x7-v1', tuple(WeeklyOpenInterval(d, 0, 86400) for d in range(7)),
                                    'UTC', (), ('fixture 24x7',)),
        {'GOLD': 'XAUUSD'}, AssetClassMap('v1', ()), ('offline fixture',))


def request(desc=None, *, start=START, end=START + 300, chunk_id='c1', symbol='GOLD', timeframe='M5', policy='p1'):
    desc = desc or descriptor()
    return ChunkRequest(chunk_id, SeriesKey(desc.source.source_uid, symbol, timeframe),
                        TimeRange(start, end), end, policy)


def coverage(req, *, status='complete', bars=1, errors=()):
    return CoverageReport(req.series, req.requested, req.closed_at_utc, status,
                          bars, req.requested.start if bars else None,
                          req.requested.end - 300 if bars else None, errors=errors)
