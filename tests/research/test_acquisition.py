from dataclasses import replace

import pytest

from services.research.acquisition import acquire, plan_chunks
from services.research.archive import HistoryArchive
from services.research.contracts import AcquisitionSpec, CalendarProfile, FetchResult, InstrumentKey, ResearchError, SeriesKey, TimeRange
from .helpers import START, bar, descriptor


class Provider:
    def __init__(self, responses):
        self.responses, self.calls = iter(responses), []

    def fetch(self, req):
        self.calls.append(req)
        result = next(self.responses)
        if isinstance(result, BaseException):
            raise result
        return result


def spec_for(desc=None, *, end=START + 900, **kwargs):
    desc = desc or descriptor()
    return AcquisitionSpec(desc.source, (SeriesKey(desc.source.source_uid, 'GOLD', 'M5'),),
                           TimeRange(START, end), end, (desc,), **kwargs)


def open_archive(root):
    return HistoryArchive(root / 'archive.sqlite', root=root, forbidden=[])


def test_planner_uses_7_days_m5_30_days_others_and_hashes_policy():
    s = spec_for(end=START + 61 * 86400)
    s = replace(s, series=tuple(replace(s.series[0], timeframe=tf) for tf in ('M5', 'M15', 'H1', 'H4')))
    chunks = plan_chunks(s)
    m5 = [c for c in chunks if c.series.timeframe == 'M5']
    assert len(m5) == 9 and m5[0].requested == TimeRange(START, START + 7 * 86400)
    for tf in ('M15', 'H1', 'H4'):
        assert len([c for c in chunks if c.series.timeframe == tf]) == 3
    assert chunks[-1].requested.end == s.requested.end
    assert plan_chunks(s) == plan_chunks(replace(s, refresh=True))
    assert chunks[0].chunk_id != plan_chunks(replace(s, max_attempts=2))[0].chunk_id


def test_dry_run_never_fetches_or_touches_archive(tmp_path):
    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError('dry-run touched ' + name)
    result = acquire(spec_for(), Forbidden(), Forbidden(), sleep=Forbidden(), dry_run=True)
    assert result.status == 'dry_run' and result.planned and result.reports == ()
    assert list(tmp_path.iterdir()) == []


def test_resume_skips_only_audited_matching_chunks(tmp_path):
    s = spec_for(end=START + 2 * 86400, m5_chunk_days=1)
    first_day = tuple(bar(START + i * 300) for i in range(288))
    second_day = tuple(bar(START + 86400 + i * 300) for i in range(288))
    archive = open_archive(tmp_path)
    p = Provider([FetchResult(first_day), KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        acquire(s, p, archive, sleep=lambda _: None)
    assert archive.watermark() == 1
    resumed = Provider([FetchResult(second_day)])
    result = acquire(s, resumed, archive, sleep=lambda _: None)
    assert len(resumed.calls) == 1 and result.status == 'complete'
    with archive.snapshot() as snap:
        actual = tuple(snap.read_series(s.series[0], s.requested))
    baseline = open_archive(tmp_path / 'uninterrupted')
    acquire(s, Provider([FetchResult(first_day), FetchResult(second_day)]), baseline, sleep=lambda _: None)
    with baseline.snapshot() as snap:
        assert actual == tuple(snap.read_series(s.series[0], s.requested))
    archive.close()
    baseline.close()


def test_empty_unknown_calendar_is_not_complete(tmp_path):
    desc = replace(descriptor(), calendar=CalendarProfile('unknown', (), 'UTC', (), ()))
    s = spec_for(desc)
    p, waits, archive = Provider([FetchResult(()), FetchResult(())]), [], open_archive(tmp_path)
    result = acquire(s, p, archive, sleep=waits.append)
    assert result.status == 'partial' and result.reports[0].status == 'unknown'
    assert len(p.calls) == 2 and waits == [1.0]
    with archive.snapshot() as snap:
        audit = snap.series_audit(s.series[0], s.requested)
        assert len(audit.attempts) == 2 and len(audit.descriptors) == 1
    # Partial/unknown checkpoints require refresh, never an implicit retry loop.
    assert acquire(s, Provider([]), archive, sleep=waits.append).status == 'partial'
    archive.close()


def test_partial_then_transport_error_persists_every_attempt_and_bars(tmp_path):
    archive = open_archive(tmp_path)
    p = Provider([FetchResult((bar(),)), FetchResult((), 'transport', 'fixture'), FetchResult((), 'transport', 'fixture')])
    waits = []
    result = acquire(spec_for(), p, archive, sleep=waits.append)
    assert result.status == 'partial' and waits == [1.0, 2.0]
    assert 'transport' in result.errors
    with archive.snapshot() as snap:
        audit = snap.series_audit(spec_for().series[0], spec_for().requested)
        assert len(audit.attempts) == 3 and audit.unresolved_errors == ('transport',)
        assert len(list(snap.read_series(spec_for().series[0], spec_for().requested))) == 1
    archive.close()


def test_repeated_partial_response_is_not_progress_or_extra_coverage(tmp_path):
    archive = open_archive(tmp_path)
    p = Provider([FetchResult((bar(),))] * 3)
    result = acquire(spec_for(), p, archive, sleep=lambda _: None)
    assert len(p.calls) == 3 and result.status == 'partial'
    assert result.reports[0].bars == 1
    archive.close()


def test_overlap_is_filtered_and_refresh_keeps_latest_revision(tmp_path):
    archive = open_archive(tmp_path)
    s = spec_for(end=START + 300)
    p = Provider([FetchResult((bar(START - 300), bar(), bar(), bar(START + 300)))])
    result = acquire(s, p, archive, sleep=lambda _: None)
    assert result.status == 'complete'
    assert result.reports[0].duplicates == 1
    acquire(replace(s, refresh=True), Provider([FetchResult((bar(close=101),))]), archive, sleep=lambda _: None)
    with archive.snapshot() as snap:
        assert list(snap.read_series(s.series[0], s.requested))[0].close == 101
    archive.close()


def test_invalid_bar_is_quarantined_and_blocks_coverage(tmp_path):
    archive = open_archive(tmp_path)
    invalid = replace(bar(START + 300), close=float('nan'))
    p = Provider([FetchResult((bar(), invalid, bar(START + 600)))] * 3)
    s = spec_for()
    result = acquire(s, p, archive, sleep=lambda _: None)
    assert result.status == 'partial' and result.reports[0].status == 'error'
    with archive.snapshot() as snap:
        assert len(list(snap.read_series(s.series[0], s.requested))) == 2
        assert snap.series_audit(s.series[0], s.requested).attempts[0].diagnostics['quarantine'][0]['code'] == 'nonfinite_price'
    archive.close()


def test_before_available_history_does_not_move_requested_start(tmp_path):
    archive = open_archive(tmp_path)
    result = acquire(spec_for(), Provider([FetchResult((bar(START + 600),))] * 3), archive, sleep=lambda _: None)
    assert result.reports[0].requested.start == START
    assert result.reports[0].first_utc == START + 600 and result.status == 'partial'
    archive.close()


def test_error_of_one_symbol_keeps_other_symbol_complete(tmp_path):
    archive = open_archive(tmp_path)
    desc = descriptor()
    key = InstrumentKey(desc.source.source_uid, 'GOLD')
    first = replace(desc, instrument_key=key)
    second = replace(desc, instrument_key=replace(key, broker_symbol='BAD'))
    s = replace(spec_for(first, end=START + 300),
                series=(SeriesKey(key.source_uid, 'GOLD', 'M5'), SeriesKey(key.source_uid, 'BAD', 'M5')),
                descriptors=(first, second))
    p = Provider([FetchResult((bar(),)), FetchResult((), 'transport', 'fixture'), FetchResult((), 'transport', 'fixture')])
    result = acquire(s, p, archive, sleep=lambda _: None)
    assert result.status == 'partial'
    assert [r.status for r in result.reports] == ['complete', 'error']
    archive.close()


@pytest.mark.parametrize('spread', ['broken', True])
def test_invalid_spread_preserves_checkpoint_and_continues_next_instrument(tmp_path, spread):
    desc = descriptor()
    key = InstrumentKey(desc.source.source_uid, 'BAD')
    bad = replace(desc, instrument_key=key)
    good = replace(desc, instrument_key=replace(key, broker_symbol='GOLD'))
    s = replace(spec_for(bad, end=START + 300, max_attempts=1),
                series=(SeriesKey(key.source_uid, 'BAD', 'M5'), SeriesKey(key.source_uid, 'GOLD', 'M5')),
                descriptors=(bad, good))
    malformed = replace(bar(), spread_points=spread)
    p = Provider([FetchResult((malformed,)), FetchResult((bar(),))])
    archive = open_archive(tmp_path)
    try:
        result = acquire(s, p, archive, sleep=lambda _: None)
        assert result.status == 'partial'
        assert [r.status for r in result.reports] == ['error', 'complete']
        assert result.errors == ('invalid_bar:invalid_spread:1577836800',)
        assert [req.series.broker_symbol for req in p.calls] == ['BAD', 'GOLD']
        assert archive.watermark() == 2
    finally:
        archive.close()
    reopened = open_archive(tmp_path)
    try:
        with reopened.snapshot() as snap:
            audit = snap.series_audit(s.series[0], s.requested)
            assert len(audit.checkpoints) == 1
            assert audit.unresolved_errors == ('invalid_bar:invalid_spread:1577836800',)
            assert len(audit.attempts) == 1
            assert audit.attempts[0].diagnostics['quarantine'] == (
                {'time': START, 'code': 'invalid_spread', 'payload_repr': repr(malformed)},)
            assert tuple(snap.read_series(s.series[0], s.requested)) == ()
            assert tuple(snap.read_series(s.series[1], s.requested)) == (bar(),)
        resumed = acquire(s, Provider([]), reopened, sleep=lambda _: None)
        assert resumed.errors == result.errors
        assert [r.status for r in resumed.reports] == ['error', 'complete']
    finally:
        reopened.close()


def test_multiple_symbols_require_explicit_descriptor_binding_before_fetch(tmp_path):
    s = spec_for()
    s = replace(s, series=(s.series[0], replace(s.series[0], broker_symbol='OTHER')))
    with pytest.raises(ResearchError, match='ambiguous_descriptor'):
        acquire(s, Provider([]), None, sleep=lambda _: None)


@pytest.mark.parametrize('kwargs', [{'max_attempts': 4}, {'max_attempts': 0}, {'m5_chunk_days': 0}])
def test_invalid_retry_or_chunk_policy_fails_before_fetch(kwargs):
    with pytest.raises(ResearchError, match='invalid_acquisition_policy'):
        plan_chunks(spec_for(**kwargs))
